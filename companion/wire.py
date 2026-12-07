"""SpireAdvisor wire format, re-implemented so the proxy never depends on the mod's code.

Message (both directions, little-endian): [u32 N][N bytes payload]
Request payload: [u32 J][J bytes UTF-8 JSON header][frame bytes]
Response payload: UTF-8 JSON
"""
from __future__ import annotations

import json
import socket
import struct
from typing import Any, Mapping

U32 = struct.Struct("<I")
# The mod's server caps messages at 4 MiB; the proxy buffers up to this size and
# switches a connection to raw byte forwarding beyond it.
MAX_BUFFERED = 64 * 1024 * 1024


class WireError(RuntimeError):
    pass


class TooLarge(WireError):
    """A message longer than MAX_BUFFERED; ``prefix`` was already read from the socket."""

    def __init__(self, prefix: bytes, n: int) -> None:
        super().__init__(f"message of {n} bytes exceeds proxy buffer limit")
        self.prefix = prefix


def recv_exact(sock: socket.socket, n: int, *, eof_ok: bool = False) -> bytes | None:
    buf = bytearray(n)
    view = memoryview(buf)
    got = 0
    while got < n:
        k = sock.recv_into(view[got:])
        if k == 0:
            if got == 0 and eof_ok:
                return None
            raise WireError(f"unexpected EOF after {got} of {n} bytes")
        got += k
    return bytes(buf)


def read_message(sock: socket.socket) -> tuple[bytes, bytes] | None:
    """Read one message. Returns (4-byte prefix, payload), or None on clean EOF."""
    prefix = recv_exact(sock, U32.size, eof_ok=True)
    if prefix is None:
        return None
    (n,) = U32.unpack(prefix)
    if n > MAX_BUFFERED:
        raise TooLarge(prefix, n)
    body = recv_exact(sock, n)
    assert body is not None
    return prefix, body


def split_request(payload: bytes) -> tuple[dict[str, Any], bytes]:
    if len(payload) < U32.size:
        raise WireError("request payload too short")
    (j,) = U32.unpack_from(payload, 0)
    if U32.size + j > len(payload):
        raise WireError("request header length exceeds payload")
    header = json.loads(payload[U32.size:U32.size + j].decode("utf-8"))
    if not isinstance(header, dict):
        raise WireError("request header is not a JSON object")
    return header, payload[U32.size + j:]


def encode_request(header: Mapping[str, Any], frame: bytes = b"") -> bytes:
    jb = json.dumps(header, separators=(",", ":")).encode("utf-8")
    payload = U32.pack(len(jb)) + jb + bytes(frame)
    return U32.pack(len(payload)) + payload


def call(port: int, header: Mapping[str, Any], frame: bytes = b"", *, host: str = "127.0.0.1",
         timeout: float = 30.0) -> dict[str, Any]:
    """One-shot request/response against a SpireAdvisor server."""
    with socket.create_connection((host, port), timeout=timeout) as s:
        s.settimeout(timeout)
        s.sendall(encode_request(header, frame))
        msg = read_message(s)
        if msg is None:
            raise WireError("server closed the connection without replying")
        obj = json.loads(msg[1].decode("utf-8"))
        if not isinstance(obj, dict):
            raise WireError("reply is not a JSON object")
        return obj


def port_in_use(port: int, host: str = "127.0.0.1") -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False
