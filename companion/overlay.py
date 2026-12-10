"""The overlay: a see-through panel drawn on top of the game window.

``blocks`` turns a panel (from ``auto.Auto.panel``) into simple display blocks; the overlay window and the page's
preview both draw those. The window is a Tk toplevel in its own thread. It never takes the focus: clicking it
leaves the game in front. Drag it anywhere (the place is kept, as a share of the game's picture); double-click
its top to put it back. Its header (always there, even with nothing else to show) has the companion's name,
version and state, and ⚙: the settings, in the box; ⚙ again goes back. It shows only while the game window
is in front.

Our mod normally draws the same box inside the game (``gamebox.py``, ``bridge/Box.cs``); the window here only
draws it when the mod can't (an older mod, or its box failed), and needs a Python with Tk.
"""
from __future__ import annotations

import ctypes
import json
import logging
import os
import sys
import threading
import time
import webbrowser
from typing import Any

log = logging.getLogger("companion.overlay")
GAME_EXE = "slaythespire2.exe"

# ---------------------------------------------------------------------- what to draw (no Tk here)
MAX_ROWS = {"event": 6, "choice": 4, "card": 5, "route": 4}
MAX_UPGRADES = 3  # an upgrade screen: the top few cards, each with what the upgrade changes and why


def _signed(d: float, digits: int = 1) -> str:
    """"+2.1", "−1.3" (a real minus sign), "0"."""
    v = round(float(d), digits)
    if v == 0:
        return "0"
    return ("+" if v > 0 else "−") + f"{abs(v):.{digits}f}"


def _reasons(lang: str, r: dict[str, Any], pick: bool) -> list[str]:
    """The row's reasons, one per line (no numbers: SpireAdvisor already shows the odds)."""
    from whatif.i18n import w

    out = list(r.get("reasons") or ([r["reason"]] if r.get("reason") else []))
    if not pick:  # the stock "nothing in particular" line belongs to the pick only
        out = [x for x in out if x not in {w(lang, k + "_nothing") for k in ("card", "event", "map")}]
    return out


MIN_SCALE = 2.0  # points: the bars' half-width at least this, so noise stays short


def _scale(values: list[float]) -> float:
    return max([MIN_SCALE] + [abs(v) for v in values])


def _no_bar(lang: str, r: dict[str, Any], on: bool) -> str:
    """Why an option has no bar where the others have one (its relic gives a choice on pickup), or that its bar
    is an average (its relic gives a random relic)."""
    from whatif.i18n import w

    if not on:
        return ""
    if r.get("no_bar"):
        return w(lang, "bar_none_pickup")
    if r.get("chosen") and r.get("delta") is not None:
        return w(lang, "bar_best_upg", r["chosen"])
    return w(lang, "bar_avg", r["avg_n"]) if r.get("avg_n") and r.get("delta") is not None else ""


def _bar(r: dict[str, Any], scale: float, on: bool) -> dict[str, Any] | None:
    """The change in the model's win chance after this choice, against the reference (Skip, no change)."""
    if not on or r.get("delta") is None or r.get("ref"):
        return None
    return {"d": float(r["delta"]), "scale": scale}


def _last_fight(lang: str, x: dict[str, Any]) -> str:
    from whatif.i18n import w

    room = w(lang, "fr_" + x["room"])
    lost = x["lost"]
    text = w(lang, "ov_last_fight" if lost >= 0 else "ov_last_fight_heal", room, x["floor"], abs(lost))
    e = x.get("expected_start")
    if e is not None:
        text += (w(lang, "ov_last_fight_exp", e) if e >= 0.5 else w(lang, "ov_last_fight_exp_gain", -e) if e <= -0.5
                 else w(lang, "ov_last_fight_exp_none"))
    return text + ("。" if lang == "zh" else ".")


def _next_fight(lang: str, room: str | None, nf: dict[str, Any] | None) -> str:
    """"Elites this act so far: 15 HP lost on average (3 fights); the model expected 18." for a fight room."""
    from whatif.i18n import w

    a = (nf or {}).get(room or "")
    if not a:
        return ""
    text = w(lang, "nf_" + a["source"], w(lang, "nf_" + room), a["lost"], a["n"])
    if a.get("expected") is not None:
        text += w(lang, "nf_exp", max(0.0, a["expected"]))
    return text + ("。" if lang == "zh" else ".")


def blocks(panel: dict[str, Any] | None, settings: Any) -> list[dict[str, Any]]:
    out = _blocks(panel, settings)
    if not panel or panel.get("status") != "ready":
        return out
    if settings.get("show_fight_hp") and panel.get("last_fight") and panel["kind"] in ("route", "card"):
        out.insert(1, {"t": "text", "style": "small", "text": _last_fight(panel["lang"], panel["last_fight"])})
    return out


