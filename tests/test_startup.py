"""Start-up in any order: the relay port, and taking it over from the mod's own server when the game was first."""
from __future__ import annotations

import socket
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from companion import takeover


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _wait_listening(port: int, seconds: float = 15.0) -> None:
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.3):
                return
        except OSError:
            time.sleep(0.1)
    raise AssertionError(f"nothing listening on {port}")


# like the mod's own server: an exclusive listening socket that keeps its clients' connections open
LISTENER = """import socket, sys, threading, time
port = int(sys.argv[sys.argv.index("--port") + 1])
s = socket.socket()
if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
    s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
s.bind(("127.0.0.1", port)); s.listen(4)
conns = []
def accept():
    while True:
        conns.append(s.accept()[0])
threading.Thread(target=accept, daemon=True).start()
time.sleep(120)
"""


def _spawn(script_path, port: int) -> subprocess.Popen:
    script_path.parent.mkdir(parents=True, exist_ok=True)
    script_path.write_text(LISTENER, encoding="utf-8")
    p = subprocess.Popen([sys.executable, "-u", str(script_path), "--port", str(port)],
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    _wait_listening(port)
    return p


# ---------------------------------------------------------------------- pieces
def test_relay_start_fails_cleanly_and_can_try_again():
    from companion.proxy import Proxy

    port = _free_port()
    holder = socket.socket()
    holder.bind(("127.0.0.1", port))
    holder.listen(1)  # the game's own mod server took the port first
    try:
        with pytest.raises(OSError):
            Proxy(port, _free_port(), lambda ex: None).start()
    finally:
        holder.close()
    p = Proxy(port, _free_port(), lambda ex: None)
    p.start()
    p.stop()


def test_listener_pid_from_netstat():
    text = """
活动连接

  协议  本地地址          外部地址        状态           PID
  TCP    127.0.0.1:47800        0.0.0.0:0              侦听           26432
  TCP    127.0.0.1:47800        127.0.0.1:56997        ESTABLISHED     26432
  TCP    127.0.0.1:56997        127.0.0.1:47800        ESTABLISHED     32676
  TCP    127.0.0.1:478001       0.0.0.0:0              LISTENING       11
"""
    assert takeover.listener_pid(47800, text) == 26432
    assert takeover.listener_pid(47801, text) is None


def test_only_the_mods_own_server_counts():
    d = r"d:\program files\steam\steamapps\common\Slay the Spire 2\mods\SpireAdvisor\server"
    mod = (r'"C:\Users\x\.spireadvisor\py311\python.exe" -X utf8 -u -B "D:\Program Files\Steam\steamapps\common'
           r'\Slay the Spire 2\mods\SpireAdvisor\server\advisor_server.py" --models-dir C:\m --port 47800 --device auto')
    assert takeover.is_mod_server(mod, d, 47800)
    assert not takeover.is_mod_server(mod.replace("--port 47800", "--port 47810"), d, 47800)  # the companion's
    assert not takeover.is_mod_server(mod.replace("advisor_server.py", "other.py"), d, 47800)
    assert not takeover.is_mod_server(mod, r"c:\elsewhere\server", 47800)
    assert not takeover.is_mod_server("", d, 47800)


# ---------------------------------------------------------------------- the whole take-over (real processes)
def test_takes_the_port_over_from_the_mods_own_server(tmp_path):
    from companion import main

    server_dir = tmp_path / "SpireAdvisor" / "server"
    port = _free_port()
    fake = _spawn(server_dir / "advisor_server.py", port)  # stands in for the mod's own server
    game = socket.create_connection(("127.0.0.1", port), timeout=5)  # the mod's client, connected to it
    app = SimpleNamespace(status="starting")
    try:
        proxy, why = main._listen(app, port, _free_port(), lambda ex: None, server_dir)
        assert proxy is not None and why == "" and app.status == "takeover"
        assert fake.wait(timeout=10) is not None  # stopped
        with pytest.raises(OSError):
            game.sendall(b"x" * 10)
            game.recv(1)  # the old connection is gone (reset or closed)
            raise OSError("closed")
        with socket.create_connection(("127.0.0.1", port), timeout=2):
            pass  # the mod reconnects: the companion listens in its place
        assert takeover.listener_pid(port) not in (None, fake.pid)
        proxy.stop()
    finally:
        game.close()
        if fake.poll() is None:
            fake.kill()


def test_never_stops_another_program(tmp_path):
    from companion import main

    port = _free_port()
    other = _spawn(tmp_path / "something" / "server.py", port)
    try:
        proxy, why = main._listen(SimpleNamespace(status="starting"), port, _free_port(), lambda ex: None,
                                  tmp_path / "SpireAdvisor" / "server", seconds=3)
        assert proxy is None and "another program" in why
        assert other.poll() is None  # still running
    finally:
        other.kill()


# ---------------------------------------------------------------------- started by the game
def test_the_relay_holds_early_connections_until_the_mod_server_is_up():
    import threading

    from companion.proxy import Proxy

    listen, upstream = _free_port(), _free_port()
    ready = threading.Event()
    p = Proxy(listen, upstream, lambda *a: None, ready=ready)
    p.start()
    try:
        c = socket.create_connection(("127.0.0.1", listen), timeout=5)  # the game connects early
        c.sendall(b"ping")
        time.sleep(0.5)
        up = socket.socket()
        up.bind(("127.0.0.1", upstream))
        up.listen(1)  # the mod's server comes up later
        ready.set()
        up.settimeout(5)
        conn, _ = up.accept()
        conn.settimeout(5)
        assert conn.recv(4) == b"ping"  # the early request goes through, nothing dropped
        conn.sendall(b"pong")
        c.settimeout(5)
        assert c.recv(4) == b"pong"
        for s in (c, conn, up):
            s.close()
    finally:
        p.stop()


def test_spireadvisors_port_check_is_answered_while_the_mod_server_loads():
    import json
    import threading

    from companion import wire
    from companion.proxy import Proxy

    listen, upstream = _free_port(), _free_port()
    ready = threading.Event()
    p = Proxy(listen, upstream, lambda *a: None, ready=ready)
    p.start()
    try:
        # SpireAdvisor 1.9's check: a hello that must be answered by an "advisor/" server within 0.45 s
        c = socket.create_connection(("127.0.0.1", listen), timeout=5)
        t0 = time.time()
        c.sendall(wire.encode_request({"op": "hello", "client": "SpireAdvisor/probe"}))
        c.settimeout(0.45)
        prefix, body = wire.read_message(c)
        assert time.time() - t0 < 0.45
        assert json.loads(body)["server"].startswith("advisor/")
        c.close()

        # the game's own hello isn't answered by the relay: it waits for the mod's server, unchanged
        g = socket.create_connection(("127.0.0.1", listen), timeout=5)
        hello = wire.encode_request({"op": "hello", "client": "SpireAdvisor/1.9.0"})
        g.sendall(hello)
        g.settimeout(0.6)
        with pytest.raises(socket.timeout):
            g.recv(1)
        up = socket.socket()
        up.bind(("127.0.0.1", upstream))
        up.listen(1)
        ready.set()
        up.settimeout(5)
        conn, _ = up.accept()
        conn.settimeout(5)
        assert wire.recv_exact(conn, len(hello)) == hello
        for s in (g, conn, up):
            s.close()
    finally:
        p.stop()


def _run_watch(w, start, end, running, in_touch=True, bye_at=0.0):
    """Tick once a second; returns (when it said to stop, why)."""
    for now in range(start, end):
        why = w.update(running, in_touch, bye_at, float(now))
        if why:
            return now, why
    return None, ""


def test_the_companion_stops_with_the_game():
    from companion.main import GameWatch

    # started by the game: right away after a goodbye, 15 s after a crash; an old goodbye doesn't count
    for bye_at, last in ((100.0, 103), (0.0, 116), (20.0, 116)):
        w = GameWatch(True, 0.0)
        assert _run_watch(w, 0, 100, True) == (None, "")
        when, why = _run_watch(w, 100, 200, False, False, bye_at)
        assert when == last and "closed" in why, (bye_at, when)
    # a hiccup in the game check isn't the game closing
    w = GameWatch(True, 0.0)
    _run_watch(w, 0, 100, True)
    assert _run_watch(w, 100, 110, False) == (None, "") and _run_watch(w, 110, 200, True) == (None, "")


def test_a_companion_started_by_hand_stops_with_the_game_too():
    from companion.main import GameWatch

    w = GameWatch(False, 0.0)
    assert _run_watch(w, 0, 300, False, False) == (None, "") and w.stop_at == w.WAIT_S  # waits for the game
    assert _run_watch(w, 300, 900, True) == (None, "") and w.stop_at is None
    when, why = _run_watch(w, 900, 1000, False, False, 900.0)
    assert when == 903 and "closed" in why
    # no game: it doesn't stay
    when, why = _run_watch(GameWatch(False, 0.0), 0, 5000, False, False)
    assert when == GameWatch.WAIT_S + 1 and "hasn't been started" in why


def test_the_companion_stops_when_the_mods_are_turned_off():
    from companion.main import GameWatch

    w = GameWatch(False, 0.0)
    assert _run_watch(w, 0, 200, True, False) == (None, "")  # the game is loading
    assert _run_watch(w, 200, 3000, True, True) == (None, "")
    when, why = _run_watch(w, 3000, 9000, True, False)
    assert when == 3000 + GameWatch.QUIET_S and "without SpireAdvisor" in why
    # the PC slept: the time asleep isn't time without the mods
    w = GameWatch(False, 0.0)
    w.update(True, True, 0.0, 1.0)
    assert w.update(True, False, 0.0, 50000.0) == ""


def test_the_game_check_finds_programs_and_does_not_leak():
    """1.2.0's helper made new ctypes types on every check, which ctypes keeps for good (230 MB a day)."""
    import os
    import tracemalloc

    from companion import gameproc

    if sys.platform != "win32":
        pytest.skip("Windows only")
    assert gameproc.pid_of("no such program.exe") == 0
    me = Path(sys.executable).name
    p = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], creationflags=0x08000000)
    try:
        assert gameproc.pid_of(me) > 0 and gameproc.pid_of(me.upper()) > 0
    finally:
        p.terminate()
        p.wait(10)
    assert os.getpid()
    tracemalloc.start()
    try:
        for _ in range(20):
            gameproc.game_running()
        before = tracemalloc.get_traced_memory()[0]
        for _ in range(200):
            gameproc.game_running()
        grown = tracemalloc.get_traced_memory()[0] - before
    finally:
        tracemalloc.stop()
    assert grown < 200 * 100, f"{grown} bytes over 200 checks"  # the old one: about 1.6 MB


