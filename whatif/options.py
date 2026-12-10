"""The choices of one out-of-combat screen and the made-up state each one leads to.

A ``Choice`` is one action row of the current screen. ``variants`` are (sub-label, apply) pairs; ``apply``
turns a copy of "the map after this room" into the state after that choice. A choice with several variants
(Smith, card removal) is scored by its best variant. A choice without variants is shown but not estimated.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Callable

from . import labels, names, states
from .frame_edit import EditableFrame
from .i18n import w

Apply = Callable[[EditableFrame], EditableFrame]


@dataclass
class Choice:
    row: int
    label: str
    variants: list[tuple[str, Apply]] = field(default_factory=list)
    note: str = ""
    is_ref: bool = False


def support(link: Any, kind: int, kind_sub: int) -> str | None:
    S = link.S
    K = S.Kind
    if kind == K.CARD_REWARD:
        return "card_reward"
    if kind == K.CARD_SELECT and kind_sub in (int(S.CardSelectSub.DECK_REMOVAL), int(S.CardSelectSub.DECK_UPGRADE)):
        return "card_select"
    if kind == K.SHOP:
        return "shop"
    if kind == K.REST:
        return "rest"
    if kind == K.MAP:
        return "map"
    if kind in (K.REWARD, K.TREASURE):
        return "reward"
    return None


def _same(e: EditableFrame) -> EditableFrame:
    return e


def _key(link: Any, f: Any, opt_row: int) -> str:
    S = link.S
    o = f.table(S.Table.OPTIONS)[opt_row]
    kind = int(o[int(S.OptionCol.KIND)])
    cat = S.OPTION_KEY_VOCAB.get(S.OptionKind(kind)) if kind in S.OptionKind._value2member_map_ else None
    return link.vname(cat, int(o[int(S.OptionCol.KEY_ID)])) if cat else "?"


def _card_name(e: EditableFrame, row: int, lang: str) -> str:
    S = e.S
    c = e.tab(S.Table.CARDS)[row]
    return names.card(e.link, int(c[int(S.CardCol.CARD_ID)]), int(c[int(S.CardCol.UPGRADE_LEVEL)]), lang)


def _deck_variants(base_like: EditableFrame, op: str, lang: str, extra: Apply | None = None) -> list[tuple[str, Apply]]:
    """One variant per distinct deck card: remove it, or upgrade it (if it can be upgraded)."""
    out: list[tuple[str, Apply]] = []
    S = base_like.S
    for r in states.deck_rows(base_like):
        c = base_like.tab(S.Table.CARDS)[r]
        cid, up = int(c[int(S.CardCol.CARD_ID)]), int(c[int(S.CardCol.UPGRADE_LEVEL)])
        if op == "upgrade" and not states.can_upgrade(base_like, r):
            continue
        name = _card_name(base_like, r, lang)

        def apply(e: EditableFrame, cid: int = cid, up: int = up) -> EditableFrame:
            row = states.find_card(e, cid, up)
            if row < 0:
                raise states.StateError("card not in deck")
            if op == "remove":
                states.remove_card(e, row)
            else:
                states.upgrade_card(e, row)
            if extra is not None:
                extra(e)
            return e

        out.append((w(lang, "remove_x" if op == "remove" else "upgrade_x", name), apply))
    return out


def _pay(price: int) -> Apply:
    def f(e: EditableFrame) -> EditableFrame:
        states.seat_set(e, "GOLD", max(0, states.seat_get(e, "GOLD") - int(price)))
        return e

    return f


def _drop_like(e: EditableFrame, src: EditableFrame, table: int, row: int) -> None:
    """Take out the player's own copy of the item at ``src`` (table, row): a deck card, a relic they hold."""
    S = e.S
    T = S.Table
    if table == int(T.CARDS):
        K = S.CardCol
        cid = int(src.tab(T.CARDS)[row][int(K.CARD_ID)])
        mine = [r for r in states.deck_rows(e) if int(e.tab(T.CARDS)[r][int(K.CARD_ID)]) == cid]
        if not mine:
            raise states.StateError("card to replace not in the deck")
        states.remove_card(e, mine[0])
    elif table == int(T.RELICS):
        R = S.RelicCol
        rid = int(src.tab(T.RELICS)[row][int(R.RELIC_ID)])
        rel = e.tab(T.RELICS)
        mine = [r for r in range(rel.shape[0]) if int(rel[r][int(R.RELIC_ID)]) == rid and int(rel[r][int(R.ZONE)]) == states.OWNED]
        if not mine:
            raise states.StateError("relic to replace not held")
        states.remove_owned(e, T.RELICS, mine[0])


