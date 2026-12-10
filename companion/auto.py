"""What the overlay shows, worked out as the game goes (no clicks).

- Route plan: when the game asks for the next room, or when the map is opened by hand (from the bridge mod);
  by hand it shows the plan made at the last map decision.
- Card reward, event, card choice: the model's pick on the screen and the reason for each option.
- Deck check: when the deck view is opened (from the bridge mod), for the deck as of the last screen outside
  combat.
- Fight: in combat, the HP the model expected the fight to cost (at its start and now) and what it has cost so
  far, from SpireAdvisor's own replies (no extra work). The route plan and card rewards also say what the last
  fight cost, and the route plan what fights like the next rooms have cost you.
- Run status (route plan): strengths, weaknesses and whether the deck is ready for the elites ahead.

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
           "deck": "show_deck", "fight": "show_fight_hp"}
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
        self._fights: Any = None  # whatif.fights.FightLog, fed every exchange
        self._logged: Any = None  # whatif.fights.LoggedFights

    def on_exchange(self, ex: Any) -> None:
        """Recorder listener (its worker thread): follow the fights, then wake the worker."""
        link = self.app.link
        if link is not None:
            try:
                if self._fights is None:
                    from whatif.fights import FightLog

                    self._fights = FightLog()
                self._fights.feed(link, ex)
            except Exception:  # noqa: BLE001
                log.exception("could not follow the fight")
        self.poke()

    def fights(self, game: str) -> list[Any]:
        return self._fights.fights(game) if self._fights is not None else []

    def _key(self, name: str, ex: Any) -> tuple[str, int, str]:
        """A result's key: the screen, the language, and for the route plan which extras were asked for."""
        s = self.app.settings
        lang = str(s.get("language"))
        if name == "route":
            lang += "|" + "".join(c for c, k in (("s", "show_strengths"), ("r", "show_ready"), ("n", "show_next_fight"))
                                  if s.get(k))
        return (name, ex.seq, lang)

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
        if ci is not None and ci.in_combat:
            fl = self.fights(cur.game)
            if self._on("fight") and fl and not fl[-1].done:
                return ("fight", cur, ci, False)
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
        out: dict[str, Any] = {"kind": name, "seq": ex.seq, "floor": info.floor, "act": info.act, "lang": lang,
                               "by_hand": by_hand, "status": "working", "data": None, "error": ""}
        fl = self.fights(ex.game)
        if name == "fight":  # nothing to compute: SpireAdvisor's replies have it all
            if not fl:
                return None
            out["status"], out["data"] = "ready", {"fight": fl[-1].view()}
            return out
        done = [x for x in fl if x.done]
        if done and name in ("route", "card"):
            out["last_fight"] = done[-1].view()
        key = self._key(name, ex)
        with self._lock:
            res = self._results.get(key)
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
        if t is not None and t[0] != "fight":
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
        for name, ex in self._jobs():
            key = self._key(name, ex)
            with self._lock:
                if key in self._results:
                    continue
            self._run(name, ex, key)
            return True
        return False

    def _run(self, name: str, ex: Any, key: tuple[str, int, str]) -> None:
        lang, extras = (key[2].split("|", 1) + [""])[:2]
        self.busy = key
        try:
            eng = self.app.get_engine()
            if name in ("route", "card"):
                data = eng.compare(ex, lang=lang)
                if name == "route":
                    data = dict(data)
                    if "s" in extras or "r" in extras:
                        try:
                            data["status"] = eng.status(ex, lang)
                        except Exception:  # noqa: BLE001 - the route plan still stands
                            log.exception("run status failed")
                    if "n" in extras:
                        data["next_fights"] = self._next_fights(ex)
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

    def _next_fights(self, ex: Any) -> dict:
        """What fights like the next rooms have cost: this run's act, else the logged runs (read once)."""
        try:
            from companion import paths
            from companion.gamelog import _safe
            from whatif import fights

            link = self.app.link
            f = link.parse(ex.frame)
            S = link.S
            act = int(f.gvals[int(S.G.ACT_INDEX)]) + 1
            char = int(f.table(S.Table.SEATS)[0][int(S.SeatCol.CHARACTER_ID)])
            if self._logged is None:
                self._logged = fights.LoggedFights(paths.companion_data_dir() / "fight_summary.json")
            logs = sorted((paths.companion_data_dir() / "logs").glob("*.sarec.gz"))
            mine = {p.name for p in logs if _safe(ex.game) in p.name}
            logged = self._logged.load(link, logs, skip=mine)
            return fights.next_fights(self.fights(ex.game), logged, act, char)
        except Exception:  # noqa: BLE001
            log.exception("could not sum up the fights")
            return {}

    def forget(self) -> None:
        """Drop all results (the language or the what-if code changed)."""
        with self._lock:
            self._results.clear()
            self.version += 1
        self.poke()
