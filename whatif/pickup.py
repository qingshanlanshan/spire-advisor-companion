"""What a relic does the moment it is picked up, for the state after taking it.

A state after an option gets the relic itself; what the relic does on pickup has to be added by hand, or the
model judges a Cursed Pearl that gave its curse but not its 333 gold. From the relic's text in the mod's
catalog (read-only):

  * numbers we can add: gain or lose gold, raise or lose max HP, heal, lose HP;
  * cards the option shows (Cursed Pearl + Greed) and starter swaps (Cracked Core → Infused Core): the option's
    own references already add them;
  * random results with a known pool (a random relic, random upgrades, a random Rare card): the state is left
    with them pending, and ``outcomes`` turns it into every possible result (or a sample of them) with its
    chance, for the win chance to be averaged over;
  * upgrades the player chooses (Yummy Cookie, Pomander): ``outcomes`` upgrades the cards that raise the
    model's win chance most, one at a time; Neow's Talisman's Strike and Defend are upgraded right away;
  * everything else (a choice of cards, removals, enchantments, potions, a new map) can't be built, so that
    option gets no win-chance bar (``Unbuildable``).
"""
from __future__ import annotations

import itertools
import math
import random
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from . import states


class Unbuildable(states.StateError):
    """What this relic gives on pickup is random, chosen later, or can't be put into a state."""


@dataclass
class Pickup:
    gold: int = 0
    gold_to_zero: bool = False
    max_hp: int = 0  # raising max HP heals as much
    hp: int = 0  # HP lost (negative) or healed
    heal_pct: int = 0
    heal_all: bool = False
    buildable: bool = True
    # ("relic", n) | ("upgrade", n, "Attack"/"Skill"/None) | ("card", n, rarity) | ("starter",): random results
    random: list[tuple] = field(default_factory=list)
    chosen_upgrades: int = 0  # cards the player picks to upgrade
    starter_upgrade: bool = False  # one Strike and one Defend


# the chance of each rarity for a random relic: the general odds of the Slay the Spire 2 wiki (Relics page,
# "Rarity") for elites, shops and chests; the game doesn't show them for a relic's random relic
RELIC_ODDS = {"Common": 0.50, "Uncommon": 0.33, "Rare": 0.17}
MAX_OUTCOMES = 128  # more possible results than this: a fixed sample of SAMPLE of them
SAMPLE = 48


_ONGOING = re.compile(r"\b(each|every|whenever|after|at the start|once|will|may|while|during)\b", re.I)
_BAD = re.compile(r"random|choose|upgrade|enchant|remove|procure|brew|potion|reward|map|mark|copy|relic|\bcommon\b|"
                  r"uncommon|\brare\b|colorless|"
                  r"transform|replace|lose all|see ", re.I)


def _plain(text: str) -> str:
    t = re.sub(r"\[/?[\w ]+\]", "", text or "")
    return re.sub(r"\s+", " ", t).strip()


def _portion(text: str) -> str:
    """The pickup part of a relic's text: the "Upon pickup, ..." sentence and the ones right after it that
    aren't about later (the Cursed Pearl's "Gain 333 Gold." is; a ring's "At the start of each combat, ..."
    isn't)."""
    sentences = re.split(r"(?<=[.!])\s+", _plain(text))
    out: list[str] = []
    for s in sentences:
        if not out:
            if s.lower().startswith("upon pickup"):
                out.append(s)
        elif _ONGOING.search(s):
            break
        else:
            out.append(s)
    return " ".join(out)


