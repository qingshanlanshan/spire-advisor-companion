"""Find the installed SpireAdvisor mod, its Python, and its data folders (read-only)."""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

STS2_APP_ID = "2868840"
MOD_ID = "SpireAdvisor"


@dataclass(frozen=True)
class ModInstall:
    dir: Path
    version: str
    source: str  # "local" (game mods folder) or "workshop"

    @property
    def server_dir(self) -> Path:
        return self.dir / "server"

    @property
    def vocab_dir(self) -> Path:
        own = self.dir / "vocab"
        return own if (own / "vocab.json").is_file() else self.dir.parent / "vocab"


def _version_key(v: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", v)[:4]) or (0,)


def steam_libraries() -> list[Path]:
    roots: list[Path] = []
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
            roots.append(Path(winreg.QueryValueEx(k, "SteamPath")[0]))
    except OSError:
        pass
    libs: list[Path] = []
    for root in roots:
        libs.append(root)
        vdf = root / "steamapps" / "libraryfolders.vdf"
        if vdf.is_file():
            for m in re.finditer(r'"path"\s+"([^"]+)"', vdf.read_text(encoding="utf-8", errors="replace")):
                libs.append(Path(m.group(1).replace("\\\\", "\\")))
    seen: set[str] = set()
    out = []
    for p in libs:
        key = str(p).lower().rstrip("\\/")
        if key not in seen and p.is_dir():
            seen.add(key)
            out.append(p)
    return out


def _read_install(d: Path, source: str) -> ModInstall | None:
    manifest = d / "SpireAdvisor.json"
    if not manifest.is_file() or not (d / "server" / "advisor_server.py").is_file():
        return None
    try:
        m = json.loads(manifest.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    if m.get("id") != MOD_ID:
        return None
    return ModInstall(d, str(m.get("version", "?")), source)


def find_mod_installs() -> list[ModInstall]:
    found: list[ModInstall] = []
    for lib in steam_libraries():
        local = lib / "steamapps" / "common" / "Slay the Spire 2" / "mods" / "SpireAdvisor"
        inst = _read_install(local, "local")
        if inst:
            found.append(inst)
        ws = lib / "steamapps" / "workshop" / "content" / STS2_APP_ID
        if ws.is_dir():
            for item in ws.iterdir():
                inst = _read_install(item, "workshop")
                if inst:
                    found.append(inst)
    found.sort(key=lambda i: _version_key(i.version), reverse=True)
    return found


def game_dir() -> Path | None:
    for lib in steam_libraries():
        d = lib / "steamapps" / "common" / "Slay the Spire 2"
        if (d / "SlayTheSpire2.exe").is_file():
            return d
    return None


def mod_data_dir() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "SpireAdvisor"


def mod_python() -> Path | None:
    """The Python the mod set up for its own server (venv first, then the portable 3.11)."""
    base = Path.home() / ".spireadvisor"
    for p in (base / "venv" / "Scripts" / "python.exe", base / "py311" / "python.exe",
              base / "venv" / "bin" / "python3", base / "python" / "bin" / "python3"):
        if p.is_file():
            return p
    return None


def mod_config(inst: ModInstall) -> dict:
    for p in (inst.dir / "SpireAdvisor.config.json", mod_data_dir() / "SpireAdvisor.config.json"):
        if p.is_file():
            try:
                return json.loads(p.read_text(encoding="utf-8-sig"))
            except (OSError, ValueError):
                return {}
    return {}


def models_dir(inst: ModInstall) -> Path:
    custom = str(mod_config(inst).get("models_dir") or "").strip()
    return Path(custom) if custom else mod_data_dir() / "models"


def companion_data_dir() -> Path:
    d = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "SpireWhatIf"
    d.mkdir(parents=True, exist_ok=True)
    return d


def project_dir() -> Path:
    return Path(__file__).resolve().parents[1]
