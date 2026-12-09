"""Map what-ifs: for each next node, the path the model itself would take from there to the boss.

Every map node reachable from here gets one made-up map screen "standing on that node" (HP, deck and
gold as now; rooms on the way are not simulated; ``?`` rooms keep the act's current odds). All of
them are scored in one batch, then each first step is followed by the model's preferred next step.
A node reached by several paths is scored once, as if reached by the first path found.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from . import maproute, states
from .frame_edit import EditableFrame

_ROOM_OF_POINT = {"Monster": "Monster", "Elite": "Elite", "Boss": "Boss", "Treasure": "Treasure", "Shop": "Shop",
                  "RestSite": "RestSite", "Unknown": "Event", "Ancient": "Event"}


def _vid(link: Any, cat: str, name: str) -> int:
    try:
        return int(link.vocab.id(cat, name))
    except (KeyError, ValueError):
        return 0


def adjacency(e: EditableFrame) -> tuple[list[list[int]], int]:
    """(children of every node, boss node row), with the mod's added edges to the boss."""
    S = e.S
    ch, boss, second = maproute.children(e.link, e.tab(S.Table.MAP_NODES), e.tab(S.Table.MAP_EDGES))
    if boss >= 0:
        ch[boss] = [k for k in ch[boss] if k != second]
    return ch, boss


def stand_at(base: EditableFrame, path: list[int], ch: list[list[int]] | None = None) -> EditableFrame:
    """The map screen after walking ``path`` (node rows, starting with a node reachable now)."""
    S, link = base.S, base.link
    T, C, St = S.Table, S.MapNodeCol, S.MapNodeState
    if ch is None:
        ch, _ = adjacency(base)
    node = path[-1]
    m = base.copy()
    nodes = m.tab(T.MAP_NODES)
    state = nodes[:, int(C.STATE)]
    state[state == int(St.CURRENT)] = int(St.VISITED)
    state[state == int(St.REACHABLE)] = int(St.NORMAL)
    for p in path[:-1]:
        state[p] = int(St.VISITED)
    state[node] = int(St.CURRENT)
    for k in ch[node]:
        state[k] = int(St.REACHABLE)
    m.gset(S.G.CUR_ROW, int(nodes[node, int(C.ROW)]))
    m.gset(S.G.CUR_COL, int(nodes[node, int(C.COL)]))
    m.gset(S.G.ACT_FLOOR, m.gget(S.G.ACT_FLOOR) + len(path))
    m.gset(S.G.TOTAL_FLOOR, m.gget(S.G.TOTAL_FLOOR) + len(path))
    room = _ROOM_OF_POINT.get(link.vname("enum:MapPointType", int(nodes[node, int(C.POINT_TYPE)])))
    if room:
        rid = _vid(link, "enum:RoomType", room)
        if rid > 0:
            m.gset(S.G.ROOM_TYPE, rid)
    _refresh_map_trailers(m)
    states._set_travel_actions(m)
    m.sort_canonical()
    return m


def move_to(e: EditableFrame, node: int) -> EditableFrame:
    return stand_at(e, [node])


def _refresh_map_trailers(m: EditableFrame) -> None:
    S, link = m.S, m.link
    T = S.Table
    nodes, edges = m.tab(T.MAP_NODES), m.tab(T.MAP_EDGES)
    rt = m.trailer(S.CALC_TABLES[2], S.CALC_N_COLS[2]) if hasattr(S, "CALC_TABLES") else None
    if rt is not None:
        rt.rows = maproute.route_rows(link, nodes, edges)
    if not hasattr(S, "PUB_V2_TABLES") or len(S.PUB_V2_TABLES) < 5:
        return
    odds = m.trailer(S.PUB_V2_TABLES[4], S.PUB_V2_N_COLS[4])
    run = m.trailer(S.PUB_V2_TABLES[0], S.PUB_V2_N_COLS[0])
    if odds is None:
        return
    # approximation of the mod's EncodePubMapNodeOdds (SpireAdvisor, MIT; see THIRD_PARTY_NOTICES.md):
    # the act's current odds on every reachable "?" node
    unknown = _vid(link, "enum:MapPointType", "Unknown")
    reach = np.flatnonzero((nodes[:, int(S.MapNodeCol.STATE)] == int(S.MapNodeState.REACHABLE))
                           & (nodes[:, int(S.MapNodeCol.POINT_TYPE)] == unknown))
    O, R = S.PubMapNodeOddsCol, S.PubRunCol
    rows = np.zeros((reach.size, odds.ncols), dtype=np.int32)
    if reach.size and run is not None and run.rows.shape[0]:
        r = run.rows[0]
        rows[:, int(O.OWNER_MAP_NODE_ROW)] = reach
        rows[:, int(O.PROB_MONSTER)] = int(r[int(R.UNK_PROB_MONSTER)])
        rows[:, int(O.PROB_ELITE)] = int(r[int(R.UNK_PROB_ELITE)])
        rows[:, int(O.PROB_TREASURE)] = int(r[int(R.UNK_PROB_TREASURE)])
        rows[:, int(O.PROB_SHOP)] = int(r[int(R.UNK_PROB_SHOP)])
        rows[:, int(O.PROB_EVENT)] = int(r[int(R.UNK_PROB_EVENT)])
    odds.rows = rows if run is not None else odds.rows[:0]


