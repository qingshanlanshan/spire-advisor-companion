"""Readable labels for a frame's action rows and a short summary of the frame."""
from __future__ import annotations

from typing import Any

from . import names
from .i18n import w
from .modlink import ModLink


def card_name(link: ModLink, f: Any, row: int, lang: str = "en") -> str:
    S = link.S
    cards = f.table(S.Table.CARDS)
    if not 0 <= row < len(cards):
        return "?"
    c = cards[row]
    return names.card(link, int(c[S.CardCol.CARD_ID]), int(c[S.CardCol.UPGRADE_LEVEL]), lang)


def creature_name(link: ModLink, f: Any, row: int, lang: str = "en") -> str:
    S = link.S
    cr = f.table(S.Table.CREATURES)
    if not 0 <= row < len(cr):
        return "?"
    kind = int(cr[row][S.CreatureCol.KIND])
    cat = S.CREATURE_MODEL_VOCAB.get(S.CreatureKind(kind), "monster") if kind in (1, 2, 3) else "monster"
    return names.title(link, cat, int(cr[row][S.CreatureCol.MODEL_ID]), lang)


def _item_name(link: ModLink, f: Any, table: int, row: int, lang: str = "en") -> str:
    S = link.S
    if table == S.Table.CARDS:
        return card_name(link, f, row, lang)
    if table == S.Table.RELICS:
        rel = f.table(S.Table.RELICS)
        return names.title(link, "relic", int(rel[row][S.RelicCol.RELIC_ID]), lang) if 0 <= row < len(rel) else "?"
    if table == S.Table.POTIONS:
        pot = f.table(S.Table.POTIONS)
        return names.title(link, "potion", int(pot[row][S.PotionCol.POTION_ID]), lang) if 0 <= row < len(pot) else "?"
    return "?"


_ITEM_ID = {"CARDS": "CARD_ID", "RELICS": "RELIC_ID", "POTIONS": "POTION_ID"}


def _item_id(link: ModLink, f: Any, table: int, row: int) -> int:
    S = link.S
    name = S.Table(table).name
    col = getattr(_col_enum(S, name), _ITEM_ID[name])
    return int(f.table(table)[row][int(col)])


def _col_enum(S: Any, table_name: str) -> Any:
    return {"CARDS": S.CardCol, "RELICS": S.RelicCol, "POTIONS": S.PotionCol}[table_name]


def _owned(link: ModLink, f: Any, table: int, row: int) -> bool:
    """Whether the player already has an item like this one (a deck card, a relic they hold)."""
    S = link.S
    item = _item_id(link, f, table, row)
    rows = f.table(table)
    if table == S.Table.CARDS:
        K = S.CardCol
        return any(int(c[K.CARD_ID]) == item and int(c[K.ZONE]) == int(S.Zone.DECK) for i, c in enumerate(rows) if i != row)
    if table == S.Table.RELICS:
        R = S.RelicCol
        return any(int(x[R.RELIC_ID]) == item and int(x[R.ZONE]) == 1 for i, x in enumerate(rows) if i != row)
    return False


def option_refs(link: ModLink, f: Any, row: int) -> tuple[tuple[int, int] | None, list[tuple[int, int]], bool]:
    """The item an option gives (table, row), the other items that come with it, and whether the first of those is
    swapped for the second (Touch of Orobas: your Cracked Core becomes an Infused Core; Archaic Tooth: a starting
    card becomes its ancient version). (None, [], False) when the option points at no item."""
    S = link.S
    T, O = S.Table, S.OptionCol
    o = f.table(T.OPTIONS)[row]
    main = (int(o[O.REF_TABLE]), int(o[O.REF_ROW]))
    kinds = (int(T.CARDS), int(T.RELICS), int(T.POTIONS))
    if main[1] < 0 or main[0] not in kinds or main[1] >= len(f.table(main[0])):
        return None, [], False
    extra: list[tuple[int, int]] = []
    off, cnt = int(o[O.REF_OFF]), int(o[O.REF_CNT])
    if off >= 0 and cnt > 0 and hasattr(T, "REFS"):
        refs, R = f.table(T.REFS), S.RefCol
        for j in range(off, min(off + cnt, len(refs))):
            t, r = int(refs[j][R.ENT_TABLE]), int(refs[j][R.ENT_ROW])
            if (t, r) != main and t in kinds and 0 <= r < len(f.table(t)):
                extra.append((t, r))
    swap = len(extra) == 2 and extra[0][0] == extra[1][0] and _owned(link, f, *extra[0])
    return main, extra, swap


