"""Sentences in game terms from the concept tests (``whatif.concepts``).

Every sentence states a measured result: the gap between two options (or one state's win chance) after a
change to the deck. Nothing here is inferred beyond that measurement.
"""
from __future__ import annotations

from typing import Any

NAMES = {
    "en": {
        "damage": "damage cards", "aoe": "AoE cards (hit all enemies)", "block": "block cards", "draw": "card draw",
        "energy": "energy cards", "powers": "Powers", "debuff": "Weak / Vulnerable cards", "poison": "poison cards",
        "shivs": "Shiv cards", "orbs": "orb cards", "strength": "Strength cards", "summon": "summon cards",
        "stars": "star cards", "basics": "basic Strikes / Defends", "curse": "curses and statuses",
    },
    "zh": {
        "damage": "伤害牌", "aoe": "群体攻击牌", "block": "格挡牌", "draw": "过牌", "energy": "能量牌",
        "powers": "能力牌", "debuff": "虚弱/易伤牌", "poison": "中毒牌", "shivs": "小刀牌", "orbs": "充能球牌",
        "strength": "力量牌", "summon": "召唤牌", "stars": "星辰牌", "basics": "基础打击/防御",
        "curse": "诅咒和状态牌",
    },
}
SHORT = {
    "en": {"damage": "damage", "aoe": "AoE", "block": "block", "draw": "draw", "energy": "energy", "powers": "Powers",
           "debuff": "Weak/Vulnerable", "poison": "poison", "shivs": "Shivs", "orbs": "orbs", "strength": "Strength",
           "summon": "summons", "stars": "stars", "basics": "basics", "curse": "curses"},
    "zh": {"damage": "伤害", "aoe": "群体攻击", "block": "格挡", "draw": "过牌", "energy": "能量", "powers": "能力",
           "debuff": "虚弱/易伤", "poison": "中毒", "shivs": "小刀", "orbs": "充能球", "strength": "力量",
           "summon": "召唤", "stars": "星辰", "basics": "基础牌", "curse": "诅咒"},
}
MIN_WIN = 0.005  # 0.5 points: smaller changes of a gap are not named
MIN_SCORE = 0.15


def name(key: str, lang: str) -> str:
    return NAMES.get(lang, NAMES["en"]).get(key) or NAMES["en"].get(key, key)


def short(key: str, lang: str) -> str:
    return SHORT.get(lang, SHORT["en"]).get(key) or SHORT["en"].get(key, key)


def change_words(kind: str, key: str, example: str, n: int, members: str, lang: str) -> str:
    """What the test did, as a phrase ("with 2 more AoE cards (like Dagger Spray)")."""
    zh = lang == "zh"
    nm = name(key, lang)
    if kind == "add":
        return (f"牌组里再多 {n} 张{nm}（如{example}）" if zh else f"with {n} more {nm} (like {example})")
    if kind == "strip":
        mem = (f"（{members}）" if zh else f" ({members})") if members else ""
        return (f"把你的{nm}{mem}换成基础打击/防御" if zh else
                f"if your {nm}{mem} were basic Strikes / Defends")
    if kind == "thin_attack":
        return f"删掉 {n} 张基础打击" if zh else f"after removing {n} basic Strikes"
    if kind == "thin_skill":
        return f"删掉 {n} 张基础防御" if zh else f"after removing {n} basic Defends"
    if kind == "clean":
        mem = (f"（{members}）" if zh else f" ({members})") if members else ""
        return f"去掉你的{nm}{mem}" if zh else f"without your {nm}{mem}"
    return kind


