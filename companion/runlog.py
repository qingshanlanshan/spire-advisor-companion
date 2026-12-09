"""Keep each run's decisions for the run review (``whatif.review``).

One gzip-compressed ``.sarec.gz`` file per game id in ``%LOCALAPPDATA%\\SpireWhatIf\\runs``: the same
records as a recording (``companion.recorder``), only ``infer`` exchanges the mod answered. The oldest
files beyond ``keep`` are deleted. Nothing is sent anywhere; turn it off in the page's settings.
"""
from __future__ import annotations

import gzip
import logging
import re
import threading
import time
from pathlib import Path
from typing import Any

from .recorder import MAGIC, _REC, _U32, Exchange

log = logging.getLogger("companion.runlog")
SUFFIX = ".sarec.gz"


def runs_dir() -> Path:
    from . import paths

    return paths.companion_data_dir() / "runs"


def _safe(game: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", game)[:60] or "game"


class RunLog:
    def __init__(self, folder: Path | None = None, keep: int = 50, enabled: bool = True) -> None:
        self.folder = Path(folder) if folder is not None else runs_dir()
        self.keep = max(1, int(keep))
        self.enabled = enabled
        self._lock = threading.Lock()
        self._files: dict[str, tuple[Path, Any]] = {}

    def on_exchange(self, ex: Exchange) -> None:
        """Recorder listener (worker thread)."""
        if ex.op == "reset":
            self.close(ex.game)
            return
        if not self.enabled or ex.op != "infer" or not ex.frame or not (ex.reply or {}).get("ok"):
            return
        with self._lock:
            ent = self._files.get(ex.game)
            if ent is None:
                ent = self._open(ex.game)
                if ent is None:
                    return
            path, fh = ent
            try:
                fh.write(_REC.pack(ex.t_request, ex.t_reply, len(ex.request_payload)) + ex.request_payload
                         + _U32.pack(len(ex.reply_payload)) + ex.reply_payload)
                fh.flush()  # readable up to here while the run goes on
            except OSError:
                log.exception("run log write failed; this run is no longer logged")
                self._close_locked(ex.game)

    def _open(self, game: str) -> tuple[Path, Any] | None:
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            path = self.folder / f"{time.strftime('%Y%m%d-%H%M%S')}_{_safe(game)}{SUFFIX}"
            fh = gzip.open(path, "wb", compresslevel=5)
            fh.write(MAGIC)
            self._files[game] = (path, fh)
            self._prune()
            return path, fh
        except OSError:
            log.exception("could not start the run log")
            return None

    def _prune(self) -> None:
        files = sorted(self.folder.glob("*" + SUFFIX), key=lambda p: p.name)
        open_paths = {p for p, _ in self._files.values()}
        extra = len(files) - self.keep
        for p in files:
            if extra <= 0:
                break
            if p in open_paths:
                continue
            try:
                p.unlink()
                extra -= 1
            except OSError:
                pass

    def _close_locked(self, game: str) -> None:
        ent = self._files.pop(game, None)
        if ent is not None:
            try:
                ent[1].close()
            except OSError:
                pass

    def close(self, game: str | None = None) -> None:
        with self._lock:
            for g in ([game] if game is not None else list(self._files)):
                self._close_locked(g)

    def set_enabled(self, on: bool) -> None:
        self.enabled = bool(on)
        if not on:
            self.close()


def list_runs(folder: Path | None = None) -> list[Path]:
    d = Path(folder) if folder is not None else runs_dir()
    if not d.is_dir():
        return []
    return sorted(d.glob("*" + SUFFIX), key=lambda p: p.name, reverse=True)
