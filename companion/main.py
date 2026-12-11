"""SpireAdvisor Companion: entry point.

Starts the mod's own server on a side port and sits between the mod and that server as a transparent proxy.
From the decisions it sees, it draws an overlay on top of the game: the route plan on the map, the reasons for
card rewards, events and card choices, and a deck check when the deck view is opened (``auto``, ``overlay``;
our bridge mod says which screens are open, ``bridge``). A local page holds the settings.
The game and the companion start in any order (``takeover``); the companion never opens the game and keeps
running when the game closes, so a reopened game uses it again.
"""
from __future__ import annotations

import argparse
import logging
import os
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Any

from . import paths, takeover, wire
from .auto import Auto
from .bridge import Bridge
from .modserver import ModServer
from .proxy import Proxy
from .gamebox import GameBox
from .overlay import Overlay, blocks
from .gamelog import GameLog, move_old_runs
from .recorder import Exchange, Recorder
from .settings import Settings
from .web import WebServer

log = logging.getLogger("companion")
GAME_EXE = "SlayTheSpire2.exe"
# SpireAdvisor versions this companion was tested with; others get a warning on the page (a mod update
# can change the frame format, which may make Compare / Why? fail; the advice in the game is unaffected).
TESTED_MOD_VERSIONS = ("1.7.4", "1.9.0")
BRIDGE_TRIES = 20  # 10 s


class GameIdle:
    """How long the game has gone without a connection to the companion."""

    def __init__(self, now: float | None = None) -> None:
        self.since: float | None = time.time() if now is None else now

    def update(self, connected: bool, now: float | None = None) -> float:
        now = time.time() if now is None else now
        if connected:
            self.since = None
            return 0.0
        if self.since is None:
            self.since = now
        return now - self.since


def last_model_file() -> Path:
    """Remembers the model file loaded last time; the next start preloads it at once."""
    return paths.companion_data_dir() / "last_model.txt"


