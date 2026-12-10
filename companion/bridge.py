"""Messages from our bridge mod (bridge/SpireAdvisorCompanion.cs): which game screens are open.

The bridge sends a small JSON datagram to 127.0.0.1 whenever the open screens change and once a second
otherwise: ``{"v": 1, "pid": <game pid>, "open": ["NDeckViewScreen", "NMapScreen", ...]}``, and
``"bye": true`` when the game closes (a companion the game started then stops right away). Without it (not
installed, or an old game build) the overlay still works from the mod's decisions, but can't tell when the deck
view or the map is opened by hand.

The same messages carry the state of the box the mod draws in the game (``"box": {"ok": 1, "have": <ver>}``),
and the mod sends what the player did with it (``{"ev": ...}``, see ``gamebox.py``). ``send`` answers on the
same socket, to the address the mod's messages come from.
"""
from __future__ import annotations

import json
import logging
import socket
import threading
import time
from typing import Any, Callable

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
        self.addr: tuple[str, int] | None = None  # where the mod's messages come from
        self.box_ok = False  # the mod draws the box in the game
        self.box_have = 0  # the version of the box it has
        self.box_err = ""  # why it can't draw it
        self.on_event: Callable[[dict[str, Any]], None] | None = None
        self.on_heartbeat: Callable[[], None] | None = None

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
                data, addr = self._sock.recvfrom(65535)  # type: ignore[union-attr]
            except socket.timeout:
                continue
            except OSError:
                if self._stop.is_set():
                    return
                time.sleep(0.2)
                continue
            self.handle(data, addr=addr)

    def send(self, data: bytes) -> None:
        s, addr = self._sock, self.addr
        if s is None or addr is None:
            return
        try:
            s.sendto(data, addr)
        except OSError as e:
            log.debug("can't reach the mod: %s", e)

    def handle(self, data: bytes, now: float | None = None, addr: tuple[str, int] | None = None) -> None:
        try:
            msg = json.loads(data.decode("utf-8"))
            if msg.get("ev"):  # the player did something with the box
                if self.on_event is not None:
                    try:
                        self.on_event(msg)
                    except Exception:  # noqa: BLE001
                        log.exception("box event failed")
                return
            names = frozenset(str(x) for x in msg.get("open", []))
            pid = int(msg["pid"]) if msg.get("pid") is not None else None
            bye = bool(msg.get("bye"))
            box = msg.get("box") if isinstance(msg.get("box"), dict) else {}
            box_ok, box_have, box_err = bool(box.get("ok")), int(box.get("have") or 0), str(box.get("err") or "")
        except (ValueError, TypeError, KeyError, AttributeError):
            return
        t = time.time() if now is None else now
        with self._lock:
            was_alive = self.alive_at(now)
            if bye:
                changed = was_alive
                self._open, self.pid, self.seen, self.bye_at = frozenset(), pid, 0.0, t
                self.box_ok = False
            else:
                changed = names != self._open or not was_alive
                self._open, self.pid, self.seen = names, pid, t
                if box_err and box_err != self.box_err:
                    log.warning("the mod can't draw the box: %s", box_err)
                self.box_ok, self.box_have, self.box_err = box_ok, box_have, box_err
                if addr is not None:
                    self.addr = addr
            self.messages += 1
        if bye:
            log.info("the game is closing")
            return
        if self.on_heartbeat is not None:
            try:
                self.on_heartbeat()
            except Exception:  # noqa: BLE001
                log.exception("answering the mod failed")
        if changed:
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
