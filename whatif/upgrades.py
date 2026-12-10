"""What upgrading a card changes, in words, from the mod's card catalog (read only).

"Upgrade: Block 3 → 5, loses Exhaust." Numbers are the card's own (``vars``), named by the game's words for them:
a power's name for "...Power" numbers (Weak, Stretch), the common ones (Damage, Block, Energy) by hand.
"""
from __future__ import annotations

import re
from typing import Any

from . import names, states
from .i18n import w

_COMMON = {
    "Damage": ("Damage", "伤害"), "Block": ("Block", "格挡"), "Energy": ("Energy", "能量"),
    "Cards": ("cards", "张数"), "Repeat": ("times", "次数"), "Heal": ("Heal", "回复"), "Gold": ("Gold", "金币"),
    "HpLoss": ("HP loss", "失去生命"), "MaxHp": ("Max HP", "最大生命"), "Forge": ("Forge", "铸造"),
    "Summon": ("Summon", "召唤"), "Stars": ("Stars", "星辰"),
}


def _snake(name: str) -> str:
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name).upper()


def term(link: Any, var: str, lang: str) -> str:
    """The game's word for one of a card's numbers."""
    if var in _COMMON:
        return _COMMON[var][1 if lang == "zh" else 0]
    if var.endswith("Power"):
        t = names.text(link, "powers", f"{_snake(var)}.title", lang)
        if t:
            return t
        var = var[:-len("Power")]
    return re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", var)


def keyword(link: Any, kw: str, lang: str) -> str:
    return names.text(link, "card_keywords", f"{kw.upper()}.title", lang) or kw


def changes(link: Any, card_id: int, level: int, lang: str) -> list[str]:
    """Each thing the next upgrade changes ([] if the catalog doesn't say, or it can't be upgraded)."""
    cur, nxt = states.card_level_info(link, card_id, level), states.card_level_info(link, card_id, level + 1)
    if not cur or not nxt:
        return []
    out = []
    a, b = cur.get("energy_cost"), nxt.get("energy_cost")
    if a is not None and b is not None and int(a) != int(b) and int(a) >= 0:
        out.append(w(lang, "upg_cost", a, b))
    cv, nv = cur.get("vars") or {}, nxt.get("vars") or {}
    for name in list(nv):
        x, y = (cv.get(name) or {}).get("base"), (nv.get(name) or {}).get("base")
        if x is not None and y is not None and x != y:
            out.append(f"{term(link, name, lang)} {x} → {y}")
    ck, nk = cur.get("keywords"), nxt.get("keywords")
    if ck is not None and nk is not None:
        out += [w(lang, "upg_loses", keyword(link, k, lang)) for k in ck if k not in nk]
        out += [w(lang, "upg_gains", keyword(link, k, lang)) for k in nk if k not in ck]
    return out


def change_line(link: Any, card_id: int, level: int, lang: str) -> str:
    parts = changes(link, card_id, level, lang)
    if not parts:
        return w(lang, "upg_other")
    return w(lang, "upg_change", ("，" if lang == "zh" else ", ").join(parts))
