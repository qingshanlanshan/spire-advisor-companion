r"""Install or remove the add-on: the companion for players who got SpireAdvisor Companion's box from the Steam
Workshop.

The Workshop's rules let no mod start programs, so the Workshop item is only the box drawn in the game; this
add-on (from GitHub) is the companion that fills it. Installing copies it to
``%USERPROFILE%\.spire-advisor-companion\addon`` and makes a Start menu entry, "SpireAdvisor Companion", that
starts it. Nothing starts with Windows: the companion is started before or while playing and stops when the game
closes. (Version 1.2.0 had a helper that started with Windows; installing or removing the add-on takes that
out.) SpireAdvisor itself is never touched. Needs only the standard library; "Install add-on.cmd" and
"Uninstall add-on.cmd" run it.

    python addon.py install [--no-start-menu]
    python addon.py uninstall [--keep-folder]
    python addon.py status
"""
from __future__ import annotations

import argparse
import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path

SRC = Path(__file__).resolve().parent
sys.path.insert(0, str(SRC))
from companion import __version__, gameproc, paths, takeover  # noqa: E402 - standard library only

sys.path.pop(0)
DIRS = ("companion", "whatif")
FILES = ("launch.py", "addon.py", "README.md", "LICENSE", "THIRD_PARTY_NOTICES.md", "requirements.txt",
         "setup-python.cmd", "setup-python.ps1", "Install add-on.cmd", "Uninstall add-on.cmd",
         "Start SpireAdvisor + Companion.cmd")
SKIP = {"__pycache__", ".pytest_cache"}
ADDON_DIR = Path.home() / paths.HOME_NAME / "addon"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "SpireAdvisorCompanion"
START_MENU = Path(os.environ.get("APPDATA", str(Path.home()))) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
SHORTCUT = "SpireAdvisor Companion.lnk"
WATCH_PID = "watch.pid"  # the helper of 1.2.0 wrote its process id here, in the data folder
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_SHORTCUT_PS = r"""
$path = $env:SW_PATH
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


def copy_files(src: Path, dst: Path) -> int:
    """Make ``dst`` hold the add-on's files from ``src``; returns the number of files written."""
    n = 0
    dst.mkdir(parents=True, exist_ok=True)
    want = set(DIRS) | set(FILES)
    for p in dst.iterdir():
        if p.name not in want and p.name not in SKIP:
            shutil.rmtree(p) if p.is_dir() else p.unlink()
    for d in DIRS:
        n += _sync(src / d, dst / d)
    for f in FILES:
        s, d = src / f, dst / f
        if not s.is_file():
            raise FileNotFoundError(s)
        if not d.is_file() or d.read_bytes() != s.read_bytes():
            shutil.copy2(s, d)
            n += 1
    return n


def _sync(src: Path, dst: Path) -> int:
    n = 0
    dst.mkdir(parents=True, exist_ok=True)
    want = {p.name for p in src.iterdir() if p.name not in SKIP and p.suffix != ".pyc"}
    for p in dst.iterdir():
        if p.name not in want and p.name not in SKIP:
            shutil.rmtree(p) if p.is_dir() else p.unlink()
    for name in sorted(want):
        s, d = src / name, dst / name
        if s.is_dir():
            n += _sync(s, d)
        elif not d.is_file() or d.read_bytes() != s.read_bytes():
            shutil.copy2(s, d)
            n += 1
    return n


def autostart() -> str:
    """What 1.2.0 set to start with Windows ("" if nothing does)."""
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            return str(winreg.QueryValueEx(k, RUN_NAME)[0])
    except OSError:
        return ""


def remove_autostart() -> bool:
    """Take the helper of 1.2.0 out of what starts with Windows."""
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, RUN_NAME)
        return True
    except OSError:
        return False


def shortcut(pyw: Path | None, folder: Path = ADDON_DIR, remove: bool = False) -> str:
    """Make (or remove) the Start menu entry that starts the companion; returns its path ("" if none)."""
    path = START_MENU / SHORTCUT
    env = dict(os.environ, SW_PATH=str(path))
    if remove:
        env["SW_REMOVE"] = "1"
    else:
        START_MENU.mkdir(parents=True, exist_ok=True)
        env.update(SW_TARGET=str(pyw), SW_ARGS=f'-B "{folder / "launch.py"}"', SW_DIR=str(folder),
                   SW_ICON=str(folder / "companion" / "icon.ico"))
    out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _SHORTCUT_PS], env=env,
                         capture_output=True, text=True, errors="replace", timeout=60, creationflags=_NO_WINDOW)
    return (out.stdout or "").strip() if out.returncode == 0 else ""


