"""Install the companion with a desktop shortcut that starts it and opens its page.

Copies the program to ``%USERPROFILE%\\.spire-whatif\\app`` (your settings and recordings there are
kept) and puts "SpireAdvisor Companion" on the desktop; it runs ``launch.py`` with the companion's own
Python. It also builds our small bridge mod (it starts the companion with the game, only when SpireAdvisor
is loaded) and puts it in its own folder, ``<game>\\mods\\SpireAdvisorCompanionBridge``
(it tells the companion when the deck view or the map is open). SpireAdvisor's folder is never touched.

    python install.py              install, or update after the code changed
    python install.py --uninstall  remove the shortcut and the bridge mod (the app folder stays)
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent
HOME = Path.home() / ".spire-whatif"
APP = HOME / "app"
VENV_PYW = HOME / "venv" / "Scripts" / "pythonw.exe"
DIRS = ("companion", "whatif", "bridge")
FILES = ("launch.py", "install.py", "README.md", "requirements.txt", "Start SpireAdvisor + Companion.cmd")
SKIP = {"__pycache__", ".pytest_cache", "build"}
SHORTCUT_NAME = "SpireAdvisor Companion.lnk"
OLD_SHORTCUTS = ("SpireAdvisor What-If.lnk",)  # the name before the rename
OLD_LINK_KEY = r"Software\Classes\spirewhatif"  # an earlier version's link; Chrome would not pass it on

_SHORTCUT_PS = r"""
$path = Join-Path ([Environment]::GetFolderPath('Desktop')) $env:SW_NAME
if ($env:SW_REMOVE) { if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path; 'removed' }; exit 0 }
$s = (New-Object -ComObject WScript.Shell).CreateShortcut($path)
$s.TargetPath = $env:SW_TARGET
$s.Arguments = $env:SW_ARGS
$s.WorkingDirectory = $env:SW_DIR
$s.IconLocation = $env:SW_ICON
$s.Description = 'Start SpireAdvisor Companion and open its page'
$s.Save()
$path
"""


def _sync_dir(src: Path, dst: Path) -> int:
    """Make ``dst`` match ``src`` (code only); returns the number of files written."""
    n = 0
    dst.mkdir(parents=True, exist_ok=True)
    want = {p.name for p in src.iterdir() if p.name not in SKIP and p.suffix != ".pyc"}
    for p in dst.iterdir():
        if p.name not in want and p.name not in SKIP:
            shutil.rmtree(p) if p.is_dir() else p.unlink()
    for name in sorted(want):
        s, d = src / name, dst / name
        if s.is_dir():
            n += _sync_dir(s, d)
        elif not d.is_file() or d.read_bytes() != s.read_bytes():
            shutil.copy2(s, d)
            n += 1
    return n


def copy_app() -> int:
    APP.mkdir(parents=True, exist_ok=True)
    n = sum(_sync_dir(SRC / d, APP / d) for d in DIRS)
    for f in FILES:
        s, d = SRC / f, APP / f
        if s.is_file() and (not d.is_file() or d.read_bytes() != s.read_bytes()):
            shutil.copy2(s, d)
            n += 1
    if not (APP / "settings.local.json").is_file() and (SRC / "settings.local.json").is_file():
        shutil.copy2(SRC / "settings.local.json", APP / "settings.local.json")
    return n


def shortcut_args() -> str:
    return f'-B "{APP / "launch.py"}"'


def shortcut(pyw: Path | None, remove: bool = False, name: str = SHORTCUT_NAME) -> str:
    """Create (or remove) the desktop shortcut; returns its path ("" if there was nothing to remove)."""
    env = dict(os.environ, SW_NAME=name, SW_REMOVE="1" if remove else "", SW_TARGET=str(pyw or ""),
               SW_ARGS=shortcut_args(), SW_DIR=str(APP), SW_ICON=f"{APP / 'companion' / 'icon.ico'},0")
    out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _SHORTCUT_PS], env=env,
                         capture_output=True, text=True, timeout=60,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if out.returncode != 0:
        raise RuntimeError(out.stderr.strip() or "could not write the shortcut")
    return out.stdout.strip()


def remove_old_link() -> bool:
    """Remove the ``spirewhatif://`` link an earlier version registered."""
    import winreg

    def delete(path: str) -> None:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_ALL_ACCESS) as k:
            while True:
                try:
                    sub = winreg.EnumKey(k, 0)
                except OSError:
                    break
                delete(path + "\\" + sub)
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path)

    try:
        delete(OLD_LINK_KEY)
        return True
    except FileNotFoundError:
        return False


def bridge_mod(remove: bool = False, pyw: Path | None = None) -> str:
    """Build and install the bridge mod (or remove it); returns what happened, in a line."""
    sys.path.insert(0, str(SRC / "bridge"))
    try:
        import build as bridge_build  # bridge/build.py
    finally:
        sys.path.pop(0)
    game = bridge_build.game_dir()
    if game is None:
        return "Slay the Spire 2 was not found, so the bridge mod wasn't installed (see bridge/build.py)."
    if remove:
        return ("Removed the bridge mod: " if bridge_build.uninstall(game) else "No bridge mod to remove: ") + \
            str(bridge_build.mod_folder(game))
    try:
        dest = bridge_build.install(game, pyw, APP / "launch.py" if pyw is not None else None)
        return f"Bridge mod: {dest} (restart the game once to load it; it starts the companion with the game)"
    except Exception as e:  # noqa: BLE001 - the overlay still works without it
        return f"The bridge mod could not be installed ({e}); the deck check won't open with the deck view."


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--uninstall", action="store_true", help="remove the desktop shortcut")
    args = ap.parse_args(argv)
    if args.uninstall:
        print("Removed the desktop shortcut." if shortcut(None, remove=True) else "There was no desktop shortcut.")
        for old in OLD_SHORTCUTS:
            shortcut(None, remove=True, name=old)
        remove_old_link()
        print(bridge_mod(remove=True))
        print(f"The app folder stays: {APP}")
        return 0
    pyw = VENV_PYW if VENV_PYW.is_file() else Path(sys.executable).with_name("pythonw.exe")
    if not pyw.is_file():
        print(f"pythonw.exe not found (looked for {VENV_PYW}); see README.md, Setup.")
        return 1
    if SRC == APP:
        print("Already running from the installed copy; nothing to copy.")
    else:
        print(f"Copied {copy_app()} changed files to {APP}")
    if remove_old_link():
        print("Removed the old spirewhatif:// link.")
    for old in OLD_SHORTCUTS:
        if shortcut(None, remove=True, name=old):
            print(f"Removed the old desktop shortcut {old[:-4]!r}.")
    print(bridge_mod(pyw=pyw))
    print(f"Desktop shortcut: {shortcut(pyw)}")
    print(f'  runs: "{pyw}" {shortcut_args()}')
    print("Changes to companion/ take effect when the companion next starts; whatif/ changes on the next screen.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
