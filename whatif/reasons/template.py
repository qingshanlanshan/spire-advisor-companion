"""Template reasons (default; offline). Built only from the facts sheet produced by ``whatif.factors``.

Facts sheet keys used here:
    option, versus            labels of the two choices
    unit                      "win" (gap in win probability) or "score" (gap in the model's action score)
    gap                       option minus versus
    option_value, versus_value  win chances (unit "win" only; may be None)
    hp, max_hp, gold
    factors                   [{label, effect, kind}], effect > 0 favours ``option``
    extras                    extra sentences (already in the right language)
"""
from __future__ import annotations

from typing import Any

SMALL_WIN = 0.015  # 1.5 win-chance points
SMALL_SCORE = 0.3


def _pts(x: float) -> float:
    return abs(100.0 * x)


def factor_phrase(f: dict[str, Any], facts: dict[str, Any], lang: str) -> str:
    k, label = f.get("kind", ""), f["label"]
    if lang == "zh":
        return {
            "card": f"牌组中的{label}", "relic": f"遗物{label}", "potion": f"药水{label}",
            "hp": f"你当前的生命值（{facts.get('hp')}/{facts.get('max_hp')}）", "max_hp": f"你的最大生命值（{facts.get('max_hp')}）",
            "gold": f"你的{facts.get('gold')}金币", "hand": f"手牌中的{label}", "power": f"状态{label}",
        }.get(k, label)
    return {
        "card": f"the {label} in your deck", "relic": f"your {label}", "potion": f"your {label}",
        "hp": f"your current HP ({facts.get('hp')}/{facts.get('max_hp')})", "max_hp": f"your max HP ({facts.get('max_hp')})",
        "gold": f"your {facts.get('gold')} gold", "hand": f"{label} in your hand", "power": label,
    }.get(k, label)



def cf_phrase(f: dict[str, Any], facts: dict[str, Any], lang: str) -> str:
    """The made-up change behind a factor, as a condition: "with no gold", "without the Bulk Up+"."""
    k, label = f.get("kind", ""), f["label"]
    hp, mx = facts.get("hp"), facts.get("max_hp")
    full = hp is None or mx is None or hp < mx
    if lang == "zh":
        return {"card": f"没有{label}时", "relic": f"没有{label}时", "potion": f"没有{label}时",
                "hp": "满血时" if full else "半血时", "gold": "没有金币时", "hand": f"手牌中没有{label}时",
                "power": f"没有{label}时"}.get(k, f"没有{label}时")
    return {"card": f"without the {label}", "relic": f"without {label}", "potion": f"without {label}",
            "hp": "at full HP" if full else "at half HP", "gold": "with no gold",
            "hand": f"without {label} in your hand", "power": f"without {label}"}.get(k, f"without {label}")

