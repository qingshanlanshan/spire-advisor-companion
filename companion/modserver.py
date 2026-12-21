"""Start the mod's own inference server, unmodified, with the mod's own Python."""
from __future__ import annotations

import logging
import os
import subprocess
import time
from pathlib import Path
from typing import Callable

from . import wire

log = logging.getLogger("companion.modserver")


class ModServer:
    def __init__(self, python: Path, server_dir: Path, vocab_dir: Path, models_dir: Path, port: int,
                 log_path: Path) -> None:
        self.python = python
        self.server_dir = server_dir
        self.vocab_dir = vocab_dir
        self.models_dir = models_dir
        self.port = port
        self.log_path = log_path
        self.proc: subprocess.Popen | None = None
        self.hello: dict | None = None

    def command(self) -> list[str]:
        # Same arguments the mod's start_server.ps1 passes (see its STARTING_SERVER block),
        # except the port, and --parent-pid so the server exits with the companion.
        return [
            str(self.python), "-X", "utf8", "-u", "-B", str(self.server_dir / "advisor_server.py"),
            "--models-dir", str(self.models_dir),
            "--vocab-dir", str(self.vocab_dir),
            "--weights", "ema",
            "--host", "127.0.0.1",
            "--port", str(self.port),
            "--device", "auto",
            "--rules-mode", "ckpt",
            "--parent-pid", str(os.getpid()),
        ]

    def start(self) -> None:
        env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV")}
        env["PYTHONUTF8"] = "1"
        env["PYTHONUNBUFFERED"] = "1"
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        logf = open(self.log_path, "ab")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        log.info("starting mod server: %s", " ".join(self.command()))
        self.proc = subprocess.Popen(self.command(), cwd=str(self.server_dir), env=env, stdin=subprocess.DEVNULL,
                                     stdout=logf, stderr=subprocess.STDOUT, creationflags=flags)
        logf.close()

    def alive(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    def log_tail(self, n: int = 20) -> str:
        try:
            lines = self.log_path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return ""
        return "\n".join(lines[-n:])

    def wait_ready(self, timeout: float = 240.0, give_up: Callable[[], bool] = lambda: False) -> dict:
        """The server's answer once it is up, or {} as soon as ``give_up`` says so."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            if give_up():
                return {}
            if not self.alive():
                raise RuntimeError("the mod's server exited during start-up:\n" + self.log_tail())
            try:
                hello = wire.call(self.port, {"op": "hello"}, timeout=10)
                if hello.get("ok", True):
                    self.hello = hello
                    return hello
            except (OSError, wire.WireError, ValueError):
                pass
            time.sleep(0.5)
        raise TimeoutError("the mod's server did not answer within %.0f s:\n%s" % (timeout, self.log_tail()))

    def stop(self) -> None:
        if self.proc is None:
            return
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        self.proc = None
