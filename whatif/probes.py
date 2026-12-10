"""The made-up changes behind the reasons on a choice screen (card reward, card choice, event, map).

Each probe changes one thing in a copy of the real screen; the model is asked again, and the options' scores
before and after say what the pick depends on (``whatif.reasons.why`` turns that into sentences):

  * your cards (one group at a time), relics, potions, HP and gold. Never the character's starting cards and
    relics (or the Ascension curse): every run has them, so they explain nothing;
  * what the deck lacks: two more cards of one kind (``concepts``: block, draw, energy, ...), on screens that
    add a card to the deck;
  * the act's boss: each other boss of this act in its place (the game shows the boss from the start);
  * the elites left on the map, turned into normal fights (not on the map screen, where the path is the choice).
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import numpy as np

from . import concepts, factors, maproute, names, states
from .factors import Ablation, starters  # noqa: F401 - starters: here for callers
from .frame_edit import EditableFrame

log = logging.getLogger("whatif.probes")


def _cat(link: Any) -> dict:
    return states._catalog(str(Path(link.vocab_dir) / "catalog.json"))


def _vid(link: Any, cat: str, name: str) -> int | None:
    try:
        return int(link.vocab.id(cat, name))
    except Exception:  # noqa: BLE001
        return None


def boss_name(link: Any, enc: int, lang: str) -> str:
    return names.title(link, "encounter", enc, lang)


def _bosses(e: EditableFrame) -> tuple[int, list[int]]:
    """(this act's boss, the act's other bosses)."""
    S, link = e.S, e.link
    cur = int(e.gget(S.G.BOSS_ENCOUNTER))
    act = _cat(link).get("act", {}).get(str(int(e.gget(S.G.ACT_ID)))) or {}
    ids = [i for i in (_vid(link, "encounter", n) for n in act.get("boss_encounters", [])) if i]
    if cur not in ids:
        return cur, []
    return cur, [b for b in ids if b != cur]


def _set_boss(enc: int) -> factors.Edit:
    def f(e: EditableFrame) -> None:
        e.gset(e.S.G.BOSS_ENCOUNTER, enc)

    return f


def elites_ahead(e: EditableFrame) -> np.ndarray:
    S = e.S
    nodes = e.tab(S.Table.MAP_NODES)
    if not nodes.shape[0]:
        return np.zeros(0, dtype=bool)
    C = S.MapNodeCol
    elite = maproute.point_type_ids(e.link)["Elite"]
    return (nodes[:, int(C.POINT_TYPE)] == elite) & (nodes[:, int(C.ROW)] > int(e.gget(S.G.CUR_ROW)))


def _no_elites(e: EditableFrame) -> None:
    """The elites left on the map become normal fights; the route summary the model reads follows."""
    S = e.S
    m = elites_ahead(e)
    if not m.any():
        return
    nodes = e.tab(S.Table.MAP_NODES)
    nodes[m, int(S.MapNodeCol.POINT_TYPE)] = maproute.point_type_ids(e.link)["Monster"]
    rt = e.trailer(S.CALC_TABLES[2], S.CALC_N_COLS[2]) if hasattr(S, "CALC_TABLES") else None
    if rt is not None and rt.rows.shape[0]:
        rt.rows = maproute.route_rows(e.link, nodes, e.tab(S.Table.MAP_EDGES))


def offered_cards(e: EditableFrame, rows: list[int]) -> dict[int, tuple[int, int]]:
    """Action row -> (card id, upgrade) for the options that put an offered card into the deck."""
    S = e.S
    A, AC = S.Table.ACTIONS, S.ActionCol
    acts, cards = e.tab(A), e.tab(S.Table.CARDS)
    out = {}
    for r in rows:
        if 0 <= r < acts.shape[0] and int(acts[r, int(AC.VERB)]) == int(S.Verb.PICK_OFFER_CARD) \
                and int(acts[r, int(AC.SRC_TABLE)]) == int(S.Table.CARDS):
            cr = int(acts[r, int(AC.SRC_ROW)])
            out[r] = (int(cards[cr, int(S.CardCol.CARD_ID)]), int(cards[cr, int(S.CardCol.UPGRADE_LEVEL)]))
    return out


def for_screen(e: EditableFrame, lang: str, *, adds_cards: bool = False, on_map: bool = False) -> list[Ablation]:
    """The probes for one screen (``adds_cards``: the options put a card into the deck)."""
    out = factors.shared_ablations([e], lang, gold=not adds_cards)  # never the starting cards and relics
    if adds_cards:
        for t in concepts.tests_for(e):
            if t.kind == "add":
                out.append(Ablation(t.concept, t.concept, "concept", t.edit, key=t.concept))
    try:
        cur, others = _bosses(e)
        for b in others:
            out.append(Ablation(boss_name(e.link, cur, lang), boss_name(e.link, b, lang), "boss", _set_boss(b), key=b))
    except Exception:  # noqa: BLE001 - no boss to swap on this screen
        log.debug("no boss probes", exc_info=True)
    if not on_map:
        n = int(elites_ahead(e).sum())
        if n:
            out.append(Ablation("elites", "elites", "elites", _no_elites, n=n))
    return out
