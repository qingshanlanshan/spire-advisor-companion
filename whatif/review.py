"""Run review: your choices in a logged run against the model's (``companion.runlog``).

For every decision the run log has the screen, the model's probabilities, and (in the next request's
``prev_action``) the option you took. Out of combat, a choice that differs from the model's pick is
scored like "Compare options": the model's win chance after each option. The cost of a choice is the
win chance after the model's pick minus the win chance after yours. The biggest costs get a Why? in
game terms (``whatif.concepts``), and the concepts behind them are counted across the run.

In combat only the model's probabilities are used (no after-state): a choice the model gave under 5 %
while its own pick had over 50 % counts as a clear difference.
"""
from __future__ import annotations

import logging
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import labels
from .i18n import w

log = logging.getLogger("whatif.review")
COST_FLAG = 0.015  # 1.5 win-chance points: below this a difference is noise
COMBAT_USER_MAX = 0.05
COMBAT_TOP_MIN = 0.5
MAX_COSTED = 60  # out-of-combat differences scored per review (each is one Compare)
MAX_EXPLAINED = 6  # biggest costs that also get a Why? in game terms


@dataclass
class Decision:
    ex: Any
    frame: Any
    kind: str
    kind_sub: int
    act: int
    floor: int
    in_combat: bool
    user_row: int
    probs: dict[int, float]
    banned: set[int]

    @property
    def top_row(self) -> int:
        ok = {r: p for r, p in self.probs.items() if r not in self.banned}
        return max(ok, key=lambda r: ok[r]) if ok else -1

    @property
    def user_prob(self) -> float:
        return self.probs.get(self.user_row, 0.0)

    @property
    def top_prob(self) -> float:
        return self.probs.get(self.top_row, 0.0)


def decisions(link: Any, exchanges: list[Any]) -> list[Decision]:
    """Decisions with the option you took, from a run's exchanges (peeks and re-sends dropped)."""
    S = link.S
    live = []
    for ex in exchanges:
        if ex.op != "infer" or not ex.frame or not (ex.reply or {}).get("ok") or ex.header.get("peek"):
            continue
        try:
            f = link.parse(ex.frame)
        except Exception:  # noqa: BLE001
            continue
        live.append((ex, f))
    # the last request of each (episode, step) is the one answered on screen
    last: dict[tuple[int, int], int] = {}
    for i, (ex, f) in enumerate(live):
        last[(int(f.episode_id), int(f.step_id))] = i
    keep = sorted(last.values())
    out: list[Decision] = []
    for a, b in zip(keep, keep[1:]):
        ex, f = live[a]
        nex, nf = live[b]
        if int(nf.episode_id) != int(f.episode_id) or int(nf.step_id) != int(f.step_id) + 1:
            continue
        row = int(nex.header.get("prev_action", -1))
        if not 0 <= row < int(f.n_actions):
            continue
        rep = ex.reply or {}
        probs = {int(x.get("row", -1)): float(x.get("prob", 0.0)) for x in rep.get("actions", [])}
        banned = {int(x.get("row", -1)) for x in rep.get("actions", []) if x.get("banned")}
        g = f.gvals
        kind = int(g[int(S.G.KIND)])
        out.append(Decision(
            ex=ex, frame=f, kind=S.Kind(kind).name if kind in S.Kind._value2member_map_ else str(kind),
            kind_sub=int(g[int(S.G.KIND_SUB)]), act=int(g[int(S.G.ACT_INDEX)]) + 1, floor=int(g[int(S.G.TOTAL_FLOOR)]),
            in_combat=bool(g[int(S.G.IN_COMBAT)]), user_row=row, probs=probs, banned=banned))
    return out


