"""Keep copies of recent (request, reply) exchanges, and optionally save them to disk.

Recording file format (``.sarec``): magic ``SAREC1\\n``, then per exchange
``[f64 t_request][f64 t_reply][u32 len][request payload][u32 len][reply payload]``.
Payloads are exactly the bytes on the wire (without the outer length prefix).
"""
from __future__ import annotations

import collections
import json
import logging
import queue
import struct
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, BinaryIO, Iterator

from . import wire

log = logging.getLogger("companion.recorder")
MAGIC = b"SAREC1\n"
_REC = struct.Struct("<ddI")
_U32 = struct.Struct("<I")


@dataclass
class Exchange:
    seq: int
    t_request: float
    t_reply: float
    header: dict[str, Any]
    frame: bytes
    reply: dict[str, Any] | None
    request_payload: bytes = field(repr=False, default=b"")
    reply_payload: bytes = field(repr=False, default=b"")

    @property
    def op(self) -> str:
        return str(self.header.get("op", ""))

    @property
    def game(self) -> str:
        return str(self.header.get("game", ""))


def parse_exchange(seq: int, req: bytes, rep: bytes, t0: float, t1: float) -> Exchange:
    header, frame = wire.split_request(req)
    try:
        reply = json.loads(rep.decode("utf-8"))
        if not isinstance(reply, dict):
            reply = None
    except (UnicodeDecodeError, ValueError):
        reply = None
    return Exchange(seq, t0, t1, header, frame, reply, req, rep)


def read_recording(path: Path) -> Iterator[Exchange]:
    """Exchanges of a recording (``.sarec``) or a run log (``.sarec.gz``, possibly still being written)."""
    import gzip

    opener = gzip.open if str(path).endswith(".gz") else open
    with opener(path, "rb") as f:
        try:
            if f.read(len(MAGIC)) != MAGIC:
                raise ValueError(f"{path} is not a companion recording")
            seq = 0
            while True:
                head = f.read(_REC.size)
                if len(head) < _REC.size:
                    return
                t0, t1, n = _REC.unpack(head)
                req = f.read(n)
                mb = f.read(_U32.size)
                if len(req) < n or len(mb) < _U32.size:
                    return  # last record still being written
                (m,) = _U32.unpack(mb)
                rep = f.read(m)
                if len(rep) < m:
                    return
                seq += 1
                yield parse_exchange(seq, req, rep, t0, t1)
        except EOFError:  # a gzip file whose run is still going (no end marker yet)
            return


class Recorder:
    def __init__(self, per_game: int = 400) -> None:
        self.per_game = per_game
        self._lock = threading.Lock()
        self._games: dict[str, collections.deque[Exchange]] = {}
        self._latest: Exchange | None = None
        self._q: queue.Queue = queue.Queue(maxsize=10000)
        self._seq = 0
        self._file: BinaryIO | None = None
        self.file_path: Path | None = None
        self.n_exchanges = 0
        self.last_time = 0.0
        self.listeners: list = []  # callables(Exchange) run on the worker thread
        threading.Thread(target=self._worker, name="recorder", daemon=True).start()

    # called from proxy threads: must be cheap
    def submit(self, req: bytes, rep: bytes, t0: float, t1: float) -> None:
        try:
            self._q.put_nowait((req, rep, t0, t1))
        except queue.Full:
            pass

    def _worker(self) -> None:
        while True:
            req, rep, t0, t1 = self._q.get()
            self._seq += 1
            try:
                ex = parse_exchange(self._seq, req, rep, t0, t1)
            except Exception as e:  # malformed: keep forwarding, skip recording
                log.debug("unparseable exchange: %s", e)
                continue
            with self._lock:
                self.n_exchanges += 1
                self.last_time = t1
                if ex.op == "reset":
                    self._games.pop(ex.game, None)
                elif ex.op == "infer" and ex.reply is not None and ex.reply.get("ok"):
                    dq = self._games.setdefault(ex.game, collections.deque(maxlen=self.per_game))
                    dq.append(ex)
                    self._latest = ex
                f = self._file
                if f is not None:
                    try:
                        f.write(_REC.pack(t0, t1, len(req)) + req + _U32.pack(len(rep)) + rep)
                        f.flush()
                    except OSError:
                        log.exception("recording write failed; recording stopped")
                        self._file = None
            for fn in list(self.listeners):
                try:
                    fn(ex)
                except Exception:
                    log.exception("recorder listener failed")

    def latest(self) -> Exchange | None:
        with self._lock:
            return self._latest

    def history(self, game: str) -> list[Exchange]:
        with self._lock:
            return list(self._games.get(game, ()))

    def set_recording(self, on: bool, folder: Path) -> None:
        with self._lock:
            if on and self._file is None:
                folder.mkdir(parents=True, exist_ok=True)
                self.file_path = folder / time.strftime("%Y%m%d-%H%M%S.sarec")
                self._file = open(self.file_path, "wb")
                self._file.write(MAGIC)
            elif not on and self._file is not None:
                self._file.close()
                self._file = None

    @property
    def recording(self) -> bool:
        return self._file is not None
