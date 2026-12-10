"""Read-only access to the installed mod's Python package (``server/spire``) and data files.

Nothing is copied or changed: the mod's server folder is put on ``sys.path`` so this process
uses exactly the frame format, schema, tokenizer and model code of the installed mod version.
"""
from __future__ import annotations

import json
import sys
from functools import lru_cache
from pathlib import Path
from typing import Any


class ModLink:
    def __init__(self, server_dir: Path, vocab_dir: Path, mod_version: str = "?") -> None:
        self.server_dir = Path(server_dir)
        self.vocab_dir = Path(vocab_dir)
        self.mod_version = mod_version
        sd = str(self.server_dir)
        if sd not in sys.path:
            sys.path.insert(0, sd)
        # Never write __pycache__ into the mod's folder (later lazy imports of spire.* too).
        sys.dont_write_bytecode = True
        from spire import proto, schema, vocab  # noqa: E402  (mod package)

        self.proto = proto
        self.S = schema
        self.vocab = vocab.Vocab.load(self.vocab_dir / "vocab.json")
        loc_path = self.vocab_dir / "fair-localization-eng.json"
        self.loc: dict[str, dict[str, str]] = {}
        if loc_path.is_file():
            data = json.loads(loc_path.read_text(encoding="utf-8"))
            tables = data.get("tables", data)
            if isinstance(tables, dict):
                self.loc = tables

    def parse(self, frame_bytes: bytes) -> Any:
        return self.proto.parse_frame(frame_bytes, verify_hashes=False)

    def vname(self, cat: str, idx: int) -> str:
        try:
            return self.vocab.name(cat, int(idx))
        except (IndexError, KeyError, ValueError):
            return "?"

    @lru_cache(maxsize=4096)
    def title(self, cat: str, idx: int) -> str:
        """English display name of a vocab entry (card / relic / potion / power / monster / ...)."""
        key = self.vname(cat, idx)
        if key in ("?", "<PAD>", "<UNK>"):
            return key
        table, suffix = {
            "card": ("cards", "title"), "relic": ("relics", "title"), "potion": ("potions", "title"),
            "power": ("powers", "title"), "monster": ("monsters", "name"), "orb": ("orbs", "title"),
            "enchantment": ("enchantments", "title"), "affliction": ("afflictions", "title"),
            "event": ("events", "title"), "character": ("characters", "title"),
            "encounter": ("encounters", "title"),
        }.get(cat, ("", ""))
        if table:
            val = self.loc.get(table, {}).get(f"{key}.{suffix}")
            if val:
                return _strip_markup(val)
        return key.replace("_", " ").title()


def _strip_markup(s: str) -> str:
    import re

    return re.sub(r"\[/?[a-z]+\]", "", s).strip()
