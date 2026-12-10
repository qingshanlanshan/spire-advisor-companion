"""Display names of cards, relics, potions, ... in the page language.

English comes from the mod's localization file (``ModLink.title``); Chinese from the game's own
translations (``gameloc``), falling back to English for anything missing.
"""
from __future__ import annotations

import re
import threading
from pathlib import Path
from typing import Any

from . import gameloc

_TABLE = {
    "card": ("cards", "title"), "relic": ("relics", "title"), "potion": ("potions", "title"),
    "power": ("powers", "title"), "monster": ("monsters", "name"), "orb": ("orbs", "title"),
    "enchantment": ("enchantments", "title"), "affliction": ("afflictions", "title"),
    "event": ("events", "title"), "character": ("characters", "title"), "encounter": ("encounters", "title"),
}
GAME_LANG = {"zh": "zhs"}
_lock = threading.Lock()
_tables: dict[str, dict[str, dict[str, str]]] = {}


def _game_dir(link: Any) -> Path | None:
    for d in Path(link.server_dir).parents:
        if (d / "SlayTheSpire2.pck").is_file():
            return d
    try:
        from companion import paths

        return paths.game_dir()
    except Exception:  # noqa: BLE001
        return None


def _cache_dir() -> Path:
    try:
        from companion import paths

        return paths.companion_data_dir()
    except Exception:  # noqa: BLE001
        import tempfile

        return Path(tempfile.gettempdir())


def tables(link: Any, lang: str) -> dict[str, dict[str, str]]:
    gl = GAME_LANG.get(lang)
    if not gl:
        return {}
    with _lock:
        if gl not in _tables:
            _tables[gl] = gameloc.load(_game_dir(link), gl, _cache_dir())
        return _tables[gl]


def strip_markup(s: str) -> str:
    return re.sub(r"\[/?[a-z]+\]", "", s).strip()


def title(link: Any, cat: str, idx: int, lang: str = "en") -> str:
    if lang != "en":
        key = link.vname(cat, idx)
        table, suffix = _TABLE.get(cat, ("", ""))
        if table and key not in ("?", "<PAD>", "<UNK>"):
            val = tables(link, lang).get(table, {}).get(f"{key}.{suffix}")
            if val:
                return strip_markup(val)
    return link.title(cat, idx)


def text(link: Any, table: str, key: str, lang: str = "en") -> str | None:
    """Any localized string by table and full key (e.g. events / "<EVENT>.pages.<PAGE>.options.<OPT>.title")."""
    if lang != "en":
        val = tables(link, lang).get(table, {}).get(key)
        if val:
            return strip_markup(val)
    val = link.loc.get(table, {}).get(key)
    return strip_markup(val) if val else None


def card(link: Any, card_id: int, upgrade: int, lang: str = "en") -> str:
    return title(link, "card", card_id, lang) + ("+" * upgrade if upgrade <= 2 else f"+{upgrade}")
