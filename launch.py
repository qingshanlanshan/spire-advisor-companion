r"""Open the companion's page, starting the companion first if it isn't running.

The desktop shortcut (made by install.py) runs this with pythonw, so nothing pops up but the page.
The companion runs without a window; see README.md for when it stops. Its console output goes to
``%LOCALAPPDATA%\SpireWhatIf\console.log``, and this script notes each start in ``launch.log`` there.

    pythonw launch.py [--dry-run] [other companion options]

The bridge mod runs it with ``--with-game`` when the game starts: then it opens nothing, leaves a companion
that is already running alone.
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


def _settings() -> dict:
    try:
        d = json.loads((HERE / "settings.local.json").read_text(encoding="utf-8"))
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
    d = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "SpireWhatIf"
    d.mkdir(parents=True, exist_ok=True)
    return d


def note(msg: str) -> None:
    """One line in launch.log (pythonw has no console to show anything)."""
    try:
        with open(_data_dir() / "launch.log", "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")
    except OSError:
        pass


def companion_command(extra: list[str]) -> list[str]:
    exe = Path(sys.executable)
    pyw = exe.with_name("pythonw.exe")
    return [str(pyw if pyw.is_file() else exe), "-B", "-m", "companion", *extra]


def main(argv: list[str] | None = None) -> int:
    try:
        return _main(argv)
    except Exception:
        note("failed:\n" + traceback.format_exc())
        raise


def _main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if "--dry-run" not in args:
        note(f"started with {args}")
    dry = "--dry-run" in args
    # the link itself ("spirewhatif://open/") carries no options; anything else goes to the companion
    extra = [a for a in args if a != "--dry-run" and not a.lower().startswith("spirewhatif:")]
    port = int(_settings().get("web_port", 47801))
    if "--web" in extra[:-1]:
        port = int(extra[extra.index("--web") + 1])
    url = f"http://127.0.0.1:{port}/"
    with_game = "--with-game" in extra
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
    cmd = companion_command(extra)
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