def _blocks(panel: dict[str, Any] | None, settings: Any) -> list[dict[str, Any]]:
    from whatif.i18n import w

    if not panel:
        return []
    lang, kind = panel["lang"], panel["kind"]
    d0 = panel.get("data") or {}
    out: list[dict[str, Any]] = [{"t": "title", "text": d0.get("title") or w(lang, "ov_" + kind),
                                  "sub": w(lang, "ov_floor", panel["floor"])}]
    if panel["status"] == "working":
        return out + [{"t": "text", "text": w(lang, "ov_working"), "style": "muted"}]
    if panel["status"] == "error":
        return out + [{"t": "text", "text": w(lang, "ov_error", panel["error"]), "style": "muted"}]
    d = panel["data"] or {}
    if kind == "route":
        if panel.get("by_hand"):
            out.append({"t": "text", "text": w(lang, "ov_planned", panel["floor"]), "style": "muted"})
        routes = d.get("routes", [])
        pick = d.get("pick_row")
        if d.get("summary"):
            out.append({"t": "text", "text": d["summary"], "style": "normal"})
        if d.get("map"):
            pnodes = next((r["nodes"] for r in routes if r["row"] == pick), [])
            out.append({"t": "map", "map": d["map"], "pick": pnodes,
                        "alts": [r["nodes"] for r in routes if r["row"] != pick]})
        rows = sorted(d.get("rows", []), key=lambda r: -(r.get("share") or 0.0))
        nf = d.get("next_fights") if settings.get("show_next_fight") else None
        for r in rows[:MAX_ROWS["route"]]:
            c = r.get("counts") or {}
            out.append({"t": "row", "label": r["label"], "pick": r["row"] == pick,
                        "tag": w(lang, "ov_counts", c.get("elites", 0), c.get("rests", 0), c.get("shops", 0),
                                 c.get("unknown", 0)) if c else "",
                        "fight": _next_fight(lang, r.get("first_type"), nf),
                        "reasons": _reasons(lang, r, r["row"] == pick)})
        st = d.get("status") or {}
        if settings.get("show_strengths") and (st.get("strengths") or st.get("weaknesses")):
            sc = _scale([x["points"] for x in st.get("strengths", []) + st.get("weaknesses", [])])
            for key, head in (("strengths", "ov_strengths"), ("weaknesses", "ov_weaknesses")):
                if st.get(key):
                    out.append({"t": "head", "text": w(lang, head)})
                    out.append({"t": "bars", "unit": "points", "scale": sc,
                                "items": [{"text": x["text"], "d": x["points"]} for x in st[key]]})
        rd = st.get("ready")
        if settings.get("show_ready") and rd:
            out.append({"t": "text", "text": rd["text"],
                        "style": {True: "good", False: "bad"}.get(rd.get("ok"), "muted")})
        return out
    if kind == "fight":
        x = d.get("fight") or {}
        out[0]["text"] = w(lang, "ov_fight_" + x.get("room", "Monster"))
        # The model's prediction of what the whole fight costs: when it began, and now (from how it's going).
        # Then what it has cost so far, on the same scale.
        pred = [{"text": w(lang, k), "d": max(0.0, x[f])} for k, f in (("ov_fight_exp_start", "expected_start"),
                                                                         ("ov_fight_exp_now", "expected_now"))
                if x.get(f) is not None]
        lost = [{"text": w(lang, "ov_fight_lost"), "d": max(0, x.get("lost", 0))}]
        sc = max([1.0] + [i["d"] for i in pred + lost])
        if pred:
            out.append({"t": "head", "text": w(lang, "ov_fight_pred")})
            out.append({"t": "bars", "unit": "hp", "one_sided": True, "items": pred, "scale": sc, "indent": 1})
        out.append({"t": "bars", "unit": "hp", "one_sided": True, "items": lost, "scale": sc, "strong": True})
        return out
    if kind == "card":
        wants_on = bool(settings.get("show_wants"))
        win_on = bool(settings.get("show_win"))
        rows = d.get("rows", [])
        best = max(rows, key=lambda r: r.get("share") or 0.0)["row"] if rows else None
        shown = sorted(rows, key=lambda r: -(r.get("share") or 0.0))[:MAX_ROWS["card"]]
        sc = _scale([r["delta"] for r in shown if r.get("delta") is not None])
        for r in shown:
            tag = w(lang, "ov_rank", r["rank"], r["rank_of"]) if wants_on and r.get("rank") else ""
            out.append({"t": "row", "label": r["label"], "pick": r["row"] == best,
                        "tag": tag, "bar": _bar(r, sc, win_on), "reasons": _reasons(lang, r, r["row"] == best)})
        W = d.get("wants")
        if wants_on and W:
            if W.get("n_beat") is not None:
                out.append({"t": "text", "text": w(lang, "ov_beat", W["n_beat"], W["n"]), "style": "small"})
            for line in W.get("lines", []):
                out.append({"t": "text", "text": line, "style": "small"})
        return out
    if kind in ("event", "choice"):
        rows = d.get("rows", [])
        n = MAX_UPGRADES if d.get("upgrade") else MAX_ROWS[kind]
        win_on = bool(settings.get("show_win"))
        sc = _scale([r["delta"] for r in rows[:n] if r.get("delta") is not None])
        for r in rows[:n]:
            pk = r["row"] == d.get("pick_row")
            out.append({"t": "row", "label": r["label"], "pick": pk, "tag": _no_bar(lang, r, win_on),
                        "bar": _bar(r, sc, win_on), "reasons": _reasons(lang, r, pk)})
        if len(rows) > n:
            out.append({"t": "text", "text": w(lang, "ov_more", len(rows) - n), "style": "muted"})
        return out
    if kind == "deck":
        if d.get("pwin") is not None:
            out.append({"t": "text", "text": w(lang, "ov_deck_win", 100 * d["pwin"], d.get("size", "?")),
                        "style": "muted"})
        if d.get("relies"):
            out.append({"t": "head", "text": w(lang, "ov_relies")})
            out += [{"t": "text", "text": x["text"], "style": "normal"} for x in d["relies"][:3]]
        if d.get("wants"):
            out.append({"t": "head", "text": w(lang, "ov_would_like")})
            out += [{"t": "text", "text": x["text"], "style": "normal"} for x in d["wants"][:3]]
        return out
    return out


