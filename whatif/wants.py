"""What the deck wants: every card a card reward can offer this character, scored by the model on this screen.

Each card of the character's pool (Common, Uncommon, Rare) is put into one offer slot of the real card reward,
in place of the card there; the other offers stay as they are. Its score is the model's own score for picking
that slot minus its score for Skip, the same head that makes the mod's advice. Above 0, the model would rather
take the card than skip it. Rebuilding an offered card into the slot this way scores within about 0.1 of the
real offer (tests/test_wants.py).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

from . import concepts
from .frame_edit import EditableFrame

REWARD_RARITIES = ("Common", "Uncommon", "Rare")
MIN_GROUP = 4  # pool cards a concept needs before it gets a "wanted / not wanted" line
GROUP_GAP = 0.25  # how far (score points) a concept's average must sit from the pool's average to be named
_COPY = ("CARD_ID", "UPGRADE_LEVEL", "ENERGY_COST", "COST_FLAGS", "STAR_COST", "KEYWORD_BITS", "ENCHANT_ID",
         "ENCHANT_AMOUNT", "ENCHANT_STATUS", "AFFLICTION_ID", "AFFLICTION_AMOUNT", "REPLAY_COUNT")


@dataclass
class Plan:
    slot: int  # action row the pool cards go into
    ref: int  # action row they are scored against (Skip, or another offer when there is no Skip)
    ref_skip: bool
    offered: dict[int, tuple[int, int]]  # action row -> (card id, upgrade level) on the real screen
    frames: list[EditableFrame] = field(default_factory=list)
    keys: list[tuple[int, int, int]] = field(default_factory=list)  # (card id, slot row, ref row) per frame


@dataclass
class Wants:
    ref_skip: bool
    pool: list[tuple[int, float]]  # (card id, score against the reference), best first
    offered: dict[int, float]  # action row -> its own score against the reference on the real screen
    offered_ids: dict[int, tuple[int, int]]
    rarity: dict[int, str]

    @property
    def n(self) -> int:
        return len(self.pool)

    @property
    def n_beat(self) -> int:
        """Pool cards the model would rather take than skip."""
        return sum(1 for _, s in self.pool if s > 0)

    def rank(self, score: float) -> int:
        """1 = better than every pool card."""
        return 1 + sum(1 for _, s in self.pool if s > score)


def swap_offer(e: EditableFrame, card_row: int, cid: int, level: int = 0) -> None:
    """Make the offered card at ``card_row`` another card (catalog stats), keeping its place in the offer."""
    S = e.S
    K, V = S.CardCol, S.VarCol
    new, vars_ = concepts.make_card(e, cid, level)
    VT = S.Table.VARS
    vt = e.tab(VT)
    mine = [j for j in range(vt.shape[0]) if int(vt[j, int(V.OWNER_TABLE)]) == int(S.Table.CARDS)
            and int(vt[j, int(V.OWNER_ROW)]) == card_row]
    if mine:
        e.delete_rows(VT, mine)
    c = e.tab(S.Table.CARDS)
    for col in _COPY:
        c[card_row, int(getattr(K, col))] = new[int(getattr(K, col))]
    c[card_row, int(K.VAR_OFF)] = -1
    c[card_row, int(K.VAR_CNT)] = 0
    if len(vars_):
        v = np.array(vars_, dtype=np.int32).copy()
        v[:, int(V.OWNER_ROW)] = card_row
        vi = int(VT)
        e.t[vi] = np.concatenate([e.t[vi], v], axis=0)
        e.row_ids[vi] = np.concatenate([e.row_ids[vi], np.full(v.shape[0], -1, dtype=np.int64)])
    e.sort_canonical()


def pool(link: Any, char: str) -> list[concepts.CardFeat]:
    return [c for c in concepts._pool_cards(link, char) if c.rarity in REWARD_RARITIES]


def prepare(link: Any, src: EditableFrame, skip_rows: list[int]) -> Plan | None:
    """The made-up offers to score, or None when this screen has no card offer to reuse.

    ``skip_rows``: the action rows that take nothing (the game's Skip is an option row on card rewards).
    """
    S = link.S
    A, AC = S.Table.ACTIONS, S.ActionCol
    acts = src.tab(A)
    cards = src.tab(S.Table.CARDS)
    skip = [r for r in skip_rows if 0 <= r < acts.shape[0]]
    pick = [r for r in range(acts.shape[0]) if int(acts[r, int(AC.VERB)]) == int(S.Verb.PICK_OFFER_CARD)
            and int(acts[r, int(AC.SRC_TABLE)]) == int(S.Table.CARDS)]
    if not pick or (not skip and len(pick) < 2):
        return None
    slot = pick[0]
    ref = skip[0] if skip else pick[1]
    offered = {}
    for r in pick:
        cr = int(acts[r, int(AC.SRC_ROW)])
        offered[r] = (int(cards[cr, int(S.CardCol.CARD_ID)]), int(cards[cr, int(S.CardCol.UPGRADE_LEVEL)]))
    plan = Plan(slot, ref, bool(skip), offered)
    crow = int(acts[slot, int(AC.SRC_ROW)])
    Ai = int(A)
    for c in pool(link, concepts.character(src)):
        x = src.copy()
        try:
            swap_offer(x, crow, c.card_id, 0)
        except Exception:  # noqa: BLE001 - a card the catalog can't build is left out
            continue
        rs, rk = x.current_row(Ai, slot), x.current_row(Ai, ref)
        if rs < 0 or rk < 0:
            continue
        plan.frames.append(x)
        plan.keys.append((c.card_id, rs, rk))
    return plan if plan.frames else None


def finish(link: Any, src: EditableFrame, plan: Plan, real_logits: Any, evs: list[Any]) -> Wants:
    scores: dict[int, float] = {}
    for (cid, rs, rk), ev in zip(plan.keys, evs):
        scores.setdefault(cid, float(ev.logits[rs] - ev.logits[rk]))
    rar = {c.card_id: c.rarity for c in pool(link, concepts.character(src))}
    offered = {r: float(real_logits[r] - real_logits[plan.ref]) for r in plan.offered}
    return Wants(plan.ref_skip, sorted(scores.items(), key=lambda kv: -kv[1]), offered, dict(plan.offered), rar)


def groups(link: Any, w: Wants) -> tuple[list[dict], list[dict]]:
    """Concepts whose cards the model wants clearly more (or less) than the average pool card right now."""
    if w.n < 2 * MIN_GROUP:
        return [], []
    mean = sum(s for _, s in w.pool) / w.n
    by: dict[str, list[tuple[int, float]]] = {}
    for cid, s in w.pool:
        ft = concepts.feat(link, cid, 0)
        for key in (ft.amounts if ft else {}):
            by.setdefault(key, []).append((cid, s))
    rows = []
    for key, xs in by.items():
        if len(xs) < MIN_GROUP:
            continue
        m = sum(s for _, s in xs) / len(xs)
        rows.append({"concept": key, "mean": m - mean, "n": len(xs),
                     "best": [cid for cid, _ in sorted(xs, key=lambda kv: -kv[1])[:3]],
                     "worst": [cid for cid, _ in sorted(xs, key=lambda kv: kv[1])[:3]]})
    wanted = sorted([r for r in rows if r["mean"] >= GROUP_GAP], key=lambda r: -r["mean"])[:2]
    unwanted = sorted([r for r in rows if r["mean"] <= -GROUP_GAP], key=lambda r: r["mean"])[:2]
    return wanted, unwanted