class App:
    def __init__(self, settings: Settings, inst: paths.ModInstall, recorder: Recorder,
                 modserver: ModServer | None, proxy: Proxy | None) -> None:
        self.settings = settings
        self.inst = inst
        self.recorder = recorder
        self.modserver = modserver
        self.proxy = proxy
        self.link: Any = None
        self.link_error = ""
        self.engine: Any = None
        self.engine_error = ""
        self._engine_lock = threading.Lock()
        self._code_stamp: tuple | None = None
        self._preloading = False
        self._state_cache: tuple[tuple[int, str], dict] | None = None
        # start-up progress shown on the page: starting | takeover | ready | error
        self.status = "starting"
        self.with_game = False  # started by the game (its bridge mod): stops when the game closes
        self.url = ""  # the settings page
        self.status_detail = ""
        self.quit = threading.Event()  # set by the page's stop button
        self.stop_at: float | None = None  # when the companion will stop because nothing uses it
        self.last_use = 0.0  # last time the page was open: counts as use for the idle stop
        self.bridge: Bridge | None = None
        self.auto: Auto | None = None
        self.overlay: Overlay | None = None
        self.gamebox: GameBox | None = None
        self.gamelog: GameLog | None = None
        try:
            from whatif.modlink import ModLink

            self.link = ModLink(inst.server_dir, inst.vocab_dir, inst.version)
        except Exception as e:  # the page still shows raw rows without labels
            self.link_error = f"{type(e).__name__}: {e}"
            log.exception("could not load the mod's Python package")

    # ------------------------------------------------------------------ analysis engine (lazy, GPU)
    def get_engine(self) -> Any:
        """The analysis engine, rebuilt when the what-if code changes on disk (no companion restart needed).

        A failure is not remembered: the next click tries again.
        """
        with self._engine_lock:
            self._reload_if_changed()
            if self.engine is None:
                try:
                    from whatif.engine import Engine

                    self.engine = Engine(self.link, self.inst)
                    self.engine_error = ""
                except Exception as e:
                    self.engine_error = f"{type(e).__name__}: {e}"
                    log.exception("analysis engine unavailable")
                    raise RuntimeError(self.engine_error) from e
            return self.engine

    def preload(self, mf: str | None = None) -> None:
        """Load the analysis engine and a model onto the GPU ahead of the first click.

        ``mf`` defaults to the model of the latest decision, else the one loaded last time. Runs in the
        background; it only loads weights (no model is run). The file name is remembered so the next start
        can load it at once.
        """
        if mf is None:
            ex = self.recorder.latest()
            mf = (ex.reply or {}).get("model_file") if ex is not None else None
        if mf is None:
            try:
                mf = last_model_file().read_text(encoding="utf-8").strip() or None
            except OSError:
                mf = None
        if not mf or self._preloading:
            return
        eng = self.engine
        if eng is not None and getattr(eng.runner, "model_file", "") == mf:
            return
        self._preloading = True

        def run() -> None:
            try:
                self.get_engine().runner.model_for(mf)
                log.info("preloaded %s", mf)
                try:
                    last_model_file().write_text(mf, encoding="utf-8")
                except OSError:
                    pass
            except Exception:
                log.exception("preload failed")
            finally:
                self._preloading = False

        threading.Thread(target=run, name="preload", daemon=True).start()

    def _reload_if_changed(self) -> None:
        stamp = _code_stamp()
        if stamp != self._code_stamp:
            if self._code_stamp is not None:
                log.info("what-if code changed; reloading")
                _forget_whatif_modules()
                self._state_cache = None
                self.engine = None
                self.engine_error = ""
                if self.auto is not None:
                    self.auto.forget()
            self._code_stamp = stamp

    # ------------------------------------------------------------------ API
    def release_model(self) -> None:
        """Free the GPU while the game is closed; the model loads again with the next decision."""
        with self._engine_lock:
            if self.engine is None:
                return
            self.engine = None
        import gc

        gc.collect()
        torch = sys.modules.get("torch")
        if torch is not None and torch.cuda.is_available():
            torch.cuda.empty_cache()
        say("The game has been closed for a while; the model is released from the GPU until it returns.")

    def should_stop(self) -> str:
        """Why the companion should stop ("" = keep going): the page's stop button."""
        return "Stopped from the page." if self.quit.is_set() else ""

    def in_use(self) -> bool:
        """The settings page was open in the last few minutes."""
        return time.time() - self.last_use < 300

    def api_state(self, query: dict | None = None) -> dict:
        self.last_use = time.time()
        lang = str(self.settings.get("language"))
        if self._engine_lock.acquire(blocking=False):  # skip the check while an analysis is running
            try:
                self._reload_if_changed()
            finally:
                self._engine_lock.release()
        out: dict[str, Any] = {
            "companion": {
                "status": self.status,
                "status_detail": self.status_detail,
                "stop_in": (max(0, round(self.stop_at - time.time())) if self.stop_at else None),
                "mod_version": self.inst.version,
                "mod_tested": self.inst.version in TESTED_MOD_VERSIONS,
                "mod_source": self.inst.source,
                "mod_server": "running" if (self.modserver and self.modserver.alive()) else "stopped",
                "game_connected": bool(self.proxy and self.proxy.connections_open > 0),
                "exchanges": self.recorder.n_exchanges,
                "recording": self.recorder.recording,
                "recording_file": str(self.recorder.file_path or ""),
                "logs_dir": str(self.gamelog.folder) if self.gamelog is not None else "",
                "labels_error": self.link_error,
                "engine": self._engine_status(),
                "engine_device": getattr(self.engine, "device_name", ""),
                "with_game": self.with_game,
            },
            "settings": self.settings.public(),
            "decision": None,
            "overlay": self._overlay_status(),
            "panel": [],
        }
        if self.auto is not None:
            try:
                out["panel"] = blocks(self.auto.panel(), self.settings)
            except Exception as e:  # noqa: BLE001
                out["panel"] = [{"t": "text", "text": f"{type(e).__name__}: {e}", "style": "muted"}]
        ex = self.recorder.latest()
        if ex is not None:
            out["decision"] = self._decision(ex, lang)
        return out

    def _overlay_status(self) -> dict:
        b, o, a, g = self.bridge, self.overlay, self.auto, self.gamebox
        return {
            "bridge": bool(b is not None and b.alive),
            "bridge_ever": bool(b is not None and b.messages > 0),
            "screens": sorted(b.open_screens()) if b is not None else [],
            "shown": bool((o is not None and o.shown) or (g is not None and g.active)),
            "in_game": bool(g is not None and g.active),
            # the window's problem matters only when the mod doesn't draw the box
            "error": ("" if g is not None and g.active else
                      "; ".join(x for x in ((g.error if g is not None else ""), (o.error if o is not None else "")) if x)),
            "busy": (a.busy[0] if (a is not None and a.busy) else ""),
        }

    def brief(self) -> dict:
        """What the overlay's header shows (cheap: asked several times a second)."""
        b = self.bridge
        return {"status": self.status, "detail": self.status_detail, "mod_version": self.inst.version,
                "engine": self._engine_status(), "device": getattr(self.engine, "device_name", ""),
                "model": getattr(getattr(self.engine, "runner", None), "model_file", "") or "",
                "bridge": bool(b is not None and b.alive)}

    def _engine_status(self) -> str:
        """ready (model on the GPU) | loading | not loaded | error: ..."""
        runner = getattr(self.engine, "runner", None)
        if runner is not None and getattr(runner, "model", None) is not None:
            return "ready"
        if self._preloading:
            return "loading"
        if self.engine_error:
            return "error: " + self.engine_error
        return "not loaded"

    def _decision(self, ex: Exchange, lang: str) -> dict:
        key = (ex.seq, lang)
        if self._state_cache and self._state_cache[0] == key:
            return self._state_cache[1]
        rep = ex.reply or {}
        dec: dict[str, Any] = {
            "seq": ex.seq, "time": ex.t_reply, "game": ex.game, "peek": bool(ex.header.get("peek")),
            "pwin": rep.get("pwin"), "value": rep.get("value"), "floors_pred": rep.get("floors_pred"),
            "hp_pred": rep.get("hp_pred"), "model": rep.get("model"), "options": [],
        }
        frame = None
        if self.link is not None:
            try:
                from whatif import labels

                frame = self.link.parse(ex.frame)
                dec.update(labels.summary(self.link, frame, lang))
            except Exception as e:
                dec["parse_error"] = f"{type(e).__name__}: {e}"
                frame = None
        for a in rep.get("actions", []):
            if a.get("banned"):
                continue
            row = int(a.get("row", -1))
            label = f"#{row}"
            if frame is not None:
                try:
                    from whatif import labels

                    label = labels.action_label(self.link, frame, row, lang)
                except Exception:
                    pass
            dec["options"].append({"row": row, "label": label, "prob": a.get("prob", 0.0)})
        try:
            from whatif.engine import screen_panel

            dec["panel"] = screen_panel(dec.get("kind", ""), dec.get("kind_sub", 0), bool(dec.get("in_combat")))
        except Exception:
            dec["panel"] = None
        self._state_cache = (key, dec)
        return dec

    def api_quit(self, body: dict) -> dict:
        log.info("stop requested from the page")
        self.quit.set()
        return {"ok": True}

    def api_settings_get(self, query: dict | None = None) -> dict:
        return self.settings.public()

    def api_settings_post(self, body: dict) -> dict:
        return self.change_settings(body)

    def change_settings(self, changes: dict) -> dict:
        """From the page or the overlay's own settings."""
        pub = self.settings.update(changes)
        if self.gamelog is not None and "logs_keep" in changes:
            self.gamelog.set_keep(int(pub["logs_keep"]))
        self._state_cache = None
        if self.auto is not None:
            self.auto.poke()
        return pub