# ---------------------------------------------------------------------- the game window (Win32)
if sys.platform == "win32":
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    user32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    user32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.GetParent.argtypes = [wintypes.HWND]
    user32.GetParent.restype = wintypes.HWND
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_long]
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                    ctypes.c_int, ctypes.c_uint]
    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM,
                                       wintypes.LPARAM]
    user32.CallWindowProcW.restype = LRESULT
    user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
    user32.SetWindowLongPtrW.restype = ctypes.c_void_p
    user32.GetAsyncKeyState.restype = ctypes.c_short
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                    ctypes.POINTER(wintypes.DWORD)]

    def _pid_of(hwnd: int) -> int:
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return int(pid.value)

    def _exe_of(pid: int) -> str:
        h = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(1024)
            n = wintypes.DWORD(1024)
            if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
                return buf.value
            return ""
        finally:
            kernel32.CloseHandle(h)

    def find_game_window(pid: int | None = None) -> int | None:
        """The game's largest visible window (``pid`` if known, else by its exe name)."""
        found: list[tuple[int, int]] = []
        exe_cache: dict[int, bool] = {}

        def cb(hwnd: int, _: int) -> bool:
            if not user32.IsWindowVisible(hwnd):
                return True
            p = _pid_of(hwnd)
            if pid is not None:
                ok = p == pid
            else:
                if p not in exe_cache:
                    exe_cache[p] = _exe_of(p).lower().endswith(GAME_EXE)
                ok = exe_cache[p]
            if ok:
                r = client_rect(hwnd)
                if r is not None:
                    found.append((r[2] * r[3], hwnd))
            return True

        user32.EnumWindows(WNDENUMPROC(cb), 0)
        return max(found)[1] if found else None

    def client_rect(hwnd: int) -> tuple[int, int, int, int] | None:
        rc = wintypes.RECT()
        if not user32.GetClientRect(hwnd, ctypes.byref(rc)):
            return None
        pt = wintypes.POINT(0, 0)
        user32.ClientToScreen(hwnd, ctypes.byref(pt))
        w, h = rc.right - rc.left, rc.bottom - rc.top
        if w < 200 or h < 150:
            return None
        return (pt.x, pt.y, w, h)

    def game_in_front(hwnd: int) -> bool:
        fg = user32.GetForegroundWindow()
        return bool(fg) and (fg == hwnd or _pid_of(fg) == _pid_of(hwnd))

    def mouse_down() -> bool:
        return bool(user32.GetAsyncKeyState(0x01) & 0x8000)  # VK_LBUTTON

    def ours_of(hwnd: int) -> bool:
        return _pid_of(hwnd) == os.getpid()

    def ours_in_front() -> bool:
        fg = user32.GetForegroundWindow()
        return bool(fg) and ours_of(fg)

else:  # pragma: no cover - the overlay is Windows-only
    def mouse_down() -> bool:
        return False

    def ours_in_front() -> bool:
        return False

    def ours_of(hwnd: int) -> bool:
        return False

    def find_game_window(pid: int | None = None) -> int | None:
        return None

    def client_rect(hwnd: int) -> tuple[int, int, int, int] | None:
        return None

    def game_in_front(hwnd: int) -> bool:
        return False


# ---------------------------------------------------------------------- the window (Tk, own thread)
BG, EDGE, FG, MUTED, ACCENT, BAR_BG = "#15171d", "#3a3f4b", "#ece8de", "#a7a294", "#e2b453", "#2b303b"
GOOD, BAD = "#7cc47f", "#e0705f"
NODE = {"Monster": "#9aa0a6", "Elite": "#e06c5a", "RestSite": "#6cc070", "Shop": "#e2c453", "Unknown": "#a98bd8",
        "Treasure": "#e8a33d", "Boss": "#d0453a", "Ancient": "#5ec8d8"}
LETTER = {"Monster": "", "Elite": "E", "RestSite": "R", "Shop": "$", "Unknown": "?", "Treasure": "T", "Boss": "B",
          "Ancient": "A"}
FONT = "Microsoft YaHei UI"


def _px(gh: int, scale: float) -> int:
    """Text size in pixels for a game picture ``gh`` pixels high."""
    return int(min(max(gh / 64.0, 12), 22) * scale)


def _share(s: Any, key: str) -> float:
    try:
        return float(s.get(key))
    except (TypeError, ValueError):
        return -1.0


def moved(s: Any) -> bool:
    return _share(s, "overlay_x") >= 0 and _share(s, "overlay_y") >= 0


def place(rect: tuple[int, int, int, int], width: int, height: int, s: Any) -> tuple[int, int]:
    """Where the box goes over the game's picture: where it was dragged to, else at the right side near the
    top; always inside the picture."""
    gx, gy, gw, gh = rect
    if moved(s):
        x, y = gx + round(_share(s, "overlay_x") * gw), gy + round(_share(s, "overlay_y") * gh)
    else:
        x, y = gx + gw - width - int(0.012 * gw), gy + int(0.09 * gh)
    return min(max(x, gx), gx + gw - width), min(max(y, gy), gy + gh - height)


# ---------------------------------------------------------------------- the header, always on the box
def status_line(b: dict[str, Any], lang: str) -> tuple[str, bool]:
    """The header's second line: the companion's state, SpireAdvisor's version, the model. And: is it a problem?"""
    from whatif.i18n import w

    parts, warn = [], False
    st = b.get("status")
    if st == "starting":
        parts.append(w(lang, "hdr_starting"))
    elif st == "takeover":
        parts.append(w(lang, "hdr_takeover"))
    elif st == "error":
        parts.append(w(lang, "hdr_error", str(b.get("detail") or "")[:120]))
        warn = True
    if b.get("mod_version"):
        parts.append(f"SpireAdvisor {b['mod_version']}")
    eng = str(b.get("engine") or "")
    if eng == "ready":
        model = str(b.get("model") or "").split("-")[0] or "?"
        parts.append(w(lang, "hdr_model", model, "CPU" if b.get("device") == "CPU" else "GPU"))
    elif eng == "loading":
        parts.append(w(lang, "hdr_loading"))
    elif eng.startswith("error"):
        parts.append(w(lang, "hdr_model_error", eng[6:].strip()[:120]))
        warn = True
    elif eng:
        parts.append(w(lang, "hdr_idle"))
    if b.get("bridge") is False:
        parts.append(w(lang, "hdr_no_bridge"))
        warn = True
    return " · ".join(parts), warn


def bar_text(d: float, unit: str, lang: str) -> str:
    """The number next to a bar."""
    from whatif.i18n import w

    return w(lang, "ov_hp", f"{abs(d):.0f}") if unit == "hp" else w(lang, "ov_points", _signed(d))


def box_view(app: Any, settings_open: bool) -> tuple[str, list[dict[str, Any]], tuple]:
    """What the box shows now: its view ("panel", "settings" or "idle": just the header), its blocks (the
    header first), and a key that changes when a new panel comes up (it then starts at the top)."""
    s = app.settings
    auto = getattr(app, "auto", None)
    panel = auto.panel() if auto is not None else None
    lang = str(s.get("language") or "en")
    if settings_open:
        view, body = "settings", settings_blocks(s, lang)
    elif panel:
        view, body = "panel", blocks(panel, s)
    else:  # nothing to show: just the header, so the box is always there to find
        view, body = "idle", []
    key = (view, (panel or {}).get("kind"), (panel or {}).get("seq")) if view == "panel" else (view,)
    return view, [header_block(app, lang, settings_open)] + body, key


