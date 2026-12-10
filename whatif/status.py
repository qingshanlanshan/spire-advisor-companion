"""The run's strengths and weaknesses, and whether the deck is ready for the elites ahead, in win-chance points.

Each is one change to the real screen, scored by the model (no fights are simulated):

  * a card group, relic, potion of yours, or your gold, taken away: what it is worth to you (a strength when
    losing it costs points, a weakness when the run would be better without it);
  * your HP set to full: what the missing HP costs;
  * two more cards of one kind: what the deck lacks;
  * the act's boss swapped for each of its other bosses: whether this boss suits the deck;
  * the elites ahead made normal fights: if that lowers the win chance, the deck is ready for them and wants
    their relics; if it raises it, it isn't ready.

The character's starting cards and relics are left alone (``factors.starters``). Points don't add up (each is
measured alone), and anything under ``MIN`` points is left out as noise.
"""
from __future__ import annotations

from statistics import mean
from typing import Any

from . import concepts, factors, probes
from .factors import Ablation
from .i18n import w
from .reasons import why

MIN = 1.0  # points of win chance: smaller changes are noise
TOP = 3


def probes_for(e: Any, lang: str) -> list[Ablation]:
    out = factors.shared_ablations([e], lang)
    for t in concepts.tests_for(e):
        if t.kind == "add":
            out.append(Ablation(t.concept, t.concept, "concept", t.edit, key=t.concept))
    try:
        cur, others = probes._bosses(e)
        for b in others:
            out.append(Ablation(probes.boss_name(e.link, cur, lang), probes.boss_name(e.link, b, lang), "boss",
                                probes._set_boss(b), key=b))
    except Exception:  # noqa: BLE001 - no boss to swap on this screen
        pass
    n = int(probes.elites_ahead(e).sum())
    if n:
        out.append(Ablation("elites", "elites", "elites", probes._no_elites, n=n))
    return out


def summarise(lang: str, now: float, done: list[tuple[Ablation, float]], facts: dict[str, Any]) -> dict:
    """{"strengths": [{"text", "points"}], "weaknesses": [...], "ready": {"text", "ok"} | None}; points are
    positive for strengths, negative for weaknesses (what they cost you)."""
    good: list[tuple[float, str]] = []
    bad: list[tuple[float, str]] = []
    boss: list[float] = []
    boss_name = ""
    ready = None
    for ab, p in done:
        d = 100 * (p - now)  # the change's effect on the win chance
        if ab.kind in ("card", "relic", "potion", "gold"):
            worth = -d  # taking it away costs this much
            name = (w(lang, "st_gold", facts.get("gold")) if ab.kind == "gold"
                    else why._item(ab.label, "card" if ab.kind == "card" else ab.kind, lang))
            if worth >= MIN:
                good.append((worth, name))
            elif worth <= -MIN:
                bad.append((worth, w(lang, "st_holds_back", name)))
        elif ab.kind == "hp":
            if facts.get("hp") is not None and facts.get("max_hp") and facts["hp"] < facts["max_hp"] and d >= MIN:
                bad.append((-d, w(lang, "st_hp", facts["hp"], facts["max_hp"])))
        elif ab.kind == "concept":
            if d >= MIN:
                bad.append((-d, w(lang, "st_short", why._cname(ab.key, lang))))
        elif ab.kind == "boss":
            boss.append(d)
            boss_name = ab.label
        elif ab.kind == "elites":
            n = ab.n
            if d <= -MIN:
                ready = {"text": w(lang, "st_ready", n, -d), "ok": True}
            elif d >= MIN:
                ready = {"text": w(lang, "st_not_ready", n, d), "ok": False}
            else:
                ready = {"text": w(lang, "st_even", n), "ok": None}
    if boss:
        b = mean(boss)  # positive: the act's other bosses would suit the deck better
        if b >= MIN:
            bad.append((-b, w(lang, "st_boss_bad", boss_name)))
        elif b <= -MIN:
            good.append((-b, w(lang, "st_boss_good", boss_name)))
    good.sort(key=lambda x: -x[0])
    bad.sort(key=lambda x: x[0])
    return {"strengths": [{"text": t, "points": v} for v, t in good[:TOP]],
            "weaknesses": [{"text": t, "points": v} for v, t in bad[:TOP]], "ready": ready}