def helper_pid() -> int:
    """The process id of the helper of 1.2.0 (0 if it isn't running)."""
    try:
        pid = int((paths.companion_data_dir() / WATCH_PID).read_text(encoding="ascii").strip())
    except (OSError, ValueError):
        return 0
    cmd = takeover.command_line(pid).lower()
    return pid if "launch.py" in cmd and "--watch" in cmd else 0


def stop_helper() -> bool:
    pid = helper_pid()
    if not pid:
        return False
    try:
        os.kill(pid, signal.SIGTERM)  # TerminateProcess on Windows
    except OSError:
        return False
    try:
        (paths.companion_data_dir() / WATCH_PID).unlink()
    except OSError:
        pass
    return True


def pick_pythonw() -> Path | None:
    """A Python without a window for the Start menu entry (it only needs the standard library;
    launch.py picks the companion's own Python each time): ours if made, else SpireAdvisor's."""
    for py in paths.python_choices():
        return paths.windowless(py)
    return None


def game_running() -> bool:
    return gameproc.game_running()


def remove_helper() -> list[str]:
    """Stop the helper of 1.2.0 and take it out of what starts with Windows."""
    done = []
    pid = helper_pid()
    if pid:
        done.append("Stopped the old helper." if stop_helper() else
                    f"Couldn't stop the old helper (process {pid}); it is gone after the next Windows start.")
    if remove_autostart():
        done.append("Nothing of the companion starts with Windows any more.")
    return done


def install(src: Path = SRC, folder: Path = ADDON_DIR, start_menu: bool = True) -> list[str]:
    """Install (or update) the add-on; returns what was done. Raises SystemExit with what to do if it can't."""
    if game_running():
        raise SystemExit("Close the game first (the companion may be running from the add-on), then run this again.")
    pyw = pick_pythonw()
    if pyw is None:
        raise SystemExit("No Python found to run the add-on with. Start the game once with SpireAdvisor (it sets up "
                         "its Python), close it,\nthen run this again. Or run setup-python.cmd here to give the "
                         "companion its own Python.")
    done = remove_helper()
    if src.resolve() != folder.resolve():
        n = copy_files(src, folder)
        done.append(f"Copied the add-on {__version__} to {folder} ({n} files written).")
    if start_menu:
        made = shortcut(pyw, folder)
        if made:
            done.append(f'Start menu: "{SHORTCUT[:-4]}" starts the companion. Start it before or while '
                        "you play; it stops when the game closes.")
    return done


def uninstall(folder: Path = ADDON_DIR, keep_folder: bool = False) -> list[str]:
    if game_running():
        raise SystemExit("Close the game first, then run this again.")
    done = remove_helper()
    if shortcut(None, folder, remove=True):
        done.append("Removed the Start menu entry.")
    if not keep_folder and folder.is_dir():
        shutil.rmtree(folder)
        done.append(f"Removed {folder}.")
    return done


def status(folder: Path = ADDON_DIR) -> list[str]:
    installed = (folder / "launch.py").is_file()
    out = [f"Add-on folder: {folder}" + ("" if installed else " (not installed)")]
    cmd = autostart()
    out.append(f"Starts with Windows: {cmd} (the helper of 1.2.0; install again to take it out)" if cmd else
               "Starts with Windows: nothing")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("install", help="install or update the add-on")
    i.add_argument("--no-start-menu", action="store_true", help="no Start menu entry")
    u = sub.add_parser("uninstall", help="remove the add-on (settings and logs stay)")
    u.add_argument("--keep-folder", action="store_true", help=argparse.SUPPRESS)  # Uninstall add-on.cmd removes it
    sub.add_parser("status", help="show what is installed")
    args = ap.parse_args(argv)
    if args.cmd == "install":
        lines = install(start_menu=not args.no_start_menu)
    elif args.cmd == "uninstall":
        lines = uninstall(keep_folder=args.keep_folder)
    else:
        lines = status()
    for line in lines:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
