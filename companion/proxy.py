"""Transparent TCP proxy between the SpireAdvisor mod and the mod's own server.

Every byte is forwarded unchanged. Copies of each (request, reply) pair are handed to
``on_exchange`` after the reply has already been sent on, so recording never delays advice.
"""
from __future__ import annotations

import collections
import json
import logging
import select
import socket
import threading
import time
from typing import Callable

from . import wire

log = logging.getLogger("companion.proxy")

ExchangeFn = Callable[[bytes, bytes, float, float], None]

# SpireAdvisor 1.9+ checks its port before using a server it didn't start: a hello from client
# "SpireAdvisor/probe" that must be answered within 0.45 s by a server named "advisor/...". Anything slower
# counts as another program, and SpireAdvisor then runs its own server on another port, without the companion.
# While the mod's server is still loading, the relay answers that check itself; nothing else is touched.
PROBE_CLIENT = "SpireAdvisor/probe"
STARTING_REPLY = {"ok": True, "server": "advisor/1", "starting": True}
PEEK_BYTES = 4096


def _first_message(client: socket.socket) -> tuple[str, int] | None:
    """Look at the first message waiting on ``client`` without taking it: ("probe", size), ("other", 0), or
    None while it hasn't fully arrived."""
    try:
        if not select.select([client], [], [], 0)[0]:
            return None
        data = client.recv(PEEK_BYTES, socket.MSG_PEEK)
    except OSError:
        return "other", 0
    if not data:
        return "other", 0  # closed
    if len(data) < wire.U32.size:
        return None
    (n,) = wire.U32.unpack_from(data)
    size = wire.U32.size + n
    if size > PEEK_BYTES:
        return "other", 0
    if len(data) < size:
        return None
    try:
        header, _ = wire.split_request(data[wire.U32.size:size])
    except Exception:
        return "other", 0
    if header.get("op") == "hello" and header.get("client") == PROBE_CLIENT:
        return "probe", size
    return "other", 0


def _answer_probe(client: socket.socket, size: int) -> None:
    try:
        wire.recv_exact(client, size)
        body = json.dumps(STARTING_REPLY, separators=(",", ":")).encode("utf-8")
        client.sendall(wire.U32.pack(len(body)) + body)
    except OSError:
        pass
    finally:
        client.close()


def _set_nodelay(s: socket.socket) -> None:
    try:
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except OSError:
        pass


def _raw_pump(src: socket.socket, dst: socket.socket) -> None:
    while True:
        chunk = src.recv(65536)
        if not chunk:
            return
        dst.sendall(chunk)


class Proxy:
    def __init__(self, listen_port: int, upstream_port: int, on_exchange: ExchangeFn,
                 host: str = "127.0.0.1", ready: threading.Event | None = None,
                 hold_s: float = 180.0) -> None:
        self.host = host
        self.ready = ready  # set once the upstream server is up; connections made before then wait for it
        self.hold_s = hold_s
        self.listen_port = listen_port
        self.upstream_port = upstream_port
        self.on_exchange = on_exchange
        self._sock: socket.socket | None = None
        self._stop = threading.Event()
        self._conns: set[socket.socket] = set()
        self._lock = threading.Lock()
        self.connections_total = 0
        self.connections_open = 0

    def start(self) -> None:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            # Windows: stop any other process from binding the same port behind our back.
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            s.bind((self.host, self.listen_port))
            s.listen(16)
        except OSError:
            s.close()
            raise
        self._sock = s
        threading.Thread(target=self._accept_loop, name="proxy-accept", daemon=True).start()
        log.info("proxy listening on %s:%d -> %d", self.host, self.listen_port, self.upstream_port)

    def stop(self) -> None:
        self._stop.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
        with self._lock:
            conns = list(self._conns)
        for c in conns:
            try:
                c.close()
            except OSError:
                pass

    def _accept_loop(self) -> None:
        assert self._sock is not None
        while not self._stop.is_set():
            try:
                client, _ = self._sock.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(client,), name="proxy-conn", daemon=True).start()

    def _track(self, *socks: socket.socket, add: bool) -> None:
        with self._lock:
            for s in socks:
                (self._conns.add if add else self._conns.discard)(s)
            self.connections_open += 1 if add else -1
            if add:
                self.connections_total += 1

    def _serve(self, client: socket.socket) -> None:
        _set_nodelay(client)
        if self.ready is not None and not self.ready.is_set():
            deadline = time.time() + self.hold_s
            judged = False
            while not self.ready.wait(0.25 if judged else 0.02):
                if self._stop.is_set() or time.time() > deadline:
                    client.close()
                    return
                if not judged:
                    first = _first_message(client)
                    if first is not None and first[0] == "probe":
                        log.info("answered SpireAdvisor's port check while the mod's server loads")
                        _answer_probe(client, first[1])
                        return
                    if first is not None:
                        judged = True
                        log.info("holding a connection until the mod's server is up")
        try:
            upstream = socket.create_connection((self.host, self.upstream_port), timeout=10)
        except OSError as e:
            log.warning("upstream %d unavailable (%s); dropping client so the mod retries", self.upstream_port, e)
            client.close()
            return
        upstream.settimeout(None)
        _set_nodelay(upstream)
        self._track(client, upstream, add=True)
        pending: collections.deque[tuple[float, bytes]] = collections.deque()

        def c2u() -> None:
            try:
                while True:
                    try:
                        msg = wire.read_message(client)
                    except wire.TooLarge as e:
                        upstream.sendall(e.prefix)  # oversized message: forward bytes untouched from here on
                        _raw_pump(client, upstream)
                        return
                    if msg is None:
                        return
                    prefix, payload = msg
                    upstream.sendall(prefix + payload)
                    pending.append((time.time(), payload))
            except OSError:
                pass
            finally:
                try:
                    upstream.shutdown(socket.SHUT_WR)
                except OSError:
                    pass

        def u2c() -> None:
            try:
                while True:
                    try:
                        msg = wire.read_message(upstream)
                    except wire.TooLarge as e:
                        client.sendall(e.prefix)
                        _raw_pump(upstream, client)
                        return
                    if msg is None:
                        return
                    prefix, payload = msg
                    client.sendall(prefix + payload)
                    t1 = time.time()
                    req = pending.popleft() if pending else None
                    if req is not None:
                        try:
                            self.on_exchange(req[1], payload, req[0], t1)
                        except Exception:  # recording must never break forwarding
                            log.exception("exchange callback failed")
            except OSError:
                pass
            finally:
                try:
                    client.shutdown(socket.SHUT_WR)
                except OSError:
                    pass

        t_up = threading.Thread(target=c2u, name="proxy-c2u", daemon=True)
        t_up.start()
        u2c()
        t_up.join(timeout=5)
        for s in (client, upstream):
            try:
                s.close()
            except OSError:
                pass
        self._track(client, upstream, add=False)
