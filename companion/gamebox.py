"""The box drawn inside the game by our mod (``bridge/Box.cs``), with Godot's own UI, the way SpireAdvisor draws
its panel.

The companion decides what the box shows (the same blocks as the overlay window and the page) and sends them to
the mod over the bridge's UDP socket, to the address the mod's messages come from:

    b"SACB <ver> <part> <parts>\\n" + a piece of the JSON    the box (a big one comes in pieces)
    b"SACK <ver>\\n"                                         nothing new: the box it has is current

The mod says in each of its messages what it has (``"box": {"ok": 1, "have": <ver>}``, or ``{"ok": 0, "err":
...}`` when it can't draw), and sends ``{"ev": "act", "id": ..., "ver": ...}`` for a click,
``{"ev": "move", "x": .., "y": ..}`` after a drag (shares of the game's picture) and ``{"ev": "reset"}`` for a
double-click on the top. While the mod draws the box, the overlay window stays hidden; without it (an older mod,
or the box failed) the window draws it, if this Python has Tk.
"""
from __future__ import annotations

import json
import logging
import threading
import time
import webbrowser
from typing import Any

from . import overlay as ov

log = logging.getLogger("companion.gamebox")
CHUNK = 48_000  # bytes of JSON per datagram
TICK_S = 0.15
KEEP_VERSIONS = 3  # clicks on a box a moment old still count


def prepare(bl: list[dict[str, Any]], lang: str, acts: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """The blocks as the mod draws them: each clickable thing gets an id (``acts`` says what it does), and each
    bar its number as text (the mod has no translations)."""
    n = 0

    def act(a: dict[str, Any]) -> str:
        nonlocal n
        n += 1
        k = f"a{n}"
        acts[k] = a
        return k

    out = []
    for b in bl:
        b = dict(b)
        t = b.get("t")
        if t == "header":
            b["id"] = act({"do": "gear"})
        elif t == "check":
            b["id"] = act({"changes": {b["key"]: not b["on"]}}) if b.get("enabled") else ""
        elif t == "choice":
            b["options"] = [[v, name, "" if v == b.get("value") else act({"changes": {b["key"]: v}})]
                            for v, name in b.get("options", [])]
        elif t == "step":
            for d in ("up", "down"):
                b[d + "_id"] = "" if b.get(d) is None else act({"changes": {b["key"]: b[d]}})
        elif t == "action":
            b["id"] = act({"changes": b["changes"]} if b.get("changes") else {"do": b.get("do") or "open_page"})
        elif t == "bars":
            b["items"] = [dict(it, v=ov.bar_text(it["d"], b.get("unit", "points"), lang)) for it in b.get("items", [])]
        elif t == "row" and b.get("bar"):
            b["bar"] = dict(b["bar"], v=ov.bar_text(b["bar"]["d"], "points", lang))
        out.append(b)
    return out


class GameBox:
    def __init__(self, app: Any) -> None:
        self.app = app
        self.settings_open = False  # ⚙ shows the settings in the box; ⚙ again goes back
        self.ver = int(time.time() * 1000) % 1_000_000_000  # a restarted companion starts from a new number
        self._sig: str | None = None
        self._data = b""
        self._acts: dict[int, dict[str, dict[str, Any]]] = {}
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.sends = 0  # boxes sent (for the tests and the log)

    # -------------------------------------------------------------- state
    @property
    def active(self) -> bool:
        """Is our mod drawing the box in the game?"""
        b = getattr(self.app, "bridge", None)
        return bool(b is not None and b.alive and b.box_ok)

    @property
    def error(self) -> str:
        b = getattr(self.app, "bridge", None)
        return str(getattr(b, "box_err", "") or "") if b is not None else ""

    def model(self) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
        s = self.app.settings
        _, bl, key = ov.box_view(self.app, self.settings_open)
        lang = str(s.get("language") or "en")
        acts: dict[str, dict[str, Any]] = {}
        m = {"show": True, "lang": lang,
             "scale": min(max(float(s.get("overlay_scale") or 1.0), 0.6), 2.0),
             "opacity": min(max(float(s.get("overlay_opacity") or 0.92), 0.3), 1.0),
             "x": ov._share(s, "overlay_x"), "y": ov._share(s, "overlay_y"),
             "key": json.dumps(key, default=str), "blocks": prepare(bl, lang, acts)}
        return m, acts

    # -------------------------------------------------------------- sending
    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="gamebox", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.wait(TICK_S):
            try:
                if self.active:
                    self.push()
            except Exception:  # noqa: BLE001
                log.exception("sending the box failed")

    def push(self) -> bool:
        """Send the box if it changed; returns whether it was sent."""
        m, acts = self.model()
        sig = json.dumps(m, ensure_ascii=False, sort_keys=True, default=str)
        with self._lock:
            if sig == self._sig:
                return False
            self.ver += 1
            self._sig = sig
            self._data = json.dumps(dict(m, ver=self.ver), ensure_ascii=False, default=str).encode("utf-8")
            self._acts[self.ver] = acts
            for v in [v for v in self._acts if v <= self.ver - KEEP_VERSIONS]:
                del self._acts[v]
            ver, data = self.ver, self._data
        self._send(ver, data)
        return True

    def _send(self, ver: int, data: bytes) -> None:
        b = self.app.bridge
        if b is None:
            return
        parts = [data[i:i + CHUNK] for i in range(0, len(data), CHUNK)] or [b""]
        for i, part in enumerate(parts):
            b.send(f"SACB {ver} {i} {len(parts)}\n".encode("ascii") + part)
        self.sends += 1

    def on_heartbeat(self) -> None:
        """The mod said what it has: send the box again if it lacks the current one, else say it's current."""
        b = self.app.bridge
        if b is None or not b.box_ok:
            return
        if not self.push():
            with self._lock:
                ver, data = self.ver, self._data
            if b.box_have != ver and data:
                self._send(ver, data)
            else:
                b.send(f"SACK {ver}\n".encode("ascii"))

    # -------------------------------------------------------------- what the player did
    def on_event(self, msg: dict[str, Any]) -> None:
        ev = msg.get("ev")
        try:
            if ev == "act":
                with self._lock:
                    a = self._acts.get(int(msg.get("ver", -1)), {}).get(str(msg.get("id")))
                if a is None:
                    return
                if a.get("do") == "gear":
                    self.settings_open = not self.settings_open
                elif a.get("do") == "open_page":
                    url = getattr(self.app, "url", "") or f"http://127.0.0.1:{self.app.settings.get('web_port')}/"
                    threading.Thread(target=webbrowser.open, args=(url,), name="open-page", daemon=True).start()
                elif a.get("changes"):
                    self._change(a["changes"])
            elif ev == "move":
                x, y = (min(max(float(msg[k]), 0.0), 1.0) for k in ("x", "y"))
                self._change({"overlay_x": round(x, 4), "overlay_y": round(y, 4)})
            elif ev == "reset":
                self._change({"overlay_x": -1.0, "overlay_y": -1.0})
            else:
                return
        except (TypeError, ValueError, KeyError):
            return
        self.push()

    def _change(self, changes: dict[str, Any]) -> None:
        change = getattr(self.app, "change_settings", None)
        (change or self.app.settings.update)(changes)