def test_the_launcher_when_the_game_starts_it(monkeypatch, capsys):
    sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[1]))
    import launch

    monkeypatch.setattr(launch, "_settings", lambda: {"web_port": 1})
    monkeypatch.setattr(launch, "_port_open", lambda port: True)
    monkeypatch.setattr(launch, "pick_python", lambda wait=False: (Path(sys.executable), []))
    assert launch.main(["--with-game", "--dry-run"]) == 0
    assert "would leave it" in capsys.readouterr().out  # already running: no second one, no page
    monkeypatch.setattr(launch, "_port_open", lambda port: False)
    assert launch.main(["--with-game", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "would start" in out and "--with-game" in out


def test_the_launcher_does_not_start_after_the_game_has_closed(monkeypatch):
    """SpireAdvisor's first start can take minutes to set up its Python: the game may be closed by then."""
    import launch

    notes = []
    monkeypatch.setattr(launch, "note", notes.append)
    monkeypatch.setattr(launch, "_move_old_data", lambda: None)
    monkeypatch.setattr(launch, "_settings", lambda: {"web_port": 1})
    monkeypatch.setattr(launch, "_port_open", lambda port: False)
    monkeypatch.setattr(launch, "game_running", lambda: False)
    monkeypatch.setattr(launch, "usable", lambda py: "still being set up")
    monkeypatch.setattr(launch, "_tell", lambda msg: pytest.fail("no message box for a closed game"))
    monkeypatch.setattr(launch.subprocess, "Popen", lambda *a, **k: pytest.fail("started without the game"))
    assert launch.main(["--with-game"]) == 0
    assert any("closed meanwhile" in n for n in notes)
    # what 1.2.0 set to start with Windows ends at once
    notes.clear()
    assert launch.main(["--watch"]) == 0 and not notes


def test_the_launcher_picks_a_python_that_can_run_the_companion(monkeypatch):
    import launch

    own, theirs = Path("C:/own/python.exe"), Path("C:/spireadvisor/python.exe")
    paths = launch._paths()
    monkeypatch.setattr(paths, "python_choices", lambda: [own, theirs])
    monkeypatch.setattr(launch, "usable", lambda py: "" if py == theirs else f"{py} can't import PyTorch")
    py, why = launch.pick_python()
    assert py == theirs and why == [f"{own} can't import PyTorch"]
    monkeypatch.setattr(launch, "usable", lambda py: "no")
    assert launch.pick_python() == (None, ["no", "no"])
    monkeypatch.setattr(paths, "python_choices", lambda: [])
    py, why = launch.pick_python()
    assert py is None and "start the game once" in why[0]


def test_the_check_and_start_commands_run(tmp_path):
    import subprocess

    import launch

    assert launch.usable(Path(sys.executable)) == ""  # the test Python has PyTorch and numpy
    assert "didn't run" in launch.usable(tmp_path / "missing.exe")
    # the start command puts the program folder on the path itself, as SpireAdvisor's portable Python needs
    cmd = launch.companion_command(["--help"], Path(sys.executable))
    cmd[0] = sys.executable  # with a console, to read what it prints
    env = {k: v for k, v in __import__("os").environ.items() if k != "PYTHONPATH"}
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120, cwd=tmp_path, env=env)
    assert r.returncode == 0 and "--with-game" in r.stdout


def _fake_builds(tmp_path, monkeypatch, b):
    """Stand-ins for the two builds of the bridge: the GitHub one refers to Process (it starts the companion),
    the Workshop one doesn't."""
    full_dll, box_dll = tmp_path / "out" / "full.dll", tmp_path / "out" / "box.dll"
    full_dll.parent.mkdir(exist_ok=True)
    full_dll.write_bytes(b"MZ\x00Process\x00ProcessStartInfo\x00")
    box_dll.write_bytes(b"MZ\x00Box\x00")
    monkeypatch.setattr(b, "build", lambda game, out, box=False: box_dll if box else full_dll)
    return full_dll, box_dll


def test_the_workshop_folder(tmp_path, monkeypatch):
    """What Mega Crit's uploader takes: content, workshop.json and image.png. The content is the box only:
    Mega Crit's review turns down mods that start programs or ship code other than C# and GDScript."""
    import json

    import install

    b = install._bridge()
    _fake_builds(tmp_path, monkeypatch, b)
    out = tmp_path / "upload"
    out.mkdir()
    (out / "old.txt").write_text("x", encoding="utf-8")
    install.make_workshop(out, tmp_path)
    content = out / "content"
    assert {p.name for p in content.iterdir()} == {f"{install.NAME}.dll", f"{install.NAME}.json", "LICENSE"}
    assert b.scan(content / f"{install.NAME}.dll") == []  # the build that starts nothing
    man = json.loads((content / f"{install.NAME}.json").read_text(encoding="utf-8"))
    assert man["id"] == install.NAME and man["version"] == install.version() and "add-on" in man["description"]
    assert not (out / "old.txt").exists()
    assert 0 < (out / "image.png").stat().st_size < 1024 * 1024
    cfg = json.loads((out / "workshop.json").read_text(encoding="utf-8"))
    assert cfg["visibility"] == "private"  # never public by accident on the first upload
    assert cfg["dependencies"] == []  # SpireAdvisor comes from its GitHub releases, not the Workshop
    assert cfg["changeNote"].startswith(f"v{install.version()}")
    d = cfg["description"]
    assert "[h1]SpireAdvisor Companion[/h1]" in d and "中文简介" in d and len(d.encode("utf-8")) < 8000
    assert "3845124339" not in d and d.count("github.com/YuuLuo/spire-advisor/releases") == 4
    assert d.count("Install add-on.cmd") == 2 and d.count("SpireAdvisorCompanion-Addon") == 2  # both languages

    # after the first upload the uploader's files stay, and Steam's visibility setting is left alone
    (out / "mod_id.txt").write_text("123", encoding="utf-8")
    (content / "launch.py").write_text("x", encoding="utf-8")  # left from an earlier version's upload
    install.make_workshop(out, tmp_path)
    assert (out / "mod_id.txt").read_text(encoding="utf-8") == "123"
    assert "visibility" not in json.loads((out / "workshop.json").read_text(encoding="utf-8"))
    assert not (content / "launch.py").exists()


def test_the_workshop_build_starts_nothing():
    """Both builds of the bridge, compiled against the installed game: the Workshop one refers to nothing Mega
    Crit's review turns down (starting programs, native code, loading code); the GitHub one starts the companion."""
    import tempfile

    import install

    b = install._bridge()
    game = b.game_dir()
    if game is None or b.csc_path() is None:
        pytest.skip("the game or the C# compiler isn't installed")
    with tempfile.TemporaryDirectory() as tmp:
        box = b.build(game, Path(tmp) / "box", box=True)
        full = b.build(game, Path(tmp) / "full")
        assert b.scan(box) == []
        assert "Process" in b.scan(full)


def test_the_bridge_is_rebuilt_after_a_game_update(tmp_path):
    import os

    import install

    b = install._bridge()
    data = tmp_path / "data_sts2_windows_x86_64"
    data.mkdir()
    ref = data / "sts2.dll"
    ref.write_bytes(b"MZ")
    dll = tmp_path / f"{b.NAME}.dll"
    dll.write_bytes(b"MZ")
    newest = max(f.stat().st_mtime for f in b.sources())
    os.utime(ref, (newest, newest))
    os.utime(dll, (newest + 10, newest + 10))
    assert b.up_to_date(dll, tmp_path)
    os.utime(ref, (newest + 20, newest + 20))  # Steam updated the game
    assert not b.up_to_date(dll, tmp_path) and b.up_to_date(dll)


def test_the_drop_in_folder(tmp_path, monkeypatch):
    import zipfile

    import install

    b = install._bridge()
    _fake_builds(tmp_path, monkeypatch, b)
    dest = tmp_path / "mods" / install.NAME
    dest.mkdir(parents=True)
    (dest / "companion.cfg").write_text("old", encoding="utf-8")  # an earlier version's file: removed
    assert install.assemble(dest, tmp_path) > 10
    names = {p.name for p in dest.iterdir()}
    assert {"companion", "whatif", "launch.py", f"{b.NAME}.dll", f"{b.NAME}.json", "README.md", "LICENSE",
            "setup-python.cmd", "uninstall.cmd"} <= names and "companion.cfg" not in names
    assert "bridge" not in names and "tests" not in names and "install.py" not in names
    assert not list(dest.rglob("__pycache__")) and not (dest / "settings.local.json").exists()
    assert "Process" in b.scan(dest / f"{b.NAME}.dll")  # the build that starts the companion
    # up to date: nothing copied or built again (the running game may have the dll loaded)
    real_build = b.build
    monkeypatch.setattr(b, "build", lambda game, out, box=False: (_ for _ in ()).throw(AssertionError("rebuilt")))
    assert install.assemble(dest, tmp_path) == 0
    # the release zips: the one folder, to unzip into the game's mods; and the add-on, for the Workshop's box
    monkeypatch.setattr(b, "build", real_build)
    monkeypatch.setattr(b, "up_to_date", lambda dll, game=None: False)
    full, add = install.make_zip(tmp_path / "dist", tmp_path)
    assert full.name == f"{install.NAME}-{install.version()}.zip"
    with zipfile.ZipFile(full) as f:
        tops = {n.split("/")[0] for n in f.namelist()}
        assert tops == {install.NAME} and f"{install.NAME}/launch.py" in f.namelist()
    assert add.name == f"{install.NAME}-Addon-{install.version()}.zip"
    with zipfile.ZipFile(add) as f:
        names = f.namelist()
        top = f"{install.NAME}-Addon"
        assert {n.split("/")[0] for n in names} == {top}
        for want in ("Install add-on.cmd", "Uninstall add-on.cmd", "addon.py", "launch.py", "setup-python.cmd",
                     "README.md", "companion/main.py", "whatif/runner.py"):
            assert f"{top}/{want}" in names, want
        assert not [n for n in names if n.endswith(".dll") or "__pycache__" in n or n.endswith(".pyc")]


def test_the_add_on_installer(tmp_path, monkeypatch):
    import addon

    key = r"Software\SpireAdvisorCompanionTest\Run"
    monkeypatch.setattr(addon, "RUN_KEY", key)
    monkeypatch.setattr(addon, "START_MENU", tmp_path / "Start Menu")
    monkeypatch.setattr(addon, "game_running", lambda: False)
    monkeypatch.setattr(addon, "pick_pythonw", lambda: Path(sys.executable))
    monkeypatch.setattr(addon, "helper_pid", lambda: 0)

    def old_helper():  # as 1.2.0 left it
        import winreg

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key) as k:
            winreg.SetValueEx(k, addon.RUN_NAME, 0, winreg.REG_SZ, 'pythonw.exe -B launch.py --watch')

    folder = tmp_path / "addon"
    try:
        old_helper()
        assert "--watch" in addon.autostart()
        done = addon.install(folder=folder)
        assert (folder / "launch.py").is_file() and (folder / "companion" / "main.py").is_file()
        assert (folder / "Install add-on.cmd").is_file() and not list(folder.rglob("__pycache__"))
        assert addon.autostart() == "" and any("starts with Windows any more" in d for d in done)
        assert (tmp_path / "Start Menu" / addon.SHORTCUT).is_file()
        # again: nothing starts with Windows, and there is nothing left to take out
        assert not [d for d in addon.install(folder=folder) if "Windows" in d] and addon.autostart() == ""
        # nothing runs while the game is open (the companion may be running from the folder)
        monkeypatch.setattr(addon, "game_running", lambda: True)
        with pytest.raises(SystemExit):
            addon.install(folder=folder)
        monkeypatch.setattr(addon, "game_running", lambda: False)
        old_helper()
        addon.uninstall(folder=folder)
        assert addon.autostart() == "" and not folder.exists()
        assert not (tmp_path / "Start Menu" / addon.SHORTCUT).exists()
    finally:
        import winreg

        for k in (key, r"Software\SpireAdvisorCompanionTest"):
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, k)
            except OSError:
                pass


