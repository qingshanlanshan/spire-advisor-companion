"""General lessons from the model ("teacher"), measured on real game states from your logged runs.

The public SpireNet game host can't feed the mod's current models (they need inputs only the mod
produces), so instead of new games the teacher is asked about made-up variants of states you actually
reached. Nothing in the mod or its models is changed or copied.

For every out-of-combat screen in the run logs (one per floor) the state on the map after that room is
taken, plus a few variants with random cards of your character added (bigger, different decks). On each
state the model scores adding every card of the character's pool: the gain in win chance over the state
without it. From those numbers:

  * a card table per act (average gain, how often the card is the best of a random three-card offer);
  * concept rules: how much a card that gives AoE, block, draw, ... is worth depending on how many such
    cards the deck already has (a small ridge regression on catalog facts only);
  * how well each simple model agrees with the teacher on random three-card offers in states it didn't
    see (the "coverage": how much of the teacher's card choice the rules explain).

Runs on the GPU only when the page's "Build lessons" button is pressed; results are saved as JSON.
"""
from __future__ import annotations

import json
import logging
import random
import time
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

import numpy as np

from . import concepts, names, states
from .frame_edit import EditableFrame

log = logging.getLogger("whatif.lessons")
RULE_CONCEPTS = ("damage", "aoe", "block", "draw", "energy", "powers", "debuff", "poison", "shivs", "orbs", "strength",
                 "summon", "stars")
BUCKETS = ("0", "1", "2", "3+")
N_VARIANTS = 4  # random-deck variants per real state
MAX_STATES = 120  # real screens per build (a random sample beyond this): about 5 minutes on a laptop GPU
OFFERS_PER_STATE = 300
RIDGE = 3.0


@dataclass
class Base:
    state: EditableFrame
    act: int
    floor: int
    source: str  # run file
    synthetic: bool = False


# ---------------------------------------------------------------------- states from the run logs
def collect_states(link: Any, files: list[Path], character: str | None = None) -> tuple[dict[str, list[Base]], dict[str, Counter]]:
    """One map-after-room state per (run, floor) for every out-of-combat screen; also the models the mod used."""
    from collections import Counter

    from companion.recorder import read_recording

    S = link.S
    by_char: dict[str, list[Base]] = defaultdict(list)
    models: dict[str, Counter] = defaultdict(Counter)
    for p in files:
        seen: set[int] = set()
        try:
            exs = list(read_recording(p))
        except Exception as e:  # noqa: BLE001
            log.info("skipped %s: %s", p.name, e)
            continue
        for ex in exs:
            if ex.op != "infer" or not ex.frame or not (ex.reply or {}).get("ok"):
                continue
            try:
                f = link.parse(ex.frame)
            except Exception:  # noqa: BLE001
                continue
            g = f.gvals
            if bool(g[int(S.G.IN_COMBAT)]):
                continue
            floor = int(g[int(S.G.TOTAL_FLOOR)])
            src = EditableFrame.from_frame(link, f)
            ch = concepts.character(src)
            mf = (ex.reply or {}).get("model_file") or ""
            if mf.upper().startswith(ch.upper()):
                models[ch][mf] += 1
            if floor in seen or (character and ch != character):
                continue
            try:
                base = states.after_room_map(src)
            except Exception:  # noqa: BLE001
                continue
            seen.add(floor)
            by_char[ch].append(Base(base, int(g[int(S.G.ACT_INDEX)]) + 1, floor, p.name))
    return by_char, models


