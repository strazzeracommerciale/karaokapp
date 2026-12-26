"""Priorità bassa per download e ffmpeg, così non rubano la riproduzione."""

from __future__ import annotations

import ctypes
import logging
import sys
from ctypes import wintypes

logger = logging.getLogger(__name__)

_THREAD_PRIORITY_BELOW_NORMAL = -1
_BELOW_NORMAL_PRIORITY_CLASS = 0x00004000
_TH32CS_SNAPPROCESS = 0x00000002
_PROCESS_SET_INFORMATION = 0x0200
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_FFMPEG_NAMES = frozenset({"ffmpeg.exe", "ffprobe.exe"})


class _ProcessEntry32(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


def _kernel32() -> ctypes.WinDLL:
    """Carica kernel32 con i tipi HANDLE a 64 bit, altrimenti il thread risulta invalido."""
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentThread.restype = wintypes.HANDLE
    kernel32.GetCurrentThread.argtypes = []
    kernel32.SetThreadPriority.argtypes = [wintypes.HANDLE, ctypes.c_int]
    kernel32.SetThreadPriority.restype = wintypes.BOOL
    kernel32.GetThreadPriority.argtypes = [wintypes.HANDLE]
    kernel32.GetThreadPriority.restype = ctypes.c_int
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry32)]
    kernel32.Process32FirstW.restype = wintypes.BOOL
    kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry32)]
    kernel32.Process32NextW.restype = wintypes.BOOL
    kernel32.GetCurrentProcessId.restype = wintypes.DWORD
    kernel32.GetCurrentProcessId.argtypes = []
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.SetPriorityClass.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.SetPriorityClass.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    return kernel32


def current_thread_priority() -> int | None:
    """Priorità del thread corrente, oppure None fuori da Windows."""
    if sys.platform != "win32":
        return None
    kernel32 = _kernel32()
    return int(kernel32.GetThreadPriority(kernel32.GetCurrentThread()))


def lower_current_thread_priority() -> None:
    """Porta il thread corrente sotto la priorità normale, solo su Windows."""
    if sys.platform != "win32":
        return
    kernel32 = _kernel32()
    handle = kernel32.GetCurrentThread()
    if not kernel32.SetThreadPriority(handle, _THREAD_PRIORITY_BELOW_NORMAL):
        logger.warning(
            "Priorità thread download non abbassata, errore %s",
            ctypes.get_last_error(),
        )


def lower_ffmpeg_children() -> None:
    """Abbassa la priorità dei processi ffmpeg/ffprobe figli di questo programma."""
    if sys.platform != "win32":
        return
    kernel32 = _kernel32()
    snapshot = kernel32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
    invalid = ctypes.c_void_p(-1).value
    if not snapshot or snapshot == invalid:
        logger.warning("Elenco processi non disponibile per abbassare ffmpeg")
        return
    try:
        entry = _ProcessEntry32()
        entry.dwSize = ctypes.sizeof(_ProcessEntry32)
        if not kernel32.Process32FirstW(snapshot, ctypes.byref(entry)):
            return
        parent = kernel32.GetCurrentProcessId()
        while True:
            name = entry.szExeFile.lower()
            if entry.th32ParentProcessID == parent and name in _FFMPEG_NAMES:
                _set_below_normal(kernel32, int(entry.th32ProcessID))
            if not kernel32.Process32NextW(snapshot, ctypes.byref(entry)):
                break
    finally:
        kernel32.CloseHandle(snapshot)


def _set_below_normal(kernel32: ctypes.WinDLL, pid: int) -> None:
    handle = kernel32.OpenProcess(
        _PROCESS_SET_INFORMATION | _PROCESS_QUERY_LIMITED_INFORMATION,
        False,
        pid,
    )
    if not handle:
        return
    try:
        if not kernel32.SetPriorityClass(handle, _BELOW_NORMAL_PRIORITY_CLASS):
            logger.debug("Priorità ffmpeg %s non abbassata", pid)
    finally:
        kernel32.CloseHandle(handle)
