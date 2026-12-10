"""Game logs: every screen the mod asked about, one file per game, always on.

One gzip-compressed ``.sarec.gz`` file per game id (and per start of the companion) in
``%LOCALAPPDATA%\\SpireAdvisorCompanion\\logs``: the same records as a recording (``companion.recorder``), only the
``infer`` exchanges the mod answered (about 1 MB for a whole run). The newest ``keep`` files are kept (the
"Game logs to keep" setting); older ones are deleted. Nothing is sent anywhere. They are for looking into a
problem afterwards (``python -m whatif.inspect <file>``) and for the tests.
"""
from __future__ import annotations

import gzip
import logging
import re
import shutil
import threading
import time
from pathlib import Path
from typing import Any

from .recorder import MAGIC, _REC, _U32, Exchange

log = logging.getLogger("companion.gamelog")
SUFFIX = ".sarec.gz"


def logs_dir() -> Path:
    from . import paths

    return paths.companion_data_dir() / "logs"


def _safe(game: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]", "_", game)[:60] or "game"


class GameLog:
    def __init__(self, folder: Path | None = None, keep: int = 10) -> None:
        self.folder = Path(folder) if folder is not None else logs_dir()
        self.keep = max(1, int(keep))
        self._lock = threading.Lock()
        self._files: dict[str, tuple[Path, Any]] = {}

    def on_exchange(self, ex: Exchange) -> None:
        """Recorder listener (its worker thread)."""
        if ex.op == "reset":
            self.close(ex.game)
            return
        if ex.op != "infer" or not ex.frame or not (ex.reply or {}).get("ok"):
            return
        with self._lock:
            ent = self._files.get(ex.game)
            if ent is None:
                ent = self._open(ex.game)
                if ent is None:
                    return
            try:
                ent[1].write(_REC.pack(ex.t_request, ex.t_reply, len(ex.request_payload)) + ex.request_payload
                             + _U32.pack(len(ex.reply_payload)) + ex.reply_payload)
                ent[1].flush()  # readable up to here while the game goes on
            except OSError:
                log.exception("game log write failed; this game is no longer logged")
                self._close_locked(ex.game)

    def _open(self, game: str) -> tuple[Path, Any] | None:
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            path = self.folder / f"{time.strftime('%Y%m%d-%H%M%S')}_{_safe(game)}{SUFFIX}"
            fh = gzip.open(path, "wb", compresslevel=5)
            fh.write(MAGIC)
            self._files[game] = (path, fh)
            self._prune_locked()
            log.info("logging this game to %s", path)
            return path, fh
        except OSError:
            log.exception("could not start the game log")
            return None

    def set_keep(self, keep: int) -> None:
        with self._lock:
            self.keep = max(1, int(keep))
            self._prune_locked()

    def _prune_locked(self) -> None:
        try:
            files = sorted(self.folder.glob("*" + SUFFIX), key=lambda p: p.name)
        except OSError:
            return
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


def move_old_runs(data_dir: Path) -> int:
    """Earlier versions kept these logs in ``runs``: move them to ``logs`` (once)."""
    old, new = data_dir / "runs", data_dir / "logs"
    if not old.is_dir():
        return 0
    moved = 0
    new.mkdir(parents=True, exist_ok=True)
    for p in old.glob("*" + SUFFIX):
        try:
            shutil.move(str(p), str(new / p.name))
            moved += 1
        except OSError:
            pass
    try:
        old.rmdir()
    except OSError:
        pass
    return moved