def test_settings_live_in_the_data_folder(tmp_path, monkeypatch):
    from companion import paths

    monkeypatch.setattr(paths, "companion_data_dir", lambda: tmp_path / "data")
    (tmp_path / "data").mkdir()
    monkeypatch.setattr(paths, "home_dir", lambda: tmp_path / "home")
    (tmp_path / "home" / "app").mkdir(parents=True)
    (tmp_path / "home" / "app" / paths.SETTINGS_FILE).write_text('{"language": "zh"}', encoding="utf-8")
    f = paths.settings_file()  # carried over from the earlier install once
    assert f == tmp_path / "data" / paths.SETTINGS_FILE and "zh" in f.read_text(encoding="utf-8")
    f.write_text("{}", encoding="utf-8")
    assert paths.settings_file().read_text(encoding="utf-8") == "{}"  # not again
    assert paths.recordings_dir() == tmp_path / "data" / "recordings"


def test_the_game_check_answers_in_utf8_mode():
    """Python's UTF-8 mode is the companion's. (Until 1.2.1 it asked tasklist, whose answer in the console's code
    page, GBK on Chinese Windows, once crashed the companion at the end of every game.)"""
    if sys.platform != "win32":
        pytest.skip("Windows only")
    root = Path(__file__).resolve().parents[1]
    for code in ("from companion import gameproc; print(gameproc.game_running())",
                 "import addon; print(addon.game_running())"):
        r = subprocess.run([sys.executable, "-X", "utf8", "-B", "-c", code], cwd=root, capture_output=True,
                           timeout=60)
        assert r.returncode == 0 and r.stdout.strip() in (b"True", b"False"), (code, r.stderr[-300:])
