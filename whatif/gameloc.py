"""The game's own translations (read-only from the installed game's ``SlayTheSpire2.pck``).

The pck is a Godot package; its ``localization/<lang>/<table>.json`` files are plain JSON. Only the
tables used for names are read, and the result is cached in the companion's data folder until the
game updates.
"""
from __future__ import annotations

import json
import logging
import struct
from pathlib import Path

log = logging.getLogger("whatif.gameloc")
TABLES = ("cards", "relics", "potions", "powers", "monsters", "orbs", "enchantments", "afflictions", "events",
          "characters", "card_keywords", "encounters")
_FILEBASE_RELATIVE = 2  # pack flag: file offsets are relative to file_base
_PACK_DIR_ENCRYPTED = 1


def _read_tables(pck: Path, lang_dir: str) -> dict[str, dict[str, str]]:
    want = {f"localization/{lang_dir}/{t}.json": t for t in TABLES}
    out: dict[str, dict[str, str]] = {}
    with open(pck, "rb") as f:
        if f.read(4) != b"GDPC":
            raise ValueError("not a Godot package")
        fmt = struct.unpack("<4I", f.read(16))[0]
        flags, base = struct.unpack("<IQ", f.read(12))
        if flags & _PACK_DIR_ENCRYPTED:
            raise ValueError("package directory is encrypted")
        if fmt >= 3:
            (dir_off,) = struct.unpack("<Q", f.read(8))
            f.seek(dir_off)
        else:
            f.read(16 * 4)
        (n,) = struct.unpack("<I", f.read(4))
        found: dict[str, tuple[int, int]] = {}
        for _ in range(n):
            (pl,) = struct.unpack("<I", f.read(4))
            path = f.read(pl).rstrip(b"\0").decode("utf-8", "replace")
            off, size = struct.unpack("<QQ", f.read(16))
            f.read(16)  # md5
            (fl,) = struct.unpack("<I", f.read(4))
            if path in want and not fl & 1:  # skip encrypted files
                found[path] = (off + (base if flags & _FILEBASE_RELATIVE else 0), size)
        for path, (off, size) in found.items():
            f.seek(off)
            data = json.loads(f.read(size).decode("utf-8-sig"))
            if isinstance(data, dict):
                out[want[path]] = {str(k): str(v) for k, v in data.items()}
    return out


def load(game_dir: Path | None, lang_dir: str, cache_dir: Path) -> dict[str, dict[str, str]]:
    """{table: {key: text}} for one game language (e.g. "zhs"); {} if the game can't be read."""
    if game_dir is None:
        return {}
    pck = Path(game_dir) / "SlayTheSpire2.pck"
    if not pck.is_file():
        return {}
    st = pck.stat()
    stamp = f"{st.st_size}:{st.st_mtime_ns}:{','.join(TABLES)}"  # read again when the game or the tables change
    cache = Path(cache_dir) / f"game-loc-{lang_dir}.json"
    try:
        cached = json.loads(cache.read_text(encoding="utf-8"))
        if cached.get("stamp") == stamp:
            return cached["tables"]
    except (OSError, ValueError, KeyError):
        pass
    try:
        tables = _read_tables(pck, lang_dir)
    except Exception as e:  # noqa: BLE001 - names fall back to English
        log.warning("could not read the game's %s text: %s", lang_dir, e)
        return {}
    try:
        cache.write_text(json.dumps({"stamp": stamp, "tables": tables}, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass
    return tables
