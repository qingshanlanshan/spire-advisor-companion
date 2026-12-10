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
        if 0 <= src_r < len(nodes):
            n = nodes[src_r]
            col, cur = int(n[S.MapNodeCol.COL]), int(f.gvals[S.G.CUR_COL])
            side = "left" if col < cur else "right" if col > cur else "straight"
            pt = link.vname("enum:MapPointType", int(n[S.MapNodeCol.POINT_TYPE]))
            return w(lang, "go", w(lang, side), w(lang, pt))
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