def offered_item_label(link: ModLink, f: Any, row: int, lang: str) -> str:
    """"Electric Shrymp", "Blood-Soaked Rose + Enthralled", "Touch of Orobas (Cracked Core → Infused Core)";
    "" when the option points at no item."""
    main, extra, swap = option_refs(link, f, row)
    if main is None:
        return ""
    name = _item_name(link, f, *main, lang)
    if swap:
        a, b = (_item_name(link, f, *x, lang) for x in extra)
        return f"{name}（{a} → {b}）" if lang == "zh" else f"{name} ({a} → {b})"
    if extra:
        return name + " + " + ("、" if lang == "zh" else ", ").join(_item_name(link, f, *x, lang) for x in extra)
    return name


def option_label(link: ModLink, f: Any, row: int, lang: str) -> str:
    S = link.S
    opts = f.table(S.Table.OPTIONS)
    if not 0 <= row < len(opts):
        return "?"
    o = opts[row]
    kind = int(o[S.OptionCol.KIND])
    key_id = int(o[S.OptionCol.KEY_ID])
    ref_t, ref_r = int(o[S.OptionCol.REF_TABLE]), int(o[S.OptionCol.REF_ROW])
    cat = S.OPTION_KEY_VOCAB.get(S.OptionKind(kind)) if kind in S.OptionKind._value2member_map_ else None
    key = link.vname(cat, key_id) if cat else "?"
    if kind == S.OptionKind.SHOP_ENTRY:
        price = int(o[S.OptionCol.PRICE])
        item = _item_name(link, f, ref_t, ref_r, lang) if ref_r >= 0 else w(lang, key)
        return w(lang, "buy", item, price)
    if kind == S.OptionKind.REWARD_ITEM:
        if key == "Gold":
            return w(lang, "reward", w(lang, "gold", int(o[S.OptionCol.AMOUNT])))
        if ref_r >= 0 and ref_t in (S.Table.RELICS, S.Table.POTIONS, S.Table.CARDS):
            return w(lang, "reward", _item_name(link, f, ref_t, ref_r, lang))
        return w(lang, "reward", w(lang, key))
    if kind in (S.OptionKind.REST_OPTION, S.OptionKind.CARD_REWARD_ALT):
        return w(lang, key)
    if kind == S.OptionKind.TREASURE_RELIC and ref_r >= 0:
        return _item_name(link, f, ref_t, ref_r, lang)
    if kind == S.OptionKind.EVENT_OPTION:
        item = offered_item_label(link, f, row, lang)  # an Ancient's relic choices are all titled "Relic Option"
        if item:
            return item
        if ".options." in key:  # the vocabulary holds the full key: <EVENT>.pages.<PAGE>.options.<OPTION>
            title = names.text(link, "events", f"{key}.title", lang)
        else:
            g = f.gvals
            ev = link.vname("event", g[S.G.EVENT_ID])
            page = link.vname("event_page", g[S.G.EVENT_PAGE_KEY])
            title = names.text(link, "events", f"{ev}.pages.{page}.options.{key}.title", lang)
        if title:
            return title
        key = key.rsplit(".", 1)[-1]
    return key.replace("_", " ").title() if key not in ("?", "<UNK>") else f"#{row}"


def event_title(link: ModLink, f: Any, lang: str) -> str:
    """The event's name on an event screen ("" if unknown)."""
    S = link.S
    try:
        ev = link.vname("event", int(f.gvals[S.G.EVENT_ID]))
    except Exception:  # noqa: BLE001
        return ""
    if not ev or ev in ("?", "<UNK>"):
        return ""
    return names.text(link, "events", f"{ev}.title", lang) or ev.replace("_", " ").title()