def _relic(e: EditableFrame, src: EditableFrame, r: int, lang: str, shown: bool = False,
           swap: bool = False) -> EditableFrame:
    """Take relic row ``r`` of ``src``, with what it does on pickup (the Cursed Pearl's 333 gold, a Mango's max
    HP); ``pickup.Unbuildable`` if that is random or chosen later (a random relic)."""
    from . import pickup

    states.add_relic_from(e, src, r)
    p = pickup.of(src.link, int(src.tab(src.S.Table.RELICS)[r][int(src.S.RelicCol.RELIC_ID)]), shown, swap)
    if p is not None:
        pickup.apply(e, p, w(lang, "bar_none_pickup"))
    return e


def _take_items(src: EditableFrame, main: tuple[int, int], extra: list[tuple[int, int]], swap: bool, lang: str) -> Apply:
    """An event option that gives an item (an Ancient's relics): the item, what comes with it (a curse, a card),
    or the swap it makes (your Cracked Core for an Infused Core), and what a relic does on pickup (the Cursed
    Pearl's 333 gold). A relic whose pickup can't be built (a random relic) raises ``pickup.Unbuildable``."""
    T = src.S.Table

    def give(e: EditableFrame, t: int, r: int, shown: bool = False) -> None:
        if t == int(T.CARDS):
            states.add_card_from(e, src, r)
        elif t == int(T.RELICS):
            _relic(e, src, r, lang, shown, swap and (t, r) == tuple(main))
        elif not states.add_potion_from(e, src, r):
            raise states.StateError(w(lang, "no_slot"))

    def apply(e: EditableFrame) -> EditableFrame:
        give(e, *main, shown=bool(extra))
        if swap:
            _drop_like(e, src, *extra[0])
            give(e, *extra[1])
        else:
            for t, r in extra:
                give(e, t, r)
        return e

    return apply


