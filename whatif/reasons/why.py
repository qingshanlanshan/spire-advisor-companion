"""Reasons for a choice, in words and without numbers, from the probes of ``whatif.probes``.

The model scores every option on the real screen and on each made-up change. What an option *depends on* is
read off its log-odds against the other options (its score minus the log-sum-exp of theirs):

  * the pick: the changes that lower it most are why it is picked ("works with your Trash to Treasure",
    "your deck is short on energy cards, and this adds it", "good against this act's boss");
  * on a card reward, a reason must also move the pick itself (against Skip: a change that only makes another
    card better is no reason to take this one) and favour it over the *other offered cards* (a change that makes
    every card better than skipping says nothing about this card);
  * two more cards of a kind that would make the pick clearly better say what to build towards;
  * what the deck wants most / least right now (every card the reward could offer, scored by the model:
    ``whatif.wants``) names what an offered card brings or lacks;
  * any other option: the one change that would raise it most, if that makes it a real contender;
  * an upgrade screen: each of the top few cards gets its own reasons, as if it were the pick.

A change that takes options off the screen (your Holograms, on a screen that offers to upgrade one) is read on
the options both screens have, so losing a competitor doesn't count as support.

Only changes of at least ``MIN`` (log-odds) are named, and only those within ``REL`` of the strongest one.
"""
from __future__ import annotations

import math
import re
from statistics import mean
from typing import Any

from ..i18n import w
from . import concept_text

MIN = 0.75  # a change must move the option's log-odds this much to be named (about 2x the odds)
MIN_HP = 0.5  # HP is a plain fact of the run: a smaller effect is enough
GROW = 1.0  # "gets better with more X": the pick must gain this much, against everything and against the other cards
REL = 0.35  # ... and be at least this share of the strongest change named for it
MAX_REASONS = 3
CONTENDER = -2.0  # another option's log-odds after the change must reach this (about 12%) to be named


def log_odds(lg: dict[int, float], row: int) -> float:
    others = [v for r, v in lg.items() if r != row]
    if not others:
        return 0.0
    m = max(others)
    return lg[row] - (m + math.log(sum(math.exp(v - m) for v in others)))


def _group(label: str) -> tuple[str, int]:
    m = re.match(r"^(.*) ×(\d+)$", label)
    return (m.group(1), int(m.group(2))) if m else (label, 1)


def _item(label: str, kind: str, lang: str) -> str:
    name, n = _group(label)
    if kind == "card" and n > 1:
        return f"{n}张{name}" if lang == "zh" else f"{n} {name}{'' if name.endswith('s') else 's'}"
    return name


def _cname(key: str, lang: str) -> str:
    """A concept's name in a sentence ("AoE cards", without the explanation in brackets)."""
    return re.sub(r"\s*[（(][^)）]*[)）]", "", concept_text.name(key, lang))


def _join(items: list[str], lang: str) -> str:
    if lang == "zh":
        return "和".join(items) if len(items) <= 2 else "、".join(items[:-1]) + "和" + items[-1]
    return " and ".join(items) if len(items) <= 2 else ", ".join(items[:-1]) + " and " + items[-1]


class _Move:
    """One probe's effect on one option: ``d`` its log-odds change, ``vs`` its change against the other offered
    cards, ``own`` against the options that take nothing (Skip) (None when there are none), ``after`` its
    log-odds after the change."""

    def __init__(self, ab: Any, d: float, vs: float | None, own: float | None, after: float) -> None:
        self.ab, self.d, self.vs, self.own, self.after = ab, d, vs, own, after

    @property
    def key(self) -> tuple[str, Any]:
        return (self.ab.kind, self.ab.key if self.ab.kind in ("concept", "boss") else self.ab.label)


def _moves(row: int, base: dict[int, float], alt: list[tuple[Any, dict[int, float]]],
           cards: list[int] = (), refs: list[int] = ()) -> list[_Move]:
    """Every probe's effect on ``row``, on the options both screens have; the boss probes become one (their
    average)."""

    def against(lg: dict[int, float], rows: list[int]) -> float | None:
        rows = [r for r in rows if r in lg]
        if not rows:
            return None
        return (lg[row] - base[row]) - mean(lg[r] - base[r] for r in rows)

    out, boss = [], []
    for ab, lg in alt:
        if row not in lg:
            continue
        lg = {r: v for r, v in lg.items() if r in base}
        lo0 = log_odds({r: base[r] for r in lg}, row)
        m = _Move(ab, log_odds(lg, row) - lo0, against(lg, list(cards)), against(lg, list(refs)), log_odds(lg, row))
        (boss if ab.kind == "boss" else out).append(m)
    if boss:
        def avg(xs: list[float | None]) -> float | None:
            xs = [x for x in xs if x is not None]
            return mean(xs) if xs else None

        out.append(_Move(boss[0].ab, mean(m.d for m in boss), avg([m.vs for m in boss]), avg([m.own for m in boss]),
                         mean(m.after for m in boss)))
    return out