@dataclass
class Branch:
    first_row: int  # TRAVEL action row on the real map screen
    first_node: int
    frame: EditableFrame
    path: list[int] = field(default_factory=list)
    done: bool = False
    pwin: float = 0.0
    floors: float = 0.0


@dataclass
class Plan:
    base: EditableFrame
    first: dict[int, int]  # TRAVEL action row -> node
    boss: int
    order: list[int]  # nodes to score, in batch order
    frames: dict[int, EditableFrame]  # node -> "standing on it" map screen

    def first_states(self) -> list[tuple[int, EditableFrame]]:
        """(TRAVEL row, made-up state) for every first step that isn't the boss."""
        return [(r, self.frames[n]) for r, n in sorted(self.first.items()) if n in self.frames]


def prepare(base: EditableFrame, max_nodes: int = 256) -> Plan:
    """The made-up map screens for every node reachable from ``base`` (scored later in one batch)."""
    S = base.S
    first = states.travel_targets(base)
    ch, boss = adjacency(base)
    flags = base.tab(S.Table.MAP_NODES)[:, int(S.MapNodeCol.FLAGS)]
    boss_flag = int(S.MapNodeFlag.BOSS) | int(S.MapNodeFlag.SECOND_BOSS)
    parent: dict[int, int | None] = {}
    order: list[int] = []
    queue: deque[int] = deque()
    for n in sorted(set(first.values())):
        if not int(flags[n]) & boss_flag:
            parent[n] = None
            queue.append(n)
    while queue and len(order) < max_nodes:
        n = queue.popleft()
        order.append(n)
        for k in ch[n]:
            if k not in parent and not int(flags[k]) & boss_flag:
                parent[k] = n
                queue.append(k)

    def path_to(n: int) -> list[int]:
        p: list[int] = []
        cur: int | None = n
        while cur is not None:
            p.append(cur)
            cur = parent[cur]
        return p[::-1]

    return Plan(base, first, boss, order, {n: stand_at(base, path_to(n), ch) for n in order})


def finish(plan_: Plan, evals: list[Any]) -> list[Branch]:
    """Follow the model's preferred next step from every first step; ``evals`` match ``plan_.order``."""
    evs = dict(zip(plan_.order, evals))
    frames = plan_.frames
    branches: list[Branch] = []
    for row, n in sorted(plan_.first.items()):
        if n not in frames:  # the boss itself is the next step
            branches.append(Branch(row, n, plan_.base, [n], True, float("nan"), float("nan")))
            continue
        b = Branch(row, n, frames[n], [n], pwin=evs[n].pwin, floors=evs[n].floors)
        cur = n
        for _ in range(len(plan_.order) + 1):
            tt = states.travel_targets(frames[cur])
            ev = evs[cur]
            if not tt:
                break
            best = max(sorted(tt), key=lambda r: ev.logits[r] if r < len(ev.logits) else -1e9)
            nxt = tt[best]
            b.path.append(nxt)
            if nxt not in frames:  # boss (or beyond what was scored)
                break
            cur = nxt
        b.done = True
        branches.append(b)
    return branches


def plan(runner: Any, base: EditableFrame, max_nodes: int = 256) -> list[Branch]:
    """One planned path per TRAVEL action of ``base`` (a map screen)."""
    p = prepare(base, max_nodes)
    if not p.first:
        return []
    return finish(p, runner.evaluate([p.frames[n].frame() for n in p.order]))


def path_counts(link: Any, e: EditableFrame, path: list[int]) -> dict[str, int]:
    S = link.S
    types = e.tab(S.Table.MAP_NODES)[:, int(S.MapNodeCol.POINT_TYPE)]
    names = [link.vname("enum:MapPointType", int(types[n])) for n in path]
    return {"elites": names.count("Elite"), "rests": names.count("RestSite"), "shops": names.count("Shop"),
            "unknown": names.count("Unknown"), "monsters": names.count("Monster")}


_NODE_STATE = {"CURRENT": "current", "VISITED": "visited", "REACHABLE": "reachable"}


def map_view(link: Any, e: EditableFrame) -> dict[str, Any]:
    """The act map for drawing: nodes (row, col, type, state) and edges, with the mod's added edges to the boss."""
    S = e.S
    C, St = S.MapNodeCol, S.MapNodeState
    nodes = e.tab(S.Table.MAP_NODES)
    ch, boss = adjacency(e)
    names_of = {int(getattr(St, k)): v for k, v in _NODE_STATE.items() if hasattr(St, k)}
    second = int(S.MapNodeFlag.SECOND_BOSS)
    out = []
    for i in range(nodes.shape[0]):
        if i != boss and int(nodes[i, int(C.FLAGS)]) & second:
            continue  # a second boss is beyond this act's plan
        out.append({"id": i, "row": int(nodes[i, int(C.ROW)]), "col": int(nodes[i, int(C.COL)]),
                    "type": link.vname("enum:MapPointType", int(nodes[i, int(C.POINT_TYPE)])),
                    "state": names_of.get(int(nodes[i, int(C.STATE)]), "")})
    ids = {n["id"] for n in out}
    edges = [[i, k] for i in sorted(ids) for k in ch[i] if k in ids]
    cur = next((n["id"] for n in out if n["state"] == "current"), -1)
    return {"nodes": out, "edges": edges, "current": cur, "boss": boss}