def _code_stamp() -> tuple:
    """Modification times of the what-if code (whatif/**/*.py)."""
    root = paths.project_dir() / "whatif"
    return tuple(sorted((str(p.relative_to(root)), p.stat().st_mtime_ns) for p in root.rglob("*.py")))


def _forget_whatif_modules() -> None:
    """Drop the loaded what-if modules so the next import reads the new code.

    ``whatif`` itself and ``whatif.modlink`` stay: the App holds the ModLink (the mod's package).
    """
    for name in [n for n in sys.modules if n.startswith("whatif.")]:
        if name != "whatif.modlink":
            del sys.modules[name]


def _closed_long_enough(gone_since: float, bridge: Any, now: float | None = None) -> bool:
    """For a companion the game started: has the game been gone long enough to stop? Right away when the game
    said goodbye (it closed normally), otherwise (a crash, an old bridge) after 15 s."""
    now = time.time() if now is None else now
    bye = float(getattr(bridge, "bye_at", 0.0) or 0.0) if bridge is not None else 0.0
    grace = 2.0 if bye and gone_since - bye < 60 else 15.0
    return now - gone_since > grace


def _game_running() -> bool:
    # As bytes: tasklist answers in the console's code page (GBK on Chinese Windows: its "no tasks" message
    # isn't UTF-8, which Python's UTF-8 mode would fail to read); the game's name is plain ASCII either way.
    try:
        out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {GAME_EXE}", "/NH"], capture_output=True,
                             timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return False
    return GAME_EXE.lower().encode("ascii") in (out.stdout or b"").lower()