def header_block(app: Any, lang: str, settings_open: bool) -> dict[str, Any]:
    from . import __version__

    brief = getattr(app, "brief", None)
    try:
        b = brief() if brief is not None else {}
    except Exception as e:  # noqa: BLE001
        b = {"status": "error", "detail": f"{type(e).__name__}: {e}"}
    text, warn = status_line(b, lang)
    return {"t": "header", "text": "SpireAdvisor Companion", "version": f"v{__version__}", "status": text,
            "warn": warn, "active": settings_open}


# ---------------------------------------------------------------------- the settings, in the box
STEPS = {"overlay_scale": (0.6, 2.0, 0.1), "overlay_opacity": (0.3, 1.0, 0.05)}
CHECKS = (("show_route", "set_route", 0), ("show_strengths", "set_strengths", 1), ("show_ready", "set_ready", 1),
          ("show_next_fight", "set_next_fight", 1),
          ("show_card_reward", "set_card", 0), ("show_wants", "set_wants", 1),
          ("show_event", "set_event", 0), ("show_card_choice", "set_choice", 0), ("show_deck", "set_deck", 0),
          ("show_fight_hp", "set_fight_hp", 0), ("show_win", "set_win", 0))


def step(key: str, value: Any, d: int) -> Any:
    """The setting's next value up (d = 1) or down (d = -1), or None at the end."""
    if key == "logs_keep":
        from .settings import LOGS_KEEP

        v = int(value or 10)
        nxt = [x for x in LOGS_KEEP if (x > v if d > 0 else x < v)]
        return (nxt[0] if d > 0 else nxt[-1]) if nxt else None
    lo, hi, inc = STEPS[key]
    v = float(value)
    n = min(max(round(v + d * inc, 2), lo), hi)
    return None if abs(n - v) < 1e-9 else n


def _shown(key: str, value: Any) -> str:
    return str(int(value)) if key == "logs_keep" else f"{round(100 * float(value))}%"


def settings_blocks(s: Any, lang: str) -> list[dict[str, Any]]:
    """The settings, drawn in the box over the game (the same ones as on the page)."""
    from whatif.i18n import w

    out: list[dict[str, Any]] = [
        {"t": "title", "text": w(lang, "set_title"), "sub": ""},
        {"t": "choice", "key": "language", "text": w(lang, "set_language"), "value": s.get("language") or "en",
         "options": [["en", "English"], ["zh", "中文"]]},
        {"t": "head", "text": w(lang, "set_show")}]
    parent = ""
    for key, label, sub in CHECKS:
        if not sub:
            parent = key
        out.append({"t": "check", "key": key, "text": w(lang, label), "on": bool(s.get(key)), "sub": sub,
                    "enabled": bool(s.get(parent)) or not sub})
    out.append({"t": "head", "text": w(lang, "set_box")})
    for key, label in (("overlay_scale", "set_size"), ("overlay_opacity", "set_opacity")):
        v = s.get(key)
        out.append({"t": "step", "key": key, "text": w(lang, label), "value": _shown(key, v),
                    "down": step(key, v, -1), "up": step(key, v, 1)})
    if moved(s):
        out.append({"t": "action", "text": w(lang, "set_reset"), "changes": {"overlay_x": -1.0, "overlay_y": -1.0}})
    out.append({"t": "head", "text": w(lang, "set_logs_head")})
    v = s.get("logs_keep")
    out.append({"t": "step", "key": "logs_keep", "text": w(lang, "set_logs"), "value": _shown("logs_keep", v),
                "down": step("logs_keep", v, -1), "up": step("logs_keep", v, 1)})
    out.append({"t": "action", "text": w(lang, "set_page"), "do": "open_page", "style": "small"})
    return out


