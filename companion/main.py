"""SpireAdvisor What-If companion: entry point.

Starts the mod's own server on a side port, sits between the mod and that server as a
transparent proxy, and serves a local page with what-if comparisons and "Why?" reasons.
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

from . import paths, wire
from .modserver import ModServer
from .proxy import Proxy
from .recorder import Exchange, Recorder
from .settings import Settings
from .web import WebServer

log = logging.getLogger("companion")
GAME_EXE = "SlayTheSpire2.exe"
# SpireAdvisor versions this companion was tested with; others get a warning on the page (a mod update
# can change the frame format, which may make Compare / Why? fail; the advice in the game is unaffected).
TESTED_MOD_VERSIONS = ("1.7.4",)


class PageTabs:
    """Which page tabs are open: each tab polls with its own id and says goodbye when it closes.

    "All closed": the last open tab said goodbye and nothing polled for a short spell after it (so a reload,
    which says goodbye and then polls as a new tab, doesn't count), or every tab has gone silent (a lost
    goodbye or a crash). Background tabs still poll at least once a minute, so SILENT is well above that.
    """

    GRACE = 10.0  # s
    SILENT = 150.0  # s

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._seen: dict[str, float] = {}
        self._last_left: float | None = None

    def seen(self, tab: str | None, now: float | None = None) -> None:
        if tab:
            with self._lock:
                if tab not in self._seen:
                    log.info("page tab %s opened (%d open)", tab, len(self._seen) + 1)
                self._seen[tab] = time.time() if now is None else now
                self._last_left = None

    def bye(self, tab: str | None, now: float | None = None) -> None:
        now = time.time() if now is None else now
        with self._lock:
            self._seen.pop(tab or "", None)
            log.info("page tab %s closed (%d open)", tab, len(self._seen))
            if not self._seen:
                self._last_left = now

    def all_closed(self, now: float | None = None) -> bool:
        now = time.time() if now is None else now
        with self._lock:
            if any(now - t <= self.SILENT for t in self._seen.values()):
                return False
            if self._seen:  # tabs that never said goodbye but stopped polling
                return True
            return self._last_left is not None and now - self._last_left > self.GRACE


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
        # start-up progress shown on the page: close_game | starting | ready | error
        self.status = "starting"
        self.status_detail = ""
        self.quit = threading.Event()  # set by the page's stop button
        self.tabs = PageTabs()
        self.stop_at: float | None = None  # when the companion will stop because the game isn't running
        # The page was closed (or stopped) while the game runs: the model is released, but the relay and the
        # mod's server keep serving the game until it closes. Opening the page again leaves this mode.
        self.detached = False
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
            self._code_stamp = stamp

    # ------------------------------------------------------------------ API
    def detach(self, why: str) -> None:
        """The page is gone but the game runs: release the model, keep the relay for the game."""
        self.detached = True
        say(f"{why} The game is running, so the mod's server keeps serving it until the game closes; "
            "only the what-if model is released from the GPU.")
        with self._engine_lock:
            self.engine = None
        import gc

        gc.collect()
        torch = sys.modules.get("torch")
        if torch is not None and torch.cuda.is_available():
            torch.cuda.empty_cache()
            log.info("model released; GPU memory still held by the companion: %.0f MB",
                     torch.cuda.memory_reserved() / 2**20)

    def attach(self) -> None:
        self.detached = False
        self.quit.clear()
        say("The page is open again; loading the model.")

    def should_stop(self) -> str:
        """Why the page part should stop ("" = keep going): the page's stop button or the last tab closed."""
        if self.quit.is_set():
            return "Stopped from the page."
        if self.settings.get("stop_when_page_closed") and self.tabs.all_closed():
            return "The page was closed."
        return ""

    def api_bye(self, body: dict) -> dict:
        self.tabs.bye(str(body.get("tab") or ""))
        return {"ok": True}

    def api_state(self, query: dict | None = None) -> dict:
        tab = (query or {}).get("tab")
        self.tabs.seen(tab)
        if tab and self.detached:
            self.attach()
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
                "labels_error": self.link_error,
                "engine": self._engine_status(),
                "engine_device": getattr(self.engine, "device_name", ""),
            },
            "settings": self.settings.public(),
            "decision": None,
        }
        ex = self.recorder.latest()
        if ex is not None:
            out["decision"] = self._decision(ex, lang)
        return out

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
            from whatif.engine import compare_support

            dec["compare"] = compare_support(dec.get("kind", ""), dec.get("kind_sub", 0))
        except Exception:
            dec["compare"] = None
        self._state_cache = (key, dec)
        return dec

    def _exchange_for(self, body: dict) -> Exchange:
        ex = self.recorder.latest()
        if ex is None:
            raise RuntimeError("no decision seen yet")
        seq = body.get("seq")
        if seq is not None and int(seq) != ex.seq:
            raise RuntimeError("the game has moved on; refresh and try again")
        return ex

    def api_compare(self, body: dict) -> dict:
        ex = self._exchange_for(body)
        return self.get_engine().compare(ex, self.recorder.history(ex.game), lang=str(self.settings.get("language")))

    def api_why(self, body: dict) -> dict:
        ex = self._exchange_for(body)
        return self.get_engine().why(ex, self.recorder.history(ex.game), option=int(body["row"]),
                                     versus=(int(body["versus"]) if body.get("versus") is not None else None),
                                     settings=self.settings)

    def api_quit(self, body: dict) -> dict:
        log.info("stop requested from the page")
        self.quit.set()
        return {"ok": True}

    def api_settings_get(self, query: dict | None = None) -> dict:
        return self.settings.public()

    def api_settings_post(self, body: dict) -> dict:
        pub = self.settings.update(body)
        self.recorder.set_recording(bool(pub.get("record")), paths.project_dir() / "recordings")
        self._state_cache = None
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