def _run_facts(link: Any, exchanges: list[Any], lang: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for ex in reversed(exchanges):
        if ex.op == "infer" and ex.frame:
            try:
                out = labels.summary(link, link.parse(ex.frame), lang)
                out["model"] = (ex.reply or {}).get("model") or (ex.reply or {}).get("model_file")
                out["pwin"] = (ex.reply or {}).get("pwin")
            except Exception:  # noqa: BLE001
                continue
            break
    return out


def review(engine: Any, path: Path, lang: str = "en", progress: Any = None) -> dict[str, Any]:
    """The whole review of one run log (GPU: one Compare per scored difference, one Why? per explained one)."""
    from companion.recorder import read_recording

    return review_exchanges(engine, list(read_recording(path)), Path(path).name, lang, progress)


def _real_choice(link: Any, d: Decision) -> bool:
    """On rewards / treasure screens the order of taking things isn't a choice; leaving something behind is."""
    if d.kind not in ("REWARD", "TREASURE"):
        return True
    S = link.S
    verb = int(d.frame.actions[d.user_row, int(S.ActionCol.VERB)])
    return verb == int(S.Verb.PROCEED)


def review_exchanges(engine: Any, exchanges: list[Any], name: str, lang: str = "en", progress: Any = None) -> dict[str, Any]:
    from .engine import compare_support
    from .reasons import concept_text

    t0 = time.perf_counter()
    link = engine.link
    ds = decisions(link, exchanges)
    facts = _run_facts(link, exchanges, lang)
    combat = [d for d in ds if d.in_combat]
    # map choices are judged by the model's own probabilities too: their win chances can't include the room itself
    maps = [d for d in ds if not d.in_combat and d.kind == "MAP"]
    other = [d for d in ds if not d.in_combat and d.kind != "MAP"]
    res: dict[str, Any] = {
        "file": name, "run": facts, "n_decisions": len(ds),
        "combat": {"n": len(combat), "agree": sum(1 for d in combat if d.user_row == d.top_row), "clear": []},
        "other": {"n": len(other), "agree": sum(1 for d in other if d.user_row == d.top_row)},
        "map": {"n": len(maps), "agree": sum(1 for d in maps if d.user_row == d.top_row), "clear": []},
        "flagged": [], "by_screen": [], "themes": [], "notes": [],
    }
    # combat: clear differences by the model's own probabilities
    clear = [d for d in combat if d.user_prob < COMBAT_USER_MAX and d.top_prob > COMBAT_TOP_MIN and d.user_row != d.top_row]
    clear.sort(key=lambda d: -(d.top_prob - d.user_prob))
    res["combat"]["n_clear"] = len(clear)
    for d in clear[:8]:
        res["combat"]["clear"].append({
            "floor": d.floor, "act": d.act,
            "yours": labels.action_label(link, d.frame, d.user_row, lang), "your_prob": d.user_prob,
            "model": labels.action_label(link, d.frame, d.top_row, lang), "model_prob": d.top_prob,
        })
    mclear = [d for d in maps if d.user_prob < COMBAT_USER_MAX and d.top_prob > COMBAT_TOP_MIN and d.user_row != d.top_row]
    mclear.sort(key=lambda d: -(d.top_prob - d.user_prob))
    res["map"]["n_clear"] = len(mclear)
    for d in mclear[:8]:
        res["map"]["clear"].append({
            "floor": d.floor, "act": d.act,
            "yours": labels.action_label(link, d.frame, d.user_row, lang), "your_prob": d.user_prob,
            "model": labels.action_label(link, d.frame, d.top_row, lang), "model_prob": d.top_prob,
        })
    # out of combat: score the differences
    diffs = [d for d in other if d.user_row != d.top_row and compare_support(d.kind, d.kind_sub) and _real_choice(link, d)]
    if len(diffs) > MAX_COSTED:
        res["notes"].append(w(lang, "rv_capped", MAX_COSTED, len(diffs)))
        diffs = sorted(diffs, key=lambda d: -(d.top_prob - d.user_prob))[:MAX_COSTED]
    scored = []
    for k, d in enumerate(diffs):
        if progress is not None:
            progress(k, len(diffs))
        try:
            cmp_ = engine.compare(d.ex, None, lang=lang, cache=False)
        except Exception as e:  # noqa: BLE001 - one screen that can't be rebuilt doesn't stop the review
            log.info("review: compare failed at floor %s: %s", d.floor, e)
            continue
        pw = {int(r["row"]): r["pwin"] for r in cmp_.get("rows", []) if r.get("pwin") is not None}
        if d.user_row not in pw:
            continue
        ref_row = d.top_row if d.top_row in pw else max(pw, key=lambda r: pw[r])
        cost = pw[ref_row] - pw[d.user_row]
        scored.append((d, ref_row, cost))
    by_screen: dict[str, list[float]] = {}
    for d, ref_row, cost in scored:
        by_screen.setdefault(d.kind, []).append(cost)
    res["by_screen"] = [{"kind": k, "label": w(lang, k), "n": len(v), "n_costly": sum(1 for c in v if c >= COST_FLAG),
                         "total": sum(max(0.0, c) for c in v)} for k, v in sorted(by_screen.items())]
    flagged = sorted([x for x in scored if x[2] >= COST_FLAG], key=lambda x: -x[2])
    themes: Counter = Counter()
    for i, (d, ref_row, cost) in enumerate(flagged):
        item = {
            "floor": d.floor, "act": d.act, "screen": w(lang, d.kind),
            "yours": labels.action_label(link, d.frame, d.user_row, lang),
            "model": labels.action_label(link, d.frame, ref_row, lang),
            "cost": cost, "your_prob": d.user_prob, "model_prob": d.probs.get(ref_row, 0.0),
            "concepts": [], "reason": "",
        }
        if i < MAX_EXPLAINED:
            try:
                why = engine.why(d.ex, None, option=ref_row, versus=d.user_row, settings={"language": lang}, cache=False)
                item["reason"] = why.get("reason", "")
                item["concepts"] = [c["text"] for c in why.get("concepts", [])]
                for c in why.get("concepts", []):
                    themes[(c["concept"], c["kind"], c["delta"] > 0)] += 1
            except Exception as e:  # noqa: BLE001
                log.info("review: why failed at floor %s: %s", d.floor, e)
        res["flagged"].append(item)
    res["themes"] = [{"text": _theme_text(k, n, lang, concept_text), "n": n} for k, n in themes.most_common(5) if n >= 2]
    res["total_cost"] = sum(c for _, _, c in flagged)
    res["ms"] = 1000 * (time.perf_counter() - t0)
    return res


def _theme_text(key: tuple[str, str, bool], n: int, lang: str, concept_text: Any) -> str:
    concept, kind, grows = key
    nm = concept_text.short(concept, lang)
    zh = lang == "zh"
    if kind == "add" and not grows:
        return f"{n} 次：模型的选择是在补你牌组缺少的{nm}" if zh else f"{n}×: the model's pick was filling a lack of {nm} in your deck"
    if kind == "add" and grows:
        return f"{n} 次：模型的选择和{nm}配合得好" if zh else f"{n}×: the model's pick worked with {nm}"
    if kind == "strip" and grows:
        return f"{n} 次：模型的选择能弥补{nm}的不足" if zh else f"{n}×: the model's pick made up for weak {nm}"
    if kind == "strip":
        return f"{n} 次：模型的选择依赖你现有的{nm}" if zh else f"{n}×: the model's pick leaned on the {nm} you had"
    if kind.startswith("thin"):
        return (f"{n} 次：牌组精简程度影响了这个选择" if zh else f"{n}×: how thin your deck was mattered for the pick")
    return f"{n} 次：{nm}" if zh else f"{n}×: {nm}"