def _join(items: list[str], lang: str) -> str:
    if lang == "zh":
        return "和".join(items) if len(items) <= 2 else "、".join(items[:-1]) + "和" + items[-1]
    if len(items) <= 2:
        return " and ".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def render(facts: dict[str, Any], lang: str = "en") -> str:
    zh = lang == "zh"
    opt, vs = facts["option"], facts["versus"]
    gap = float(facts["gap"])
    win = facts.get("unit") == "win"
    small = abs(gap) < (SMALL_WIN if win else SMALL_SCORE)
    winner, loser = (opt, vs) if gap >= 0 else (vs, opt)
    out: list[str] = []

    # 1. the verdict
    if win:
        ov, vv = facts.get("option_value"), facts.get("versus_value")
        both = ov is not None and vv is not None
        if small:
            out.append(f"模型认为{opt}和{vs}几乎一样（相差 {100 * gap:+.1f} 个胜率百分点），选哪个都可以。" if zh else
                       f"The model sees {opt} and {vs} as almost even ({100 * gap:+.1f} win-chance points), so either is reasonable.")
        elif zh:
            word = "多" if gap > 0 else "少"
            out.append(f"模型估计{opt}比{vs}{word}约 {_pts(gap):.1f} 个胜率百分点"
                       + (f"（{100 * ov:.0f}% 对 {100 * vv:.0f}%）。" if both else "。"))
        else:
            word = "more" if gap > 0 else "fewer"
            out.append(f"The model gives {opt} about {_pts(gap):.1f} {word} win-chance points than {vs}"
                       + (f" ({100 * ov:.0f}% vs {100 * vv:.0f}%)." if both else "."))
    else:
        if small:
            out.append(f"在这个局面下，模型对{opt}和{vs}的评分几乎相同。" if zh else
                       f"In this position the model scores {opt} and {vs} almost the same.")
        else:
            out.append(f"在这个局面下，模型明显更倾向于{winner}而不是{loser}。" if zh else
                       f"In this position the model clearly prefers {winner} to {loser}.")

    # 2. what supports the better option, 3. what pulls the other way
    sign = 1.0 if gap >= 0 else -1.0
    facs = [f for f in facts.get("factors", []) if abs(float(f["effect"])) > 1e-6]
    pros = sorted([f for f in facs if sign * float(f["effect"]) > 0], key=lambda f: -abs(float(f["effect"])))[:2]
    if len(pros) == 2 and abs(float(pros[1]["effect"])) < 0.4 * abs(float(pros[0]["effect"])):
        pros = pros[:1]  # name a second reason only when it is of the same order as the first
    cons = sorted([f for f in facs if sign * float(f["effect"]) < 0], key=lambda f: -abs(float(f["effect"])))[:1]
    cons = [f for f in cons if abs(float(f["effect"])) >= 0.2 * abs(gap)]  # only a counter-pull that matters
    if small:  # within noise: naming reasons would explain noise
        pros, cons = [], []
    if pros and abs(float(pros[0]["effect"])) > abs(gap):  # without the top reason the other option would win
        top = pros[0]
        fp, cf = factor_phrase(top, facts, lang), cf_phrase(top, facts, lang)
        if zh:
            out.append(f"{winner}领先主要是因为{fp}：{cf}，" + (f"{loser}会反超。" if win else f"模型会改选{loser}。"))
        else:
            out.append(f"{_cap(winner)} comes out ahead mainly because of {fp}: {cf}, "
                       + (f"{loser} would come out ahead instead." if win else f"the model would pick {loser} instead."))
    elif pros:
        names = _join([factor_phrase(f, facts, lang) for f in pros], lang)
        if win:
            amounts = _join([f"{_pts(float(f['effect'])):.1f}" for f in pros], lang)
            out.append(f"{winner}更好主要是因为{names}：去掉它们，差距会分别缩小约 {amounts} 个百分点。" if zh else
                       f"{winner[:1].upper() + winner[1:]} comes out ahead mainly because of {names}: "
                       f"without them the gap shrinks by about {amounts} points.")
        else:
            out.append(f"{winner}更好主要是因为{names}；去掉它们，这个倾向会明显减弱。" if zh else
                       f"{winner[:1].upper() + winner[1:]} comes out ahead mainly because of {names}; "
                       f"without them the preference weakens noticeably.")
    if cons:
        c = cons[0]
        if win:
            out.append(f"{factor_phrase(c, facts, lang)}则有利于{loser}（约 {_pts(float(c['effect'])):.1f} 个百分点）。" if zh else
                       f"{factor_phrase(c, facts, lang)[:1].upper() + factor_phrase(c, facts, lang)[1:]} pulls the other "
                       f"way, towards {loser} (about {_pts(float(c['effect'])):.1f} points).")
        else:
            out.append(f"{factor_phrase(c, facts, lang)}则有利于{loser}。" if zh else
                       f"{factor_phrase(c, facts, lang)[:1].upper() + factor_phrase(c, facts, lang)[1:]} pulls the other "
                       f"way, towards {loser}.")

    # 4. caveats and extras
    if small:
        out.append("这么小的差异在模型的误差范围内，可以凭自己的计划决定。" if zh else
                   "A difference this small is within the model's noise, so go with your own plan.")
    elif not pros:
        out.append("没有哪一张牌、遗物或数值能单独解释这个差异，主要来自整体局面。" if zh else
                   "No single card, relic or stat explains much of it; it comes from the position as a whole.")
    out.extend(facts.get("extras", []))
    return (" " if not zh else "").join(out[:5])


