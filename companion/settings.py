"""Companion settings, stored in ``settings.local.json`` in the companion's data folder
(``%LOCALAPPDATA%\\SpireAdvisorCompanion``; ``paths.settings_file``)."""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from .paths import settings_file

DEFAULTS: dict[str, Any] = {
    "language": "en",              # "en" | "zh"
    # the panels over the game; each can be turned off (a panel that is off is never computed)
    "show_route": True,            # route plan on the map
    "show_card_reward": True,      # reasons on card rewards
    "show_wants": True,            # card rewards: each card's rank for the deck, and what the deck wants
    "show_event": True,            # reasons on event options
    "show_card_choice": True,      # reasons when choosing cards (remove, upgrade, transform, ...)
    "show_deck": True,             # deck check when the deck view is opened
    "show_win": True,              # bars: the change in win chance after each choice, against Skip / no change
    "show_strengths": True,        # route plan: the run's strengths and weaknesses, in win-chance points
    "show_ready": True,            # route plan: ready for the elites ahead, or not
    "show_next_fight": True,       # route plan: HP lost in fights like the next rooms (this act, or logged runs)
    "show_fight_hp": True,         # in fights: expected HP loss (start and now) and HP lost; the last fight after
    "overlay_scale": 1.0,          # text size
    "overlay_opacity": 0.92,
    "overlay_x": -1.0,             # where the box was dragged to, as a share of the game's picture (-1: right side)
    "overlay_y": -1.0,
    "logs_keep": 10,               # game logs kept in %LOCALAPPDATA%\\SpireAdvisorCompanion\\logs (one per game, always on)
    "listen_port": 47800,          # where the mod connects
    "upstream_port": 47810,        # where the mod's own server runs under the companion
    "web_port": 47801,
    "bridge_port": 47802,          # where the bridge mod says which screens are open (UDP)
    "mod_dir": "",                 # override auto-detected mod folder
    "mod_python": "",              # override the mod's Python
    "preload_model": True,         # load the model onto the GPU while the game runs
    "release_model_after_min": 5,  # free the GPU when the game has been closed this long (0 = never)
    "stop_after_idle_min": 0,      # stop when neither the game nor the page was used this long (0 = never)
}
PUBLIC_EDITABLE = ("language", "show_route", "show_card_reward", "show_wants", "show_event", "show_card_choice",
                   "show_deck", "show_win", "show_strengths", "show_ready", "show_next_fight", "show_fight_hp", "overlay_scale", "overlay_opacity", "overlay_x", "overlay_y", "logs_keep")
LOGS_KEEP = (1, 2, 3, 5, 10, 20, 30, 50)  # the choices offered


class Settings:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or settings_file()
        self._lock = threading.Lock()
        self._data: dict[str, Any] = dict(DEFAULTS)
        if self.path.is_file():
            try:
                loaded = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):  # unknown (e.g. retired) keys are dropped on the next save
                    self._data.update({k: v for k, v in loaded.items() if k in DEFAULTS})
            except (OSError, ValueError):
                pass

    def get(self, key: str) -> Any:
        with self._lock:
            return self._data.get(key, DEFAULTS.get(key))

    def public(self) -> dict[str, Any]:
        with self._lock:
            return {k: self._data.get(k, DEFAULTS.get(k)) for k in PUBLIC_EDITABLE}

    def update(self, changes: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            for k, v in changes.items():
                if k in PUBLIC_EDITABLE:
                    self._data[k] = _coerce(k, v)
            data = dict(self._data)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)
        return self.public()


def _coerce(key: str, v: Any) -> Any:
    """A value from the page, as the setting's own type (within sane limits)."""
    d = DEFAULTS[key]
    if isinstance(d, bool):
        return bool(v)
    if key in ("overlay_x", "overlay_y"):
        try:
            f = float(v)
        except (TypeError, ValueError):
            return -1.0
        return -1.0 if not f >= 0 else min(f, 0.98)
    if isinstance(d, float):
        lo, hi = {"overlay_scale": (0.6, 2.0), "overlay_opacity": (0.3, 1.0)}.get(key, (float("-inf"), float("inf")))
        try:
            return min(max(float(v), lo), hi)
        except (TypeError, ValueError):
            return d
    if key == "logs_keep":
        try:
            return min(max(int(v), 1), 50)
        except (TypeError, ValueError):
            return d
    if key == "language":
        return "zh" if v == "zh" else "en"
    return v
