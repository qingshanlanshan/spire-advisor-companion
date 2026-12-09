"""Companion settings, stored in ``settings.local.json`` next to the project (git-ignored)."""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from .paths import project_dir

DEFAULTS: dict[str, Any] = {
    "language": "en",              # "en" | "zh"
    "record": False,               # save every exchange to recordings/ (test frames)
    "listen_port": 47800,          # where the mod connects
    "upstream_port": 47810,        # where the mod's own server runs under the companion
    "web_port": 47801,
    "mod_dir": "",                 # override auto-detected mod folder
    "mod_python": "",              # override the mod's Python
    "launch_game": True,
    "exit_with_game": True,
    "preload_model": True,         # load the model onto the GPU when a decision arrives (no GPU work until a click)
    "stop_after_game_idle_min": 5,  # stop when the game hasn't been running for this long (0 = never)
    "stop_when_page_closed": True,  # last page tab closed: release the model; stop too unless the game runs
    "review_log": True,            # keep each run's decisions for the run review (%LOCALAPPDATA%\\SpireWhatIf\\runs)
    "review_keep_runs": 50,        # run logs kept (oldest deleted first)
}
PUBLIC_EDITABLE = ("language", "record", "review_log")


class Settings:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (project_dir() / "settings.local.json")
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
                    self._data[k] = v
            data = dict(self._data)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.path)
        return self.public()