def _setup_logging() -> Path:
    logf = paths.companion_data_dir() / "companion.log"
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                        handlers=[logging.FileHandler(logf, encoding="utf-8")])
    return logf


def say(msg: str) -> None:
    log.info("%s", msg)
    if sys.stdout is not None:  # no console under pythonw
        try:
            print(msg, flush=True)
        except OSError:
            pass


def _wait(app: App, seconds: float) -> str:
    """Sleep up to ``seconds``; returns why to stop if that came up meanwhile."""
    deadline = time.time() + seconds
    while True:
        why = app.should_stop()
        left = deadline - time.time()
        if why or left <= 0:
            return why
        app.quit.wait(min(1.0, left))


def _listen(app: App, listen: int, upstream: int, submit: Any, server_dir: Path,
            seconds: float = 20.0, ready: threading.Event | None = None) -> tuple[Proxy | None, str]:
    """Listen on the mod's port. If the game was started first, its mod's own server holds the port: stop
    that server (only that one, see ``takeover``) and listen in its place; the mod reconnects to the
    companion. Returns (proxy, "") or (None, why the port can't be used)."""
    deadline = time.time() + seconds
    stopped: set[int] = set()
    err: OSError | None = None
    while True:
        proxy = Proxy(listen, upstream, submit, ready=ready)
        try:
            proxy.start()
            if stopped:
                say(f"Listening on port {listen} in place of the mod's own server; the game reconnects by itself.")
            return proxy, ""
        except OSError as e:
            err = e
        pid = takeover.listener_pid(listen)
        if pid is not None and pid not in stopped:
            cmd = takeover.command_line(pid)
            if not takeover.is_mod_server(cmd, server_dir, listen):
                return None, (f"Port {listen} is used by another program (process {pid}: {cmd[:160] or '?'}). "
                              "Close it, then start the companion again.")
            app.status = "takeover"
            say(f"The game's own advisor server is on port {listen} (the game was started first); taking the "
                "port over. The game keeps running.")
            try:
                takeover.stop(pid)
            except OSError as e:
                log.warning("could not stop the mod's own server (pid %d): %s", pid, e)
            stopped.add(pid)
        if time.time() > deadline:
            return None, f"Could not listen on port {listen}: {err}"
        time.sleep(0.05)