MIN_EFFECT = 0.0015  # factors smaller than this (0.15 points) are not named


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:]


def row_line(lang: str, is_best: bool, vs: str, gap: float, factors: list[Any], facts: dict[str, Any]) -> str:
    """One line for a Compare row: where the option stands against ``vs`` and the biggest reason each way.

    ``factors`` have .label, .kind and .effect (> 0 favours this row's option).
    """
    from ..i18n import w

    zh = lang == "zh"
    small = abs(gap) < SMALL_WIN
    noise = w(lang, "noise") if small else ""
    # within noise the options can't be ranked, so no reason is named for the order either
    pros = [] if small else [f for f in factors if f.effect >= MIN_EFFECT]
    cons = [] if small else [f for f in factors if f.effect <= -MIN_EFFECT]
    pros.sort(key=lambda f: -f.effect)
    cons.sort(key=lambda f: f.effect)

    def ph(f: Any) -> str:
        p = factor_phrase({"label": f.label, "kind": f.kind}, facts, lang)
        return p if zh else _cap(p)

    level = abs(gap) < 0.0005
    if is_best:
        parts = [w(lang, "line_best_level", vs) if level else w(lang, "line_best", 100 * abs(gap), vs, noise)]
        if pros:
            parts.append(w(lang, "line_why_ahead", ph(pros[0]) if zh else factor_phrase(
                {"label": pros[0].label, "kind": pros[0].kind}, facts, lang)))
        if cons:
            parts.append(w(lang, "line_other_way", ph(cons[0]), vs))
    else:
        parts = [w(lang, "line_level", vs) if level else w(lang, "line_behind", 100 * abs(gap), vs, noise)]
        if cons:
            parts.append(w(lang, "line_why_behind", ph(cons[0]) if zh else factor_phrase(
                {"label": cons[0].label, "kind": cons[0].kind}, facts, lang), vs))
        if pros:
            parts.append(w(lang, "line_in_favour", ph(pros[0]) if zh else factor_phrase(
                {"label": pros[0].label, "kind": pros[0].kind}, facts, lang)))
    return ("" if zh else " ").join(parts)


MAP_MIN = 0.05  # a change of at least 5 points in the model's pick share is named


def map_line(lang: str, row: int, best: int, p: dict[int, float], alt: list[tuple[Any, dict[int, float]]],
             labels_: dict[int, str], facts: dict[str, Any]) -> str:
    """One line for a map option: the single change that moves the model's own pick the most.

    ``p``: the model's share of every next node now; ``alt``: (ablation with .label / .kind, the shares after
    that change). Win chances aren't used on the map: the room itself can't be simulated.
    """
    from ..i18n import w

    now = p[row]
    if row == best:  # the change that lowers the pick's share most
        cand = min(alt, key=lambda a: a[1][row] - now, default=None)
        moved = cand is not None and now - cand[1][row] >= MAP_MIN
    else:  # the change that raises this option's share most
        cand = max(alt, key=lambda a: a[1][row] - now, default=None)
        moved = cand is not None and cand[1][row] - now >= MAP_MIN
    if not moved:
        return w(lang, "map_nothing")
    ab, after = cand
    f = {"label": ab.label, "kind": ab.kind}
    fp, cf = factor_phrase(f, facts, lang), cf_phrase(f, facts, lang)
    top = max(after, key=lambda r: after[r])
    a, b = 100 * now, 100 * after[row]
    if row == best:
        return w(lang, "map_flip", fp, cf, labels_[top], a, b) if top != row else w(lang, "map_lean", fp, cf, a, b)
    return w(lang, "map_other_flip", fp, cf, a, b) if top == row else w(lang, "map_other_lean", fp, cf, a, b)
