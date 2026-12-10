"""What the overlay shows, worked out as the game goes (no clicks).

- Route plan: when the game asks for the next room, or when the map is opened by hand (from the bridge mod);
  by hand it shows the plan made at the last map decision.
- Card reward, event, card choice: the model's pick on the screen and the reason for each option.
- Deck check: when the deck view is opened (from the bridge mod), for the deck as of the last screen outside
  combat.

One analysis runs at a time on the companion's own copy of the model; the newest screen goes first. Each panel
can be turned off in the settings, and a turned-off panel is never computed.
"""
from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from typing import Any

log = logging.getLogger("companion.auto")

SETTING = {"route": "show_route", "card": "show_card_reward", "event": "show_event", "choice": "show_card_choice",
           "deck": "show_deck"}
KEEP = 16  # results kept


@dataclass
class Info:
    seq: int
    kind: str
    kind_sub: int
    in_combat: bool
    floor: int
    act: int
    panel: str | None


class Auto:
    def __init__(self, app: Any, bridge: Any = None) -> None:
        self.app = app
        self.bridge = bridge
        self._wake = threading.Event()
        self._lock = threading.Lock()
        self._info: dict[int, Info | None] = {}
        self._results: dict[tuple[str, int, str], tuple[str, Any]] = {}
        self.busy: tuple[str, int, str] | None = None
        self.version = 0

    def start(self) -> None:
        threading.Thread(target=self._loop, name="auto", daemon=True).start()

    def poke(self, *_: Any) -> None:
        self._wake.set()

    # ------------------------------------------------------------------ screens
    def info(self, ex: Any) -> Info | None:
        if ex.seq in self._info:
            return self._info[ex.seq]
        out = None
        link = self.app.link
        if link is not None and ex.frame:
            try:
                from whatif.engine import screen_panel

                f = link.parse(ex.frame)
                S, g = link.S, f.gvals
                k = int(g[S.G.KIND])
                kind = S.Kind(k).name if k in S.Kind._value2member_map_ else str(k)
                sub, combat = int(g[S.G.KIND_SUB]), bool(g[S.G.IN_COMBAT])
                out = Info(ex.seq, kind, sub, combat, int(g[S.G.TOTAL_FLOOR]), int(g[S.G.ACT_INDEX]) + 1,
                           screen_panel(kind, sub, combat))
            except Exception:  # noqa: BLE001
                log.exception("could not read screen %d", ex.seq)
        if len(self._info) > 400:
            self._info = {k: v for k, v in self._info.items() if k > ex.seq - 200}
        self._info[ex.seq] = out
        return out

    def _exchanges(self) -> list[Any]:
        """This game's screens, newest first. SpireAdvisor's preview ("peek") requests count: it sends them for
        what is on screen, and when you play by hand the map often comes only as a preview."""
        rec = self.app.recorder
        ex = rec.latest()
        if ex is None:
            return []
        return list(reversed(rec.history(ex.game)))

    def _on(self, panel: str) -> bool:
        s = self.app.settings
        return bool(s.get(SETTING[panel]))

    def target(self) -> tuple[str, Any, Info, bool] | None:
        """(panel, exchange, its screen, by hand) for what should be on screen now, or None."""
        exs = self._exchanges()
        if not exs:
            return None
        b = self.bridge
        bridge_on = b is not None and b.alive
        if bridge_on and b.deck_open:
            if not self._on("deck"):
                return None
            for e in exs:
                i = self.info(e)
                if i is not None and not i.in_combat:
                    return ("deck", e, i, True)
            return None
        cur, ci = exs[0], self.info(exs[0])
        if ci is not None and ci.panel == "route":  # the game asks for the next room: the map is open
            return ("route", cur, ci, False) if self._on("route") else None
        if bridge_on and b.map_open:
            if not self._on("route"):
                return None
            for e in exs:
                i = self.info(e)
                if i is not None and i.kind == "MAP":
                    return ("route", e, i, True)
            return None
        if ci is not None and ci.panel is not None and self._on(ci.panel):
            return (ci.panel, cur, ci, False)
        return None

    # ------------------------------------------------------------------ the panel
    def panel(self) -> dict[str, Any] | None:
        t = self.target()
        if t is None:
            return None
        name, ex, info, by_hand = t
        lang = str(self.app.settings.get("language"))
        key = (name, ex.seq, lang)
        with self._lock:
            res = self._results.get(key)
        out: dict[str, Any] = {"kind": name, "seq": ex.seq, "floor": info.floor, "act": info.act, "lang": lang,
                               "by_hand": by_hand, "status": "working", "data": None, "error": ""}
        if res is not None:
            if res[0] == "ok":
                if name in ("event", "choice") and len(res[1].get("rows", [])) < 2:
                    return None  # one way on: nothing to choose
                out["status"], out["data"] = "ready", res[1]
            else:
                out["status"], out["error"] = "error", res[1]
        else:
            self.poke()
        return out

    # ------------------------------------------------------------------ the work
    def _jobs(self) -> list[tuple[str, Any]]:
        """What to compute: what's on screen, then the current decision's panel (ready before it's needed)."""
        jobs: list[tuple[str, Any]] = []
        t = self.target()
        if t is not None:
            jobs.append((t[0], t[1]))
        exs = self._exchanges()
        if exs:
            ci = self.info(exs[0])
            if ci is not None and ci.panel is not None and self._on(ci.panel) and (ci.panel, exs[0]) not in jobs:
                jobs.append((ci.panel, exs[0]))
        return jobs

    def _loop(self) -> None:
        while True:
            self._wake.wait(1.0)
            self._wake.clear()
            try:
                while self._step():
                    pass
            except Exception:  # noqa: BLE001
                log.exception("overlay analysis failed")

    def _step(self) -> bool:
        """Run the first job not done yet; True if one ran (there may be more)."""
        lang = str(self.app.settings.get("language"))
        for name, ex in self._jobs():
            key = (name, ex.seq, lang)
            with self._lock:
                if key in self._results:
                    continue
            self._run(name, ex, key)
            return True
        return False

    def _run(self, name: str, ex: Any, key: tuple[str, int, str]) -> None:
        lang = key[2]
        self.busy = key
        try:
            eng = self.app.get_engine()
            if name in ("route", "card"):
                data = eng.compare(ex, lang=lang)
            elif name == "event":
                data = eng.picks(ex, lang, "event")
            elif name == "choice":
                data = eng.picks(ex, lang, "card")
            else:
                data = eng.deck(ex, lang=lang)
            res: tuple[str, Any] = ("ok", data)
            log.info("%s for decision %d ready in %.0f ms", name, ex.seq, float(data.get("ms", 0.0)))
        except Exception as e:  # noqa: BLE001
            log.exception("%s for decision %d failed", name, ex.seq)
            res = ("error", f"{type(e).__name__}: {e}"[:300])
        finally:
            self.busy = None
        with self._lock:
            self._results[key] = res
            if len(self._results) > KEEP:
                for k in sorted(self._results, key=lambda k: k[1])[:len(self._results) - KEEP]:
                    del self._results[k]
            self.version += 1

    def forget(self) -> None:
        """Drop all results (the language or the what-if code changed)."""
        with self._lock:
            self._results.clear()
            self.version += 1
        self.poke()
