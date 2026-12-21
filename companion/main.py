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

from . import gameproc, paths, takeover, wire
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
STOP_WITHIN_S = 30  # once it should stop


class GameWatch:
    """The companion lives no longer than the game, however it was started.

    It stops when the game closes: right away when the game said goodbye (our mod does when it closes normally),
    else (a crash) after 15 s. Started by hand before the game, it waits a while for it. And it stops when the
    game runs without us: neither SpireAdvisor nor the box has been in touch for minutes (both turned off in the
    game's mod list, say). ``update`` returns why to stop, "" to keep going.
    """

    WAIT_S = 10 * 60  # started by hand: how long the game may take to come
    QUIET_S = 5 * 60  # the game runs, but nothing in it talks to us

    def __init__(self, with_game: bool, now: float) -> None:
        self.start = self.last = now
        self.seen = with_game
        self.gone = 0.0  # since when the game has been closed
        self.quiet = 0.0
        self.stop_at: float | None = None  # when it stops unless the game comes

    def update(self, running: bool, in_touch: bool, bye_at: float, now: float) -> str:
        step = min(max(now - self.last, 0.0), 5.0)  # the PC may have slept in between
        self.last = now
        if running:
            self.seen, self.gone, self.stop_at = True, 0.0, None
            self.quiet = 0.0 if in_touch else self.quiet + step
            if self.quiet > self.QUIET_S:
                return "The game runs without SpireAdvisor and the companion's box; stopping."
            return ""
        self.quiet = 0.0
        if not self.seen:
            self.stop_at = self.start + self.WAIT_S
            return "The game hasn't been started; stopping." if now > self.stop_at else ""
        self.gone = self.gone or now
        grace = 2.0 if bye_at and self.gone - bye_at < 60 else 15.0
        return "The game has closed; stopping." if now - self.gone > grace else ""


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
        self.with_game = False  # started by the game (its bridge mod)
        self.url = ""  # the settings page
        self.status_detail = ""
        self.quit = threading.Event()  # set by the page's stop button, and when the game closes
        self.why_stop = ""  # why, if it isn't the button
        self.stop_at: float | None = None  # when the companion will stop unless the game is started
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
    def should_stop(self) -> str:
        """Why the companion should stop ("" = keep going): the game closed, or the page's stop button."""
        return (self.why_stop or "Stopped from the page.") if self.quit.is_set() else ""

    def follow_game(self) -> None:
        """Stop with the game (``GameWatch``), whatever the companion is doing just then, starting up included."""
        threading.Thread(target=self._follow_game, name="game-watch", daemon=True).start()

    def _follow_game(self) -> None:
        w = GameWatch(self.with_game, time.time())
        while not self.quit.is_set():
            b, p = self.bridge, self.proxy
            why = w.update(gameproc.game_running(), (b is not None and b.alive) or (p is not None and p.connections_open > 0),
                           b.bye_at if b is not None else 0.0, time.time())
            self.stop_at = w.stop_at
            if why:
                self.why_stop = why
                self.quit.set()
                break
            self.quit.wait(1.0)
        # Stopping takes a second or two; if something hangs, don't stay behind. SpireAdvisor's server goes with
        # this process (its --parent-pid).
        time.sleep(STOP_WITHIN_S)
        log.error("still running %d s after it should have stopped; ending the process", STOP_WITHIN_S)
        logging.shutdown()
        os._exit(1)

    def api_state(self, query: dict | None = None) -> dict:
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
                    help="started by the game's bridge mod: don't open the page")
    ap.add_argument("--listen", type=int, help="port the mod connects to (default 47800)")
    ap.add_argument("--upstream", type=int, help="port for the mod's own server (default 47810)")
    ap.add_argument("--web", type=int, help="page port (default 47801)")
    ap.add_argument("--bridge", type=int, help="UDP port the bridge mod reports to (default 47802)")
    ap.add_argument("--no-overlay", action="store_true", help="don't draw the box over the game (the page still shows it)")
    ap.add_argument("--record", action="store_true",
                    help="also save all traffic, uncompressed, to recordings/ (for development)")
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
    say("Started by the game; stops when the game closes." if args.with_game else
        "Started by hand; waits for the game, and stops when the game closes.")
    app.follow_game()
    app.auto = Auto(app)
    recorder.listeners.append(app.auto.on_exchange)  # follows the fights, then wakes the worker
    bridge = Bridge(args.bridge or int(settings.get("bridge_port")), on_change=app.auto.poke)
    for attempt in range(BRIDGE_TRIES):  # a companion that is stopping may hold it for a moment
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
            hello = modserver.wait_ready(give_up=app.quit.is_set)
        except Exception as e:
            proxy.stop()  # don't hold the game's connection for a server that isn't coming
            _linger_on_error(app, f"The mod's server failed to start: {e}")
            return 4
        if app.quit.is_set():  # the game closed meanwhile, or the page's stop button
            say(app.should_stop())
            return 0
        model = hello.get("model") or hello.get("model_file") or "?"
        if isinstance(model, dict):
            model = model.get("name") or model.get("file") or "?"
        say(f"Mod server ready (model: {model}).")
        upstream_ready.set()
        app.status = "ready"
        say("Ready. The box appears in the game; the companion stops when the game closes.")
        if sys.stdout is not None and sys.stdout.isatty():
            say("Keep this window open while you play. Press Ctrl+C to stop.")
        else:
            say("Running in the background; stop it with the power button on the page.")

        while True:
            why = _wait(app, 2)
            if why:
                say(why)
                break
            if settings.get("preload_model") and not app.stop_at:  # not before the game is there
                app.preload()
            if not modserver.alive():
                say("The mod's server stopped; restarting it...")
                log.warning("mod server exited:\n%s", modserver.log_tail())
                modserver.start()
                try:
                    if modserver.wait_ready(give_up=app.quit.is_set):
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
