"""HP lost in fights: what the model expected and what happened, from the screens SpireAdvisor is asked about.

SpireAdvisor's reply to every screen in a fight carries the model's predicted HP after the fight (``hp_pred``,
a share of max HP). The first one is the expectation at the start; the latest one is the expectation now. A fight
ends at the first screen outside combat (usually the rewards).

Before a fight nothing can be predicted (the monsters, their moves and your draws aren't known yet), so the
next room on the map gets what fights of that kind have cost you: in this run's act first, else in your logged
runs with the same character and act.
"""
from __future__ import annotations

import json
import logging
import threading
from dataclasses import asdict, dataclass
from pathlib import Path
from statistics import mean
from typing import Any

log = logging.getLogger("whatif.fights")

ROOMS = ("Monster", "Elite", "Boss")


@dataclass
class Fight:
    act: int
    floor: int
    room: str  # Monster | Elite | Boss
    character: int
    start_hp: int
    max_hp: int
    pred_start: float | None  # expected HP when it ends, as predicted at the start
    hp_now: int
    pred_now: float | None  # ... as predicted on the latest screen
    end_hp: int | None = None  # None while it lasts (or if the run ended in it)

    @property
    def done(self) -> bool:
        return self.end_hp is not None

    @property
    def lost(self) -> int:
        return self.start_hp - (self.end_hp if self.end_hp is not None else self.hp_now)

    @property
    def expected_start(self) -> float | None:
        """The HP the fight was expected to cost, at its start (negative: a gain, e.g. healing relics)."""
        return None if self.pred_start is None else self.start_hp - self.pred_start

    @property
    def expected_now(self) -> float | None:
        return None if self.pred_now is None else self.start_hp - self.pred_now

    def view(self) -> dict:
        return {"act": self.act, "floor": self.floor, "room": self.room, "start_hp": self.start_hp,
                "max_hp": self.max_hp, "hp_now": self.hp_now, "lost": self.lost, "done": self.done,
                "expected_start": self.expected_start, "expected_now": self.expected_now}


class FightLog:
    """Fights per game, fed every exchange in order (``feed``)."""

    def __init__(self) -> None:
        self.games: dict[str, list[Fight]] = {}
        self._lock = threading.Lock()

    def feed(self, link: Any, ex: Any) -> None:
        if getattr(ex, "op", "") != "infer" or not ex.frame or not (ex.reply or {}).get("ok"):
            return
        S = link.S
        f = link.parse(ex.frame)
        g = f.gvals
        seat = f.table(S.Table.SEATS)[0]
        hp, mhp = int(seat[int(S.SeatCol.HP)]), int(seat[int(S.SeatCol.MAX_HP)])
        combat = bool(g[int(S.G.IN_COMBAT)])
        ratio = (ex.reply or {}).get("hp_pred")
        pred = float(ratio) * mhp if (combat and isinstance(ratio, (int, float))) else None
        with self._lock:
            fl = self.games.setdefault(ex.game, [])
            cur = fl[-1] if fl and not fl[-1].done else None
            if combat:
                if cur is None:
                    room = link.vname("enum:RoomType", int(g[int(S.G.ROOM_TYPE)]))
                    fl.append(Fight(int(g[int(S.G.ACT_INDEX)]) + 1, int(g[int(S.G.TOTAL_FLOOR)]),
                                    room if room in ROOMS else "Monster", int(seat[int(S.SeatCol.CHARACTER_ID)]),
                                    hp, mhp, pred, hp, pred))
                else:
                    cur.hp_now = hp
                    if pred is not None:
                        cur.pred_now = pred
                        if cur.pred_start is None:
                            cur.pred_start = pred
            elif cur is not None:
                cur.end_hp = hp
            if len(self.games) > 4:  # keep the newest games
                for k in list(self.games)[:-4]:
                    del self.games[k]

    def fights(self, game: str) -> list[Fight]:
        with self._lock:
            return list(self.games.get(game, ()))


def averages(fights: list[Fight], act: int, room: str, character: int | None = None) -> dict | None:
    """What finished fights of one kind in one act cost: {"n", "lost", "expected"} (expected: the model's
    prediction at the start, over the fights that have one), or None."""
    xs = [x for x in fights if x.done and x.act == act and x.room == room
          and (character is None or x.character == character)]
    if not xs:
        return None
    exp = [x.expected_start for x in xs if x.expected_start is not None]
    return {"n": len(xs), "lost": mean(x.lost for x in xs), "expected": mean(exp) if exp else None}


# ---------------------------------------------------------------------- earlier runs (the game logs)
class LoggedFights:
    """Finished fights of the logged runs, read once per log file and kept in a small cache next to the logs."""

    def __init__(self, cache: Path) -> None:
        self.cache = cache
        self._lock = threading.Lock()
        self._data: dict[str, dict] | None = None

    def load(self, link: Any, logs: list[Path], skip: set[str] = frozenset()) -> list[Fight]:
        from companion.recorder import read_recording

        with self._lock:
            if self._data is None:
                try:
                    self._data = json.loads(self.cache.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    self._data = {}
            changed = False
            out: list[Fight] = []
            keep = {}
            for p in logs:
                if p.name in skip:
                    continue
                try:
                    st = p.stat()
                except OSError:
                    continue
                stamp = f"{st.st_size}:{int(st.st_mtime)}"
                ent = self._data.get(p.name)
                if ent is None or ent.get("stamp") != stamp:
                    fl = FightLog()
                    try:
                        for ex in read_recording(p):
                            fl.feed(link, ex)
                    except Exception:  # noqa: BLE001 - a log still being written, or cut short
                        log.info("could not read all of %s", p.name, exc_info=True)
                    ent = {"stamp": stamp, "fights": [asdict(x) for g in fl.games.values() for x in g if x.done]}
                    changed = True
                keep[p.name] = ent
                out += [Fight(**x) for x in ent["fights"]]
            if changed or set(keep) != set(self._data):
                self._data = keep
                try:
                    self.cache.write_text(json.dumps(keep), encoding="utf-8")
                except OSError:
                    log.info("could not write %s", self.cache)
            return out


def next_fights(run: list[Fight], logged: list[Fight], act: int, character: int) -> dict[str, dict]:
    """For each kind of fight room: what such fights cost, this run's act first, else the logged runs'
    (same character and act). {"Elite": {"n", "lost", "expected", "source": "run" | "logs"}, ...}"""
    out = {}
    for room in ROOMS:
        a = averages(run, act, room)
        if a is not None:
            out[room] = dict(a, source="run")
            continue
        a = averages(logged, act, room, character)
        if a is not None:
            out[room] = dict(a, source="logs")
    return out