def screen_reasons(lang: str, base: dict[int, float], alt: list[tuple[Any, dict[int, float]]],
                   facts: dict[str, Any], screen: str, *, offered: dict[int, set[str]] | None = None,
                   wanted: set[str] | frozenset = frozenset(), unwanted: set[str] | frozenset = frozenset()
                   ) -> dict[int, list[str]]:
    """Lines for every option of a screen (the model's pick is the best-scored one).

    ``offered``: on screens that add a card, option row -> the concepts its card brings (catalog facts); the
    other rows (Skip) get no lines. ``wanted`` / ``unwanted``: the deck's most / least wanted concepts.
    """
    if len(base) < 2:
        return {r: [] for r in base}
    best = max(base, key=lambda r: base[r])
    adds = offered is not None and best in offered
    cards = [r for r in (offered or {}) if r != best] if adds else []
    refs = [r for r in base if r not in (offered or {})] if adds else []
    out: dict[int, list[str]] = {}
    pick_moves = _moves(best, base, alt, cards, refs)
    lines, used = _for_pick(lang, pick_moves, facts, screen, (offered or {}).get(best, set()),
                            "add" if adds else None, wanted)
    out[best] = lines
    for r in base:
        if r == best:
            continue
        if offered is not None and r not in offered:
            out[r] = []
            continue
        out[r] = _against(lang, _moves(r, base, alt, []), facts, used, (offered or {}).get(r, set()), unwanted)
    return out


def upgrade_reasons(lang: str, base: dict[int, float], alt: list[tuple[Any, dict[int, float]]],
                    facts: dict[str, Any], rows: list[int], supplies: dict[int, set[str]]) -> dict[int, list[str]]:
    """An upgrade screen: each of ``rows`` (the top few cards) explained as if it were the pick, against every
    other card on the screen. ``supplies``: row -> the concepts that card brings. No stock line: the caller says
    what the upgrade changes."""
    out = {}
    for row in rows:
        moves = _moves(row, base, alt, [r for r in base if r != row])
        out[row], _ = _for_pick(lang, moves, facts, "upgrade", supplies.get(row, set()), "upgrade", frozenset())
    return out


def _for_pick(lang: str, moves: list[_Move], facts: dict[str, Any], screen: str, supplies: set[str],
              kind: str | None, wanted: set[str] | frozenset) -> tuple[list[str], set]:
    """``kind``: "add" (the pick adds a card: card rewards), "upgrade" (it upgrades one), None (anything else)."""
    adds_card = kind == "add"

    def counts(m: _Move) -> bool:
        need = MIN_HP if m.ab.kind == "hp" else MIN
        if m.d > -need or any(x is not None and x > -need / 2 for x in (m.vs, m.own)):
            return False
        return m.ab.kind != "concept" or m.ab.key in supplies

    support = sorted((m for m in moves if counts(m)), key=lambda m: m.d)
    if support:
        top = -support[0].d
        support = [m for m in support if -m.d >= REL * top]
    out: list[tuple[float, str]] = []
    items = [m for m in support if m.ab.kind in ("card", "relic", "potion")]
    if items:
        names = _join([_item(m.ab.label, m.ab.kind, lang) for m in items[:2]], lang)
        out.append((items[0].d, w(lang, "rs_because" if kind is None else "rs_works_with", names)))
    named = set()
    for m in support:
        ab = m.ab
        if ab.kind == "concept":
            named.add(ab.key)
            out.append((m.d, w(lang, "rs_short_upg" if kind == "upgrade" else "rs_short", _cname(ab.key, lang))))
        elif ab.kind == "hp":
            low = facts.get("hp") is not None and facts.get("max_hp") is not None and facts["hp"] < facts["max_hp"]
            out.append((m.d, w(lang, "rs_hp_low" if low else "rs_hp_full", facts.get("hp"), facts.get("max_hp"))))
        elif ab.kind == "gold":
            out.append((m.d, w(lang, "rs_gold", facts.get("gold"))))
        elif ab.kind == "boss":
            out.append((m.d, w(lang, "rs_boss", ab.label)))
        elif ab.kind == "elites":
            out.append((m.d, w(lang, "rs_elites")))
    out.sort(key=lambda x: x[0])
    lines = [s for _, s in out[:MAX_REASONS]]
    if adds_card:
        brings = [k for k in sorted(supplies & set(wanted)) if k not in named]
        if brings and len(lines) < MAX_REASONS:
            lines.append(w(lang, "rs_wanted", _join([_cname(k, lang) for k in brings[:2]], lang)))
    if kind is not None:
        grow = max((m for m in moves if m.ab.kind == "concept" and m.d >= GROW
                    and all(x is None or x >= GROW for x in (m.vs, m.own))), key=lambda m: m.d, default=None)
        if grow is not None:
            lines.append(w(lang, "rs_grows", _cname(grow.ab.key, lang)))
    if not lines and kind != "upgrade":
        lines = [w(lang, f"{screen}_nothing")]
    return lines, {m.key for m in support}


def _against(lang: str, moves: list[_Move], facts: dict[str, Any], used: set, supplies: set[str],
             unwanted: set[str] | frozenset) -> list[str]:
    out = []
    lacks = sorted(supplies & set(unwanted))
    if lacks:
        out.append(w(lang, "rs_unwanted", _join([_cname(k, lang) for k in lacks[:2]], lang)))
    ok = [m for m in moves if m.d >= MIN and m.after >= CONTENDER and m.ab.kind not in ("gold", "concept")
          and m.key not in used]
    if not ok:
        return out
    ab = max(ok, key=lambda m: m.d).ab
    if ab.kind in ("card", "relic", "potion"):
        out.append(w(lang, "rs_held_back", _item(ab.label, ab.kind, lang)))
    elif ab.kind == "hp":
        low = facts.get("hp") is not None and facts.get("max_hp") is not None and facts["hp"] < facts["max_hp"]
        out.append(w(lang, "rs_better_full_hp" if low else "rs_better_low_hp"))
    elif ab.kind == "boss":
        out.append(w(lang, "rs_other_boss", ab.label))
    elif ab.kind == "elites":
        out.append(w(lang, "rs_fewer_elites"))
    return out