def next_node_numbers(link: ModLink, f: Any) -> dict[int, int]:
    """The rooms you can go to next, numbered 1, 2, ... from left to right (as on the map): {node row: number}.
    "Left" and "right" don't say which, when there are more than one on a side."""
    S = link.S
    acts, nodes = f.table(S.Table.ACTIONS), f.table(S.Table.MAP_NODES)
    rows = {int(a[S.ActionCol.SRC_ROW]) for a in acts if int(a[S.ActionCol.VERB]) == S.Verb.TRAVEL}
    rows = sorted((r for r in rows if 0 <= r < len(nodes)), key=lambda r: (int(nodes[r][S.MapNodeCol.COL]), r))
    return {r: i + 1 for i, r in enumerate(rows)}


def action_label(link: ModLink, f: Any, row: int, lang: str = "en") -> str:
    S = link.S
    acts = f.table(S.Table.ACTIONS)
    if not 0 <= row < len(acts):
        return w(lang, "unknown", row)
    a = acts[row]
    verb = int(a[S.ActionCol.VERB])
    src_t, src_r, tgt = int(a[S.ActionCol.SRC_TABLE]), int(a[S.ActionCol.SRC_ROW]), int(a[S.ActionCol.TGT_ROW])
    V = S.Verb
    if verb == V.END_TURN:
        return w(lang, "end_turn")
    if verb == V.UNDO_END_TURN:
        return w(lang, "undo_end_turn")
    if verb in (V.PLAY_CARD, V.USE_POTION):
        name = _item_name(link, f, src_t, src_r, lang)
        base = "play" if verb == V.PLAY_CARD else "use"
        if tgt >= 0:
            return w(lang, base + "_on", name, creature_name(link, f, tgt, lang))
        return w(lang, base, name)
    if verb == V.DISCARD_POTION:
        return w(lang, "discard_potion", _item_name(link, f, src_t, src_r, lang))
    if verb == V.TRAVEL:
        nodes = f.table(S.Table.MAP_NODES)
        num = next_node_numbers(link, f).get(src_r)
        if num is not None:
            pt = link.vname("enum:MapPointType", int(nodes[src_r][S.MapNodeCol.POINT_TYPE]))
            return w(lang, "go", num, w(lang, pt))
        return w(lang, "unknown", row)
    if verb == V.SELECT_CARD:
        return w(lang, "select", card_name(link, f, src_r, lang))
    if verb == V.PICK_OFFER_CARD:
        return w(lang, "take", card_name(link, f, src_r, lang))
    if verb == V.CHOOSE_OPTION:
        return option_label(link, f, src_r, lang)
    simple = {V.CONFIRM_SELECTION: "confirm", V.CANCEL: "cancel", V.SKIP: "skip", V.PROCEED: "proceed",
              V.OPEN_CHEST: "open_chest", V.CRYSTAL_CLICK: "crystal"}
    if verb in simple:
        return w(lang, simple[verb])
    return w(lang, "unknown", row)


def summary(link: ModLink, f: Any, lang: str = "en") -> dict[str, Any]:
    S = link.S
    g = f.gvals
    kind = int(g[S.G.KIND])
    kind_name = S.Kind(kind).name if kind in S.Kind._value2member_map_ else str(kind)
    seats = f.table(S.Table.SEATS)
    seat = seats[0] if len(seats) else None
    out: dict[str, Any] = {
        "kind": kind_name,
        "kind_label": w(lang, kind_name),
        "kind_sub": int(g[S.G.KIND_SUB]),
        "act": int(g[S.G.ACT_INDEX]) + 1,
        "floor": int(g[S.G.TOTAL_FLOOR]),
        "in_combat": bool(g[S.G.IN_COMBAT]),
        "episode": int(f.episode_id),
        "step": int(f.step_id),
    }
    if seat is not None:
        out.update(hp=int(seat[S.SeatCol.HP]), max_hp=int(seat[S.SeatCol.MAX_HP]), gold=int(seat[S.SeatCol.GOLD]),
                   character=names.title(link, "character", int(seat[S.SeatCol.CHARACTER_ID]), lang))
    return out