def choices(link: Any, f: Any, src: EditableFrame, base: EditableFrame, lang: str) -> list[Choice]:
    S = link.S
    A, V, T = S.ActionCol, S.Verb, S.Table
    kind = int(f.kind)
    out: list[Choice] = []
    for r in range(int(f.n_actions)):
        a = f.actions[r]
        verb, st, sr = int(a[int(A.VERB)]), int(a[int(A.SRC_TABLE)]), int(a[int(A.SRC_ROW)])
        ch = Choice(r, labels.action_label(link, f, r, lang))
        out.append(ch)
        if verb in (int(V.USE_POTION), int(V.DISCARD_POTION)):
            continue
        if verb in (int(V.SKIP), int(V.PROCEED), int(V.CANCEL)):
            ch.variants, ch.is_ref = [("", _same)], True
            continue
        if verb == int(V.PICK_OFFER_CARD):
            ch.variants = [("", lambda e, sr=sr: (states.add_card_from(e, src, sr), e)[1])]
            continue
        if verb == int(V.SELECT_CARD) and kind == int(S.Kind.CARD_SELECT):
            c = src.tab(T.CARDS)[sr]
            cid, up = int(c[int(S.CardCol.CARD_ID)]), int(c[int(S.CardCol.UPGRADE_LEVEL)])
            removal = int(f.kind_sub) == int(S.CardSelectSub.DECK_REMOVAL)

            def apply(e: EditableFrame, cid: int = cid, up: int = up, removal: bool = removal) -> EditableFrame:
                row = states.find_card(e, cid, up)
                if row < 0:
                    raise states.StateError("selected card not found in the deck")
                (states.remove_card if removal else states.upgrade_card)(e, row)
                return e

            ch.variants = [("", apply)]
            continue
        if verb == int(V.TRAVEL):
            continue  # handled by route.plan
        if verb != int(V.CHOOSE_OPTION) or st != int(T.OPTIONS):
            continue
        o = f.table(T.OPTIONS)[sr]
        okind = int(o[int(S.OptionCol.KIND)])
        key = _key(link, f, sr)
        ref_t, ref_r = int(o[int(S.OptionCol.REF_TABLE)]), int(o[int(S.OptionCol.REF_ROW)])
        price, amount = int(o[int(S.OptionCol.PRICE)]), int(o[int(S.OptionCol.AMOUNT)])
        OK = S.OptionKind
        if okind == int(OK.CARD_REWARD_ALT):
            if key == "SKIP":
                ch.variants, ch.is_ref = [("", _same)], True
            continue
        if okind == int(OK.SHOP_ENTRY):
            pay = _pay(max(price, 0))
            if key == "CARD_REMOVAL":
                ch.variants = _deck_variants(base, "remove", lang, extra=pay)
            elif ref_t == int(T.CARDS) and ref_r >= 0:
                ch.variants = [("", lambda e, rr=ref_r, pay=pay: pay((states.add_card_from(e, src, rr), e)[1]))]
            elif ref_t == int(T.RELICS) and ref_r >= 0:
                ch.variants = [("", lambda e, rr=ref_r, pay=pay: pay(_relic(e, src, rr, lang)))]
            elif ref_t == int(T.POTIONS) and ref_r >= 0:
                def buy_potion(e: EditableFrame, rr: int = ref_r, pay: Apply = pay) -> EditableFrame:
                    if not states.add_potion_from(e, src, rr):
                        raise states.StateError(w(lang, "no_slot"))
                    return pay(e)

                ch.variants = [("", buy_potion)]
            continue
        if okind == int(OK.REST_OPTION):
            if key == "HEAL":
                mx = states.seat_get(src, "MAX_HP")
                amt = int(math.floor(0.3 * mx))
                ch.variants = [(w(lang, "heal_n", amt), lambda e, amt=amt: (states.heal(e, amt), e)[1])]
            elif key == "SMITH":
                ch.variants = _deck_variants(base, "upgrade", lang)
            continue
        if okind == int(OK.REWARD_ITEM):
            if key == "Gold":
                ch.variants = [("", lambda e, n=amount: (states.seat_set(e, "GOLD", states.seat_get(e, "GOLD") + max(n, 0)), e)[1])]
            elif key == "Relic" and ref_t == int(T.RELICS) and ref_r >= 0:
                ch.variants = [("", lambda e, rr=ref_r: _relic(e, src, rr, lang))]
            elif key == "Potion" and ref_t == int(T.POTIONS) and ref_r >= 0:
                def take_potion(e: EditableFrame, rr: int = ref_r) -> EditableFrame:
                    if not states.add_potion_from(e, src, rr):
                        raise states.StateError(w(lang, "no_slot"))
                    return e

                ch.variants = [("", take_potion)]
            elif key == "Card":
                ch.note = w(lang, "opens_card_reward")
            continue
        if okind == int(OK.EVENT_OPTION):
            main, extra, swap = labels.option_refs(link, f, sr)
            if main is not None:
                ch.variants = [("", _take_items(src, main, extra, swap, lang))]
            continue
        if okind == int(OK.TREASURE_RELIC) and ref_t == int(T.RELICS) and ref_r >= 0:
            ch.variants = [("", lambda e, rr=ref_r: _relic(e, src, rr, lang))]
    return out
