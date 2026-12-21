r"""Start the companion (and open its page, unless the game started it).

The bridge mod (SpireAdvisorCompanion.dll, in this same folder in the game's mods) runs this with any Python it
finds when the game starts. This script then picks the Python to run the companion with: our own environment
if one was made (setup-python.cmd), else SpireAdvisor's own, read-only (we install nothing into it), checked to
import PyTorch and numpy first. It only needs the standard library itself.

The companion runs without a window; see README.md for when it stops. Its console output goes to
``%LOCALAPPDATA%\SpireAdvisorCompanion\console.log``, and this script notes each start in ``launch.log`` there.

    python launch.py [--dry-run] [other companion options]

The bridge mod runs it with ``--with-game --game-dir <the game's folder>`` when the game starts: then it opens
nothing, leaves a companion that is already running alone, and first moves the logs folder of before the
rename (``SpireWhatIf``) to its new name.
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import traceback
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOG_LIMIT = 1_000_000  # bytes; console.log starts over when larger
MIN_TORCH = (2, 15)
WAIT_S = 20 * 60  # on SpireAdvisor's first start its Python is still being set up: wait this long for it
# start the companion from this folder: SpireAdvisor's embedded Python ignores the script's folder and PYTHONPATH
BOOT = "import sys, runpy; sys.path.insert(0, {here!r}); runpy.run_module('companion', run_name='__main__', alter_sys=True)"
CHECK = ("import sys, torch, numpy; v = tuple(int(x) for x in torch.__version__.split('+')[0].split('.')[:2]); "
         "print(torch.__version__); raise SystemExit(0 if sys.version_info >= (3, 10) and v >= {mt!r} else 3)")


def _paths():
    sys.path.insert(0, str(HERE))
    try:
        from companion import paths  # standard library only
    finally:
        sys.path.pop(0)
    return paths


def game_running() -> bool:
    sys.path.insert(0, str(HERE))
    try:
        from companion import gameproc  # standard library only
    finally:
        sys.path.pop(0)
    return gameproc.game_running()


def _settings() -> dict:
    try:
        f = _paths().companion_data_dir() / "settings.local.json"
        d = json.loads(f.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False


def _data_dir() -> Path:
    return _paths().companion_data_dir()


def _move_old_data() -> None:
    if _paths().move_old_data():
        note("moved the logs folder to its new name")


def usable(py: Path) -> str:
    """"" if ``py`` can run the companion (PyTorch and numpy import, new enough), else why not."""
    try:
        r = subprocess.run([str(py), "-c", CHECK.format(mt=MIN_TORCH)], capture_output=True, text=True,
                           errors="replace", timeout=180, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError) as e:
        return f"{py} didn't run ({e})"
    if r.returncode == 0:
        return ""
    if r.returncode == 3:
        return f"{py} has PyTorch {r.stdout.strip()}; {'.'.join(map(str, MIN_TORCH))} or newer is needed"
    return f"{py} can't import PyTorch and numpy ({(r.stderr.strip().splitlines() or ['?'])[-1]})"


def pick_python(wait: bool = False) -> tuple[Path | None, list[str]]:
    """The Python to run the companion with, and why the others weren't (``wait``: give SpireAdvisor's first
    start time to set up its Python, as long as the game runs)."""
    paths = _paths()
    end = time.time() + (WAIT_S if wait else 0)
    while True:
        why = []
        for py in paths.python_choices():
            bad = usable(py)
            if not bad:
                return py, why
            why.append(bad)
        if not paths.python_choices():
            why.append("no Python found: neither our own environment nor SpireAdvisor's (start the game once "
                       "with SpireAdvisor so it sets up its Python)")
        if time.time() >= end or not game_running():
            return None, why
        time.sleep(20)


def _tell(msg: str) -> None:
    """A message box: the companion runs without a window, so this is the only way to say it can't start."""
    try:
        import ctypes

        ctypes.windll.user32.MessageBoxW(0, msg, "SpireAdvisor Companion", 0x30 | 0x10000)  # warning, foreground
    except Exception:  # noqa: BLE001
        pass


def note(msg: str) -> None:
    """One line in launch.log (pythonw has no console to show anything)."""
    try:
        with open(_data_dir() / "launch.log", "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
    except OSError:
        pass


def companion_command(extra: list[str], py: Path | None = None) -> list[str]:
    py = py or Path(sys.executable)
    return [str(_paths().windowless(py)), "-B", "-c", BOOT.format(here=str(HERE)), *extra]


def main(argv: list[str] | None = None) -> int:
    try:
        return _main(argv)
    except Exception:
        note("failed:\n" + traceback.format_exc())
        raise


def _main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if "--watch" in args:
        return 0  # the add-on's helper of 1.2.0, started with Windows: there is none any more
    dry = "--dry-run" in args
    if not dry and "--with-game" in args:
        _move_old_data()  # before anything opens a file in it
    if not dry:
        note(f"started with {args}")
    # the link itself ("spirewhatif://open/") carries no options; anything else goes to the companion
    extra = [a for a in args if a != "--dry-run" and not a.lower().startswith("spirewhatif:")]
    port = int(_settings().get("web_port", 47801))
    if "--web" in extra[:-1]:
        port = int(extra[extra.index("--web") + 1])
    url = f"http://127.0.0.1:{port}/"
    with_game = "--with-game" in extra
    if with_game and not dry:
        end = time.time() + 20  # the companion of a game closed just now may still be stopping
        while _port_open(port) and time.time() < end:
            time.sleep(1)
    if _port_open(port) and with_game:
        if dry:
            print("already running: would leave it")
        else:
            note("started by the game; the companion is already running")
        return 0
    if _port_open(port):
        if dry:
            print(f"already running: would open {url}")
        else:
            note(f"companion already running; opening {url}: {webbrowser.open(url)}")
        return 0
    py, why = pick_python(wait=with_game and not dry)
    for line in why:
        note(f"not using: {line}")
    if with_game and not dry and not game_running():
        note("the game has closed meanwhile; not starting")
        return 0
    if py is None:
        msg = ("SpireAdvisor Companion can't start: " + "; ".join(why) + ".\n\nRun setup-python.cmd in "
               f"{HERE} to give it its own Python (see README.md).")
        if dry:
            print(msg)
            return 1
        note(msg)
        _tell(msg)
        return 1
    cmd = companion_command(extra, py)
    if dry:
        print("would start:", subprocess.list2cmdline(cmd), "in", HERE)
        return 0
    log = _data_dir() / "console.log"
    try:
        if log.stat().st_size > LOG_LIMIT:
            log.unlink()
    except OSError:
        pass
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    for k in ("PYTHONPATH", "PYTHONHOME"):
        env.pop(k, None)
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    with open(log, "ab") as out:
        proc = subprocess.Popen(cmd, cwd=str(HERE), env=env, stdin=subprocess.DEVNULL, stdout=out,
                                stderr=subprocess.STDOUT, creationflags=flags, close_fds=True)
    note(f"started the companion (pid {proc.pid})")
    return 0  # the companion opens the page itself as soon as it is up


if __name__ == "__main__":
    sys.exit(main())