def parse(text: str, vars_: dict[str, Any], shown: bool, swap: bool) -> Pickup | None:
    """None: nothing happens on pickup. ``shown``: the option names what comes with the relic (a card),
    ``swap``: the option swaps a starter (both are added by the option itself)."""
    part = _portion(text)
    if not part:
        return None

    def num(name: str, literal: str | None) -> int:
        if literal:
            return int(literal)
        v = vars_.get(name) or {}
        return int(v.get("base", 0)) if isinstance(v, dict) else int(v or 0)

    p = Pickup()
    rest = part

    def take(pattern: str, fn: Any) -> None:
        nonlocal rest
        for m in re.finditer(pattern, rest, re.I):
            fn(m)
        rest = re.sub(pattern, " ", rest, flags=re.I)

    take(r"gain (?:\{(Gold)\}|(\d+)) gold", lambda m: setattr(p, "gold", p.gold + num("Gold", m.group(2))))
    take(r"lose all gold", lambda m: setattr(p, "gold_to_zero", True))
    take(r"raise your max hp by (?:\{(MaxHp)\}|(\d+))", lambda m: setattr(p, "max_hp", p.max_hp + num("MaxHp", m.group(2))))
    take(r"lose (?:\{(MaxHp|HpLoss)\}|(\d+)) max hp",
         lambda m: setattr(p, "max_hp", p.max_hp - num(m.group(1) or "MaxHp", m.group(2))))
    take(r"lose (?:\{(HpLoss|Damage)\}|(\d+)) hp", lambda m: setattr(p, "hp", p.hp - num(m.group(1) or "HpLoss", m.group(2))))
    take(r"heal (?:\{(Heal)\}|(\d+))% of your hp", lambda m: setattr(p, "heal_pct", num("Heal", m.group(2))))
    take(r"heal all of your hp", lambda m: setattr(p, "heal_all", True))
    take(r"obtain (?:a|an|\{Relics\}|(\d+)) random (?:\{Relics:plural:Relic\|Relics\}|relics?)",
         lambda m: p.random.append(("relic", num("Relics", m.group(1)) if "{" in m.group(0) else int(m.group(1) or 1))))
    take(r"upgrade (?:\{Cards\}|(\d+)|a) random (?:\{Cards:plural:(\w+)\|\w+\}|(card|skill|attack)s?)",
         lambda m: p.random.append(("upgrade", num("Cards", m.group(1)) if "{Cards}" in m.group(0) else int(m.group(1) or 1),
                                    _kind(m.group(2) or m.group(3)))))
    take(r"obtain a random (common|uncommon|rare) card(?: to add to your deck)?",
         lambda m: p.random.append(("card", 1, m.group(1).capitalize())))
    take(r"add an additional strike and defend to your deck", lambda m: p.random.append(("starter",)))
    take(r"upgrade 1 of your strikes and 1 of your defends", lambda m: setattr(p, "starter_upgrade", True))
    take(r"upgrade (?:\{Cards\}|(\d+)|a) (?:\{Cards:plural:card\|cards\}|cards?\b)",
         lambda m: setattr(p, "chosen_upgrades", p.chosen_upgrades + (
             num("Cards", None) if "{Cards}" in m.group(0) else int(m.group(1) or 1))))
    rest = re.sub(r"(?i)^\s*upon pickup,?", " ", rest)
    rest = re.sub(r"(?i)\b(and|then)\b|[.,!]", " ", rest).strip()
    if not rest:
        return p
    if swap:  # "replace your starter relic with ...", "Transform Foolish Shot into ...": the option does it
        return p
    p.buildable = shown and not _BAD.search(rest)  # a named card the option shows (receive Greed)
    return p


def _kind(word: str) -> str | None:
    w = word.lower()
    return "Attack" if w.startswith("attack") else "Skill" if w.startswith("skill") else None


@lru_cache(maxsize=4)
def _relics(vocab_dir: str) -> dict:
    return states._catalog(str(Path(vocab_dir) / "catalog.json")).get("relic", {})


def of(link: Any, relic_id: int, shown: bool, swap: bool) -> Pickup | None:
    r = _relics(str(link.vocab_dir)).get(str(int(relic_id))) or {}
    p = parse(str(r.get("text") or ""), r.get("vars") or {}, shown, swap)
    if p is None and r.get("has_upon_pickup_effect"):  # flagged, but the text doesn't say what it does
        return Pickup(buildable=False)
    return p


