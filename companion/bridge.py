"""Messages from our bridge mod (bridge/SpireAdvisorCompanionBridge.cs): which game screens are open.

The bridge sends a small JSON datagram to 127.0.0.1 whenever the open screens change and once a second
otherwise: ``{"v": 1, "pid": <game pid>, "open": ["NDeckViewScreen", "NMapScreen", ...]}``, and
``"bye": true`` when the game closes (a companion the game started then stops right away). Without it (not
installed, or an old game build) the overlay still works from the mod's decisions, but can't tell when the deck
view or the map is opened by hand.
"""
from __future__ import annotations

import json
import logging
import socket
import threading
import time
from typing import Callable

log = logging.getLogger("companion.bridge")
DECK_VIEW = "NDeckViewScreen"
MAP_VIEW = "NMapScreen"
SILENT_S = 3.5  # the bridge says something at least once a second while the game runs


class Bridge:
    def __init__(self, port: int, on_change: Callable[[], None] | None = None) -> None:
        self.port = port
        self.on_change = on_change
        self._lock = threading.Lock()
        self._open: frozenset[str] = frozenset()
        self.pid: int | None = None
        self.seen = 0.0
        self.bye_at = 0.0  # when the game last said it is closing
        self.messages = 0
        self._sock: socket.socket | None = None
        self._stop = threading.Event()

    def start(self) -> None:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        s.bind(("127.0.0.1", self.port))
        s.settimeout(0.5)
        self._sock = s
        threading.Thread(target=self._loop, name="bridge", daemon=True).start()
        log.info("listening for the bridge mod on udp 127.0.0.1:%d", self.port)

    def stop(self) -> None:
        self._stop.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                data, _ = self._sock.recvfrom(4096)  # type: ignore[union-attr]
            except socket.timeout:
                continue
            except OSError:
                if self._stop.is_set():
                    return
                time.sleep(0.2)
                continue
            self.handle(data)

    def handle(self, data: bytes, now: float | None = None) -> None:
        try:
            msg = json.loads(data.decode("utf-8"))
            names = frozenset(str(x) for x in msg.get("open", []))
            pid = int(msg["pid"]) if msg.get("pid") is not None else None
            bye = bool(msg.get("bye"))
        except (ValueError, TypeError, KeyError, AttributeError):
            return
        t = time.time() if now is None else now
        with self._lock:
            was_alive = self.alive_at(now)
            if bye:
                changed = was_alive
                self._open, self.pid, self.seen, self.bye_at = frozenset(), pid, 0.0, t
            else:
                changed = names != self._open or not was_alive
                self._open, self.pid, self.seen = names, pid, t
            self.messages += 1
        if bye:
            log.info("the game is closing")
        elif changed:
            log.info("open screens: %s", ", ".join(sorted(names)) or "-")
            if self.on_change is not None:
                try:
                    self.on_change()
                except Exception:  # noqa: BLE001
                    log.exception("bridge listener failed")

    def alive_at(self, now: float | None = None) -> bool:
        now = time.time() if now is None else now
        return self.seen > 0 and now - self.seen < SILENT_S

    @property
    def alive(self) -> bool:
        return self.alive_at()

    def open_screens(self) -> frozenset[str]:
        with self._lock:
            return self._open if self.alive_at() else frozenset()

    @property
    def deck_open(self) -> bool:
        return DECK_VIEW in self.open_screens()

    @property
    def map_open(self) -> bool:
        return MAP_VIEW in self.open_screens()