def model_for_character(models_dir: Path, used: dict[str, int], character: str) -> str | None:
    if used:
        return max(used, key=lambda k: used[k])
    files = sorted(Path(models_dir).glob(f"{character}-*.pt"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not files:
        files = sorted(Path(models_dir).rglob(f"{character}-*.pt"), key=lambda p: p.stat().st_mtime, reverse=True)
    return files[0].name if files else None


def pool(link: Any, character: str) -> list[concepts.CardFeat]:
    return sorted([f for f in concepts._pool_cards(link, character)
                   if f.rarity in ("Common", "Uncommon", "Rare") and f.type in ("Attack", "Skill", "Power")],
                  key=lambda f: f.card_id)


def variants(bases: list[Base], cards: list[concepts.CardFeat], rng: random.Random) -> list[Base]:
    out = []
    for b in bases:
        for _ in range(N_VARIANTS):
            e = b.state.copy()
            k = rng.choice((2, 4, 6, 8))
            try:
                for f in rng.sample(cards, min(k, len(cards))):
                    concepts.add_new_card(e, f.card_id, 0, 1)
            except Exception as err:  # noqa: BLE001
                log.info("variant skipped: %s", err)
                continue
            out.append(Base(e, b.act, b.floor, b.source, synthetic=True))
    return out


# ---------------------------------------------------------------------- the teacher's numbers
def card_gains(runner: Any, bases: list[Base], cards: list[concepts.CardFeat],
               progress: Callable[[int, int], None] | None = None) -> np.ndarray:
    """gains[i, j] = win chance of state i with card j added, minus state i's (NaN where it can't be built)."""
    gains = np.full((len(bases), len(cards)), np.nan)
    frames: list[Any] = []
    slots: list[tuple[int, int]] = []  # (state, card) per frame; card -1 = the state itself

    def flush() -> None:
        if not frames:
            return
        evs = runner.evaluate(frames)
        base_v = {i: ev.pwin for (i, j), ev in zip(slots, evs) if j < 0}
        for (i, j), ev in zip(slots, evs):
            if j >= 0:
                gains[i, j] = ev.pwin - base_v[i]
        frames.clear()
        slots.clear()

    for i, b in enumerate(bases):
        if progress is not None:
            progress(i, len(bases))
        frames.append(b.state.frame())
        slots.append((i, -1))
        for j, f in enumerate(cards):
            try:
                e = b.state.copy()
                concepts.add_new_card(e, f.card_id, 0, 1)
                frames.append(e.frame())
                slots.append((i, j))
            except Exception as err:  # noqa: BLE001
                log.info("card %s skipped: %s", f.card_id, err)
        if len(frames) >= 2 * len(cards) + 2 or len(frames) >= 240:  # a state never spans two batches
            flush()
    flush()
    return gains


# ---------------------------------------------------------------------- simple models of the teacher
def _bucket(n: int) -> int:
    return min(n, 3)


def deck_concept_counts(link: Any, e: EditableFrame) -> dict[str, int]:
    counts = concepts.deck_counts(e)
    return {c: sum(concepts.members(link, counts, c).values()) for c in RULE_CONCEPTS}


def features(card: concepts.CardFeat, deck: dict[str, int], act: int, active: list[str]) -> np.ndarray:
    x = []
    for c in active:
        has = 1.0 if c in card.amounts else 0.0
        b = _bucket(deck.get(c, 0))
        x += [has * (1.0 if b == k else 0.0) for k in range(4)]
        x += [has * (1.0 if act == a else 0.0) for a in (1, 2, 3)]
    x += [1.0 if card.type == t else 0.0 for t in ("Attack", "Skill", "Power")]
    x += [1.0 if min(max(card.cost, 0), 3) == k else 0.0 for k in range(4)]
    return np.array(x, dtype=np.float64)


def _ridge(X: np.ndarray, y: np.ndarray, lam: float = RIDGE) -> np.ndarray:
    A = X.T @ X + lam * np.eye(X.shape[1])
    return np.linalg.solve(A, X.T @ y)


def _offers(n_cards: int, rng: random.Random, n: int) -> list[tuple[int, int, int]]:
    return [tuple(rng.sample(range(n_cards), 3)) for _ in range(n)] if n_cards >= 3 else []


def agreement(gains: np.ndarray, pred: np.ndarray, rows: list[int], rng: random.Random) -> float | None:
    """How often the best of a random three-card offer by ``pred`` is the teacher's best too."""
    hit = tot = 0
    for i in rows:
        ok = np.where(np.isfinite(gains[i]))[0]
        if len(ok) < 3:
            continue
        for a, b, c in _offers(len(ok), rng, OFFERS_PER_STATE):
            js = [int(ok[a]), int(ok[b]), int(ok[c])]
            t = max(js, key=lambda j: gains[i, j])
            p = max(js, key=lambda j: pred[i, j])
            hit += int(t == p)
            tot += 1
    return (hit / tot) if tot else None


# ---------------------------------------------------------------------- build
def build(engine: Any, files: list[Path], character: str | None, lang: str = "en",
          progress: Callable[[str, int, int], None] | None = None, seed: int = 7) -> dict[str, Any]:
    from companion import paths

    t0 = time.perf_counter()
    link = engine.link
    rng = random.Random(seed)
    by_char, models = collect_states(link, files, character)
    if not by_char:
        raise RuntimeError("no out-of-combat screens in the run logs yet")
    if character is None:
        character = max(by_char, key=lambda c: len(by_char[c]))
    bases = by_char.get(character) or []
    if not bases:
        raise RuntimeError(f"no logged screens for {character}")
    n_all = len(bases)
    if n_all > MAX_STATES:
        bases = sorted(rng.sample(bases, MAX_STATES), key=lambda b: (b.source, b.floor))
    mf = model_for_character(paths.models_dir(engine_inst(engine)), dict(models.get(character, {})), character)
    if mf is None:
        raise RuntimeError(f"no model for {character} in the mod's models folder")
    engine.runner.model_for(mf)
    cards = pool(link, character)
    allb = bases + variants(bases, cards, rng)
    gains = card_gains(engine.runner, allb, cards, (lambda i, n: progress("gains", i, n)) if progress else None)
    active = [c for c in RULE_CONCEPTS if c in concepts._active_concepts(link, character)]
    # groups: a real state and its variants
    group_of = {}
    for i, b in enumerate(allb):
        group_of[i] = next(k for k, x in enumerate(bases) if x.source == b.source and x.floor == b.floor)
    decks = [deck_concept_counts(link, b.state) for b in allb]
    feats = {(i, j): features(cards[j], decks[i], allb[i].act, active) for i in range(len(allb)) for j in range(len(cards))}
    n_groups = len(bases)
    folds = [list(range(n_groups))[k::min(5, n_groups)] for k in range(min(5, n_groups))] if n_groups >= 2 else []
    pred_tier = np.full_like(gains, np.nan)
    pred_rule = np.full_like(gains, np.nan)
    pred_both = np.full_like(gains, np.nan)
    for test_groups in folds:
        test = [i for i in range(len(allb)) if group_of[i] in test_groups]
        train = [i for i in range(len(allb)) if group_of[i] not in test_groups]
        _fit_predict(gains, feats, train, test, pred_tier, pred_rule, pred_both)
    test_rows = [i for i in range(len(allb)) if np.isfinite(pred_rule[i]).any()]
    agree = {
        "tier": agreement(gains, pred_tier, test_rows, random.Random(seed)) if folds else None,
        "rules": agreement(gains, pred_rule, test_rows, random.Random(seed)) if folds else None,
        "both": agreement(gains, pred_both, test_rows, random.Random(seed)) if folds else None,
        "chance": 1 / 3,
    }
    # final models on everything
    all_rows = list(range(len(allb)))
    w_rule = _fit_rules(gains, feats, all_rows)
    out = {
        "character": character, "character_label": names.title(link, "character", _char_id(link, character), lang),
        "model": mf, "mod_version": getattr(link, "mod_version", "?"), "built": time.strftime("%Y-%m-%d %H:%M"),
        "n_states": len(bases), "n_states_all": n_all, "n_variants": len(allb) - len(bases), "n_runs": len({b.source for b in bases}),
        "acts": sorted({b.act for b in bases}), "floors": sorted({b.floor for b in bases}),
        "agreement": agree,
        "cards": _card_table(link, cards, gains, allb, lang, rng),
        "rules": _rule_table(w_rule, active, gains, feats, cards, decks, allb, lang),
        "wants": _wants(engine, bases, lang),
        "ms": 1000 * (time.perf_counter() - t0),
    }
    return out


def engine_inst(engine: Any) -> Any:
    from companion import paths

    return getattr(engine, "inst", None) or paths.find_mod_installs()[0]


def _char_id(link: Any, character: str) -> int:
    try:
        return int(link.vocab.id("character", character))
    except Exception:  # noqa: BLE001
        return 0


def _fit_rules(gains: np.ndarray, feats: dict, rows: list[int]) -> np.ndarray | None:
    X, y = [], []
    for i in rows:
        for j in range(gains.shape[1]):
            if np.isfinite(gains[i, j]):
                X.append(feats[(i, j)])
                y.append(gains[i, j])
    if len(y) < 20:
        return None
    return _ridge(np.array(X), np.array(y))


def _fit_predict(gains: np.ndarray, feats: dict, train: list[int], test: list[int], pred_tier: np.ndarray,
                 pred_rule: np.ndarray, pred_both: np.ndarray) -> None:
    tier = np.nanmean(gains[train], axis=0) if train else np.zeros(gains.shape[1])
    tier = np.where(np.isfinite(tier), tier, 0.0)
    w = _fit_rules(gains, feats, train)
    # residual model: concept rules on top of the card's own average
    X, y = [], []
    for i in train:
        for j in range(gains.shape[1]):
            if np.isfinite(gains[i, j]):
                X.append(feats[(i, j)])
                y.append(gains[i, j] - tier[j])
    w_res = _ridge(np.array(X), np.array(y)) if len(y) >= 20 else None
    for i in test:
        for j in range(gains.shape[1]):
            pred_tier[i, j] = tier[j]
            if w is not None:
                pred_rule[i, j] = float(feats[(i, j)] @ w)
            if w_res is not None:
                pred_both[i, j] = tier[j] + float(feats[(i, j)] @ w_res)


def _card_table(link: Any, cards: list[concepts.CardFeat], gains: np.ndarray, allb: list[Base], lang: str,
                rng: random.Random) -> list[dict]:
    from .reasons import concept_text

    rows = []
    acts = sorted({b.act for b in allb})
    for j, f in enumerate(cards):
        col = gains[:, j]
        ok = np.isfinite(col)
        if not ok.any():
            continue
        per_act = {}
        for a in acts:
            m = np.array([b.act == a for b in allb]) & ok
            if m.any():
                per_act[str(a)] = float(np.mean(col[m]))
        # how often it is the best of a random 3-card offer that contains it
        best = tot = 0
        for i in range(len(allb)):
            okr = np.where(np.isfinite(gains[i]))[0]
            others = [int(k) for k in okr if k != j]
            if not np.isfinite(gains[i, j]) or len(others) < 2:
                continue
            for _ in range(40):
                a, b = rng.sample(others, 2)
                tot += 1
                best += int(gains[i, j] >= max(gains[i, a], gains[i, b]))
        rows.append({
            "card_id": f.card_id, "name": names.card(link, f.card_id, 0, lang), "type": f.type, "rarity": f.rarity,
            "cost": f.cost, "concepts": sorted(f.amounts),
            "concept_labels": [concept_text.short(k, lang) for k in sorted(f.amounts)], "mean": float(np.mean(col[ok])),
            "spread": float(np.std(col[ok])), "per_act": per_act, "best_of_3": (best / tot) if tot else None,
        })
    rows.sort(key=lambda r: -r["mean"])
    return rows


def _rule_table(w: np.ndarray | None, active: list[str], gains: np.ndarray, feats: dict,
                cards: list[concepts.CardFeat], decks: list[dict], allb: list[Base], lang: str = "en") -> list[dict]:
    from .reasons import concept_text

    if w is None:
        return []
    out = []
    per = 7  # 4 buckets + 3 acts per concept
    for k, c in enumerate(active):
        support = [0, 0, 0, 0]
        for i in range(len(allb)):
            b = _bucket(decks[i].get(c, 0))
            n = sum(1 for j, f in enumerate(cards) if c in f.amounts and np.isfinite(gains[i, j]))
            support[b] += n
        n_cards = sum(1 for f in cards if c in f.amounts)
        if n_cards == 0:
            continue
        out.append({
            "concept": c, "label": concept_text.name(c, lang), "n_cards": n_cards,
            "by_count": [float(w[k * per + b]) if support[b] else None for b in range(4)],
            "support": support,
            "by_act": [float(w[k * per + 4 + a]) for a in range(3)],
        })
    return out


def _wants(engine: Any, bases: list[Base], lang: str) -> list[dict]:
    """Average of the deck-check changes over the real states, per act."""
    from .reasons import concept_text

    acc: dict[tuple[int, str, str], list[float]] = defaultdict(list)
    examples: dict[tuple[str, str], str] = {}
    for b in bases:
        tests = concepts.tests_for(b.state)
        base_v, effs = concepts.run_after_states(engine.runner, [b.state], tests)
        for e in effs:
            acc[(b.act, e.test.concept, e.test.kind)].append(e.values[0] - base_v[0])
            if e.test.example:
                examples[(e.test.concept, e.test.kind)] = concepts.example_name(engine.link, e.test.example, lang)
    out = []
    for (act, c, kind), vals in sorted(acc.items()):
        out.append({"act": act, "concept": c, "kind": kind, "mean": float(np.mean(vals)), "n": len(vals),
                    "label": concept_text.change_words(kind, c, examples.get((c, kind), ""),
                                                       concepts.ADD_COPIES if kind == "add" else concepts.THIN_COPIES,
                                                       "", lang)})
    return out


# ---------------------------------------------------------------------- saved results
def lessons_dir() -> Path:
    from companion import paths

    return paths.companion_data_dir() / "lessons"


def save(res: dict[str, Any]) -> Path:
    d = lessons_dir()
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{res['character']}.json"
    p.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    return p


def load_all() -> list[dict[str, Any]]:
    d = lessons_dir()
    out = []
    for p in sorted(d.glob("*.json")) if d.is_dir() else []:
        try:
            out.append(json.loads(p.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            continue
    return out