def apply(e: Any, p: Pickup, why: str = "what it gives on pickup can't be built") -> None:
    if not p.buildable:
        raise Unbuildable(why)
    if p.gold_to_zero:
        states.seat_set(e, "GOLD", 0)
    if p.gold:
        states.seat_set(e, "GOLD", max(0, states.seat_get(e, "GOLD") + p.gold))
    if p.max_hp:
        mx = max(1, states.seat_get(e, "MAX_HP") + p.max_hp)
        states.seat_set(e, "MAX_HP", mx)
        S = e.S
        cr = int(e.tab(S.Table.SEATS)[0, int(S.SeatCol.CREATURE_ROW)])
        if 0 <= cr < e.tab(S.Table.CREATURES).shape[0]:
            e.tab(S.Table.CREATURES)[cr, int(S.CreatureCol.MAX_HP)] = mx
        states.heal(e, max(0, p.max_hp))  # raising max HP heals as much; losing it caps HP (below)
        states.heal(e, 0)
    if p.hp:
        states.heal(e, p.hp)
    if p.heal_pct:
        states.heal(e, states.seat_get(e, "MAX_HP") * p.heal_pct // 100)
    if p.heal_all:
        states.heal(e, states.seat_get(e, "MAX_HP"))
    if p.starter_upgrade:
        _upgrade_starters(e)
    if p.chosen_upgrades:
        e.pending_upgrades = getattr(e, "pending_upgrades", 0) + p.chosen_upgrades
    if p.random:
        e.pending_random = list(getattr(e, "pending_random", [])) + list(p.random)


def settled(e: Any) -> Any:
    """``e`` itself, if nothing random or chosen is left to settle; else ``Unbuildable`` (for code that needs
    one state)."""
    if getattr(e, "pending_random", None) or getattr(e, "pending_upgrades", 0):
        raise Unbuildable("random or chosen results on pickup")
    return e


def _upgrade_starters(e: Any) -> None:
    """Upgrade one basic Strike and one basic Defend of the deck (Neow's Talisman), where there is one."""
    from . import concepts

    S = e.S
    K = S.CardCol
    basic = {f.card_id for f in concepts._all_features(str(e.link.vocab_dir / "catalog.json")).values()
             if f.level == 0 and f.basic}
    for cid in sorted(basic):
        c = e.tab(S.Table.CARDS)
        row = next((r for r in states.deck_rows(e) if int(c[r, int(K.CARD_ID)]) == cid
                    and int(c[r, int(K.UPGRADE_LEVEL)]) == 0 and states.can_upgrade(e, r)), None)
        if row is not None:
            states.upgrade_card(e, row)


def _best_upgrades(e: Any, n: int, win: Any) -> None:
    """Upgrade the ``n`` cards the player would pick: the ones whose upgrade alone raises the model's win
    chance most (``win``: states -> win chances; one call, as every call of the model costs about a second).
    Records them as ``e.chosen_upgrades``."""
    copies = _copies(e, None)
    keys = list(dict.fromkeys(copies))
    e.chosen_upgrades = []
    if not keys or n <= 0:
        return
    tries = []
    for key in keys:
        x = e.copy()
        _upgrade(x, (key,))
        tries.append(x)
    scores = win(tries)
    for i in sorted(range(len(keys)), key=lambda i: -scores[i]):
        take = min(copies.count(keys[i]), n - len(e.chosen_upgrades))
        e.chosen_upgrades += [keys[i]] * take
        if len(e.chosen_upgrades) >= n:
            break
    _upgrade(e, tuple(e.chosen_upgrades))


# ---------------------------------------------------------------------- random results
def _char(e: Any) -> str:
    from . import concepts

    return concepts.character(e)


def _relic_draws(e: Any) -> list[tuple[float, int]]:
    """(chance, relic id) of a random relic: Common/Uncommon/Rare of the shared pool and the character's own,
    leaving out the ones already held."""
    S = e.S
    R = S.RelicCol
    held = {int(x[int(R.RELIC_ID)]) for x in e.tab(S.Table.RELICS) if int(x[int(R.ZONE)]) == states.OWNED}
    pools = {"SHARED_RELIC_POOL", f"{_char(e)}_RELIC_POOL"}
    by: dict[str, list[int]] = {}
    for k, r in states.relic_catalog(e.link).items():
        if r.get("rarity") in RELIC_ODDS and r.get("pool") in pools and int(k) not in held:
            by.setdefault(str(r["rarity"]), []).append(int(k))
    tot = sum(RELIC_ODDS[k] for k in by)
    return [(RELIC_ODDS[k] / tot / len(ids), rid) for k, ids in sorted(by.items()) for rid in sorted(ids)]


def _give_relic(e: Any, rid: int, rng: random.Random) -> None:
    states.add_new_relic(e, rid)
    p = of(e.link, rid, False, False)  # what the random relic itself does on pickup (Whetstone, a gold relic)
    if p is not None and p.buildable:
        apply(e, p)
        _settle_one(e, rng)


def _copies(e: Any, kind: str | None) -> list[tuple[int, int, int]]:
    """One (card id, level, enchantment) per deck card copy that can be upgraded (of that type)."""
    from . import concepts

    S = e.S
    K = S.CardCol
    c = e.tab(S.Table.CARDS)
    out = []
    for r in states.deck_rows(e):
        if not states.can_upgrade(e, r):
            continue
        key = (int(c[r, int(K.CARD_ID)]), int(c[r, int(K.UPGRADE_LEVEL)]), int(c[r, int(K.ENCHANT_ID)]))
        f = concepts.feat(e.link, key[0], key[1])
        if kind and (f is None or f.type != kind):
            continue
        out += [key] * max(1, int(c[r, int(K.COUNT)]))
    return out


def _upgrade(e: Any, keys: tuple) -> None:
    from . import concepts

    S = e.S
    K = S.CardCol

    def find(key: tuple) -> int | None:
        c = e.tab(S.Table.CARDS)
        return next((r for r in states.deck_rows(e) if (int(c[r, int(K.CARD_ID)]), int(c[r, int(K.UPGRADE_LEVEL)]),
                                                        int(c[r, int(K.ENCHANT_ID)])) == key), None)

    for key in keys:
        row = find(key)
        if row is None:  # a random relic picked up with it already upgraded this copy: another card of its type
            f = concepts.feat(e.link, key[0], key[1])
            left = _copies(e, f.type if f is not None else None) or _copies(e, None)
            row = find(left[0]) if left else None
        if row is not None:
            states.upgrade_card(e, row)


def _choices(e: Any, item: tuple, rng: random.Random) -> list[tuple[float, Any]]:
    """(chance, edit) for one random result of a pickup."""
    from . import concepts

    if item[0] == "relic":
        draws = _relic_draws(e)
        if not draws:
            raise Unbuildable("no relic left to draw")
        if item[1] == 1:
            return [(pw, lambda x, rid=rid: _give_relic(x, rid, rng)) for pw, rid in draws]
        out = []
        for _ in range(SAMPLE):  # several relics, none twice: a sample of them
            left, got = list(draws), []
            for _ in range(min(item[1], len(left))):
                pw, rid = rng.choices(left, weights=[d[0] for d in left])[0]
                got.append(rid)
                left = [d for d in left if d[1] != rid]
            out.append((1.0 / SAMPLE, lambda x, got=tuple(got): [_give_relic(x, rid, rng) for rid in got]))
        return out
    if item[0] == "upgrade":
        copies = _copies(e, item[2])
        n = min(item[1], len(copies))
        if n == 0:
            return [(1.0, lambda x: None)]
        combos: dict[tuple, int] = {}
        if math.comb(len(copies), n) <= MAX_OUTCOMES:
            for idx in itertools.combinations(range(len(copies)), n):
                key = tuple(sorted(copies[i] for i in idx))
                combos[key] = combos.get(key, 0) + 1
        else:
            for _ in range(SAMPLE):
                key = tuple(sorted(rng.sample(copies, n)))
                combos[key] = combos.get(key, 0) + 1
        tot = sum(combos.values())
        return [(k / tot, lambda x, keys=keys: _upgrade(x, keys)) for keys, k in combos.items()]
    if item[0] == "card":
        pool = [f for f in concepts._pool_cards(e.link, _char(e)) if f.rarity == item[2]]
        if not pool:
            raise Unbuildable("no card to draw")
        return [(1.0 / len(pool), lambda x, cid=f.card_id: concepts.add_new_card(x, cid)) for f in pool]
    if item[0] == "starter":
        basic = [f for f in concepts._all_features(str(e.link.vocab_dir / "catalog.json")).values()
                 if f.level == 0 and f.basic and f.character == _char(e)]
        if not basic:
            raise Unbuildable("no starter cards")
        return [(1.0, lambda x: [concepts.add_new_card(x, f.card_id) for f in basic])]
    raise Unbuildable(f"random result {item[0]}")


def _settle_one(e: Any, rng: random.Random) -> None:
    """Settle what's random by one draw (a random relic's own random pickup, inside an outcome)."""
    while getattr(e, "pending_random", None):
        item = e.pending_random.pop(0)
        ch = _choices(e, item, rng)
        ch[rng.choices(range(len(ch)), weights=[c[0] for c in ch])[0]][1](e)


def outcomes(e: Any, seed: int = 0, win: Any = None) -> list[tuple[float, Any]]:
    """Every result of what is random about ``e`` (or a fixed sample of them) with its chance; [(1.0, e)]
    when nothing is. Upgrades the player chooses are made first, with ``win`` (states -> the model's win
    chances) picking the cards; without it they can't be built."""
    n_up = getattr(e, "pending_upgrades", 0)
    if n_up:
        if win is None:
            raise Unbuildable("chosen upgrades need the model")
        e.pending_upgrades = 0
        _best_upgrades(e, n_up, win)
    pending = list(getattr(e, "pending_random", None) or [])
    if not pending:
        return [(1.0, e)]
    e.pending_random = []
    rng = random.Random(seed)
    parts = [_choices(e, item, rng) for item in pending]
    if math.prod(len(c) for c in parts) <= MAX_OUTCOMES:
        joint = [(math.prod(c[0] for c in combo), [c[1] for c in combo]) for combo in itertools.product(*parts)]
    else:
        joint = [(1.0 / SAMPLE, [c[rng.choices(range(len(c)), weights=[x[0] for x in c])[0]][1] for c in parts])
                 for _ in range(SAMPLE)]
    out = []
    for pw, edits in joint:
        x = e.copy()
        for fn in edits:
            fn(x)
        _settle_one(x, rng)
        out.append((pw, x))
    tot = sum(pw for pw, _ in out) or 1.0
    return [(pw / tot, x) for pw, x in out]