def gap_sentence(opt: str, vs: str, gap0: float, gap1: float, kind: str, key: str, example: str, n: int,
                 members: str, unit: str, lang: str) -> str:
    """How the gap between two options moves under one change, told from the leading option's side."""
    zh = lang == "zh"
    change = change_words(kind, key, example, n, members, lang)
    if gap0 >= 0:
        win, lose, l0, l1 = opt, vs, gap0, gap1
    else:
        win, lose, l0, l1 = vs, opt, -gap0, -gap1
    d = l1 - l0
    nm = short(key, lang)
    if unit == "win":
        was, now = f"{100 * l0:.1f}", f"{100 * l1:.1f}"
        flip = ""
        if l1 < 0:
            flip = f"（{lose}会反超）" if zh else f" ({lose} would be ahead)"
        lead = (f"{win}对{lose}的领先会从 {was} 变为 {now} 个百分点{flip}" if zh else
                f"{win}'s lead over {lose} would go from {was} to {now} points{flip}")
        if kind == "add":
            if d < 0:
                return (f"{win}领先的部分原因是你的牌组缺少{nm}：{change}，{lead}。" if zh else
                        f"Part of {win}'s lead is that your deck is short on {nm}: {change}, {lead}.")
            return (f"{win}和{nm}配合得好：{change}，{lead}。" if zh else
                    f"{win} works well with {nm}: {change}, {lead}.")
        if kind == "strip":
            if d > 0:
                return (f"{win}能弥补{nm}的不足：{change}，{lead}。" if zh else
                        f"{win} makes up for {nm}: {change}, {lead}.")
            return (f"{win}依赖你现有的{nm}：{change}，{lead}。" if zh else
                    f"{win} leans on the {nm} you have: {change}, {lead}.")
        if kind in ("thin_attack", "thin_skill"):
            more = d > 0
            return (f"牌组越精简，{win}越{'有价值' if more else '不重要'}：{change}，{lead}。" if zh else
                    f"{win} matters {'more' if more else 'less'} in a thinner deck: {change}, {lead}.")
        return (f"{change}，{lead}。" if zh else f"{change[:1].upper() + change[1:]}, {lead}.")
    # score mode (map, events): the model's action scores, told qualitatively
    stronger = d > 0
    if zh:
        return f"{change}，模型会{'更' if stronger else '不那么'}倾向于{win}而不是{lose}。"
    return f"{change[:1].upper() + change[1:]}, the model would prefer {win} over {lose} {'more' if stronger else 'less'} strongly."


def pick(effects: list[tuple[Any, float, float]], unit: str, limit: int = 3) -> list[tuple[Any, float, float]]:
    """The changes that move the gap most: [(test, gap0, gap1)] sorted by |gap1 - gap0|, above noise."""
    thr = MIN_WIN if unit == "win" else MIN_SCORE
    out = [x for x in effects if abs(x[2] - x[1]) >= thr]
    out.sort(key=lambda x: -abs(x[2] - x[1]))
    seen: set[str] = set()
    res: list[tuple[Any, float, float]] = []
    # Stripping changes several cards at once and tends to move the gap most; keep room for one smaller,
    # two-card change (add / thin / clean) when there is one above the noise. One line per concept.
    for x in out:
        if len(res) >= limit:
            break
        if x[0].concept in seen:
            continue
        if len(res) == limit - 1 and x[0].kind == "strip" and all(r[0].kind == "strip" for r in res):
            small = next((y for y in out if y[0].kind != "strip" and y[0].concept not in seen), None)
            if small is not None:
                x = small
        seen.add(x[0].concept)
        res.append(x)
    return res


def change_phrase(kind: str, key: str, example: str, n: int, members: str, lang: str) -> str:
    """The change on its own, as a line start ("With 2 more AoE cards (like Dagger Spray)")."""
    change = change_words(kind, key, example, n, members, lang)
    return change if lang == "zh" else change[:1].upper() + change[1:]


def deck_line(kind: str, key: str, example: str, n: int, members: str, delta: float, lang: str) -> str:
    """One state: what the change does to the win chance."""
    change = change_phrase(kind, key, example, n, members, lang)
    if lang == "zh":
        return f"{change}：胜率 {100 * delta:+.1f} 个百分点"
    return f"{change}: {100 * delta:+.1f} win-chance points"
