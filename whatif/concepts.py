"""Deck concepts a player thinks in (AoE, block, draw, scaling, ...) and tests of the model against them.

A concept is computed exactly from the mod's card catalog (``vocab/catalog.json``, read-only): which
cards of the deck deal damage to all enemies, gain block, draw, and so on. It is a fact about the deck,
not a guess about the model.

The model's view of a concept is then *measured*, never assumed: the deck is changed in a made-up state
and the model is asked again.

  * ``add``:   two more cards that supply the concept (a plain card of the character, e.g. Dagger Spray
               for Silent's AoE) are put into the deck;
  * ``strip``: the deck's cards that supply it become basic Strikes / Defends (same deck size);
  * ``thin``:  two basic cards (Strikes, or Defends) are removed;
  * ``clean``: curses and statuses are removed.

Comparing two options under the same change shows how much of the gap between them depends on the
concept ("with two more AoE cards, Bulk Up's lead drops from 3.1 to 0.4 points"). On one state, the
change in win chance says what the model thinks the deck wants.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Any, Callable, Iterable

import numpy as np

from . import names, states
from .frame_edit import EditableFrame

log = logging.getLogger("whatif.concepts")

# CARDS.keyword_bits bit (k-1) = CardKeyword k (schema.N_KEYWORD_BITS)
_KEYWORD_BIT = {"Exhaust": 1, "Ethereal": 2, "Innate": 3, "Unplayable": 4, "Retain": 5, "Sly": 6, "Eternal": 7}
ADD_COPIES = 2
THIN_COPIES = 2


# ---------------------------------------------------------------------- per-card features (catalog)
@dataclass(frozen=True)
class CardFeat:
    card_id: int
    level: int
    type: str  # Attack | Skill | Power | Curse | Status | ...
    rarity: str
    cost: int  # -1 = unplayable / no energy cost
    x_cost: bool
    pool: str
    character: str
    basic: bool  # basic Strike / Defend
    tags: tuple[str, ...]
    amounts: dict = field(default_factory=dict, hash=False, compare=False)  # concept -> amount (> 0 = member)
    calculated: bool = False  # uses in-combat calculated numbers (not used as an example card)


def _num(vars_: dict, name: str) -> float:
    x = vars_.get(name)
    if isinstance(x, dict):
        try:
            return float(x.get("base", 0) or 0)
        except (TypeError, ValueError):
            return 0.0
    return 0.0


def _text_of(levels: list[dict]) -> str:
    for ent in levels:
        t = ent.get("text")
        if t:
            return re.sub(r"\[/?\w+\]", "", str(t))
    return ""


def features_from_catalog(cid: int, levels: list[dict], level: int) -> CardFeat | None:
    ent = next((x for x in levels if int(x.get("level", -1)) == level), None)
    if ent is None:
        return None
    v = ent.get("vars") or {}
    text = _text_of(levels)
    t = text.lower()
    ctype = str(ent.get("type", ""))
    target = str(ent.get("target_type", ""))
    hits = max(1.0, _num(v, "HitCount"), _num(v, "Repeat") if "Damage" in v else 1.0)
    dmg = _num(v, "Damage") * hits
    if dmg == 0 and ("CalculatedDamage" in v):
        dmg = _num(v, "CalculationBase") or _num(v, "CalculatedDamage")
    if ent.get("costs_x") and dmg:
        dmg *= 2  # about two energy
    poison = (_num(v, "PoisonPower") * max(1.0, _num(v, "Repeat")) + 3 * _num(v, "PoisonPerTurn")
              + 2 * _num(v, "CorrosiveWave") + 2 * _num(v, "EnvenomPower") + 4 * _num(v, "Accelerant"))
    block = _num(v, "Block") + (5 if "CalculatedBlock" in v else 0)
    if block and "next turn, gain {block" in t:
        block *= 2
    draw = 0.0
    if re.search(r"draw \{cards", t):
        draw = _num(v, "Cards")
    draw += sum(int(n) for n in re.findall(r"draw (\d+) card", t))
    if "next turn, draw" in t:
        draw += 1
    energy = _num(v, "Energy") if re.search(r"gain \{energy", t) else 0.0
    shivs = _num(v, "Shivs") + (_num(v, "Cards") if re.search(r"\{cards[^}]*\}[^.]*shiv", t) else 0.0)
    if "shiv" in t and not shivs and ctype == "Power":
        shivs = 1.0
    aoe_words = "all enemies" in t and (dmg > 0 or poison > 0 or "damage" in t or "poison" in t)
    aoe = 1.0 if ((target == "AllEnemies" and (dmg > 0 or poison > 0)) or aoe_words) else 0.0
    debuff = _num(v, "WeakPower") + _num(v, "VulnerablePower") + _num(v, "StrengthLoss") + _num(v, "Power") * (
        1 if "vulnerable" in t or "weak" in t else 0)
    strength = _num(v, "StrengthPower")
    orbs = 1.0 if "channel" in t else 0.0
    summon = _num(v, "Summon")
    stars = 1.0 if re.search(r"gain [^.]*\bstars?\b", t) or _num(v, "Stars") > 0 else 0.0
    curse = 1.0 if ctype in ("Curse", "Status") else 0.0
    basic = bool(ent.get("is_basic_strike_or_defend"))
    amounts = {
        "damage": dmg if ctype == "Attack" else 0.0,
        "aoe": aoe,
        "block": block,
        "draw": draw,
        "energy": energy,
        "powers": 1.0 if ctype == "Power" else 0.0,
        "debuff": debuff,
        "poison": poison,
        "shivs": shivs,
        "orbs": orbs,
        "strength": strength,
        "summon": summon,
        "stars": stars,
        "curse": curse,
    }
    return CardFeat(
        card_id=int(cid), level=int(level), type=ctype, rarity=str(ent.get("rarity", "")),
        cost=int(ent.get("energy_cost", -1)), x_cost=bool(ent.get("costs_x")), pool=str(ent.get("pool", "")),
        character=str(ent.get("character") or ""), basic=basic, tags=tuple(ent.get("tags") or ()),
        amounts={k: x for k, x in amounts.items() if x}, calculated=any(str(k).startswith("Calculat") for k in v),
    )


@lru_cache(maxsize=4)
def _all_features(catalog_path: str) -> dict[tuple[int, int], CardFeat]:
    cat = states._catalog(catalog_path)
    out: dict[tuple[int, int], CardFeat] = {}
    for k, levels in (cat.get("card") or {}).items():
        if not isinstance(levels, list):
            continue
        for ent in levels:
            f = features_from_catalog(int(k), levels, int(ent.get("level", 0)))
            if f is not None:
                out[(f.card_id, f.level)] = f
    return out


def feat(link: Any, cid: int, level: int) -> CardFeat | None:
    allf = _all_features(str(link.vocab_dir / "catalog.json"))
    return allf.get((int(cid), int(level))) or allf.get((int(cid), 0))


# ---------------------------------------------------------------------- which concepts exist
@dataclass(frozen=True)
class Concept:
    key: str
    edits: tuple[str, ...]  # which tests make sense: add, strip, thin_attack, thin_skill, clean
    mechanic: bool = False  # only for characters whose card pool has enough of it


CONCEPTS: tuple[Concept, ...] = (
    Concept("damage", ("add", "strip")),
    Concept("aoe", ("add", "strip")),
    Concept("block", ("add", "strip")),
    Concept("draw", ("add", "strip")),
    Concept("energy", ("add", "strip")),
    Concept("powers", ("add", "strip")),
    Concept("debuff", ("add", "strip")),
    Concept("poison", ("add", "strip"), mechanic=True),
    Concept("shivs", ("add", "strip"), mechanic=True),
    Concept("orbs", ("add", "strip"), mechanic=True),
    Concept("strength", ("add", "strip"), mechanic=True),
    Concept("summon", ("add", "strip"), mechanic=True),
    Concept("stars", ("add", "strip"), mechanic=True),
    Concept("basics", ("thin_attack", "thin_skill")),
    Concept("curse", ("clean",)),
)
BY_KEY = {c.key: c for c in CONCEPTS}
_MIN_MECHANIC_CARDS = 4


def character(e: EditableFrame) -> str:
    try:
        return e.link.vname("character", states.seat_get(e, "CHARACTER_ID"))
    except Exception:  # noqa: BLE001
        return "?"


def _pool_cards(link: Any, char: str) -> list[CardFeat]:
    pool = f"{char}_CARD_POOL"
    allf = _all_features(str(link.vocab_dir / "catalog.json"))
    return [f for (cid, lvl), f in allf.items() if lvl == 0 and f.pool == pool]


@lru_cache(maxsize=16)
def _active_concepts(link: Any, char: str) -> tuple[str, ...]:
    pool = _pool_cards(link, char)
    out = []
    for c in CONCEPTS:
        if c.mechanic and sum(1 for f in pool if c.key in f.amounts) < _MIN_MECHANIC_CARDS:
            continue
        out.append(c.key)
    return tuple(out)


def active_concepts(e: EditableFrame) -> list[str]:
    return list(_active_concepts(e.link, character(e)))


# ---------------------------------------------------------------------- example cards for "add"
_RARITY_BONUS = {"Common": 0.5, "Uncommon": 0.2, "Basic": 0.0}
_SIDE_CONCEPTS = {"aoe": {"damage"}, "shivs": {"damage"}, "poison": {"debuff"}, "strength": {"powers"},
                  "orbs": set(), "damage": set(), "powers": {"strength"}}


@lru_cache(maxsize=128)
def _example(link: Any, char: str, key: str) -> tuple[int, int] | None:
    """A plain card of the character that supplies the concept (Common or Uncommon, 0-2 energy)."""
    pool = [f for f in _pool_cards(link, char) if key in f.amounts and f.rarity in _RARITY_BONUS
            and f.rarity != "Basic" and 0 <= f.cost <= 2 and not f.x_cost and not f.calculated
            and f.type in ("Attack", "Skill", "Power")]
    if not pool:
        return None
    top = max(f.amounts[key] for f in pool) or 1.0
    ok_side = _SIDE_CONCEPTS.get(key, set()) | {key}

    def score(f: CardFeat) -> float:
        others = sum(1 for k in f.amounts if k not in ok_side)
        per_energy = f.amounts[key] / max(1, f.cost) if key in ("damage", "block") else f.amounts[key]
        return (per_energy / top) - 0.7 * others + _RARITY_BONUS.get(f.rarity, 0.0) - 0.15 * abs(f.cost - 1)

    best = max(pool, key=lambda f: (score(f), -f.card_id))
    return best.card_id, 0


def example_card(e: EditableFrame, key: str) -> tuple[int, int] | None:
    return _example(e.link, character(e), key)


def _basic_ids(link: Any, char: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for f in _pool_cards(link, char):
        if f.basic and f.type == "Attack" and "Strike" in f.tags:
            out.setdefault("Attack", f.card_id)
        elif f.basic and f.type == "Skill" and "Defend" in f.tags:
            out.setdefault("Skill", f.card_id)
    for typ, name in (("Attack", f"STRIKE_{char}"), ("Skill", f"DEFEND_{char}")):
        if typ not in out:
            try:
                out[typ] = int(link.vocab.id("card", name))
            except Exception:  # noqa: BLE001
                pass
    return out


# ---------------------------------------------------------------------- building cards
def make_card(e: EditableFrame, cid: int, level: int = 0) -> tuple[np.ndarray, np.ndarray]:
    """A deck card row and its VARS rows, built from the catalog the way the game encodes them.

    Checked against every out-of-combat card of the recorded screens (tests/test_concepts.py).
    """
    S, link = e.S, e.link
    K = S.CardCol
    info = states.card_level_info(link, int(cid), int(level))
    if info is None:
        raise states.StateError(f"card {cid} is not in the catalog")
    r = np.zeros(e.sp.n_cols[int(S.Table.CARDS)], np.int32)
    r[int(K.ZONE)] = int(S.Zone.DECK)
    r[int(K.POS)] = -1
    r[int(K.COUNT)] = 1
    r[int(K.CARD_ID)] = int(cid)
    r[int(K.UPGRADE_LEVEL)] = int(level)
    cost = int(info.get("energy_cost", -1))
    r[int(K.ENERGY_COST)] = cost if cost >= 0 else -1
    fl = 0
    if info.get("costs_x"):
        fl |= int(S.CostFlag.COSTS_X)
    if info.get("star_x"):
        fl |= int(S.CostFlag.STAR_X)
    r[int(K.COST_FLAGS)] = fl
    r[int(K.STAR_COST)] = int(info.get("star_cost", -1))
    bits = 0
    for k in info.get("keywords") or ():
        if k in _KEYWORD_BIT:
            bits |= 1 << (_KEYWORD_BIT[k] - 1)
    r[int(K.KEYWORD_BITS)] = bits
    r[int(K.ENCHANT_AMOUNT)] = -1
    r[int(K.VAR_OFF)] = -1
    r[int(K.LINK_ROW)] = -1
    r[int(K.AUX)] = -1
    nv = e.sp.n_cols[int(S.Table.VARS)]
    V = S.VarCol
    rows = []
    for name, x in (info.get("vars") or {}).items():
        try:
            vid = int(link.vocab.id("var_name", name))
        except Exception:  # noqa: BLE001
            continue
        b = int(x.get("base", 0)) if isinstance(x, dict) else 0
        q = np.zeros(nv, np.int32)
        q[int(V.OWNER_TABLE)] = int(S.Table.CARDS)
        q[int(V.TARGET_ROW)] = -1
        q[int(V.VAR_ID)] = vid
        q[int(V.SHOWN)] = q[int(V.BASE)] = q[int(V.ENCHANTED)] = b
        rows.append(q)
    rows.sort(key=lambda q: int(q[int(V.VAR_ID)]))
    return r, (np.stack(rows) if rows else np.zeros((0, nv), np.int32))


def add_new_card(e: EditableFrame, cid: int, level: int = 0, copies: int = 1) -> None:
    row, vars_ = make_card(e, cid, level)
    for _ in range(copies):
        states.insert_card(e, row, vars_)


# ---------------------------------------------------------------------- the deck as concepts
def deck_counts(e: EditableFrame) -> dict[tuple[int, int], int]:
    S = e.S
    K = S.CardCol
    c = e.tab(S.Table.CARDS)
    out: dict[tuple[int, int], int] = {}
    for r in states.deck_rows(e):
        key = (int(c[r, int(K.CARD_ID)]), int(c[r, int(K.UPGRADE_LEVEL)]))
        out[key] = out.get(key, 0) + max(1, int(c[r, int(K.COUNT)]))
    return out


def members(link: Any, counts: dict[tuple[int, int], int], key: str) -> dict[tuple[int, int], int]:
    out = {}
    for (cid, lvl), n in counts.items():
        f = feat(link, cid, lvl)
        if f is None:
            continue
        if key == "basics":
            if f.basic:
                out[(cid, lvl)] = n
        elif key in f.amounts and not (f.basic and key in ("damage", "block")):
            out[(cid, lvl)] = n
    return out


def profile(e: EditableFrame) -> dict[str, Any]:
    """Counts per concept for the current deck (facts, no model)."""
    link = e.link
    counts = deck_counts(e)
    size = sum(counts.values())
    out: dict[str, Any] = {"size": size, "concepts": {}}
    costs = []
    for (cid, lvl), n in counts.items():
        f = feat(link, cid, lvl)
        if f is not None and f.cost >= 0 and f.type in ("Attack", "Skill", "Power"):
            costs += [f.cost] * n
    out["avg_cost"] = (sum(costs) / len(costs)) if costs else 0.0
    for key in active_concepts(e):
        m = members(link, counts, key)
        out["concepts"][key] = {"cards": sum(m.values()),
                                "names": [(cid, lvl, n) for (cid, lvl), n in sorted(m.items(), key=lambda kv: -kv[1])]}
    return out


# ---------------------------------------------------------------------- the tests
Edit = Callable[[EditableFrame], None]


@dataclass
class Test:
    concept: str
    kind: str  # add | strip | thin_attack | thin_skill | clean
    edit: Edit
    example: tuple[int, int] | None = None  # the card added (kind "add")
    n_cards: int = 0  # cards changed in the base deck


def _remove_copies(e: EditableFrame, cid: int, lvl: int, n: int) -> int:
    done = 0
    while done < n:
        r = states.find_card(e, cid, lvl)
        if r < 0:
            break
        have = max(1, int(e.tab(e.S.Table.CARDS)[r, int(e.S.CardCol.COUNT)]))
        k = min(have, n - done)
        states.remove_card(e, r, copies=k)
        done += k
    return done


def tests_for(base: EditableFrame, keys: Iterable[str] | None = None,
              protect: dict[tuple[int, int], int] | None = None) -> list[Test]:
    """The concept tests that can be made on states that share ``base``'s deck.

    ``protect``: cards not to touch (the option's own card), as (card id, level) -> copies.
    """
    link = base.link
    char = character(base)
    counts = deck_counts(base)
    protect = protect or {}
    basics = _basic_ids(link, char)
    out: list[Test] = []
    for key in (keys or active_concepts(base)):
        c = BY_KEY.get(key)
        if c is None:
            continue
        mem = members(link, counts, key)
        mem = {k: n - protect.get(k, 0) for k, n in mem.items() if n - protect.get(k, 0) > 0}
        n_mem = sum(mem.values())
        for kind in c.edits:
            if kind == "add":
                ex = _example(link, char, key)
                if ex is None:
                    continue
                out.append(Test(key, kind, lambda e, ex=ex: add_new_card(e, ex[0], ex[1], ADD_COPIES), ex, ADD_COPIES))
            elif kind == "strip" and n_mem:
                def strip(e: EditableFrame, mem: dict = dict(mem)) -> None:
                    for (cid, lvl), n in mem.items():
                        f = feat(e.link, cid, lvl)
                        got = _remove_copies(e, cid, lvl, n)
                        typ = "Attack" if (f is not None and f.type == "Attack") else "Skill"
                        if got and typ in basics:
                            add_new_card(e, basics[typ], 0, got)
                out.append(Test(key, kind, strip, None, n_mem))
            elif kind in ("thin_attack", "thin_skill"):
                typ = "Attack" if kind == "thin_attack" else "Skill"
                cands = {k: n for k, n in mem.items() if (feat(link, *k) or CardFeat(0, 0, "", "", 0, False, "", "", False, ())).type == typ}
                if sum(cands.values()) < THIN_COPIES:
                    continue

                def thin(e: EditableFrame, cands: dict = cands) -> None:
                    left = THIN_COPIES
                    for (cid, lvl), n in sorted(cands.items(), key=lambda kv: kv[0][1]):  # unupgraded first
                        left -= _remove_copies(e, cid, lvl, min(n, left))
                        if left <= 0:
                            break
                out.append(Test(key, kind, thin, None, THIN_COPIES))
            elif kind == "clean" and n_mem:
                def clean(e: EditableFrame, mem: dict = dict(mem)) -> None:
                    for (cid, lvl), n in mem.items():
                        _remove_copies(e, cid, lvl, n)
                out.append(Test(key, kind, clean, None, n_mem))
    return out


@dataclass
class Effect:
    test: Test
    values: list[float]  # per side: win chance (after-state) or action score gap (score mode), after the change
    base: list[float]


def run_after_states(runner: Any, sides: list[EditableFrame], tests: list[Test]) -> tuple[list[float], list[Effect]]:
    """Win chance of every side, and of every side under every test (one GPU batch)."""
    frames = [s.frame() for s in sides]
    used: list[Test] = []
    for t in tests:
        try:
            fr = []
            for s in sides:
                x = s.copy()
                t.edit(x)
                fr.append(x.frame())
        except Exception as err:  # noqa: BLE001 - this change can't be made here
            log.info("skipped concept test %s/%s: %s", t.concept, t.kind, err)
            continue
        frames += fr
        used.append(t)
    evs = runner.evaluate(frames)
    n = len(sides)
    base = [evs[j].pwin for j in range(n)]
    effs = [Effect(t, [evs[n + k * n + j].pwin for j in range(n)], base) for k, t in enumerate(used)]
    return base, effs


def run_scores(runner: Any, e: EditableFrame, row_a: int, row_b: int, tests: list[Test]) -> tuple[float, list[Effect]]:
    """Score mode (map, events): the action-score gap A - B on the screen itself under every test."""
    A = int(e.S.Table.ACTIONS)
    frames = [e.frame()]
    used: list[tuple[Test, int, int]] = []
    for t in tests:
        try:
            x = e.copy()
            t.edit(x)
            ra, rb = x.current_row(A, row_a), x.current_row(A, row_b)
            if ra < 0 or rb < 0:
                continue
            frames.append(x.frame())
            used.append((t, ra, rb))
        except Exception as err:  # noqa: BLE001
            log.info("skipped concept test %s/%s: %s", t.concept, t.kind, err)
    evs = runner.evaluate(frames)
    gap0 = float(evs[0].logits[row_a] - evs[0].logits[row_b])
    effs = [Effect(t, [float(evs[k + 1].logits[ra] - evs[k + 1].logits[rb])], [gap0]) for k, (t, ra, rb) in enumerate(used)]
    return gap0, effs


# ---------------------------------------------------------------------- words
def example_name(link: Any, ex: tuple[int, int] | None, lang: str) -> str:
    return names.card(link, ex[0], ex[1], lang) if ex else ""
