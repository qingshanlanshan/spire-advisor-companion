"""Python port of the mod's ROUTE summary (C# ``ObsEncoder.Calc.cs`` ``CalcRoute``).

For every REACHABLE map node: rows to the boss, distance to the nearest rest / shop, the fewest
elites / fights before a rest and before the boss, and how many rests / shops / elites / ``?``
rooms lie anywhere below it. Sinks get an edge to the boss; the boss gets one to the second boss.

Derived from SpireAdvisor (https://github.com/YuuLuo/spire-advisor), MIT License,
Copyright (c) 2026 YuuLuo; see THIRD_PARTY_NOTICES.md.
"""
from __future__ import annotations

from typing import Any

import numpy as np

INF = (2**31 - 1) // 4


def point_type_ids(link: Any) -> dict[str, int]:
    out = {}
    for name in ("RestSite", "Shop", "Elite", "Monster", "Unknown", "Treasure", "Boss", "Ancient"):
        try:
            out[name] = int(link.vocab.id("enum:MapPointType", name))
        except (KeyError, ValueError):
            out[name] = -999
    return out


def children(link: Any, nodes: np.ndarray, edges: np.ndarray) -> tuple[list[list[int]], int, int]:
    """Adjacency with the mod's added edges; returns (children, boss, second_boss)."""
    S = link.S
    C, E, F = S.MapNodeCol, S.MapEdgeCol, S.MapNodeFlag
    n = nodes.shape[0]
    fl = nodes[:, int(C.FLAGS)]
    boss_rows = np.flatnonzero(fl & int(F.BOSS))
    second_rows = np.flatnonzero(fl & int(F.SECOND_BOSS))
    if not boss_rows.size:
        raise ValueError("no BOSS map node")
    boss = int(boss_rows[0])
    second = int(second_rows[0]) if second_rows.size else -1
    ch: list[list[int]] = [[] for _ in range(n)]
    for fr, to in edges[:, [int(E.FROM_NODE_ROW), int(E.TO_NODE_ROW)]].tolist():
        ch[fr].append(to)
    boss_to_second = second >= 0 and second in ch[boss]
    for i in range(n):
        if not ch[i] and i != boss and i != second:
            ch[i].append(boss)
    if second >= 0 and not boss_to_second:
        ch[boss].append(second)
    return ch, boss, second


def route_rows(link: Any, nodes: np.ndarray, edges: np.ndarray) -> np.ndarray:
    S = link.S
    C, R = S.MapNodeCol, S.RouteCol
    pt = point_type_ids(link)
    n = nodes.shape[0]
    ch, boss, second = children(link, nodes, edges)
    # post-order (children first)
    order: list[int] = []
    color = [0] * n
    for root in range(n):
        if color[root]:
            continue
        stack = [(root, 0)]
        color[root] = 1
        while stack:
            v, it = stack[-1]
            if it < len(ch[v]):
                stack[-1] = (v, it + 1)
                c = ch[v][it]
                if color[c] == 1:
                    raise ValueError(f"map graph has a cycle through node {c}")
                if color[c] == 0:
                    color[c] = 1
                    stack.append((c, 0))
                continue
            color[v] = 2
            order.append(v)
            stack.pop()

    def plus(m: int, a: int) -> int:
        return INF if m >= INF else m + a

    types = nodes[:, int(C.POINT_TYPE)].tolist()
    rb, rr, rs, rer, rfr, reb, rfb = ([INF] * n for _ in range(7))
    reach = [0] * n
    for v in order:
        t = types[v]
        rest, shop, elite = t == pt["RestSite"], t == pt["Shop"], t == pt["Elite"]
        fight = elite or t == pt["Monster"]
        m = [INF] * 7
        bits = 0
        for c in ch[v]:
            m = [min(m[0], rb[c]), min(m[1], rr[c]), min(m[2], rs[c]), min(m[3], rer[c]), min(m[4], rfr[c]),
                 min(m[5], reb[c]), min(m[6], rfb[c])]
            bits |= reach[c]
        ev, fv = int(elite), int(fight)
        target = v in (boss, second)
        rb[v] = 0 if target else plus(m[0], 1)
        reb[v] = 0 if target else plus(m[5], ev)
        rfb[v] = 0 if target else plus(m[6], fv)
        rr[v] = 0 if rest else plus(m[1], 1)
        rs[v] = 0 if shop else plus(m[2], 1)
        rer[v] = 0 if rest else plus(m[3], ev)
        rfr[v] = 0 if rest else plus(m[4], fv)
        reach[v] = bits | (1 << v)
    masks = {k: 0 for k in ("RestSite", "Shop", "Elite", "Unknown")}
    for i in range(n):
        if i in (boss, second):
            continue
        for k in masks:
            if types[i] == pt[k]:
                masks[k] |= 1 << i
    out = []
    reachable = int(S.MapNodeState.REACHABLE)

    def o(m: int) -> int:
        return -1 if m >= INF else m

    for i in range(n):
        if int(nodes[i, int(C.STATE)]) != reachable:
            continue
        if rb[i] >= INF:
            raise ValueError(f"boss not reachable from node {i}")
        row = [0] * len(R)
        row[int(R.OWNER_ROW)] = i
        row[int(R.ROWS_TO_BOSS)] = rb[i]
        row[int(R.REST_DIST)] = o(rr[i])
        row[int(R.SHOP_DIST)] = o(rs[i])
        row[int(R.ELITES_TO_REST)] = o(rer[i])
        row[int(R.FIGHTS_TO_REST)] = o(rfr[i])
        row[int(R.ELITES_TO_BOSS)] = reb[i]
        row[int(R.FIGHTS_TO_BOSS)] = rfb[i]
        row[int(R.N_REST)] = bin(reach[i] & masks["RestSite"]).count("1")
        row[int(R.N_SHOP)] = bin(reach[i] & masks["Shop"]).count("1")
        row[int(R.N_ELITE)] = bin(reach[i] & masks["Elite"]).count("1")
        row[int(R.N_UNKNOWN)] = bin(reach[i] & masks["Unknown"]).count("1")
        out.append(row)
    return np.array(out, dtype=np.int32).reshape(-1, len(R))
