""""Why?" factors: which parts of the position push option A above (or below) option B.

Each factor is one change made to *both* sides of the comparison (take a card group out of the deck,
take away a relic or potion, set HP or gold to another value). The factor's effect is how much the
A-minus-B gap shrinks when that change is made: effect > 0 means the item favours A.

Two ways to measure the gap:
  * after-state mode (out of combat, both options have a made-up "after" state): win chance of A's
    state minus win chance of B's state;
  * score mode (combat, events, map, anything else): the model's action score of A minus B on the
    current screen.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Callable, Iterable

from . import names, states
from .frame_edit import EditableFrame
from .i18n import w

log = logging.getLogger("whatif.factors")
Edit = Callable[[EditableFrame], None]
MAX_FACTORS = 6


@dataclass
class Ablation:
    label: str  # bare name used in sentences
    display: str  # what the page shows
    kind: str  # card, hand, relic, potion, hp, gold; on choice screens also concept, boss, elites (``probes``)
    edit: Edit
    key: Any = None  # concept key, boss encounter id
    n: int = 0  # elites changed


@dataclass
class Factor:
    label: str
    display: str
    kind: str
    effect: float


# ---------------------------------------------------------------------- what the two sides share
def _pickup_only(text: str) -> bool:
    """A relic whose whole text is one "Upon pickup, ..." sentence: it did its work when taken (Touch of Orobas,
    Neow's Talisman), so taking it away from a state changes nothing real."""
    import re

    t = re.sub(r"\[/?\w+\]", "", text or "")
    while re.search(r"\{[^{}]*\}", t):
        t = re.sub(r"\{[^{}]*\}", "X", t)
    sentences = [s for s in re.split(r"[.!]\s*", t) if s.strip()]
    return len(sentences) == 1 and sentences[0].strip().lower().startswith("upon pickup")


def starters(e: EditableFrame) -> tuple[set[int], set[int]]:
    """(card ids, relic ids) never named as a reason: the character's starting cards and the Ascension curse
    (every run has them), starter relics and their upgraded versions, and relics that only act on pickup."""
    from pathlib import Path

    link = e.link

    def vid(cat: str, name: str) -> int | None:
        try:
            return int(link.vocab.id(cat, name))
        except Exception:  # noqa: BLE001
            return None

    try:
        cat = states._catalog(str(Path(link.vocab_dir) / "catalog.json"))
        ent = cat.get("character", {}).get(str(states.seat_get(e, "CHARACTER_ID"))) or {}
    except Exception:  # noqa: BLE001
        ent = {}
    cards = {i for i in (vid("card", n) for n in [*ent.get("starting_deck", []), "ASCENDERS_BANE"]) if i}
    relics = {i for i in (vid("relic", n) for n in ent.get("starting_relics", [])) if i}
    try:
        relics |= {int(k) for k, r in cat.get("relic", {}).items()
                   if r.get("rarity") == "Starter" or _pickup_only(str(r.get("text") or ""))}
    except Exception:  # noqa: BLE001
        pass
    return cards, relics


def card_title(e: EditableFrame, cid: int, up: int, lang: str = "en") -> str:
    return names.card(e.link, cid, up, lang)


def deck_groups(e: EditableFrame) -> dict[tuple[int, int], int]:
    S = e.S
    c = e.tab(S.Table.CARDS)
    K = S.CardCol
    out: dict[tuple[int, int], int] = {}
    for r in states.deck_rows(e):
        key = (int(c[r, int(K.CARD_ID)]), int(c[r, int(K.UPGRADE_LEVEL)]))
        out[key] = out.get(key, 0) + max(1, int(c[r, int(K.COUNT)]))
    return out


def owned_items(e: EditableFrame, table: Any, id_col: Any, zone_col: Any, seat_col: Any) -> dict[int, int]:
    a = e.tab(table)
    out: dict[int, int] = {}
    for r in range(a.shape[0]):
        if int(a[r, int(zone_col)]) == states.OWNED and int(a[r, int(seat_col)]) == 0:
            k = int(a[r, int(id_col)])
            out[k] = out.get(k, 0) + 1
    return out


def _relics(e: EditableFrame) -> dict[int, int]:
    R = e.S.RelicCol
    return owned_items(e, e.S.Table.RELICS, R.RELIC_ID, R.ZONE, R.SEAT)


def _potions(e: EditableFrame) -> dict[int, int]:
    P = e.S.PotionCol
    return owned_items(e, e.S.Table.POTIONS, P.POTION_ID, P.ZONE, P.SEAT)


def _drop_group(cid: int, up: int) -> Edit:
    def f(e: EditableFrame) -> None:
        for _ in range(64):
            r = states.find_card(e, cid, up)
            if r < 0:
                return
            states.remove_card(e, r, copies=1 << 20)

    return f


def _drop_owned(kind: str, item_id: int) -> Edit:
    def f(e: EditableFrame) -> None:
        S = e.S
        if kind == "relic":
            t, C = S.Table.RELICS, S.RelicCol
            idc = C.RELIC_ID
        else:
            t, C = S.Table.POTIONS, S.PotionCol
            idc = C.POTION_ID
        a = e.tab(t)
        rows = [r for r in range(a.shape[0]) if int(a[r, int(C.ZONE)]) == states.OWNED
                and int(a[r, int(C.SEAT)]) == 0 and int(a[r, int(idc)]) == item_id]
        if rows:
            e.delete_rows(t, rows)

    return f


def shared_ablations(sides: list[EditableFrame], lang: str, *, deck: bool = True, hp: bool = True, gold: bool = True,
                     keep_cards: Iterable[int] = (), keep_relics: Iterable[int] = (),
                     keep_potions: Iterable[int] = ()) -> list[Ablation]:
    """Changes that can be made the same way on every side (items every side has the same number of).

    The character's starting cards and relics are left alone (``starters``).
    """
    first = sides[0]
    link = first.link
    out: list[Ablation] = []
    st_cards, st_relics = starters(first)
    keep_cards, keep_relics, keep_potions = set(keep_cards) | st_cards, set(keep_relics) | st_relics, set(keep_potions)
    if deck:
        groups = [deck_groups(s) for s in sides]
        for key, n in sorted(groups[0].items(), key=lambda kv: (-kv[1], kv[0])):
            if key[0] in keep_cards or any(g.get(key) != n for g in groups[1:]):
                continue
            name = card_title(first, *key, lang)
            out.append(Ablation(name if n == 1 else f"{name} ×{n}", name if n == 1 else f"{name} ×{n}", "card",
                                _drop_group(*key)))
    for kind, getter, keep, cat in (("relic", _relics, keep_relics, "relic"),
                                    ("potion", _potions, keep_potions, "potion")):
        have = [getter(s) for s in sides]
        for item_id, n in sorted(have[0].items()):
            if item_id in keep or any(h.get(item_id) != n for h in have[1:]):
                continue
            name = names.title(link, cat, item_id, lang)
            out.append(Ablation(name, name, kind, _drop_owned(kind, item_id)))
    if hp:
        cur, mx = states.seat_get(first, "HP"), states.seat_get(first, "MAX_HP")
        target = mx if cur < mx else max(1, mx // 2)
        out.append(Ablation(w(lang, "factor_hp"), w(lang, "f_hp", cur, mx, target), "hp",
                            lambda e, t=target: states.set_hp(e, t)))
    if gold:
        g = states.seat_get(first, "GOLD")
        if g > 0 or any(states.seat_get(s, "GOLD") > 0 for s in sides[1:]):
            out.append(Ablation(w(lang, "factor_gold"), w(lang, "f_gold", g), "gold",
                                lambda e: states.seat_set(e, "GOLD", 0)))
    return out


def hand_ablations(e: EditableFrame, lang: str, keep_rows: Iterable[int]) -> list[Ablation]:
    """Combat: take one group of identical hand cards (not used by either action) out of the hand."""
    S = e.S
    K = S.CardCol
    c = e.tab(S.Table.CARDS)
    keep_rows = set(keep_rows)
    groups: dict[tuple[int, int], int] = {}
    for r in range(c.shape[0]):
        if int(c[r, int(K.ZONE)]) != int(S.Zone.HAND) or int(c[r, int(K.SEAT)]) != 0 or r in keep_rows:
            continue
        key = (int(c[r, int(K.CARD_ID)]), int(c[r, int(K.UPGRADE_LEVEL)]))
        groups[key] = groups.get(key, 0) + 1
    out = []
    for (cid, up), n in sorted(groups.items()):
        name = card_title(e, cid, up, lang)

        def edit(x: EditableFrame, cid: int = cid, up: int = up, keep: frozenset = frozenset(keep_rows)) -> None:
            _drop_hand(x, cid, up, keep)

        out.append(Ablation(name, w(lang, "f_hand", name if n == 1 else f"{name} ×{n}"), "hand", edit))
    return out


def _drop_hand(e: EditableFrame, cid: int, up: int, keep_original: frozenset) -> None:
    S = e.S
    K, T = S.CardCol, int(S.Table.CARDS)
    c = e.tab(T)
    ids = e.row_ids[T]
    rows = [r for r in range(c.shape[0]) if int(c[r, int(K.ZONE)]) == int(S.Zone.HAND) and int(c[r, int(K.SEAT)]) == 0
            and int(c[r, int(K.CARD_ID)]) == cid and int(c[r, int(K.UPGRADE_LEVEL)]) == up
            and int(ids[r]) not in keep_original]
    if not rows:
        return
    gone_pos = sorted(int(c[r, int(K.POS)]) for r in rows)
    e.delete_rows(T, rows)
    c = e.tab(T)
    for r in range(c.shape[0]):
        if int(c[r, int(K.ZONE)]) == int(S.Zone.HAND) and int(c[r, int(K.SEAT)]) == 0:
            p = int(c[r, int(K.POS)])
            c[r, int(K.POS)] = p - sum(1 for g in gone_pos if g < p)
    states.seat_set(e, "HAND_COUNT", max(0, states.seat_get(e, "HAND_COUNT") - len(rows)))


# ---------------------------------------------------------------------- measuring
def _top(factors: list[Factor]) -> list[Factor]:
    fs = [f for f in factors if abs(f.effect) > 1e-6]
    fs.sort(key=lambda f: -abs(f.effect))
    return fs[:MAX_FACTORS]


def after_state(runner: Any, eA: EditableFrame, eB: EditableFrame, ablations: list[Ablation]
                ) -> tuple[float, float, float, list[Factor]]:
    """(gap, pwin A, pwin B, factors) with gap = pwin(A) - pwin(B)."""
    frames = [eA.frame(), eB.frame()]
    used: list[Ablation] = []
    for ab in ablations:
        try:
            a, b = eA.copy(), eB.copy()
            ab.edit(a)
            ab.edit(b)
            fa, fb = a.frame(), b.frame()
        except Exception as e:  # noqa: BLE001 - skip a change that can't be made on this state
            log.info("skipped factor %s: %s", ab.label, e)
            continue
        frames += [fa, fb]
        used.append(ab)
    evs = runner.evaluate(frames)
    gap0 = evs[0].pwin - evs[1].pwin
    out = [Factor(ab.label, ab.display, ab.kind, gap0 - (evs[2 + 2 * k].pwin - evs[3 + 2 * k].pwin))
           for k, ab in enumerate(used)]
    return gap0, evs[0].pwin, evs[1].pwin, _top(out)


def score(runner: Any, e: EditableFrame, row_a: int, row_b: int, ablations: list[Ablation]
          ) -> tuple[float, list[Factor]]:
    """(gap, factors) with gap = score(A) - score(B) on one screen; A and B are action rows of ``e``."""
    A = int(e.S.Table.ACTIONS)
    frames = [e.frame()]
    used: list[tuple[Ablation, int, int]] = []
    for ab in ablations:
        try:
            x = e.copy()
            ab.edit(x)
            ra, rb = x.current_row(A, row_a), x.current_row(A, row_b)
            if ra < 0 or rb < 0:
                continue
            fx = x.frame()
        except Exception as err:  # noqa: BLE001
            log.info("skipped factor %s: %s", ab.label, err)
            continue
        frames.append(fx)
        used.append((ab, ra, rb))
    evs = runner.evaluate(frames)
    gap0 = float(evs[0].logits[row_a] - evs[0].logits[row_b])
    out = [Factor(ab.label, ab.display, ab.kind, gap0 - float(evs[k + 1].logits[ra] - evs[k + 1].logits[rb]))
           for k, (ab, ra, rb) in enumerate(used)]
    return gap0, _top(out)


# ---------------------------------------------------------------------- many options at once (Compare)
def ablated_frames(sides: list[EditableFrame], ablations: list[Ablation]) -> tuple[list[Any], list[Ablation]]:
    """Frames of every side with every ablation (ablation-major order) and the ablations that worked."""
    frames: list[Any] = []
    used: list[Ablation] = []
    for ab in ablations:
        try:
            fr = []
            for s in sides:
                x = s.copy()
                ab.edit(x)
                fr.append(x.frame())
        except Exception as e:  # noqa: BLE001
            log.info("skipped factor %s: %s", ab.label, e)
            continue
        frames += fr
        used.append(ab)
    return frames, used


def drops(side_evals: list[Any], ablated_evals: list[Any], n_sides: int, n_used: int) -> list[list[float]]:
    """drops[side][k] = win chance of the side minus win chance with ablation k (same batch)."""
    return [[side_evals[j].pwin - ablated_evals[k * n_sides + j].pwin for k in range(n_used)] for j in range(n_sides)]


def pair_factors(used: list[Ablation], drop_a: list[float], drop_b: list[float]) -> list[Factor]:
    """Factors of A vs B from per-side drops: effect = drop(A) - drop(B), > 0 favours A."""
    return _top([Factor(ab.label, ab.display, ab.kind, da - db) for ab, da, db in zip(used, drop_a, drop_b)])
