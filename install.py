"""Install the companion with a desktop shortcut that starts it and opens its page.

Copies the program to ``%USERPROFILE%\\.spire-whatif\\app`` (your settings and recordings there are
kept) and puts "SpireAdvisor What-If" on the desktop; it runs ``launch.py`` with the companion's own
Python. Nothing outside your user account changes, and the mod's folder is never touched.

    python install.py              install, or update after the code changed
    python install.py --uninstall  remove the shortcut (the app folder stays; delete it by hand if you like)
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
DIRS = ("companion", "whatif")
FILES = ("launch.py", "install.py", "README.md", "requirements.txt", "Start SpireAdvisor + Companion.cmd")
SKIP = {"__pycache__", ".pytest_cache"}
SHORTCUT_NAME = "SpireAdvisor What-If.lnk"
OLD_LINK_KEY = r"Software\Classes\spirewhatif"  # an earlier version's link; Chrome would not pass it on

_SHORTCUT_PS = r"""
$path = Join-Path ([Environment]::GetFolderPath('Desktop')) $env:SW_NAME
if ($env:SW_REMOVE) { if (Test-Path -LiteralPath $path) { Remove-Item -LiteralPath $path; 'removed' }; exit 0 }
$s = (New-Object -ComObject WScript.Shell).CreateShortcut($path)
$s.TargetPath = $env:SW_TARGET
$s.Arguments = $env:SW_ARGS
$s.WorkingDirectory = $env:SW_DIR
$s.IconLocation = $env:SW_ICON
$s.Description = 'Start the SpireAdvisor What-If companion and open its page'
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


def shortcut(pyw: Path | None, remove: bool = False) -> str:
    """Create (or remove) the desktop shortcut; returns its path ("" if there was nothing to remove)."""
    env = dict(os.environ, SW_NAME=SHORTCUT_NAME, SW_REMOVE="1" if remove else "", SW_TARGET=str(pyw or ""),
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


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--uninstall", action="store_true", help="remove the desktop shortcut")
    args = ap.parse_args(argv)
    if args.uninstall:
        print("Removed the desktop shortcut." if shortcut(None, remove=True) else "There was no desktop shortcut.")
        remove_old_link()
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
    print(f"Desktop shortcut: {shortcut(pyw)}")
    print(f'  runs: "{pyw}" {shortcut_args()}')
    print("Changes to companion/ take effect when the companion next starts; whatif/ changes on the next click.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
