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

``--watch`` is the add-on's helper (addon.py starts it with Windows): the Steam Workshop's box may not start
programs, so this does it instead. It checks every few seconds whether the game runs; while it does and the
companion doesn't, it listens on the bridge port for the box's hello, answers it (so the box doesn't show its
note about the missing add-on), then starts the companion for that game as the GitHub bridge would
(``--with-game``), once per game. While the game is closed it holds no port, so the
companion can be started by hand as usual. One helper runs at a time.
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
GAME_EXE = "SlayTheSpire2.exe"
WATCH_POLL_S = 3.0  # the helper looks for the game this often (and listens this long for the box at a time)
WATCH_MUTEX = "Local\\SpireAdvisorCompanion.watch"
WATCH_PID = "watch.pid"  # in the data folder: the helper's process id, for addon.py to stop it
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
    start time to set up its Python)."""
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
        if time.time() >= end:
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


# ---------------------------------------------------------------------- the add-on's helper (--watch)
def _kernel32():
    import ctypes
    from ctypes import wintypes

    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    k.OpenProcess.restype = wintypes.HANDLE
    k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                             ctypes.POINTER(wintypes.DWORD)]
    k.CreateMutexW.restype = wintypes.HANDLE
    k.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    return k


def game_pid(exe: str = GAME_EXE) -> int:
    """The process id of the running game, 0 if it isn't running."""
    import ctypes
    from ctypes import wintypes

    class Entry(ctypes.Structure):  # PROCESSENTRY32W
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                    ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                    ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_wchar * 260)]

    k = _kernel32()
    k.Process32FirstW.argtypes = k.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
    snap = k.CreateToolhelp32Snapshot(2, 0)  # TH32CS_SNAPPROCESS
    if not snap or snap == ctypes.c_void_p(-1).value:
        return 0
    try:
        e = Entry()
        e.dwSize = ctypes.sizeof(Entry)
        ok = k.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            if e.szExeFile.lower() == exe.lower():
                return int(e.th32ProcessID)
            ok = k.Process32NextW(snap, ctypes.byref(e))
    finally:
        k.CloseHandle(snap)
    return 0


def game_dir_of(pid: int) -> str:
    """The folder of the program running as ``pid`` ("" if it can't be read)."""
    import ctypes
    from ctypes import wintypes

    k = _kernel32()
    h = k.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(32768)
        n = wintypes.DWORD(len(buf))
        if not k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
            return ""
        return str(Path(buf.value).parent)
    finally:
        k.CloseHandle(h)


def listen_for_box(port: int, wait_s: float) -> int:
    """Listen on the bridge port for up to ``wait_s`` for the box's hello (``{"pid": <game>, ...}``) and answer it
    the way the companion does when it has no box yet ("SACK 0"), so the box knows the add-on is here and shows
    no note about it; the game's process id, or 0 (also when the port is taken: then the companion has it)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        s.bind(("127.0.0.1", port))
    except OSError:
        s.close()
        time.sleep(wait_s)
        return 0
    try:
        end = time.time() + wait_s
        while True:
            left = end - time.time()
            if left <= 0:
                return 0
            s.settimeout(left)
            try:
                data, addr = s.recvfrom(65535)
            except socket.timeout:
                return 0
            except OSError:
                continue
            try:
                msg = json.loads(data.decode("utf-8"))
                pid = int(msg.get("pid") or 0) if isinstance(msg, dict) and not msg.get("bye") else 0
            except (ValueError, TypeError, AttributeError):
                continue
            if pid > 0:
                try:
                    s.sendto(b"SACK 0\n", addr)
                except OSError:
                    pass
                return pid
    finally:
        s.close()


def start_for_game(pid: int, game_dir: str) -> None:
    """Start the companion for the game running as ``pid``, as the GitHub bridge does."""
    cmd = [str(_paths().windowless(Path(sys.executable))), "-B", str(HERE / "launch.py"), "--with-game"]
    if game_dir:
        cmd += ["--game-dir", game_dir]
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(cmd, cwd=str(HERE), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, creationflags=flags, close_fds=True)
    note(f"the box said hello from the game (pid {pid}, {game_dir or 'folder unknown'}): starting the companion")


def watch(bridge_port: int, web_port: int, rounds: int | None = None, find_game=game_pid, listen=listen_for_box,
          start=start_for_game, running=None, sleep=time.sleep, poll_s: float = WATCH_POLL_S) -> None:
    """The helper's loop (``rounds``: stop after that many, for tests). Once per game: the companion isn't
    started again for a game it was started for, so quitting it on the page keeps it off until the next game."""
    running = running or _port_open
    done: set[int] = set()
    n = 0
    while rounds is None or n < rounds:
        n += 1
        pid = find_game()
        if not pid:
            done.clear()
            sleep(poll_s)
            continue
        if pid in done or running(web_port):
            sleep(poll_s)
            continue
        hello = listen(bridge_port, poll_s)  # the game runs and the companion doesn't: wait for the box
        if not hello:
            continue
        done.update((pid, hello))
        start(hello, game_dir_of(hello))


def _one_helper():
    """Hold the helper's lock; None if another helper has it."""
    import ctypes

    k = _kernel32()
    h = k.CreateMutexW(None, False, WATCH_MUTEX)
    if not h or ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        return None
    return h


def watch_main() -> int:
    lock = _one_helper()
    if lock is None:
        return 0  # one is running already
    pid_file = _data_dir() / WATCH_PID
    try:
        pid_file.write_text(str(os.getpid()), encoding="ascii")
    except OSError:
        pass
    settings = _settings()
    bridge_port, web_port = int(settings.get("bridge_port", 47802)), int(settings.get("web_port", 47801))
    note(f"the add-on's helper is waiting for the game (pid {os.getpid()})")
    try:
        watch(bridge_port, web_port)
    finally:
        try:
            if pid_file.read_text(encoding="ascii").strip() == str(os.getpid()):
                pid_file.unlink()
        except OSError:
            pass
    return 0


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
        return watch_main()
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