def _linger_on_error(app: App, msg: str, minutes: float = 10.0) -> None:
    """Keep the page up for a while so it can show why the start failed (the console may be minimized)."""
    app.status, app.status_detail = "error", msg
    say(msg)
    log.error("start-up failed: %s", msg)
    try:
        _wait(app, minutes * 60)
    except KeyboardInterrupt:
        pass


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="SpireAdvisor Companion")
    ap.add_argument("--no-game", action="store_true", help=argparse.SUPPRESS)  # retired: the game is never opened
    ap.add_argument("--no-browser", action="store_true", help="don't open the page")
    ap.add_argument("--game-dir", help="the game's folder (the bridge mod passes it when the game starts us)")
    ap.add_argument("--with-game", action="store_true",
                    help="started by the game's bridge mod: don't open the page, and stop when the game closes")
    ap.add_argument("--listen", type=int, help="port the mod connects to (default 47800)")
    ap.add_argument("--upstream", type=int, help="port for the mod's own server (default 47810)")
    ap.add_argument("--web", type=int, help="page port (default 47801)")
    ap.add_argument("--bridge", type=int, help="UDP port the bridge mod reports to (default 47802)")
    ap.add_argument("--no-overlay", action="store_true", help="don't draw the box over the game (the page still shows it)")
    ap.add_argument("--record", action="store_true",
                    help="also save all traffic, uncompressed, to recordings/ (for development)")
    ap.add_argument("--stop-after-idle", type=float, metavar="MIN",
                    help="stop when neither the game nor the page has been used for MIN minutes "
                         "(default from settings: 0 = never)")
    args = ap.parse_args(argv)
    if args.with_game:
        args.no_browser = True
    if args.game_dir and paths.is_game_dir(args.game_dir):
        os.environ[paths.GAME_DIR_ENV] = args.game_dir  # wherever the game is installed

    logf = _setup_logging()
    settings = Settings()
    listen = args.listen or int(settings.get("listen_port"))
    upstream = args.upstream or int(settings.get("upstream_port"))
    web_port = args.web or int(settings.get("web_port"))
    url = f"http://127.0.0.1:{web_port}/"

    if wire.port_in_use(web_port):  # already running (e.g. the bookmark was clicked twice)
        say(f"The companion is already running: {url}")
        if not args.no_browser:
            webbrowser.open(url)
        return 0

    installs = paths.find_mod_installs()
    if settings.get("mod_dir"):
        installs = [i for i in installs if str(i.dir).lower() == str(settings.get("mod_dir")).lower()] or installs
    if not installs:
        say("Could not find the SpireAdvisor mod in your Steam libraries.")
        return 2
    inst = installs[0]
    py = Path(settings.get("mod_python")) if settings.get("mod_python") else paths.mod_python()
    if py is None or not py.is_file():
        say("The mod's Python isn't set up yet. Start the game once with the mod, wait until the advisor "
            "panel connects, close the game, then start the companion again.")
        return 2
    say(f"SpireAdvisor {inst.version} ({inst.source}) at {inst.dir}")

    recorder = Recorder()
    if args.record:
        recorder.set_recording(True, paths.recordings_dir())
        say(f"Recording traffic to {recorder.file_path}")
    data_dir = paths.companion_data_dir()
    if move_old_runs(data_dir):
        say("Moved the game logs of earlier versions to the logs folder.")
    gamelog = GameLog(data_dir / "logs", int(settings.get("logs_keep") or 10))
    recorder.listeners.append(gamelog.on_exchange)

    # The page comes first, so it can show start-up progress; the model loads while the rest starts.
    app = App(settings, inst, recorder, None, None)
    app.gamelog = gamelog
    app.with_game = args.with_game
    app.url = url
    if args.with_game:
        say("Started by the game; stops when the game closes.")
    app.auto = Auto(app)
    recorder.listeners.append(app.auto.on_exchange)  # follows the fights, then wakes the worker
    bridge = Bridge(args.bridge or int(settings.get("bridge_port")), on_change=app.auto.poke)
    for attempt in range(BRIDGE_TRIES):  # the add-on's helper may be listening there for a moment (launch.py)
        try:
            bridge.start()
            app.bridge = app.auto.bridge = bridge
            break
        except OSError as e:
            if attempt == BRIDGE_TRIES - 1:
                say(f"Can't hear the bridge mod (udp port {bridge.port}: {e}); the deck check won't open with "
                    "the deck view.")
            else:
                time.sleep(0.5)
    app.auto.start()
    app.gamebox = GameBox(app)
    app.overlay = Overlay(app)
    if not args.no_overlay:
        bridge.on_event, bridge.on_heartbeat = app.gamebox.on_event, app.gamebox.on_heartbeat
        app.gamebox.start()  # drawn in the game by our mod
        app.overlay.start()  # the window, when the mod can't
    web = WebServer(web_port, {
        "/api/state": app.api_state,
        "/api/settings": app.api_settings_get,
    }, {
        "/api/settings": app.api_settings_post,
        "/api/quit": app.api_quit,
    })
    try:
        web.start()
    except OSError as e:
        say(f"Could not open the page on port {web_port}: {e}")
        return 3
    say(f"Companion page: {url}")
    say(f"Log: {logf}")
    if not args.no_browser:
        webbrowser.open(url)
    if settings.get("preload_model"):
        try:
            last = last_model_file().read_text(encoding="utf-8").strip()
        except OSError:
            last = ""
        if last:
            app.preload(last)

    modserver: ModServer | None = None
    proxy: Proxy | None = None
    try:
        if wire.port_in_use(upstream):
            _linger_on_error(app, f"Port {upstream} is already in use; set another 'upstream_port' in "
                                  "settings.local.json.")
            return 3

        # Take the mod's port first: when the game starts the companion, SpireAdvisor is starting its own server
        # at the same moment; finding the port taken, it uses the companion instead. Connections made before the
        # mod's server (below) is up wait for it.
        upstream_ready = threading.Event()
        proxy, why_not = _listen(app, listen, upstream, recorder.submit, Path(inst.server_dir), ready=upstream_ready)
        if proxy is None:
            _linger_on_error(app, why_not)
            return 3
        app.proxy = proxy

        modserver = ModServer(py, inst.server_dir, inst.vocab_dir, paths.models_dir(inst), upstream,
                              paths.companion_data_dir() / "modserver.log")
        app.modserver = modserver
        say("Starting the mod's own server (first start can take a minute)...")
        modserver.start()
        try:
            hello = modserver.wait_ready()
        except Exception as e:
            proxy.stop()  # don't hold the game's connection for a server that isn't coming
            _linger_on_error(app, f"The mod's server failed to start: {e}")
            return 4
        model = hello.get("model") or hello.get("model_file") or "?"
        if isinstance(model, dict):
            model = model.get("name") or model.get("file") or "?"
        say(f"Mod server ready (model: {model}).")
        upstream_ready.set()
        app.status = "ready"
        say("Ready. Start (or keep playing) the game whenever you like; the overlay appears over it, and the "
            "companion keeps running when the game closes.")
        if sys.stdout is not None and sys.stdout.isatty():
            say("Keep this window open while you play. Press Ctrl+C to stop.")
        else:
            say("Running in the background; stop it with the power button on the page.")

        gone_since = 0.0
        idle_min = float(args.stop_after_idle if args.stop_after_idle is not None
                         else settings.get("stop_after_idle_min") or 0)
        release_min = float(settings.get("release_model_after_min") or 0)
        idle = GameIdle()
        while True:
            why = _wait(app, 2)
            if why:
                say(why)
                break
            # The game is the mod's: while it runs (or is connected) the relay and the mod's server stay up.
            game = proxy.connections_open > 0 or _game_running()
            gone_since = 0.0 if game else (gone_since or time.time())
            idle_s = idle.update(game or app.in_use())
            if idle_min > 0:
                app.stop_at = (time.time() + idle_min * 60 - idle_s) if idle_s > 0 else None
                if idle_s > idle_min * 60:
                    say(f"Neither the game nor the page has been used for {idle_min:g} minutes; stopping.")
                    break
            if args.with_game and gone_since and _closed_long_enough(gone_since, app.bridge):
                say("The game has closed; stopping (the game started the companion).")
                break
            if game and settings.get("preload_model"):
                app.preload()
            elif release_min > 0 and gone_since and time.time() - gone_since > release_min * 60:
                app.release_model()
            if not modserver.alive():
                say("The mod's server stopped; restarting it...")
                log.warning("mod server exited:\n%s", modserver.log_tail())
                modserver.start()
                try:
                    modserver.wait_ready()
                    say("Mod server restarted.")
                except Exception as e:
                    say(f"Restart failed: {e}")
    except KeyboardInterrupt:
        pass
    finally:
        if app.overlay is not None:
            app.overlay.stop()
        if app.gamebox is not None:
            app.gamebox.stop()
        bridge.stop()
        if proxy is not None:
            proxy.stop()
        web.stop()
        if modserver is not None:
            modserver.stop()
        recorder.set_recording(False, paths.recordings_dir())
        gamelog.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
