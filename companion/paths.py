r"""Find the game, the installed SpireAdvisor mod (read-only), its Python, and our own folders.

Our folders: ``%USERPROFILE%\.spire-advisor-companion`` (program and Python environment, ``home_dir``) and
``%LOCALAPPDATA%\SpireAdvisorCompanion`` (logs and caches, ``companion_data_dir``). Versions before the rename
used ``.spire-whatif`` and ``SpireWhatIf``: those are used until they are moved (install.py moves the first,
the companion the second, the next time the game starts it).
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

STS2_APP_ID = "2868840"
MOD_ID = "SpireAdvisor"
GAME_EXE = "SlayTheSpire2.exe"
GAME_DIR_ENV = "SPIRE_GAME_DIR"  # set by the companion from --game-dir (the bridge mod passes the game's folder)
HOME_NAME, OLD_HOME_NAME = ".spire-advisor-companion", ".spire-whatif"
DATA_NAME, OLD_DATA_NAME = "SpireAdvisorCompanion", "SpireWhatIf"
GAME_DIR_FILE = "game_dir.txt"  # in home_dir(): the game folder install.py found or was given
MOD_NAME = "SpireAdvisorCompanion"  # our drop-in folder in <game>\mods (the bridge mod and the companion)
OLD_BRIDGE_NAME = "SpireAdvisorCompanionBridge"  # the bridge's own folder before the drop-in folder
SETTINGS_FILE = "settings.local.json"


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


def _steam_roots() -> list[Path]:
    roots: list[Path] = []
    try:
        import winreg

        for hive, key, name in ((winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
                                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
                                (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath")):
            try:
                with winreg.OpenKey(hive, key) as k:
                    roots.append(Path(winreg.QueryValueEx(k, name)[0]))
            except OSError:
                pass
    except ImportError:  # not Windows
        pass
    for env in ("ProgramFiles(x86)", "ProgramFiles"):
        if os.environ.get(env):
            roots.append(Path(os.environ[env]) / "Steam")
    return roots


def steam_libraries() -> list[Path]:
    """Every Steam library folder (Steam's own and the ones in libraryfolders.vdf, on any drive)."""
    roots = _steam_roots()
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
    seen: set[str] = set()
    for game in game_dirs():
        inst = _read_install(game / "mods" / MOD_ID, "local")
        if inst and str(inst.dir).lower() not in seen:
            seen.add(str(inst.dir).lower())
            found.append(inst)
    for lib in steam_libraries():
        ws = lib / "steamapps" / "workshop" / "content" / STS2_APP_ID
        if ws.is_dir():
            for item in ws.iterdir():
                inst = _read_install(item, "workshop")
                if inst:
                    found.append(inst)
    found.sort(key=lambda i: _version_key(i.version), reverse=True)
    return found


def is_game_dir(d: Path | str | None) -> bool:
    return bool(d) and (Path(str(d)) / GAME_EXE).is_file()


def _steam_game_dirs() -> list[Path]:
    """The game's folder in each Steam library: the folder name from Steam's manifest of the game, if there
    is one ("Slay the Spire 2" otherwise)."""
    out = []
    for lib in steam_libraries():
        apps = lib / "steamapps"
        name = "Slay the Spire 2"
        acf = apps / f"appmanifest_{STS2_APP_ID}.acf"
        if acf.is_file():
            m = re.search(r'"installdir"\s+"([^"]+)"', acf.read_text(encoding="utf-8", errors="replace"))
            if m:
                name = m.group(1)
        out.append(apps / "common" / name)
    return out


def remembered_game_dir() -> Path | None:
    try:
        d = Path((home_dir() / GAME_DIR_FILE).read_text(encoding="utf-8").strip())
    except OSError:
        return None
    return d if is_game_dir(d) else None


def remember_game_dir(d: Path) -> None:
    home_dir().mkdir(parents=True, exist_ok=True)
    (home_dir() / GAME_DIR_FILE).write_text(str(Path(d).resolve()) + "\n", encoding="utf-8")


def game_dirs() -> list[Path]:
    """Every folder with the game in it, best first: the one the game itself reported (the bridge mod passes
    it), the one install.py found or was given, then each Steam library's."""
    cands = [os.environ.get(GAME_DIR_ENV), remembered_game_dir(), *_steam_game_dirs()]
    out: list[Path] = []
    for c in cands:
        if is_game_dir(c) and all(str(Path(str(c))).lower() != str(o).lower() for o in out):
            out.append(Path(str(c)))
    return out


def game_dir() -> Path | None:
    ds = game_dirs()
    return ds[0] if ds else None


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


def own_python() -> Path | None:
    """Our own Python environment, if one was made on purpose (setup-python.cmd: a GPU build of PyTorch, or
    when SpireAdvisor's Python can't run the companion)."""
    for name in (HOME_NAME, OLD_HOME_NAME):
        p = Path.home() / name / "venv" / "Scripts" / "python.exe"
        if p.is_file():
            return p
    return None


def python_choices() -> list[Path]:
    """The Pythons to run the companion with, in order: our own environment if there is one, then
    SpireAdvisor's (read-only: we install nothing into it)."""
    return [p for p in (own_python(), mod_python()) if p is not None]


def windowless(py: Path) -> Path:
    w = py.with_name("pythonw.exe")
    return w if w.is_file() else py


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


def home_dir() -> Path:
    """Our program and Python environment (the folder before the rename, until install.py moves it)."""
    new, old = Path.home() / HOME_NAME, Path.home() / OLD_HOME_NAME
    return old if old.is_dir() and not new.is_dir() else new


def _data_base() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home())))


def companion_data_dir() -> Path:
    """Logs and caches (the folder before the rename, until ``move_old_data`` moves it)."""
    new, old = _data_base() / DATA_NAME, _data_base() / OLD_DATA_NAME
    if old.is_dir() and not new.is_dir():
        return old
    new.mkdir(parents=True, exist_ok=True)
    return new


def move_old_data() -> bool:
    """Rename the logs folder of before the rename to the new name (the companion does this as the game
    starts it, before anything in the folder is open); False if there was nothing to move or it's in use."""
    new, old = _data_base() / DATA_NAME, _data_base() / OLD_DATA_NAME
    if not old.is_dir() or new.exists():
        return False
    try:
        os.rename(old, new)
        return True
    except OSError:
        return False


def settings_file() -> Path:
    """Our settings (in the data folder: the program folder, in the game's mods, is never written to). The
    first time, the settings of an earlier install are carried over."""
    f = companion_data_dir() / SETTINGS_FILE
    if not f.is_file():
        for old in (home_dir() / "app" / SETTINGS_FILE, project_dir() / SETTINGS_FILE):
            if old.is_file():
                try:
                    f.write_bytes(old.read_bytes())
                except OSError:
                    pass
                break
    return f


def recordings_dir() -> Path:
    return companion_data_dir() / "recordings"


def project_dir() -> Path:
    return Path(__file__).resolve().parents[1]