class Overlay:
    def __init__(self, app: Any) -> None:
        self.app = app
        self._stop = threading.Event()
        self.shown = False
        self.error = ""
        self._sig: str | None = None
        self._hwnd_game: int | None = None
        self._last_find = 0.0
        self._thread: threading.Thread | None = None
        self._geo = ""
        self._rect: tuple[int, int, int, int] | None = None
        self._press: tuple[int, int, int, int, Any] | None = None  # pointer and box at the press, the widget
        self._dragging = False
        self._drop: tuple[int, int] | None = None  # where the box is being dragged to
        self._oldproc: int | None = None
        self._newproc: Any = None
        self._prev_fg: int | None = None  # what was in front when the overlay started
        self._settings_open = False  # ⚙ shows the settings in the box; ⚙ again goes back
        self._view = ""  # "panel", "settings" or "idle" (just the header)
        self._last_blocks: list[dict[str, Any]] = []
        # The header stays; what's below it scrolls (mouse wheel) when it is taller than the box may be.
        self.head: Any = None
        self.cv: Any = None  # the scrolling view; self.body sits in it
        self._thumb: Any = None
        self._body_item: Any = None
        self._scroll_key: Any = None  # a new panel starts at the top; the same one keeps its place
        self._line = 20  # pixels a wheel step moves, a third of a notch
        self._thumb_at: tuple[int, int, int, int] | None = None

    def start(self) -> None:
        if sys.platform != "win32":
            return
        self._thread = threading.Thread(target=self._run, name="overlay", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        t = self._thread
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=3.0)  # Tk must be torn down on its own thread

    # -------------------------------------------------------------- thread
    def _run(self) -> None:
        try:
            try:  # coordinates in real pixels, like the game's
                user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
            except Exception:  # noqa: BLE001
                pass
            import tkinter as tk
            import tkinter.font as tkfont

            self.tk, self.tkfont = tk, tkfont
            self._prev_fg = user32.GetForegroundWindow()
            self.root = tk.Tk()
            self.root.withdraw()
            self.win = tk.Toplevel(self.root)
            self.win.withdraw()
            self.win.overrideredirect(True)
            self.win.configure(bg=EDGE)
            self.win.attributes("-topmost", True)
            self.head = tk.Frame(self.win, bg=BG)
            self.head.pack(fill="x", padx=1, pady=(1, 0))
            self.cv = tk.Canvas(self.win, bg=BG, highlightthickness=0, bd=0, yscrollincrement=1, height=1)
            self.cv.pack(fill="both", expand=True, padx=1, pady=(0, 1))
            self.body = tk.Frame(self.cv, bg=BG)
            self._body_item = self.cv.create_window(0, 0, window=self.body, anchor="nw")
            self._thumb = tk.Frame(self.win, bg="#5c6270")  # where you are, when there is more to see
            self.win.update_idletasks()
            self.hwnd = int(user32.GetParent(self.win.winfo_id()) or self.win.winfo_id())
            self._no_activate()
            self._styles()
            self.root.bind_all("<ButtonPress-1>", self._on_press)
            self.root.bind_all("<B1-Motion>", self._on_motion)
            self.root.bind_all("<ButtonRelease-1>", self._on_release)
            self.root.bind_all("<Double-Button-1>", self._on_double)
            # Windows sends the wheel to the window under the pointer ("scroll inactive windows", on by
            # default), and Tk to the widget under it, focused or not: the game keeps the focus.
            self.root.bind_all("<MouseWheel>", self._on_wheel)
            self.win.attributes("-alpha", 0.0)
            self.win.geometry("10x10+-32000+-32000")
            self.win.deiconify()
            self._styles()
            self.root.update()
            self._give_back()
            self.root.after(200, self._tick)
            self.root.mainloop()
        except ImportError as e:
            if "tkinter" not in str(e):
                raise
            self.error = ("This Python has no Tk (SpireAdvisor's own Python leaves it out), so the overlay window "
                          "can't be drawn; our mod draws the box in the game instead.")
            log.warning("no overlay: %s", e)
        except Exception as e:  # noqa: BLE001
            self.error = f"{type(e).__name__}: {e}"
            log.exception("overlay stopped")
        finally:
            self.shown = False
            self.body = self.head = self.cv = self._thumb = self.win = self.root = None  # drop Tk on its thread
            self._newproc = None
            import gc

            gc.collect()

    def _styles(self) -> None:
        GWL_EXSTYLE = -20
        ex = user32.GetWindowLongW(self.hwnd, GWL_EXSTYLE)
        # layered: see-through; tool window: no taskbar button; no-activate: never focused; topmost.
        # Not transparent to clicks: the box can be dragged and has buttons.
        want = (ex | 0x00080000 | 0x00000080 | 0x08000000 | 0x00000008) & ~0x00000020
        if want != ex:
            user32.SetWindowLongW(self.hwnd, GWL_EXSTYLE, want)

    def _no_activate(self) -> None:
        """Clicking the box never activates it, so the game keeps the focus (Tk would otherwise focus the box
        after a click)."""
        if self._oldproc:
            return

        def proc(hwnd: int, msg: int, wp: int, lp: int) -> int:
            if msg == 0x0021:  # WM_MOUSEACTIVATE
                return 3  # MA_NOACTIVATE: the click still arrives
            return user32.CallWindowProcW(self._oldproc, hwnd, msg, wp, lp)

        self._newproc = WNDPROC(proc)
        self._oldproc = user32.SetWindowLongPtrW(self.hwnd, -4, ctypes.cast(self._newproc, ctypes.c_void_p))  # GWLP_WNDPROC
        if not self._oldproc:
            self._newproc = None

    # -------------------------------------------------------------- dragging and the buttons
    def _on_press(self, e: Any) -> None:
        self._press = (e.x_root, e.y_root, self.win.winfo_x(), self.win.winfo_y(), e.widget)
        self._dragging = False

    def _on_motion(self, e: Any) -> None:
        p = self._press
        if p is None:
            return
        dx, dy = e.x_root - p[0], e.y_root - p[1]
        if not self._dragging and abs(dx) + abs(dy) < 4:
            return
        self._dragging = True
        self._drop = (p[2] + dx, p[3] + dy)
        self.win.geometry(f"+{self._drop[0]}+{self._drop[1]}")

    def _on_release(self, e: Any) -> None:
        p, self._press = self._press, None
        if p is None:
            return
        if self._dragging:
            self._end_drag()
        else:
            action = getattr(p[4], "_ov_action", None)
            if action is not None:
                action()

    def _end_drag(self) -> None:
        self._dragging = False
        self._press = None
        r, drop, self._drop = self._rect, self._drop, None
        if r is None or drop is None:
            return
        x, y = drop  # not winfo_x/y: the move may not have been applied yet
        self.app.settings.update({"overlay_x": round((x - r[0]) / r[2], 4), "overlay_y": round((y - r[1]) / r[3], 4)})
        self._geo = ""

    def _on_wheel(self, e: Any) -> None:
        """Scroll what's below the header: three lines a notch."""
        if self.cv is None or not self._overflow():
            return
        step = int(-e.delta / 120 * 3 * self._line)
        if step:
            self.cv.yview_scroll(step, "units")
            self._place_thumb()

    def _overflow(self) -> int:
        """How much of what's below the header doesn't fit (pixels)."""
        return max(0, self.body.winfo_reqheight() - self.cv.winfo_height())

    def _place_thumb(self) -> None:
        view = self.cv.winfo_height()
        total = self.body.winfo_reqheight()
        if total <= view + 1 or view <= 1:
            at = None
        else:
            top, bottom = self.cv.yview()
            h = min(max(int(view * (bottom - top)), 12), view)
            at = (self.win.winfo_width() - 6, self.cv.winfo_y() + min(int(top * view), view - h), 3, h)
        if at == self._thumb_at:
            return
        self._thumb_at = at
        if at is None:
            self._thumb.place_forget()
        else:
            self._thumb.place(x=at[0], y=at[1], width=at[2], height=at[3])
            self._thumb.lift()

    def _on_double(self, e: Any) -> None:
        if getattr(e.widget, "_ov_title", False):  # double-click the title: back to its place
            self._change({"overlay_x": -1.0, "overlay_y": -1.0})

    def _change(self, changes: dict[str, Any]) -> None:
        change = getattr(self.app, "change_settings", None)
        (change or self.app.settings.update)(changes)
        self._sig = None
        self._geo = ""

    def _toggle_settings(self) -> None:
        self._settings_open = not self._settings_open
        self._sig = None

    def _open_page(self) -> None:
        url = getattr(self.app, "url", "") or f"http://127.0.0.1:{self.app.settings.get('web_port')}/"
        threading.Thread(target=webbrowser.open, args=(url,), name="open-page", daemon=True).start()

    def _give_back(self) -> None:
        """Tk activates its window when it starts, and Windows lets it take the foreground when the game (in
        front) started the companion. Whenever a window of ours is in front, hand it back: to the game, else to
        whatever was in front before."""
        if not ours_in_front():
            return
        to = None
        for h in (self._hwnd_game, self._prev_fg):
            if h and user32.IsWindow(h) and user32.IsWindowVisible(h) and not ours_of(h):
                to = h
                break
        if to is None:
            to = find_game_window(None)
        if to:
            user32.SetForegroundWindow(to)
            log.info("gave the foreground back to the game")

    def _tick(self) -> None:
        if self._stop.is_set():
            self.root.destroy()
            return
        try:
            self._give_back()
            self._update()
        except Exception:  # noqa: BLE001
            log.exception("overlay update failed")
        self.root.after(150, self._tick)

    def _game_window(self) -> int | None:
        h = self._hwnd_game
        if h and user32.IsWindow(h) and user32.IsWindowVisible(h):
            return h
        now = time.time()
        if now - self._last_find < 1.5:
            return None
        self._last_find = now
        b = getattr(self.app, "bridge", None)
        pid = b.pid if (b is not None and b.alive) else None
        self._hwnd_game = find_game_window(pid) or (find_game_window(None) if pid else None)
        return self._hwnd_game

    def _hide(self) -> None:
        if self.shown:
            self.win.attributes("-alpha", 0.0)
            self.win.geometry("+-32000+-32000")
            self._geo = ""
            self.shown = False

    def _update(self) -> None:
        s = self.app.settings
        if self._dragging:  # leave the box where the pointer has it until it is dropped
            if mouse_down():
                return
            self._end_drag()
        gb = getattr(self.app, "gamebox", None)
        if gb is not None and gb.active:  # our mod draws the box in the game itself
            self._hide()
            return
        hwnd = self._game_window()
        rect = client_rect(hwnd) if hwnd else None
        if rect is None or user32.IsIconic(hwnd) or not game_in_front(hwnd):
            self._hide()
            return
        self._rect = rect
        gx, gy, gw, gh = rect
        scale = float(s.get("overlay_scale") or 1.0)
        width = int(min(max(0.25 * gw, 320), 600) * scale)
        lang = str(s.get("language") or "en")
        view, bl, key = box_view(self.app, self._settings_open)
        sig = json.dumps([view, bl, width, gh, scale, lang], ensure_ascii=False, default=str)
        if sig != self._sig:
            self._render(bl, width, gh, scale)
            self._sig, self._view = sig, view
        self.win.update_idletasks()
        head_h, body_h = self.head.winfo_reqheight(), self.body.winfo_reqheight()
        view_h = max(1, min(body_h, int(0.86 * gh) - head_h - 2))  # the rest scrolls
        self.cv.itemconfigure(self._body_item, width=width - 2)
        self.cv.configure(height=view_h, scrollregion=(0, 0, width - 2, body_h))
        if key != self._scroll_key:
            self.cv.yview_moveto(0)
            self._scroll_key = key
        height = head_h + view_h + 2
        x, y = place(rect, width, height, s)
        geo = f"{width}x{height}+{x}+{y}"
        if geo != self._geo:
            self.win.geometry(geo)
            self.win.update_idletasks()  # resize now, not on a later idle pass
            self._geo = geo
        self._place_thumb()
        alpha = min(max(float(s.get("overlay_opacity") or 0.92), 0.3), 1.0)
        if not self.shown or abs(float(self.win.attributes("-alpha")) - alpha) > 0.01:
            self.win.attributes("-alpha", alpha)
            self._styles()
            # keep above the game without taking the focus (HWND_TOPMOST, no move / size / activate)
            user32.SetWindowPos(self.hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
            self.shown = True

    # -------------------------------------------------------------- drawing
    def _clickable(self, wdg: Any, action: Any, fg: str = MUTED, hover: str = ACCENT) -> None:
        wdg._ov_action = action
        wdg.configure(cursor="hand2")
        wdg.bind("<Enter>", lambda e: e.widget.configure(fg=hover))
        wdg.bind("<Leave>", lambda e: e.widget.configure(fg=fg))

    def _render(self, bl: list[dict[str, Any]], width: int, gh: int, scale: float) -> None:
        tk, tkfont = self.tk, self.tkfont
        for c in self.head.winfo_children() + self.body.winfo_children():
            c.destroy()
        px = _px(gh, scale)
        self._line = max(8, int(px * 1.4))  # one line of text, for the wheel
        self._last_blocks = bl
        f_title = tkfont.Font(family=FONT, size=-int(px * 1.15), weight="bold")
        f_norm = tkfont.Font(family=FONT, size=-px)
        f_bold = tkfont.Font(family=FONT, size=-px, weight="bold")
        f_small = tkfont.Font(family=FONT, size=-int(px * 0.88))
        pad = int(px * 0.8)
        inner = width - 2 * pad - 2
        for b in bl:
            t = b["t"]
            if t == "header":
                self._header(b, pad, px, f_bold, f_small, inner)
            elif t == "title":
                row = tk.Frame(self.body, bg=BG, cursor="fleur")
                row.pack(fill="x", padx=pad, pady=(int(pad * 0.6), int(pad * 0.4)))
                title = tk.Label(row, text=b["text"], font=f_title, fg=ACCENT, bg=BG)
                title.pack(side="left")
                sub = tk.Label(row, text=b.get("sub", ""), font=f_small, fg=MUTED, bg=BG)
                sub.pack(side="right")
                for wdg in (row, title, sub):
                    wdg._ov_title = True  # type: ignore[attr-defined]
            elif t == "head":
                tk.Label(self.body, text=b["text"], font=f_bold, fg=ACCENT, bg=BG, anchor="w").pack(
                    fill="x", padx=pad, pady=(int(pad * 0.5), 0))
            elif t == "text":
                style = b.get("style", "normal")
                font = f_small if style == "small" else f_norm
                fg = {"normal": FG, "good": GOOD, "bad": BAD}.get(style, MUTED)
                tk.Label(self.body, text=b["text"], font=font, fg=fg, bg=BG,
                         wraplength=inner, justify="left", anchor="w").pack(fill="x", padx=pad, pady=(0, int(pad * 0.35)))
            elif t == "bars":
                left = pad + (int(px * 1.1) if b.get("indent") else 0)
                for it in b.get("items", []):
                    line = tk.Frame(self.body, bg=BG)
                    line.pack(fill="x", padx=(left, pad), pady=(int(pad * 0.3) if b.get("strong") else 0, int(pad * 0.2)))
                    self._bar(line, it["d"], b.get("scale", MIN_SCALE), b.get("unit", "points"), inner, px, f_small,
                              one_sided=bool(b.get("one_sided")), lang=self._lang())
                    tk.Label(line, text=it["text"], font=f_bold if b.get("strong") else f_small, fg=FG, bg=BG,
                             anchor="w", justify="left", wraplength=int(inner * 0.5)).pack(side="left", fill="x")
            elif t == "row":
                self._row(b, inner, pad, px, f_norm, f_bold, f_small)
            elif t in ("choice", "check", "step", "action"):
                self._control(b, inner, pad, px, f_norm, f_bold, f_small)
            elif t == "map":
                self._map(b, inner, min(int(0.36 * gh), int(1.05 * inner)), pad)
        tk.Frame(self.body, bg=BG, height=int(pad * 0.6)).pack(fill="x")

    def _header(self, b: dict[str, Any], pad: int, px: int, f_bold: Any, f_small: Any, inner: int) -> None:
        """The companion's name and version, its state, and ⚙ (the settings; ⚙ again goes back). It stays at
        the top while the rest scrolls."""
        tk = self.tk
        top = tk.Frame(self.head, bg=BG, cursor="fleur")
        top.pack(fill="x", padx=pad, pady=(int(pad * 0.7), 0))
        name = tk.Label(top, text=b["text"], font=f_bold, fg=FG, bg=BG)
        name.pack(side="left")
        ver = tk.Label(top, text=b.get("version", ""), font=f_small, fg=MUTED, bg=BG)
        ver.pack(side="left", padx=(int(px * 0.4), 0))
        on = bool(b.get("active"))
        gear = tk.Label(top, text="⚙", font=f_bold, fg=ACCENT if on else MUTED, bg=BAR_BG if on else BG,
                        padx=int(px * 0.3))
        self._clickable(gear, self._toggle_settings, fg=ACCENT if on else MUTED, hover=ACCENT if not on else FG)
        gear.pack(side="right")
        status = tk.Label(self.head, text=b.get("status", ""), font=f_small, fg="#e8c15a" if b.get("warn") else MUTED,
                          bg=BG, anchor="w", justify="left", wraplength=inner, cursor="fleur")
        status.pack(fill="x", padx=pad, pady=(0, int(pad * 0.5)))
        for wdg in (top, name, ver, status):
            wdg._ov_title = True  # type: ignore[attr-defined]
        if len(self._last_blocks) > 1:  # a line between the header and what follows
            tk.Frame(self.head, bg=EDGE, height=1).pack(fill="x", padx=pad)

    def _control(self, b: dict[str, Any], inner: int, pad: int, px: int, f_norm: Any, f_bold: Any,
                 f_small: Any) -> None:
        """One line of the settings: a language choice, a check box, a − value + stepper, or a link."""
        tk, t = self.tk, b["t"]
        row = tk.Frame(self.body, bg=BG)
        indent = int(px * 1.4) if b.get("sub") else 0
        row.pack(fill="x", padx=(pad + indent, pad), pady=(int(pad * 0.3), int(pad * 0.3)))
        if t == "check":
            on, enabled = b["on"], b["enabled"]
            box = tk.Label(row, text="☑" if on else "☐", font=f_bold, fg=ACCENT if on and enabled else MUTED, bg=BG)
            box.pack(side="left")
            text = tk.Label(row, text=b["text"], font=f_norm, fg=FG if enabled else MUTED, bg=BG, anchor="w",
                            justify="left", wraplength=inner - indent - 2 * px)
            text.pack(side="left", fill="x", padx=(int(px * 0.4), 0))
            if enabled:
                act = (lambda k=b["key"], v=not on: self._change({k: v}))
                for wdg, fg in ((box, ACCENT if on else MUTED), (text, FG)):
                    self._clickable(wdg, act, fg=fg)
            return
        if t == "action":
            lab = tk.Label(row, text=b["text"], font=f_small if b.get("style") == "small" else f_norm, fg=ACCENT,
                           bg=BG, anchor="w", justify="left", wraplength=inner)
            lab.pack(side="left")
            act = (lambda c=b.get("changes"): self._change(c)) if b.get("changes") else self._open_page
            self._clickable(lab, act, fg=ACCENT, hover=FG)
            return
        tk.Label(row, text=b["text"], font=f_norm, fg=FG, bg=BG, anchor="w").pack(side="left")
        if t == "choice":
            for val, name in reversed(b["options"]):
                on = val == b["value"]
                lab = tk.Label(row, text=name, font=f_bold if on else f_norm, fg=BG if on else FG,
                               bg=ACCENT if on else BAR_BG, padx=int(px * 0.5))
                lab.pack(side="right", padx=(int(px * 0.3), 0))
                if not on:
                    self._clickable(lab, lambda k=b["key"], v=val: self._change({k: v}), fg=FG)
            return
        # step: − value +
        for glyph, target in (("+", b["up"]), (None, None), ("−", b["down"])):
            if glyph is None:
                tk.Label(row, text=b["value"], font=f_bold, fg=FG, bg=BG, width=5).pack(side="right")
                continue
            lab = tk.Label(row, text=glyph, font=f_bold, fg=MUTED if target is None else FG, bg=BAR_BG,
                           padx=int(px * 0.45))
            lab.pack(side="right")
            if target is not None:
                self._clickable(lab, lambda k=b["key"], v=target: self._change({k: v}), fg=FG)

    def _row(self, b: dict[str, Any], inner: int, pad: int, px: int, f_norm: Any, f_bold: Any, f_small: Any) -> None:
        tk = self.tk
        top = tk.Frame(self.body, bg=BG)
        top.pack(fill="x", padx=pad, pady=(int(pad * 0.45), 0))
        color = ACCENT if b.get("pick") else FG
        tk.Label(top, text=("▶ " if b.get("pick") else "") + b["label"], font=f_bold, fg=color, bg=BG,
                 anchor="w", wraplength=inner, justify="left").pack(side="left", fill="x")
        for extra in (b.get("tag"), b.get("fight")):
            if extra:
                tk.Label(self.body, text=extra, font=f_small, fg=MUTED, bg=BG, anchor="w", justify="left",
                         wraplength=inner).pack(fill="x", padx=pad)
        if b.get("bar"):
            line = tk.Frame(self.body, bg=BG)
            line.pack(fill="x", padx=pad, pady=(int(pad * 0.1), int(pad * 0.1)))
            self._bar(line, b["bar"]["d"], b["bar"]["scale"], "points", inner, px, f_small, lang=self._lang(),
                      side="left")
        lines = b.get("reasons") or ([b["reason"]] if b.get("reason") else [])
        for k, line in enumerate(lines):
            tk.Label(self.body, text="· " + line, font=f_small, fg=FG if b.get("pick") else MUTED, bg=BG,
                     wraplength=inner, justify="left", anchor="w").pack(
                fill="x", padx=pad, pady=(0, int(pad * 0.2) if k == len(lines) - 1 else 0))

    def _lang(self) -> str:
        try:
            return str(self.app.settings.get("language") or "en")
        except Exception:  # noqa: BLE001
            return "en"

    def _bar(self, parent: Any, d: float, scale: float, unit: str, inner: int, px: int, f_small: Any, *,
             one_sided: bool = False, lang: str = "en", side: str = "right") -> None:
        """A bar for a number: from the middle, green to the right for gains and red to the left for losses
        (``one_sided``: from the left edge, for HP lost); then the number."""
        tk = self.tk
        bw, bh = int(inner * 0.3), max(8, int(px * 0.7))
        box = tk.Frame(parent, bg=BG)
        box.pack(side=side)
        cv = tk.Canvas(box, width=bw, height=bh, bg=BG, highlightthickness=0, bd=0)
        cv.pack(side="left", pady=(int(px * 0.15), 0))
        cv.create_rectangle(0, 0, bw, bh, fill=BAR_BG, outline="")
        color = BAD if one_sided or d < 0 else GOOD
        frac = min(1.0, abs(d) / max(scale, 1e-9))
        if one_sided:
            if frac > 0:
                cv.create_rectangle(0, 0, max(1, int(bw * frac)), bh, fill=BAD, outline="")
        else:
            mid = bw // 2
            n = int(mid * frac)
            if n > 0:
                cv.create_rectangle(mid, 0, mid + n, bh, fill=color, outline="") if d > 0 else \
                    cv.create_rectangle(mid - n, 0, mid, bh, fill=color, outline="")
            cv.create_line(mid, 0, mid, bh, fill=MUTED)
        text = bar_text(d, unit, lang)
        tk.Label(box, text=text, font=f_small, fg=color if round(d, 1) else MUTED, bg=BG,
                 width=max(7, len(text))).pack(side="left", padx=(int(px * 0.4), int(px * 0.3)))

    def _map(self, b: dict[str, Any], inner: int, height: int, pad: int) -> None:
        tk = self.tk
        m = b["map"]
        nodes = {n["id"]: n for n in m.get("nodes", [])}
        if not nodes:
            return
        cv = tk.Canvas(self.body, width=inner, height=height, bg=BG, highlightthickness=0, bd=0)
        cv.pack(padx=pad, pady=(int(pad * 0.3), int(pad * 0.3)))
        rows = [n["row"] for n in nodes.values()]
        cols = [n["col"] for n in nodes.values()]
        r0, r1, c0, c1 = min(rows), max(rows), min(cols), max(cols)
        rad = max(4, min(10, int(height / max(1, (r1 - r0 + 1)) * 0.28)))
        mx, my = rad + 3, rad + 3

        def xy(n: dict[str, Any]) -> tuple[float, float]:
            x = mx + (n["col"] - c0) / max(1, c1 - c0) * (inner - 2 * mx)
            y = my + (r1 - n["row"]) / max(1, r1 - r0) * (height - 2 * my)
            return x, y

        for a, c in m.get("edges", []):
            if a in nodes and c in nodes:
                (x0, y0), (x1, y1) = xy(nodes[a]), xy(nodes[c])
                cv.create_line(x0, y0, x1, y1, fill="#3c4250", width=1)
        cur = m.get("current", -1)

        def path(ids: list[int], color: str, w: int, dash: tuple = ()) -> None:
            seq = ([cur] if cur in nodes else []) + [i for i in ids if i in nodes]
            for a, c in zip(seq, seq[1:]):
                (x0, y0), (x1, y1) = xy(nodes[a]), xy(nodes[c])
                cv.create_line(x0, y0, x1, y1, fill=color, width=w, dash=dash, capstyle="round")

        for alt in b.get("alts", []):
            path(alt, "#7d6a40", 2, (4, 3))
        path(b.get("pick", []), ACCENT, 3)
        on_path = set(b.get("pick", []))
        for n in nodes.values():
            x, y = xy(n)
            col = NODE.get(n["type"], "#9aa0a6")
            faded = n.get("state") == "visited"
            r = rad + (2 if n["type"] == "Boss" else 0)
            cv.create_oval(x - r, y - r, x + r, y + r, fill=("#3a3d45" if faded else col),
                           outline=(ACCENT if n["id"] in on_path else ("#ffffff" if n["id"] == cur else BG)),
                           width=(2 if (n["id"] in on_path or n["id"] == cur) else 1))
            letter = LETTER.get(n["type"], "")
            if letter and r >= 6:
                cv.create_text(x, y, text=letter, fill="#15171d", font=(FONT, -max(8, int(r * 1.2)), "bold"))
        for node, num in m.get("next", []):  # the rooms you can go to next, numbered as in the rows below
            if node in nodes:
                x, y = xy(nodes[node])
                tx, ty = x + rad * 1.25, y + rad * 1.25
                cv.create_oval(tx - rad * 0.85, ty - rad * 0.85, tx + rad * 0.85, ty + rad * 0.85, fill=FG, outline=BG)
                cv.create_text(tx, ty, text=str(num), fill="#15171d", font=(FONT, -max(9, int(rad * 1.3)), "bold"))