def _game_running() -> bool:
    try:
        out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {GAME_EXE}", "/NH"], capture_output=True,
                             text=True, timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return GAME_EXE.lower() in out.stdout.lower()
    except (OSError, subprocess.SubprocessError):
        return False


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


def _wait(app: App, seconds: float, ignore_page: bool = False) -> str:
    """Sleep up to ``seconds``; returns why to stop if that came up meanwhile (never, with ``ignore_page``)."""
    deadline = time.time() + seconds
    while True:
        why = "" if ignore_page else app.should_stop()
        left = deadline - time.time()
        if why or left <= 0:
            return why
        app.quit.wait(min(1.0, left))


def _wait_for_free_port(port: int, app: App) -> str:
    """Wait until the game frees the port; returns why to stop if that came up first."""
    while wire.port_in_use(port):
        why = _wait(app, 2)
        if why:
            return why
    return _wait(app, 2)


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
    ap = argparse.ArgumentParser(description="SpireAdvisor What-If companion")
    ap.add_argument("--no-game", action="store_true", help="don't launch the game")
    ap.add_argument("--no-browser", action="store_true", help="don't open the page")
    ap.add_argument("--listen", type=int, help="port the mod connects to (default 47800)")
    ap.add_argument("--upstream", type=int, help="port for the mod's own server (default 47810)")
    ap.add_argument("--web", type=int, help="page port (default 47801)")
    ap.add_argument("--record", action="store_true", help="save all traffic to recordings/ for tests")
    ap.add_argument("--stop-after-idle", type=float, metavar="MIN",
                    help="stop when the game hasn't been connected for MIN minutes (default from settings: 5)")
    args = ap.parse_args(argv)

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
    if args.record or settings.get("record"):
        recorder.set_recording(True, paths.project_dir() / "recordings")
        say(f"Recording traffic to {recorder.file_path}")

    # The page comes first, so it can show start-up progress; the model loads while the rest starts.
    app = App(settings, inst, recorder, None, None)
    web = WebServer(web_port, {
        "/api/state": app.api_state,
        "/api/settings": app.api_settings_get,
    }, {
        "/api/compare": app.api_compare,
        "/api/why": app.api_why,
        "/api/settings": app.api_settings_post,
        "/api/quit": app.api_quit,
        "/api/bye": app.api_bye,
    })
    try:
        web.start()
    except OSError as e:
        say(f"Could not open the page on port {web_port}: {e}")
        return 3
    say(f"What-if page: {url}")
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
        if wire.port_in_use(listen):
            app.status = "close_game"
            say(f"Port {listen} is in use: the game (with the mod's own server) is probably running.\n"
                "Close the game now; the companion starts as soon as the port is free and then reopens the game. "
                "Press Ctrl+C to cancel.")
            why = _wait_for_free_port(listen, app)
            if why:
                say(why)
                return 0
            app.status = "starting"
            say("Port is free; starting.")
        if wire.port_in_use(upstream):
            _linger_on_error(app, f"Port {upstream} is already in use; set another 'upstream_port' in "
                                  "settings.local.json.")
            return 3

        modserver = ModServer(py, inst.server_dir, inst.vocab_dir, paths.models_dir(inst), upstream,
                              paths.companion_data_dir() / "modserver.log")
        app.modserver = modserver
        say("Starting the mod's own server (first start can take a minute)...")
        modserver.start()
        try:
            hello = modserver.wait_ready()
        except Exception as e:
            _linger_on_error(app, f"The mod's server failed to start: {e}")
            return 4
        model = hello.get("model") or hello.get("model_file") or "?"
        if isinstance(model, dict):
            model = model.get("name") or model.get("file") or "?"
        say(f"Mod server ready (model: {model}).")

        proxy = Proxy(listen, upstream, recorder.submit)
        try:
            proxy.start()
        except OSError as e:
            proxy = None
            _linger_on_error(app, f"Could not listen on port {listen}: {e}")
            return 3
        app.proxy = proxy
        app.status = "ready"

        if settings.get("launch_game") and not args.no_game:
            say("Opening Slay the Spire 2...")
            os.startfile("steam://rungameid/2868840")  # type: ignore[attr-defined]
        if sys.stdout is not None and sys.stdout.isatty():
            say("Keep this window open while you play. Press Ctrl+C to stop.")
        else:
            say("Running in the background; stop it with the power button on the page.")

        seen_game = False
        gone_since = 0.0
        idle_min = float(args.stop_after_idle if args.stop_after_idle is not None
                         else settings.get("stop_after_game_idle_min") or 0)
        idle = GameIdle()
        while True:
            why = _wait(app, 2, ignore_page=app.detached)
            # The game is the mod's: while it runs (or is connected) the relay and the mod's server stay up,
            # whatever happens to the page.
            game = proxy.connections_open > 0 or _game_running()
            if game:
                seen_game, gone_since = True, 0.0
            if why:
                if game:
                    app.detach(why)
                else:
                    say(why + " The game isn't running; stopping.")
                    break
            idle_s = idle.update(game)
            if idle_min > 0:
                app.stop_at = (time.time() + idle_min * 60 - idle_s) if idle_s > 0 else None
                if idle_s > idle_min * 60:
                    say(f"The game hasn't been running for {idle_min:g} minutes; stopping.")
                    break
            if settings.get("preload_model") and not app.detached:
                app.preload()
            if not modserver.alive():
                say("The mod's server stopped; restarting it...")
                log.warning("mod server exited:\n%s", modserver.log_tail())
                modserver.start()
                try:
                    modserver.wait_ready()
                    say("Mod server restarted.")
                except Exception as e:
                    say(f"Restart failed: {e}")
            if settings.get("exit_with_game") and seen_game and not game:
                gone_since = gone_since or time.time()
                if time.time() - gone_since > 15:
                    say("The game has closed; stopping the companion.")
                    break
    except KeyboardInterrupt:
        pass
    finally:
        if proxy is not None:
            proxy.stop()
        web.stop()
        if modserver is not None:
            modserver.stop()
        recorder.set_recording(False, paths.project_dir() / "recordings")
    return 0


if __name__ == "__main__":
    sys.exit(main())
