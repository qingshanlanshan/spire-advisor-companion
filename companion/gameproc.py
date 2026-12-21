"""Is the game running? Read from Windows' own list of processes (standard library only).

Everything ctypes needs is made once, here: ctypes keeps every structure type it has made a pointer to, so a
check that defines its own each time leaks a little on every call.
"""
from __future__ import annotations

import ctypes
import sys
from ctypes import wintypes

from .paths import GAME_EXE


class _Entry(ctypes.Structure):  # PROCESSENTRY32W
    _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD), ("szExeFile", ctypes.c_wchar * 260)]


_k32 = None
if sys.platform == "win32":
    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    _k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    _k32.Process32FirstW.argtypes = _k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_Entry)]
    _k32.CloseHandle.argtypes = [wintypes.HANDLE]
_INVALID = ctypes.c_void_p(-1).value


def pid_of(exe: str) -> int:
    """The process id of a running program by its file name, 0 if it isn't running."""
    if _k32 is None:
        return 0
    snap = _k32.CreateToolhelp32Snapshot(2, 0)  # TH32CS_SNAPPROCESS
    if not snap or snap == _INVALID:
        return 0
    try:
        e = _Entry()
        e.dwSize = ctypes.sizeof(_Entry)
        ok = _k32.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            if e.szExeFile.lower() == exe.lower():
                return int(e.th32ProcessID)
            ok = _k32.Process32NextW(snap, ctypes.byref(e))
        return 0
    finally:
        _k32.CloseHandle(snap)


def game_running() -> bool:
    return pid_of(GAME_EXE) != 0
