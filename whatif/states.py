"""Made-up game states built from a recorded screen.

Every out-of-combat comparison is scored on the same kind of state: the map screen right after
leaving the current room (``after_room_map``), with the option's effect applied to the deck,
relics, potions, HP or gold. The map, the current node and the reachable nodes are already in
every out-of-combat frame, so no older frame is needed.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

from .frame_edit import EditableFrame

# GLOBAL slots that describe the current screen (cleared on the map screen)
_SCREEN_GLOBALS = ("KIND_SUB", "PROMPT_KEY", "PROMPT_SOURCE_CAT", "PROMPT_SOURCE_ID", "SEL_MIN", "SEL_MAX", "SEL_COUNT",
                   "SEL_FLAGS", "EVENT_ID", "EVENT_PAGE_KEY", "EVENT_FLAGS", "REST_FLAGS", "REWARD_FLAGS", "SHOP_FLAGS",
                   "TREASURE_PHASE", "CARD_REWARD_FLAGS", "BUNDLE_FLAGS", "CONFIRM_KEY", "CRYSTAL_DIVINATIONS",
                   "CRYSTAL_TOOL", "SEL_ENCHANT_ID", "SEL_ENCHANT_AMOUNT")
OWNED = 1  # RELICS / POTIONS zone of items the player holds (verified on recorded frames)
_HELD_STATUS = 2  # RELICS.STATUS of a held relic out of combat (every held relic of the recorded screens)


class StateError(RuntimeError):
    pass


# ---------------------------------------------------------------------- the map after this room
def after_room_map(e: EditableFrame) -> EditableFrame:
    """The map screen right after leaving the current room: deck, relics, potions, HP and gold as now."""
    S = e.S
    T, K = S.Table, S.CardCol
    if e.gget(S.G.IN_COMBAT):
        raise StateError("in combat")
    m = e.copy()
    cards = m.tab(T.CARDS)
    m.delete_rows(T.CARDS, [i for i in range(cards.shape[0]) if int(cards[i, int(K.ZONE)]) != int(S.Zone.DECK)])
    m.delete_rows(T.OPTIONS, range(m.tab(T.OPTIONS).shape[0]))
    rel = m.tab(T.RELICS)
    m.delete_rows(T.RELICS, [i for i in range(rel.shape[0]) if int(rel[i, int(S.RelicCol.ZONE)]) != OWNED])
    pot = m.tab(T.POTIONS)
    m.delete_rows(T.POTIONS, [i for i in range(pot.shape[0]) if int(pot[i, int(S.PotionCol.ZONE)]) != OWNED])
    acts = m.tab(T.ACTIONS)
    keep_verbs = {int(S.Verb.USE_POTION), int(S.Verb.DISCARD_POTION)}
    m.delete_rows(T.ACTIONS, [i for i in range(acts.shape[0]) if int(acts[i, int(S.ActionCol.VERB)]) not in keep_verbs])
    _set_travel_actions(m)
    for name in _SCREEN_GLOBALS:
        if hasattr(S.G, name):
            m.gset(getattr(S.G, name), 0)
    m.gset(S.G.KIND, int(S.Kind.MAP))
    for tr in m.trailers:  # the parent-menu table describes the screen we left
        if hasattr(S, "PUB_V2_TABLES") and len(S.PUB_V2_TABLES) > 5 and tr.tid == int(S.PUB_V2_TABLES[5]):
            tr.rows = tr.rows[:0]
    m.sort_canonical()
    return m


def _set_travel_actions(m: EditableFrame) -> None:
    S = m.S
    T = S.Table
    nodes = m.tab(T.MAP_NODES)
    reach = np.flatnonzero(nodes[:, int(S.MapNodeCol.STATE)] == int(S.MapNodeState.REACHABLE))
    if not reach.size:
        raise StateError("no reachable map node")
    acts = m.tab(T.ACTIONS)
    m.delete_rows(T.ACTIONS, [i for i in range(acts.shape[0]) if int(acts[i, int(S.ActionCol.VERB)]) == int(S.Verb.TRAVEL)])
    rows = np.zeros((reach.size, m.sp.n_cols[int(T.ACTIONS)]), dtype=np.int32)
    A = S.ActionCol
    rows[:, int(A.VERB)] = int(S.Verb.TRAVEL)
    rows[:, int(A.SEAT)] = 0
    rows[:, int(A.SRC_TABLE)] = int(T.MAP_NODES)
    rows[:, int(A.SRC_ROW)] = reach
    rows[:, int(A.TGT_ROW)] = -1
    m.insert_rows(T.ACTIONS, rows, m.tab(T.ACTIONS).shape[0])


def travel_targets(f_or_e: Any) -> dict[int, int]:
    """action row -> map node row for the TRAVEL actions of a frame or EditableFrame."""
    S = f_or_e.link.S if isinstance(f_or_e, EditableFrame) else None
    if S is None:
        raise TypeError("pass an EditableFrame")
    a = f_or_e.tab(S.Table.ACTIONS)
    A = S.ActionCol
    return {i: int(a[i, int(A.SRC_ROW)]) for i in range(a.shape[0]) if int(a[i, int(A.VERB)]) == int(S.Verb.TRAVEL)}


# ---------------------------------------------------------------------- seats
def seat_get(e: EditableFrame, col: str) -> int:
    return int(e.tab(e.S.Table.SEATS)[0, int(getattr(e.S.SeatCol, col))])


def seat_set(e: EditableFrame, col: str, value: int) -> None:
    e.tab(e.S.Table.SEATS)[0, int(getattr(e.S.SeatCol, col))] = int(value)


def heal(e: EditableFrame, amount: int) -> int:
    hp, mx = seat_get(e, "HP"), seat_get(e, "MAX_HP")
    new = max(1, min(mx, hp + int(amount)))
    seat_set(e, "HP", new)
    cr = int(e.tab(e.S.Table.SEATS)[0, int(e.S.SeatCol.CREATURE_ROW)])
    if 0 <= cr < e.tab(e.S.Table.CREATURES).shape[0]:
        e.tab(e.S.Table.CREATURES)[cr, int(e.S.CreatureCol.HP)] = new
    return new - hp


def set_hp(e: EditableFrame, hp: int) -> None:
    heal(e, int(hp) - seat_get(e, "HP"))


# ---------------------------------------------------------------------- cards
def deck_rows(e: EditableFrame, seat: int = 0) -> list[int]:
    S = e.S
    c = e.tab(S.Table.CARDS)
    K = S.CardCol
    return [i for i in range(c.shape[0]) if int(c[i, int(K.ZONE)]) == int(S.Zone.DECK) and int(c[i, int(K.SEAT)]) == seat]


def _card_vars(e: EditableFrame, row: int) -> np.ndarray:
    S = e.S
    c = e.tab(S.Table.CARDS)[row]
    o, k = int(c[int(S.CardCol.VAR_OFF)]), int(c[int(S.CardCol.VAR_CNT)])
    return e.tab(S.Table.VARS)[o:o + k].copy() if k > 0 else np.zeros((0, e.sp.n_cols[int(S.Table.VARS)]), np.int32)


def _key(link: Any, row: np.ndarray, vars_: np.ndarray) -> tuple:
    return link.proto.card_content_key(row, vars_ if len(vars_) else None)


def insert_card(e: EditableFrame, card: np.ndarray, vars_: np.ndarray) -> int:
    """Put one card into its (zone, seat) multiset: merges with an identical row or inserts in key order."""
    S, link = e.S, e.link
    K = S.CardCol
    card = np.array(card, dtype=np.int32).copy()
    card[int(K.POS)] = -1
    card[int(K.COUNT)] = 1
    card[int(K.LINK_ROW)] = -1
    card[int(K.SEL_COUNT)] = 0
    card[int(K.VAR_OFF)] = -1
    card[int(K.VAR_CNT)] = 0
    new_key = _key(link, card, vars_)
    cards = e.tab(S.Table.CARDS)
    zone, seat = int(card[int(K.ZONE)]), int(card[int(K.SEAT)])
    at = cards.shape[0]
    for i in range(cards.shape[0]):
        z, s = int(cards[i, int(K.ZONE)]), int(cards[i, int(K.SEAT)])
        if (z, s) < (zone, seat):
            continue
        if (z, s) > (zone, seat):
            at = i
            break
        k = _key(link, cards[i], _card_vars(e, i))
        if k == new_key:
            cards[i, int(K.COUNT)] += 1
            _bump_count(e, zone, seat, +1)
            return i
        if k > new_key:
            at = i
            break
    (row,) = e.insert_rows(S.Table.CARDS, card, at)
    if len(vars_):
        v = np.array(vars_, dtype=np.int32).copy()
        v[:, int(S.VarCol.OWNER_TABLE)] = int(S.Table.CARDS)
        v[:, int(S.VarCol.OWNER_ROW)] = row
        V = int(S.Table.VARS)
        e.t[V] = np.concatenate([e.t[V], v], axis=0)
        e.row_ids[V] = np.concatenate([e.row_ids[V], np.full(v.shape[0], -1, dtype=np.int64)])
    e.sort_canonical()
    _bump_count(e, zone, seat, +1)
    return row


def _bump_count(e: EditableFrame, zone: int, seat: int, d: int) -> None:
    S = e.S
    col = {int(S.Zone.DECK): "DECK_COUNT"}.get(zone)
    if col and seat == 0:
        seat_set(e, col, seat_get(e, col) + d)


def add_card_from(e: EditableFrame, src: EditableFrame, src_row: int) -> int:
    """Add a copy of ``src``'s card row (e.g. an offered card) to ``e``'s deck."""
    S = e.S
    card = src.tab(S.Table.CARDS)[src_row].copy()
    card[int(S.CardCol.ZONE)] = int(S.Zone.DECK)
    card[int(S.CardCol.SEAT)] = 0
    card[int(S.CardCol.AUX)] = -1
    card[int(S.CardCol.HAND_FLAGS)] = 0
    return insert_card(e, card, _card_vars(src, src_row))


def remove_card(e: EditableFrame, row: int, copies: int = 1) -> None:
    """Remove ``copies`` copies of a deck row (the row goes when its count reaches 0)."""
    S = e.S
    K = S.CardCol
    c = e.tab(S.Table.CARDS)
    zone, seat, n = int(c[row, int(K.ZONE)]), int(c[row, int(K.SEAT)]), int(c[row, int(K.COUNT)])
    k = min(copies, n)
    if n > k:
        c[row, int(K.COUNT)] = n - k
    else:
        e.delete_rows(S.Table.CARDS, [row])
    _bump_count(e, zone, seat, -k)


def find_card(e: EditableFrame, card_id: int, upgrade: int) -> int:
    S = e.S
    c = e.tab(S.Table.CARDS)
    for i in deck_rows(e):
        if int(c[i, int(S.CardCol.CARD_ID)]) == card_id and int(c[i, int(S.CardCol.UPGRADE_LEVEL)]) == upgrade:
            return i
    return -1


@lru_cache(maxsize=4)
def _catalog(path: str) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))["categories"]


def card_level_info(link: Any, card_id: int, level: int) -> dict | None:
    cat = _catalog(str(Path(link.vocab_dir) / "catalog.json"))
    levels = cat.get("card", {}).get(str(int(card_id)))
    if not isinstance(levels, list):
        return None
    for ent in levels:
        if int(ent.get("level", -1)) == level:
            return ent
    return None


def can_upgrade(e: EditableFrame, row: int) -> bool:
    S = e.S
    c = e.tab(S.Table.CARDS)[row]
    info = card_level_info(e.link, int(c[int(S.CardCol.CARD_ID)]), int(c[int(S.CardCol.UPGRADE_LEVEL)]))
    return bool(info) and int(c[int(S.CardCol.UPGRADE_LEVEL)]) < int(info.get("max_upgrade_level", 0))


def upgrade_card(e: EditableFrame, row: int) -> int:
    """Upgrade one copy of a deck card (cost and numbers from the mod's catalog); returns the new row."""
    S, link = e.S, e.link
    K, V = S.CardCol, S.VarCol
    c = e.tab(S.Table.CARDS)[row].copy()
    vars_ = _card_vars(e, row)
    cid, lvl = int(c[int(K.CARD_ID)]), int(c[int(K.UPGRADE_LEVEL)])
    cur, nxt = card_level_info(link, cid, lvl), card_level_info(link, cid, lvl + 1)
    if nxt is None:
        raise StateError("card cannot be upgraded")
    remove_card(e, row)
    c[int(K.UPGRADE_LEVEL)] = lvl + 1
    if int(c[int(K.ENERGY_COST)]) >= 0 and cur is not None and nxt.get("energy_cost") is not None:
        c[int(K.ENERGY_COST)] = max(0, int(c[int(K.ENERGY_COST)]) + int(nxt["energy_cost"]) - int(cur.get("energy_cost", 0)))
    nv = nxt.get("vars") or {}
    cv = (cur or {}).get("vars") or {}
    for r in vars_:
        name = link.vname("var_name", int(r[int(V.VAR_ID)]))
        if name in nv and "base" in nv[name]:
            delta = int(nv[name]["base"]) - int(cv.get(name, {}).get("base", nv[name]["base"]))
            for col in (V.SHOWN, V.BASE, V.ENCHANTED):
                r[int(col)] = int(r[int(col)]) + delta
    return insert_card(e, c, vars_)


# ---------------------------------------------------------------------- relics / potions
def add_relic_from(e: EditableFrame, src: EditableFrame, src_row: int) -> None:
    S = e.S
    R = S.RelicCol
    r = src.tab(S.Table.RELICS)[src_row].copy()
    vars_ = _owner_vars(src, S.Table.RELICS, src_row, R.VAR_OFF, R.VAR_CNT)
    owned = e.tab(S.Table.RELICS)
    r[int(R.ZONE)] = OWNED
    r[int(R.SEAT)] = 0
    r[int(R.POS)] = int(owned[:, int(R.POS)].max()) + 1 if owned.shape[0] else 0
    r[int(R.VAR_OFF)], r[int(R.VAR_CNT)] = -1, 0
    _insert_owned(e, S.Table.RELICS, r, vars_, before=lambda x: int(x[int(R.ZONE)]) > OWNED)


def relic_catalog(link: Any) -> dict:
    return _catalog(str(Path(link.vocab_dir) / "catalog.json")).get("relic", {})


def add_new_relic(e: EditableFrame, relic_id: int) -> None:
    """Give the player a relic built from the mod's catalog, the way the game encodes a held relic (checked
    against the held relics of the recorded screens, tests/test_pickup.py)."""
    S, link = e.S, e.link
    R, V = S.RelicCol, S.VarCol
    ent = relic_catalog(link).get(str(int(relic_id)))
    if ent is None:
        raise StateError(f"relic {relic_id} is not in the catalog")
    owned = e.tab(S.Table.RELICS)
    r = np.zeros(e.sp.n_cols[int(S.Table.RELICS)], np.int32)
    r[int(R.SEAT)] = 0
    r[int(R.ZONE)] = OWNED
    r[int(R.POS)] = int(owned[:, int(R.POS)].max()) + 1 if owned.shape[0] else 0
    r[int(R.RELIC_ID)] = int(relic_id)
    r[int(R.COUNTER)] = -1
    r[int(R.STATUS)] = _HELD_STATUS
    r[int(R.VAR_OFF)], r[int(R.VAR_CNT)] = -1, 0
    nv = e.sp.n_cols[int(S.Table.VARS)]
    rows = []
    for name, x in (ent.get("vars") or {}).items():
        if not isinstance(x, dict) or not x.get("printed"):
            continue
        try:
            vid = int(link.vocab.id("var_name", name))
        except Exception:  # noqa: BLE001
            continue
        q = np.zeros(nv, np.int32)
        q[int(V.OWNER_TABLE)] = int(S.Table.RELICS)
        q[int(V.TARGET_ROW)] = -1
        q[int(V.VAR_ID)] = vid
        q[int(V.SHOWN)] = q[int(V.BASE)] = q[int(V.ENCHANTED)] = int(x.get("base", 0))
        rows.append(q)
    rows.sort(key=lambda q: int(q[int(V.VAR_ID)]))
    vars_ = np.stack(rows) if rows else np.zeros((0, nv), np.int32)
    _insert_owned(e, S.Table.RELICS, r, vars_, before=lambda x: int(x[int(R.ZONE)]) > OWNED)


def add_potion_from(e: EditableFrame, src: EditableFrame, src_row: int) -> bool:
    S = e.S
    P = S.PotionCol
    owned = e.tab(S.Table.POTIONS)
    slots = seat_get(e, "POTION_SLOTS")
    used = {int(x[int(P.SLOT)]) for x in owned if int(x[int(P.ZONE)]) == OWNED}
    free = [s for s in range(max(slots, 0)) if s not in used]
    if not free:
        return False
    p = src.tab(S.Table.POTIONS)[src_row].copy()
    vars_ = _owner_vars(src, S.Table.POTIONS, src_row, P.VAR_OFF, P.VAR_CNT)
    p[int(P.ZONE)] = OWNED
    p[int(P.SEAT)] = 0
    p[int(P.SLOT)] = free[0]
    p[int(P.VAR_OFF)], p[int(P.VAR_CNT)] = -1, 0
    _insert_owned(e, S.Table.POTIONS, p, vars_,
                  before=lambda x: (int(x[int(P.ZONE)]), int(x[int(P.SLOT)])) > (OWNED, free[0]))
    return True


def _owner_vars(src: EditableFrame, table: Any, row: int, off_col: Any, cnt_col: Any) -> np.ndarray:
    r = src.tab(table)[row]
    o, k = int(r[int(off_col)]), int(r[int(cnt_col)])
    return src.tab(src.S.Table.VARS)[o:o + k].copy() if k > 0 else np.zeros((0, src.sp.n_cols[int(src.S.Table.VARS)]), np.int32)


def _insert_owned(e: EditableFrame, table: Any, row: np.ndarray, vars_: np.ndarray, before: Any) -> int:
    S = e.S
    a = e.tab(table)
    at = next((i for i in range(a.shape[0]) if before(a[i])), a.shape[0])
    (new,) = e.insert_rows(table, row, at)
    if len(vars_):
        v = np.array(vars_, dtype=np.int32).copy()
        v[:, int(S.VarCol.OWNER_TABLE)] = int(table)
        v[:, int(S.VarCol.OWNER_ROW)] = new
        Vt = int(S.Table.VARS)
        e.t[Vt] = np.concatenate([e.t[Vt], v], axis=0)
        e.row_ids[Vt] = np.concatenate([e.row_ids[Vt], np.full(v.shape[0], -1, dtype=np.int64)])
    e.sort_canonical()
    return new


def remove_owned(e: EditableFrame, table: Any, row: int) -> None:
    e.delete_rows(table, [row])
