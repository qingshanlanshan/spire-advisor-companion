"""Taking the mod's port over from the mod's own server, so the game and the companion can start in any order.

When the game starts first, the mod starts its own advisor server on its port (47800) and connects to it.
The companion starts the same server on its side port as usual, then stops the mod's one and listens on the
port in its place. The mod's client reconnects within a moment and from then on its requests go through the
companion; when the mod starts its server again, that server finds the port taken and exits, and the mod
keeps using the companion (the mod does the same when the companion was there first).

Only a process whose command line runs ``advisor_server.py`` from the installed mod's server folder on that
port is ever stopped. Nothing of the mod is changed.
"""
from __future__ import annotations

import os
import re
import signal
import subprocess

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def listener_pid(port: int, netstat_text: str | None = None) -> int | None:
    """The process listening on a local TCP port (``netstat -ano``), or None."""
    text = _netstat() if netstat_text is None else netstat_text
    for line in text.splitlines():
        parts = line.split()
        # TCP  127.0.0.1:47800  0.0.0.0:0  LISTENING  26432 (the state word may be localized; the foreign
        # address of a listening socket is always the zero address)
        if (len(parts) >= 4 and parts[0].upper() == "TCP" and parts[1].rsplit(":", 1)[-1] == str(port)
                and parts[2] in ("0.0.0.0:0", "[::]:0")):
            try:
                return int(parts[-1])
            except ValueError:
                continue
    return None


def _netstat() -> str:
    try:
        out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, timeout=20,
                             creationflags=_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout.decode("ascii", errors="replace")


def command_line(pid: int) -> str:
    """A process's command line ("" if it can't be read)."""
    ps = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8; "
          f"(Get-CimInstance Win32_Process -Filter 'ProcessId={int(pid)}').CommandLine")
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True,
                             timeout=30, creationflags=_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout.decode("utf-8", errors="replace").strip()


def _norm(s: str) -> str:
    return s.replace("/", "\\").replace('"', "").lower()


def is_mod_server(cmdline: str, server_dir: str | os.PathLike, port: int) -> bool:
    """True for the installed mod's own advisor server on ``port`` (and nothing else)."""
    c = _norm(cmdline)
    script = _norm(os.path.join(str(server_dir), "advisor_server.py"))
    return script in c and re.search(rf"--port\s+{int(port)}(\s|$)", c) is not None


def stop(pid: int) -> None:
    os.kill(int(pid), signal.SIGTERM)  # TerminateProcess on Windows
