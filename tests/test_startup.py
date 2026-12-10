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


def test_a_game_started_companion_stops_with_the_game():
    from companion.main import _closed_long_enough

    bye = SimpleNamespace(bye_at=100.0)
    assert not _closed_long_enough(101.0, bye, now=102.5)
    assert _closed_long_enough(101.0, bye, now=103.5)  # it said goodbye: stop right away
    assert not _closed_long_enough(101.0, SimpleNamespace(bye_at=0.0), now=110.0)  # a crash: wait 15 s
    assert _closed_long_enough(101.0, None, now=117.0)
    assert not _closed_long_enough(500.0, bye, now=510.0)  # an old goodbye doesn't count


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


def test_the_drop_in_folder(tmp_path, monkeypatch):
    import zipfile

    import install

    b = install._bridge()
    fake = tmp_path / "out" / f"{b.NAME}.dll"
    fake.parent.mkdir()
    fake.write_bytes(b"MZ")
    monkeypatch.setattr(b, "build", lambda game, out: fake)
    dest = tmp_path / "mods" / install.NAME
    dest.mkdir(parents=True)
    (dest / "companion.cfg").write_text("old", encoding="utf-8")  # an earlier version's file: removed
    assert install.assemble(dest, tmp_path) > 10
    names = {p.name for p in dest.iterdir()}
    assert {"companion", "whatif", "launch.py", f"{b.NAME}.dll", f"{b.NAME}.json", "README.md", "LICENSE",
            "setup-python.cmd", "uninstall.cmd"} <= names and "companion.cfg" not in names
    assert "bridge" not in names and "tests" not in names and "install.py" not in names
    assert not list(dest.rglob("__pycache__")) and not (dest / "settings.local.json").exists()
    # up to date: nothing copied or built again (the running game may have the dll loaded)
    monkeypatch.setattr(b, "build", lambda game, out: (_ for _ in ()).throw(AssertionError("rebuilt")))
    assert install.assemble(dest, tmp_path) == 0
    # the release zip holds the one folder, to unzip into the game's mods
    monkeypatch.setattr(b, "up_to_date", lambda dll: False)
    monkeypatch.setattr(b, "build", lambda game, out: fake)
    z = install.make_zip(tmp_path / "dist", tmp_path)
    assert z.name == f"{install.NAME}-{install.version()}.zip"
    with zipfile.ZipFile(z) as f:
        tops = {n.split("/")[0] for n in f.namelist()}
        assert tops == {install.NAME} and f"{install.NAME}/launch.py" in f.namelist()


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
