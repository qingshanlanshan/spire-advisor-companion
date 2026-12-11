r"""Install or remove the add-on: the companion for players who got SpireAdvisor Companion's box from the Steam
Workshop.

The Workshop's rules let no mod start programs, so the Workshop item is only the box drawn in the game; this
add-on (from GitHub) is the companion that fills it. Installing copies it to
``%USERPROFILE%\.spire-advisor-companion\addon`` and, if wanted, starts its small helper with Windows
(``launch.py --watch``): the helper starts the companion whenever the game starts and the box says hello, and
the companion stops when the game closes, as with the GitHub drop-in folder. A Start menu entry,
"SpireAdvisor Companion", starts the companion by hand. SpireAdvisor itself is never touched. Needs only the
standard library; "Install add-on.cmd" and "Uninstall add-on.cmd" run it.

    python addon.py install [--no-autostart] [--no-start-menu]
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
from companion import __version__, paths, takeover  # noqa: E402 - standard library only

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
WATCH_PID = "watch.pid"  # launch.py's helper writes its process id here, in the data folder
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


def helper_command(pyw: Path, folder: Path = ADDON_DIR) -> str:
    return subprocess.list2cmdline([str(pyw), "-B", str(folder / "launch.py"), "--watch"])


def autostart() -> str:
    """The helper's start-with-Windows command ("" if it doesn't start with Windows)."""
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            return str(winreg.QueryValueEx(k, RUN_NAME)[0])
    except OSError:
        return ""


def set_autostart(command: str | None) -> None:
    """Start the helper with Windows with ``command``, or not (None)."""
    import winreg

    if command is None:
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
                winreg.DeleteValue(k, RUN_NAME)
        except FileNotFoundError:
            pass
        return
    with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, command)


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
    """The running helper's process id (0 if none is running)."""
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


def start_helper(pyw: Path, folder: Path = ADDON_DIR) -> None:
    flags = _NO_WINDOW | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen([str(pyw), "-B", str(folder / "launch.py"), "--watch"], cwd=str(folder),
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=flags, close_fds=True)


def pick_pythonw() -> Path | None:
    """A Python without a window for the helper and the Start menu entry (it only needs the standard library;
    launch.py picks the companion's own Python each time): ours if made, else SpireAdvisor's."""
    for py in paths.python_choices():
        return paths.windowless(py)
    return None


def game_running() -> bool:
    try:
        out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {paths.GAME_EXE}", "/NH"], capture_output=True,
                             timeout=20, creationflags=_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return False
    # as bytes: tasklist answers in the console's code page (GBK on Chinese Windows), not always UTF-8
    return paths.GAME_EXE.lower().encode("ascii") in (out.stdout or b"").lower()


def install(src: Path = SRC, folder: Path = ADDON_DIR, start_with_windows: bool = True,
            start_menu: bool = True, start_now: bool = True) -> list[str]:
    """Install (or update) the add-on; returns what was done. Raises SystemExit with what to do if it can't."""
    if game_running():
        raise SystemExit("Close the game first (the companion may be running from the add-on), then run this again.")
    pyw = pick_pythonw()
    if pyw is None:
        raise SystemExit("No Python found to run the add-on with. Start the game once with SpireAdvisor (it sets up "
                         "its Python), close it,\nthen run this again. Or run setup-python.cmd here to give the "
                         "companion its own Python.")
    done = []
    if stop_helper():
        done.append("Stopped the helper of the earlier install.")
    if src.resolve() != folder.resolve():
        n = copy_files(src, folder)
        done.append(f"Copied the add-on {__version__} to {folder} ({n} files written).")
    if start_with_windows:
        set_autostart(helper_command(pyw, folder))
        done.append("The helper starts with Windows and starts the companion whenever the game starts.")
        if start_now:
            start_helper(pyw, folder)
            done.append("Started the helper.")
    else:
        set_autostart(None)
        done.append('Not started with Windows: start "SpireAdvisor Companion" from the Start menu before or while '
                    "you play.")
    if start_menu:
        made = shortcut(pyw, folder)
        if made:
            done.append(f'Start menu: "{SHORTCUT[:-4]}" starts the companion and opens its page.')
    return done


def uninstall(folder: Path = ADDON_DIR, keep_folder: bool = False) -> list[str]:
    if game_running():
        raise SystemExit("Close the game first, then run this again.")
    done = []
    if stop_helper():
        done.append("Stopped the helper.")
    if autostart():
        set_autostart(None)
        done.append("It no longer starts with Windows.")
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
    out.append(f"Starts with Windows: {cmd}" if cmd else "Starts with Windows: no")
    pid = helper_pid()
    out.append(f"Helper running: pid {pid}" if pid else "Helper running: no")
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("install", help="install or update the add-on")
    i.add_argument("--no-autostart", action="store_true", help="don't start its helper with Windows")
    i.add_argument("--no-start-menu", action="store_true", help="no Start menu entry")
    u = sub.add_parser("uninstall", help="remove the add-on (settings and logs stay)")
    u.add_argument("--keep-folder", action="store_true", help=argparse.SUPPRESS)  # Uninstall add-on.cmd removes it
    sub.add_parser("status", help="show what is installed")
    args = ap.parse_args(argv)
    if args.cmd == "install":
        lines = install(start_with_windows=not args.no_autostart, start_menu=not args.no_start_menu)
    elif args.cmd == "uninstall":
        lines = uninstall(keep_folder=args.keep_folder)
    else:
        lines = status()
    for line in lines:
        print(line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
