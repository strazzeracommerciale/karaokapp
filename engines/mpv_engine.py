"""Motore mpv con la stessa interfaccia di VlcEngine.

Su Windows il dialogo usa named pipe e l'embed passa da HWND.
Su macOS il dialogo usa un socket Unix. Il mpv attuale apre una finestra propria:
la si allinea al widget Qt. Sul televisore la finestra nasce già sullo schermo
esterno: la geometria da sola, partendo dal Mac, non la sposta.
Il processo non viene chiuso quando si spegne il monitor esterno: resta in pausa
nel widget nascosto e, alla riaccensione, fa un solo salto alla posizione del
brano. Il tono (Rubber Band, da -5 a +5) vive sul lettore che ha l'audio.
La posizione arriva dagli eventi di mpv: la UI usa l'ultimo valore valido,
avanzato con l'orologio se il lettore sta suonando.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QScreen
from PyQt6.QtWidgets import QApplication, QWidget

import config

logger = logging.getLogger(__name__)

_PITCH_AF = "@rb:rubberband=pitch-scale={scale:.12f}:formant=preserved:engine=faster"
_PITCH_LABEL = "rb"
_PIPE_OPEN_ATTEMPTS = 80
_PIPE_OPEN_WAIT_SEC = 0.05
_PIPE_READ_WAIT_SEC = 0.01
_GENERIC_READ_WRITE = 0xC0000000
_OPEN_EXISTING = 3
_FILE_FLAG_OVERLAPPED = 0x80
_OBSERVE_TIME = 1
_OBSERVE_DURATION = 2
_OBSERVE_EOF = 3
_OBSERVE_AUDIO = 4
# Cocoa: sopra menu bar (24), icone di stato (25) e finestra HDMI (26).
_MACOS_ONTOP_LEVEL_ABOVE_MENU = 27
_AUDIO_HELP_TIMEOUT_SEC = 2.0
_MACOS_LIBS: dict[str, object] = {}
_MACOS_CF_UTF8 = 0x08000100
_MACOS_ANALOG_UIDS = {"BuiltInSpeakerDevice", "BuiltInHeadphoneDevice"}
_AUDIO_REJECT = (
    "apple tv",
    "airplay",
    "hdmi",
    "displayport",
    "display port",
    "bluetooth",
    "airpods",
    "digital",
    "spdif",
    "audio remoto",
    "remote audio",
    "-screen",
)
_AUDIO_JACK = (
    "headphone",
    "headphones",
    "cuffie",
    "jack",
    "headset",
    "auricolari",
)
_AUDIO_ANALOG = (
    "builtin",
    "built-in",
    "built in",
    "speaker",
    "speakers",
    "altoparlanti",
    "realtek",
    "analog",
)


def mpv_executable() -> Path:
    """Eseguibile mpv accanto al programma, oppure nel PATH in sviluppo."""
    if sys.platform == "win32":
        bundled = config.INSTALL_DIR / "mpv" / "mpv.exe"
        if bundled.is_file():
            return bundled
        raise RuntimeError(f"mpv non trovato: {bundled}")
    candidates = (
        config.INSTALL_DIR / "mpv.app" / "Contents" / "MacOS" / "mpv",
        config.INSTALL_DIR / "mpv" / "mpv",
        config.INSTALL_DIR / "bin" / "mpv",
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    found = shutil.which("mpv")
    if found:
        return Path(found)
    raise RuntimeError("mpv non trovato accanto al programma né nel PATH")


def parse_mpv_audio_device_help(text: str) -> list[tuple[str, str]]:
    """Estrae (nome, descrizione) dall'elenco `--audio-device=help`."""
    devices: list[tuple[str, str]] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line.startswith("'") or "' (" not in line:
            continue
        name, _, rest = line[1:].partition("' (")
        desc = rest[:-1] if rest.endswith(")") else rest
        if name:
            devices.append((name, desc))
    return devices


def list_mpv_audio_devices() -> list[tuple[str, str]]:
    """Elenca le uscite audio viste da mpv, senza aprire il lettore."""
    try:
        completed = subprocess.run(
            [str(mpv_executable()), "--no-config", "--audio-device=help"],
            capture_output=True,
            text=True,
            timeout=_AUDIO_HELP_TIMEOUT_SEC,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("Elenco uscite audio mpv non disponibile: %s", exc)
        return []
    return parse_mpv_audio_device_help(f"{completed.stdout}\n{completed.stderr}")


def _audio_blob(name: str, description: str) -> str:
    return f"{name} {description}".lower()


def _audio_rejected(name: str, description: str) -> bool:
    blob = _audio_blob(name, description)
    if name in {"auto", "openal"}:
        return True
    if " tv" in f" {blob}" or blob.endswith(" tv") or blob.startswith("tv "):
        return True
    return any(token in blob for token in _AUDIO_REJECT)


def analog_jack_device(devices: list[tuple[str, str]]) -> str | None:
    """Sceglie il jack analogico. Scarta TV, HDMI, AirPlay e il predefinito."""
    ranked: list[tuple[int, int, str]] = []
    for name, description in devices:
        if _audio_rejected(name, description):
            continue
        blob = _audio_blob(name, description)
        jack = 1 if any(token in blob for token in _AUDIO_JACK) else 0
        analog = 1 if any(token in blob for token in _AUDIO_ANALOG) else 0
        if not jack and not analog:
            continue
        native = 1 if name.startswith(("coreaudio/", "wasapi/")) else 0
        ranked.append((jack, analog + native, name))
    if not ranked:
        return None
    ranked.sort(reverse=True)
    return ranked[0][2]


def _macos_fourcc(text: str) -> int:
    return int.from_bytes(text.encode("ascii"), "big")


def _macos_coreaudio():
    """Carica CoreAudio una sola volta. Fuori da macOS non serve."""
    if sys.platform != "darwin":
        return None
    loaded = _MACOS_LIBS.get("coreaudio")
    if loaded is None:
        import ctypes
        import ctypes.util

        loaded = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreAudio"))
        _MACOS_LIBS["coreaudio"] = loaded
    return loaded


def _macos_corefoundation():
    """Carica CoreFoundation per leggere i nomi dei dispositivi."""
    if sys.platform != "darwin":
        return None
    loaded = _MACOS_LIBS.get("corefoundation")
    if loaded is None:
        import ctypes
        import ctypes.util

        loaded = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreFoundation"))
        _MACOS_LIBS["corefoundation"] = loaded
    return loaded


def _macos_address(selector: str, scope: str = "glob"):
    import ctypes

    class AudioObjectPropertyAddress(ctypes.Structure):
        _fields_ = [
            ("mSelector", ctypes.c_uint32),
            ("mScope", ctypes.c_uint32),
            ("mElement", ctypes.c_uint32),
        ]

    return AudioObjectPropertyAddress(_macos_fourcc(selector), _macos_fourcc(scope), 0)


def _macos_property_ids(object_id: int, selector: str, scope: str = "glob") -> list[int]:
    """Legge un elenco di identificativi CoreAudio."""
    core_audio = _macos_coreaudio()
    if core_audio is None:
        return []
    import ctypes

    address = _macos_address(selector, scope)
    size = ctypes.c_uint32(0)
    status = core_audio.AudioObjectGetPropertyDataSize(
        object_id,
        ctypes.byref(address),
        0,
        None,
        ctypes.byref(size),
    )
    if status != 0 or size.value < 4:
        return []
    count = size.value // 4
    data = (ctypes.c_uint32 * count)()
    status = core_audio.AudioObjectGetPropertyData(
        object_id,
        ctypes.byref(address),
        0,
        None,
        ctypes.byref(size),
        data,
    )
    if status != 0:
        return []
    return [int(data[index]) for index in range(count)]


def _macos_property_u32(object_id: int, selector: str) -> int | None:
    core_audio = _macos_coreaudio()
    if core_audio is None:
        return None
    import ctypes

    address = _macos_address(selector)
    value = ctypes.c_uint32(0)
    size = ctypes.c_uint32(ctypes.sizeof(value))
    status = core_audio.AudioObjectGetPropertyData(
        object_id,
        ctypes.byref(address),
        0,
        None,
        ctypes.byref(size),
        ctypes.byref(value),
    )
    if status != 0:
        return None
    return int(value.value)


def _macos_property_string(object_id: int, selector: str) -> str:
    core_audio = _macos_coreaudio()
    core_foundation = _macos_corefoundation()
    if core_audio is None or core_foundation is None:
        return ""
    import ctypes

    address = _macos_address(selector)
    value = ctypes.c_void_p()
    size = ctypes.c_uint32(ctypes.sizeof(value))
    status = core_audio.AudioObjectGetPropertyData(
        object_id,
        ctypes.byref(address),
        0,
        None,
        ctypes.byref(size),
        ctypes.byref(value),
    )
    if status != 0 or not value.value:
        return ""
    core_foundation.CFStringGetCStringPtr.restype = ctypes.c_char_p
    core_foundation.CFStringGetCStringPtr.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    raw = core_foundation.CFStringGetCStringPtr(value, _MACOS_CF_UTF8)
    if raw:
        text = raw.decode("utf-8", errors="replace")
    else:
        buffer = ctypes.create_string_buffer(512)
        core_foundation.CFStringGetCString.argtypes = [
            ctypes.c_void_p,
            ctypes.c_char_p,
            ctypes.c_long,
            ctypes.c_uint32,
        ]
        core_foundation.CFStringGetCString(value, buffer, 512, _MACOS_CF_UTF8)
        text = buffer.value.decode("utf-8", errors="replace")
    core_foundation.CFRelease.argtypes = [ctypes.c_void_p]
    core_foundation.CFRelease(value)
    return text


def macos_default_output_id() -> int | None:
    """Identificativo CoreAudio dell'uscita predefinita di macOS."""
    if sys.platform != "darwin":
        return None
    try:
        return _macos_property_u32(1, "dOut")
    except (OSError, AttributeError, TypeError, ValueError) as exc:
        logger.warning("Uscita predefinita macOS non leggibile: %s", exc)
        return None


def macos_analog_output_ids() -> set[int]:
    """Identificativi CoreAudio del jack analogico e degli altoparlanti interni."""
    if sys.platform != "darwin":
        return set()
    found: set[int] = set()
    try:
        for device_id in _macos_property_ids(1, "dev#"):
            uid = _macos_property_string(device_id, "uid ")
            name = _macos_property_string(device_id, "lnam")
            blob = _audio_blob(uid, name)
            if "microphone" in blob or "microfono" in blob:
                continue
            if uid in _MACOS_ANALOG_UIDS:
                found.add(device_id)
                continue
            if _audio_rejected(uid, name):
                continue
            if any(token in blob for token in _AUDIO_JACK) or any(
                token in blob for token in ("speaker", "speakers", "altoparlanti", "analog")
            ):
                found.add(device_id)
    except (OSError, AttributeError, TypeError, ValueError) as exc:
        logger.warning("Elenco jack CoreAudio non leggibile: %s", exc)
        return set()
    return found


def macos_mpv_geometry(x: int, y: int, width: int, height: int, scale: float) -> str:
    """Geometria mpv in pixel: sul Retina Qt ragiona in punti e mpv in pixel."""
    factor = scale if scale > 0 else 1.0
    pixel_w = max(1, round(width * factor))
    pixel_h = max(1, round(height * factor))
    pixel_x = round(x * factor)
    pixel_y = round(y * factor)
    return f"{pixel_w}x{pixel_h}+{pixel_x}+{pixel_y}"


def macos_ax_place_window(pid: int, x: int, y: int) -> bool:
    """Sposta la finestra mpv: su macOS la geometria IPC cambia la misura, non la posizione."""
    if sys.platform != "darwin" or pid <= 0:
        return False
    try:
        import ctypes
        import ctypes.util

        app_services = _MACOS_LIBS.get("appservices")
        core_foundation = _macos_corefoundation()
        if app_services is None:
            app_services = ctypes.cdll.LoadLibrary(ctypes.util.find_library("ApplicationServices"))
            _MACOS_LIBS["appservices"] = app_services
        if core_foundation is None:
            return False

        class CGPoint(ctypes.Structure):
            _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]

        app_services.AXUIElementCreateApplication.restype = ctypes.c_void_p
        app_services.AXUIElementCreateApplication.argtypes = [ctypes.c_int]
        app_services.AXUIElementCopyAttributeValue.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p),
        ]
        app_services.AXUIElementSetAttributeValue.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_void_p,
        ]
        app_services.AXValueCreate.restype = ctypes.c_void_p
        app_services.AXValueCreate.argtypes = [ctypes.c_int, ctypes.c_void_p]
        core_foundation.CFStringCreateWithCString.restype = ctypes.c_void_p
        core_foundation.CFStringCreateWithCString.argtypes = [
            ctypes.c_void_p,
            ctypes.c_char_p,
            ctypes.c_uint32,
        ]
        core_foundation.CFArrayGetCount.restype = ctypes.c_long
        core_foundation.CFArrayGetCount.argtypes = [ctypes.c_void_p]
        core_foundation.CFArrayGetValueAtIndex.restype = ctypes.c_void_p
        core_foundation.CFArrayGetValueAtIndex.argtypes = [ctypes.c_void_p, ctypes.c_long]
        core_foundation.CFRelease.argtypes = [ctypes.c_void_p]

        def cfstr(text: str):
            return core_foundation.CFStringCreateWithCString(
                None, text.encode("utf-8"), _MACOS_CF_UTF8
            )

        app = app_services.AXUIElementCreateApplication(pid)
        windows = ctypes.c_void_p()
        attr = cfstr("AXWindows")
        status = app_services.AXUIElementCopyAttributeValue(app, attr, ctypes.byref(windows))
        core_foundation.CFRelease(attr)
        if status != 0 or not windows.value or core_foundation.CFArrayGetCount(windows) < 1:
            if windows.value:
                core_foundation.CFRelease(windows)
            if app:
                core_foundation.CFRelease(app)
            return False
        window = core_foundation.CFArrayGetValueAtIndex(windows, 0)
        point = CGPoint(float(x), float(y))
        pos_val = app_services.AXValueCreate(1, ctypes.byref(point))
        pos_attr = cfstr("AXPosition")
        set_status = app_services.AXUIElementSetAttributeValue(window, pos_attr, pos_val)
        core_foundation.CFRelease(pos_attr)
        if pos_val:
            core_foundation.CFRelease(pos_val)
        core_foundation.CFRelease(windows)
        if app:
            core_foundation.CFRelease(app)
        return set_status == 0
    except (OSError, AttributeError, TypeError, ValueError) as exc:
        logger.warning("Posizione finestra mpv non aggiornata: %s", exc)
        return False


def macos_ax_hide_window(pid: int, width: int) -> bool:
    """Porta la finestra mpv fuori dal bordo sinistro: su questo mpv minimizzare non la toglie."""
    if sys.platform != "darwin" or pid <= 0:
        return False
    try:
        import ctypes
        import ctypes.util

        app_services = _MACOS_LIBS.get("appservices")
        core_foundation = _macos_corefoundation()
        if app_services is None:
            app_services = ctypes.cdll.LoadLibrary(ctypes.util.find_library("ApplicationServices"))
            _MACOS_LIBS["appservices"] = app_services
        if core_foundation is None:
            return False
        app_services.AXUIElementCreateApplication.restype = ctypes.c_void_p
        app_services.AXUIElementCreateApplication.argtypes = [ctypes.c_int]
        app_services.AXUIElementCopyAttributeValue.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p),
        ]
        core_foundation.CFStringCreateWithCString.restype = ctypes.c_void_p
        core_foundation.CFStringCreateWithCString.argtypes = [
            ctypes.c_void_p,
            ctypes.c_char_p,
            ctypes.c_uint32,
        ]
        core_foundation.CFArrayGetCount.restype = ctypes.c_long
        core_foundation.CFArrayGetCount.argtypes = [ctypes.c_void_p]
        core_foundation.CFRelease.argtypes = [ctypes.c_void_p]
        attr = core_foundation.CFStringCreateWithCString(None, b"AXWindows", _MACOS_CF_UTF8)
        app = app_services.AXUIElementCreateApplication(pid)
        windows = ctypes.c_void_p()
        status = app_services.AXUIElementCopyAttributeValue(app, attr, ctypes.byref(windows))
        core_foundation.CFRelease(attr)
        count = 0
        if status == 0 and windows.value:
            count = int(core_foundation.CFArrayGetCount(windows))
        if windows.value:
            core_foundation.CFRelease(windows)
        if app:
            core_foundation.CFRelease(app)
        if count < 1:
            return True
    except (OSError, AttributeError, TypeError, ValueError) as exc:
        logger.warning("Finestra mpv non nascosta: %s", exc)
        return False
    return macos_ax_place_window(pid, -max(width, 1), 0)


def macos_ax_window_origin(pid: int) -> tuple[int, int] | None:
    """Origine della finestra mpv in punti Qt. None se la finestra non c'è."""
    if sys.platform != "darwin" or pid <= 0:
        return None
    try:
        import ctypes
        import ctypes.util

        app_services = _MACOS_LIBS.get("appservices")
        core_foundation = _macos_corefoundation()
        if app_services is None:
            app_services = ctypes.cdll.LoadLibrary(ctypes.util.find_library("ApplicationServices"))
            _MACOS_LIBS["appservices"] = app_services
        if core_foundation is None:
            return None

        class CGPoint(ctypes.Structure):
            _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]

        app_services.AXUIElementCreateApplication.restype = ctypes.c_void_p
        app_services.AXUIElementCreateApplication.argtypes = [ctypes.c_int]
        app_services.AXUIElementCopyAttributeValue.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p),
        ]
        app_services.AXValueGetValue.restype = ctypes.c_bool
        app_services.AXValueGetValue.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_void_p,
        ]
        core_foundation.CFStringCreateWithCString.restype = ctypes.c_void_p
        core_foundation.CFStringCreateWithCString.argtypes = [
            ctypes.c_void_p,
            ctypes.c_char_p,
            ctypes.c_uint32,
        ]
        core_foundation.CFArrayGetCount.restype = ctypes.c_long
        core_foundation.CFArrayGetCount.argtypes = [ctypes.c_void_p]
        core_foundation.CFArrayGetValueAtIndex.restype = ctypes.c_void_p
        core_foundation.CFArrayGetValueAtIndex.argtypes = [ctypes.c_void_p, ctypes.c_long]
        core_foundation.CFRelease.argtypes = [ctypes.c_void_p]

        def cfstr(text: str):
            return core_foundation.CFStringCreateWithCString(
                None, text.encode("utf-8"), _MACOS_CF_UTF8
            )

        app = app_services.AXUIElementCreateApplication(pid)
        windows = ctypes.c_void_p()
        attr = cfstr("AXWindows")
        status = app_services.AXUIElementCopyAttributeValue(app, attr, ctypes.byref(windows))
        core_foundation.CFRelease(attr)
        if status != 0 or not windows.value or core_foundation.CFArrayGetCount(windows) < 1:
            if windows.value:
                core_foundation.CFRelease(windows)
            if app:
                core_foundation.CFRelease(app)
            return None
        window = core_foundation.CFArrayGetValueAtIndex(windows, 0)
        pos_attr = cfstr("AXPosition")
        value = ctypes.c_void_p()
        pos_status = app_services.AXUIElementCopyAttributeValue(
            window, pos_attr, ctypes.byref(value)
        )
        core_foundation.CFRelease(pos_attr)
        point = CGPoint()
        origin = None
        if pos_status == 0 and value.value:
            if app_services.AXValueGetValue(value, 1, ctypes.byref(point)):
                origin = (int(round(point.x)), int(round(point.y)))
            core_foundation.CFRelease(value)
        core_foundation.CFRelease(windows)
        if app:
            core_foundation.CFRelease(app)
        return origin
    except (OSError, AttributeError, TypeError, ValueError) as exc:
        logger.warning("Origine finestra mpv non leggibile: %s", exc)
        return None


def macos_process_output_ids(pid: int) -> list[int]:
    """Uscite CoreAudio aperte adesso dal processo indicato."""
    if sys.platform != "darwin" or pid <= 0:
        return []
    try:
        for process_object in _macos_property_ids(1, "prs#"):
            process_pid = _macos_property_u32(process_object, "ppid")
            if process_pid != pid:
                continue
            outputs = _macos_property_ids(process_object, "pdv#", "outp")
            if outputs:
                return outputs
            return _macos_property_ids(process_object, "pdv#", "glob")
    except (OSError, AttributeError, TypeError, ValueError) as exc:
        logger.warning("Uscita CoreAudio del processo %s non leggibile: %s", pid, exc)
    return []


def ipc_endpoint(role: str) -> str:
    """Nome del canale IPC verso mpv, named pipe su Windows e socket altrove."""
    if sys.platform == "win32":
        import ctypes

        pid = ctypes.windll.kernel32.GetCurrentProcessId()
        return rf"\\.\pipe\mpv-app-{pid}-{role}"
    return str(Path(tempfile.gettempdir()) / f"mpv-app-{os.getpid()}-{role}.sock")


def open_ipc(name: str) -> "_Pipe | _UnixIpc":
    """Apre il canale IPC adatto alla piattaforma."""
    if sys.platform == "win32":
        return _Pipe(name)
    return _UnixIpc(name)


def semitone_ratio(steps: int) -> float:
    """Rapporto di frequenza per uno spostamento di `steps` semitoni."""
    return 2.0 ** (steps / 12.0)


def pitch_filter(steps: int) -> str:
    """Filtro Rubber Band per `steps` semitoni. A zero il filtro è spento."""
    if steps == 0:
        return ""
    return _PITCH_AF.format(scale=semitone_ratio(steps))


def estimated_time(
    cached_time: float | None,
    cached_at: float | None,
    now: float,
    advancing: bool,
) -> float | None:
    """Posizione stimata: l'ultimo valore mpv, più il tempo trascorso se sta suonando."""
    if cached_time is None or cached_time < 0:
        return None
    if not advancing or cached_at is None:
        return float(cached_time)
    return float(cached_time) + max(0.0, now - cached_at)


def loadfile_command(path: str, start_time: float) -> tuple[object, ...]:
    """Argomenti IPC di loadfile.

    Su mpv 0.41 il terzo argomento è l'indice in scaletta, non le opzioni.
    L'offset di «Inizia da qui» va nel quarto, altrimenti il brano non parte.
    """
    if start_time > 0.2:
        return ("loadfile", path, "replace", -1, f"start={start_time:.3f}")
    return ("loadfile", path, "replace")


class _Pipe:
    """Canale named pipe verso mpv, protetto da un lock."""

    def __init__(self, name: str) -> None:
        import ctypes
        from ctypes import wintypes

        self._ctypes = ctypes
        self._wintypes = wintypes
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.kernel.CreateFileW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.LPVOID,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.HANDLE,
        ]
        self.kernel.CreateFileW.restype = ctypes.c_void_p
        self.kernel.WriteFile.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
            wintypes.LPVOID,
        ]
        self.kernel.WriteFile.restype = wintypes.BOOL
        self.kernel.ReadFile.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.POINTER(wintypes.DWORD),
            wintypes.LPVOID,
        ]
        self.kernel.ReadFile.restype = wintypes.BOOL
        self.kernel.PeekNamedPipe.argtypes = [
            ctypes.c_void_p,
            ctypes.c_void_p,
            wintypes.DWORD,
            ctypes.c_void_p,
            ctypes.POINTER(wintypes.DWORD),
            ctypes.c_void_p,
        ]
        self.kernel.PeekNamedPipe.restype = wintypes.BOOL
        self.kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        self.kernel.CloseHandle.restype = wintypes.BOOL
        self.handle = None
        self._lock = threading.Lock()
        last_error = 0
        for _ in range(_PIPE_OPEN_ATTEMPTS):
            handle = self.kernel.CreateFileW(
                name,
                _GENERIC_READ_WRITE,
                0,
                None,
                _OPEN_EXISTING,
                _FILE_FLAG_OVERLAPPED,
                None,
            )
            invalid = ctypes.c_void_p(-1).value
            if handle and handle != invalid:
                self.handle = handle
                break
            last_error = ctypes.get_last_error()
            time.sleep(_PIPE_OPEN_WAIT_SEC)
        if not self.handle:
            raise RuntimeError(f"canale mpv non aperto, errore {last_error}")
        self.request_id = 0
        self.buffer = b""
        self._events: list[dict] = []

    def call(self, *args: object, timeout: float = 0.8) -> dict:
        """Invia un comando e attende la risposta con lo stesso request_id."""
        with self._lock:
            self.request_id += 1
            request_id = self.request_id
            payload = (
                json.dumps({"command": list(args), "request_id": request_id}).encode("utf-8")
                + b"\n"
            )
            written = self._wintypes.DWORD()
            outgoing = self._ctypes.create_string_buffer(payload)
            ok = self.kernel.WriteFile(
                self.handle, outgoing, len(payload), self._ctypes.byref(written), None
            )
            if not ok:
                raise RuntimeError(
                    f"scrittura verso mpv fallita, errore {self._ctypes.get_last_error()}"
                )
            deadline = time.perf_counter() + timeout
            while time.perf_counter() < deadline:
                reply: dict | None = None
                for message in self._drain():
                    if message.get("request_id") == request_id:
                        reply = message
                    elif message.get("event"):
                        self._events.append(message)
                if reply is not None:
                    return reply
                time.sleep(_PIPE_READ_WAIT_SEC)
            raise TimeoutError(args)

    def take_events(self) -> list[dict]:
        """Ritira gli eventi già arrivati, senza inviare un nuovo comando."""
        with self._lock:
            events = self._events
            self._events = []
            for message in self._drain():
                if message.get("event"):
                    events.append(message)
            return events

    def _drain(self) -> list[dict]:
        available = self._wintypes.DWORD()
        self.kernel.PeekNamedPipe(self.handle, None, 0, None, self._ctypes.byref(available), None)
        if available.value:
            chunk = self._ctypes.create_string_buffer(available.value)
            read = self._wintypes.DWORD()
            self.kernel.ReadFile(
                self.handle, chunk, available.value, self._ctypes.byref(read), None
            )
            self.buffer += chunk.raw[: read.value]
        messages: list[dict] = []
        while b"\n" in self.buffer:
            line, self.buffer = self.buffer.split(b"\n", 1)
            line = line.strip()
            if not line:
                continue
            try:
                messages.append(json.loads(line.decode("utf-8")))
            except json.JSONDecodeError:
                continue
        return messages

    def close(self) -> None:
        """Chiude l'handle del canale."""
        with self._lock:
            if self.handle:
                self.kernel.CloseHandle(self.handle)
                self.handle = None


class _UnixIpc:
    """Canale socket Unix verso mpv, protetto da un lock."""

    def __init__(self, name: str) -> None:
        self._sock: socket.socket | None = None
        self._lock = threading.Lock()
        self.request_id = 0
        self.buffer = b""
        self._events: list[dict] = []
        last_error = ""
        for _ in range(_PIPE_OPEN_ATTEMPTS):
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                sock.connect(name)
                sock.settimeout(_PIPE_READ_WAIT_SEC)
                self._sock = sock
                break
            except OSError as exc:
                last_error = str(exc)
                sock.close()
                time.sleep(_PIPE_OPEN_WAIT_SEC)
        if self._sock is None:
            raise RuntimeError(f"canale mpv non aperto, errore {last_error}")

    def call(self, *args: object, timeout: float = 0.8) -> dict:
        """Invia un comando e attende la risposta con lo stesso request_id."""
        with self._lock:
            if self._sock is None:
                raise RuntimeError("canale mpv chiuso")
            self.request_id += 1
            request_id = self.request_id
            payload = (
                json.dumps({"command": list(args), "request_id": request_id}).encode("utf-8")
                + b"\n"
            )
            self._sock.sendall(payload)
            deadline = time.perf_counter() + timeout
            while time.perf_counter() < deadline:
                reply: dict | None = None
                for message in self._drain():
                    if message.get("request_id") == request_id:
                        reply = message
                    elif message.get("event"):
                        self._events.append(message)
                if reply is not None:
                    return reply
                time.sleep(_PIPE_READ_WAIT_SEC)
            raise TimeoutError(args)

    def take_events(self) -> list[dict]:
        """Ritira gli eventi già arrivati, senza inviare un nuovo comando."""
        with self._lock:
            events = self._events
            self._events = []
            for message in self._drain():
                if message.get("event"):
                    events.append(message)
            return events

    def _drain(self) -> list[dict]:
        if self._sock is None:
            return []
        while True:
            try:
                chunk = self._sock.recv(65536)
            except socket.timeout:
                break
            except OSError:
                break
            if not chunk:
                break
            self.buffer += chunk
        messages: list[dict] = []
        while b"\n" in self.buffer:
            line, self.buffer = self.buffer.split(b"\n", 1)
            line = line.strip()
            if not line:
                continue
            try:
                messages.append(json.loads(line.decode("utf-8")))
            except json.JSONDecodeError:
                continue
        return messages

    def close(self) -> None:
        """Chiude il socket verso mpv."""
        with self._lock:
            if self._sock is not None:
                try:
                    self._sock.close()
                except OSError:
                    logger.warning("chiusura socket mpv non riuscita")
                self._sock = None


class MpvEngine:
    """Lettore mpv embeddato in un widget Qt, oppure solo audio."""

    _alive: list["MpvEngine"] = []
    _role_seq = 0

    def __init__(self, *extra_args: str) -> None:
        flags = set(extra_args)
        self._no_video = "--no-video" in flags
        self._no_audio = "--no-audio" in flags
        self._pitch = "--karokapp-pitch" in flags
        self._hwdec_no = "--hwdec=no" in flags
        if self._no_video:
            role = "filler"
        elif self._no_audio:
            role = "ext"
        elif self._pitch:
            role = "karaoke"
        else:
            role = "video"
        MpvEngine._role_seq += 1
        self._role = f"{role}-{MpvEngine._role_seq}"
        self._pipe_name = ipc_endpoint(self._role)
        self._proc: subprocess.Popen[bytes] | None = None
        self._pipe: _Pipe | _UnixIpc | None = None
        self._hwnd: int | None = None
        self._widget: QWidget | None = None
        self._path: str | None = None
        self._has_media = False
        self._paused = True
        self._held = False
        self._eof = False
        self._eof_sent = False
        self._stopped_at = 0.0
        self._semitones = 0
        self._volume = 100
        self._muted = False
        self._leader: MpvEngine | None = None
        self._position_callback: Callable[[float], None] | None = None
        self._end_callback: Callable[[], None] | None = None
        self._hold_until = 0.0
        self._ready_at = 0.0
        self._drift_hits = 0
        self._resyncs = 0
        self._cache_lock = threading.Lock()
        self._cached_time: float | None = None
        self._cached_at: float | None = None
        self._cached_duration: float | None = None
        self._cached_eof = False
        self._observing = False
        self._pitch_filter_on = False
        self._poll_stop = threading.Event()
        self._poller: threading.Thread | None = None
        self._position_timer = QTimer()
        self._position_timer.setInterval(config.MPV_UI_POSITION_MS)
        self._position_timer.timeout.connect(self._emit_position)
        self._drift_timer = QTimer()
        self._drift_timer.setInterval(config.MPV_UI_POSITION_MS)
        self._drift_hits_needed = config.MPV_DRIFT_HITS
        self._drift_timer.timeout.connect(self._correct_drift)
        self._macos_place_timer = QTimer()
        self._macos_place_timer.setInterval(config.MPV_UI_POSITION_MS)
        self._macos_place_timer.timeout.connect(self._sync_macos_window)
        self._macos_place_sig: tuple[object, ...] | None = None
        self._audio_device: str | None = None
        self._macos_default_output: int | None = None
        self._audio_unmute_after = 0.0
        self._audio_rebind_at = 0.0
        self._audio_forced_mute = False
        self._audio_lock_guard = threading.Lock()
        self._audio_lock_stop = threading.Event()
        self._audio_lock_thread: threading.Thread | None = None
        self._audio_lock_timer = QTimer()
        self._audio_lock_timer.setInterval(config.MPV_UI_POSITION_MS)
        self._audio_lock_timer.timeout.connect(self._lock_analog_audio)
        MpvEngine._alive.append(self)

    def clone(self) -> "MpvEngine":
        """Secondo video senza audio, collegato all'orologio di questo lettore."""
        secondary = MpvEngine("--no-audio")
        secondary._leader = self
        return secondary

    def set_output_widget(self, widget: QWidget) -> None:
        """Incorpora il video nel widget. Se la finestra è la stessa, non ricrea mpv."""
        self._widget = widget
        widget.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
        widget.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors, True)
        hwnd = int(widget.winId())
        self._ensure_process(hwnd)
        self._sync_macos_window()

    def set_position_callback(self, callback: Callable[[float], None] | None) -> None:
        self._position_callback = callback
        if callback is not None:
            self._position_timer.start()

    def set_end_callback(self, callback: Callable[[], None] | None) -> None:
        self._end_callback = callback
        if callback is not None:
            self._position_timer.start()

    def set_semitones(self, steps: int) -> bool:
        """Sposta il tono di `steps` semitoni rispetto all'originale, fra -5 e +5.

        Restituisce True se mpv ha accettato il filtro, o se il processo non è ancora
        avviato e il valore verrà applicato al caricamento.
        """
        target = max(-5, min(5, int(steps)))
        if not self._pitch:
            self._semitones = target
            return True
        if self._pipe is None:
            self._semitones = target
            return True
        previous = self._semitones
        self._semitones = target
        if self._apply_pitch(timeout=1.5):
            return True
        self._semitones = previous
        return False

    def semitones(self) -> int:
        return self._semitones

    def load(
        self,
        path_or_url: str,
        loop: bool = False,
        start_time: float = 0.0,
        audio_url: str | None = None,
    ) -> None:
        """Carica un file o uno stream. Il secondo schermo non ricarica lo stesso file."""
        if not path_or_url:
            return
        self._ensure_process(self._hwnd)
        if not self._no_audio:
            self._command("set_property", "mute", True, timeout=1.5)
        self._command("set_property", "loop-file", "inf" if loop else "no")
        fresh_stop = self._stopped_at > 0 and (time.monotonic() - self._stopped_at) < 0.5
        same_file = (
            self._no_audio
            and self._has_media
            and self._path == path_or_url
            and not fresh_stop
            and not audio_url
        )
        self._eof = False
        self._eof_sent = False
        self._held = False
        self._ready_at = time.monotonic() + 1.5
        self._hold_until = time.monotonic() + 2.5
        self._drift_hits = 0
        self._reset_cache(start_time)
        if same_file:
            logger.info(
                "Secondo schermo già sul brano, salto a %.3f: %s",
                start_time,
                self._role,
            )
            self.seek(start_time)
            if self._leader is not None and not self._drift_timer.isActive():
                self._drift_timer.start()
            return
        reply = self._command(*loadfile_command(path_or_url, start_time), timeout=2.0)
        if reply is None or reply.get("error") not in (None, "success"):
            logger.error("Caricamento mpv non riuscito (%s): %s", self._role, reply)
            return
        self._path = path_or_url
        if not self._no_audio:
            self._audio_unmute_after = time.monotonic() + config.MPV_COMMAND_TIMEOUT_SEC
        self._has_media = True
        self._paused = False
        self._command("set_property", "audio-files", [audio_url] if audio_url else [], timeout=1.5)
        if self._pitch:
            self._apply_pitch(timeout=1.5)
        self._lock_analog_audio()
        self._command("set_property", "volume", self._volume, timeout=1.5)
        if self._leader is not None and not self._drift_timer.isActive():
            self._drift_timer.start()
        logger.info("mpv carica %s (start=%.3f, ruolo=%s)", path_or_url, start_time, self._role)
        self._sync_macos_window()

    def play(self) -> None:
        self._ensure_process(self._hwnd)
        self._paused = False
        self._held = False
        self._command("set_property", "pause", False)
        if self._position_callback is not None or self._end_callback is not None:
            self._position_timer.start()
        if self._leader is not None and self._has_media and not self._drift_timer.isActive():
            self._drift_timer.start()

    def pause(self) -> None:
        self._paused = True
        self._command("set_property", "pause", True)

    def stop(self) -> None:
        """Ferma il brano. Il secondo schermo resta vivo, solo in pausa."""
        self._stopped_at = time.monotonic()
        self._paused = True
        self._eof = False
        self._eof_sent = False
        self._position_timer.stop()
        if self._proc is None:
            return
        if self._no_audio:
            # In pausa la finestra resta sul televisore e AX non riesce a spostarla.
            # Lo stop toglie la finestra; il load successivo la rifà nascere.
            self._held = True
            self._has_media = False
            self._drift_hits = 0
            self._drift_timer.stop()
            self._command("stop")
            self._sync_macos_window()
            return
        self._held = False
        self._has_media = False
        self._reset_cache(0.0)
        self._command("stop")
        self._sync_macos_window()

    def seek(self, seconds: float) -> None:
        mode = "absolute+exact" if self._no_audio else "absolute"
        self._eof = False
        self._eof_sent = False
        target = max(0.0, float(seconds))
        self._command("seek", target, mode, timeout=config.MPV_COMMAND_TIMEOUT_SEC)
        with self._cache_lock:
            self._cached_time = target
            self._cached_at = time.monotonic()
            self._cached_eof = False
        if self._no_audio:
            self._drift_hits = 0
            self._hold_until = time.monotonic() + 2.5
            self._ready_at = time.monotonic() + 1.2

    def set_mute(self, mute: bool) -> None:
        self._muted = bool(mute)
        if not self._no_audio:
            self._lock_analog_audio()

    def set_volume(self, volume: int) -> None:
        self._volume = max(0, min(100, int(volume)))
        if not self._no_audio:
            self._command("set_property", "volume", self._volume)

    def get_position(self) -> float:
        duration = self.get_duration()
        if duration <= 0:
            return 0.0
        return max(0.0, min(1.0, (self.get_time() / 1000.0) / duration))

    def get_time(self) -> int:
        """Millisecondi correnti. Se mpv non risponde, resta l'ultimo valore valido."""
        estimated = self._estimated_time()
        if estimated is None:
            return 0
        return int(estimated * 1000)

    def get_duration(self) -> float:
        """Durata in secondi. Se mpv non risponde, resta l'ultima durata valida."""
        with self._cache_lock:
            if self._cached_duration is not None and self._cached_duration > 0:
                return self._cached_duration
        return 0.0

    def is_playing(self) -> bool:
        return self._has_media and not self._paused and not self._held and not self._eof

    def shutdown(self) -> None:
        proc = self._proc
        pipe = self._pipe
        self._proc = None
        self._pipe = None
        self._has_media = False
        self._path = None
        self._paused = True
        self._position_timer.stop()
        self._drift_timer.stop()
        self._macos_place_timer.stop()
        self._audio_lock_timer.stop()
        self._stop_audio_lock_thread()
        self._stop_poller()
        if pipe is not None:
            try:
                pipe.call("quit", timeout=0.3)
            except Exception as exc:
                logger.warning("Chiusura mpv %s: %s", self._role, exc)
            pipe.close()
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=2)
            except subprocess.TimeoutExpired:
                proc.kill()
        if sys.platform != "win32":
            socket_path = Path(self._pipe_name)
            if socket_path.exists():
                try:
                    socket_path.unlink()
                except OSError:
                    logger.warning("socket mpv non rimosso: %s", socket_path)

    @classmethod
    def shutdown_all(cls) -> None:
        for engine in list(cls._alive):
            engine.shutdown()
        cls._alive.clear()

    def _filter(self) -> str:
        return pitch_filter(self._semitones)

    def _apply_pitch(self, timeout: float) -> bool:
        """Accende Rubber Band solo fuori dalla tonalità originale.

        Il primo scostamento inserisce il filtro. I clic successivi cambiano
        solo il pitch, senza ricostruire la catena audio.
        """
        if self._semitones == 0:
            if not self._pitch_filter_on:
                return True
            reply = self._command("set_property", "af", "", timeout=timeout)
            ok = reply is not None and reply.get("error") in (None, "success")
            if ok:
                self._pitch_filter_on = False
            return ok
        scale = f"{semitone_ratio(self._semitones):.12f}"
        if self._pitch_filter_on:
            reply = self._command(
                "af-command",
                _PITCH_LABEL,
                "set-pitch",
                scale,
                timeout=timeout,
            )
            if reply is not None and reply.get("error") in (None, "success"):
                return True
        reply = self._command("set_property", "af", self._filter(), timeout=timeout)
        ok = reply is not None and reply.get("error") in (None, "success")
        if ok:
            self._pitch_filter_on = True
        return ok

    def _hide_macos_window(self) -> bool:
        """Nasconde la finestra mpv quando il widget non deve mostrare video."""
        self._command("set_property", "fullscreen", False)
        width = 1
        if self._widget is not None:
            width = max(self._widget.width(), 1)
            if self._no_audio:
                screen = self._widget.screen()
                if screen is not None:
                    width = max(screen.geometry().width(), width)
        if self._proc is None:
            return False
        return macos_ax_hide_window(self._proc.pid, width)

    def _sync_macos_window(self) -> None:
        """Allinea la finestra mpv al widget: su questo mpv --wid non incorpora il video."""
        if sys.platform != "darwin" or self._no_video or self._pipe is None:
            return
        widget = self._widget
        host_hidden = widget is None or widget.window().isMinimized()
        # Il secondario resta visibile anche se il widget Qt è coperto:
        # nasconderlo minimizzava mpv e lasciava il televisore nero.
        widget_hidden = widget is None or (not self._no_audio and not widget.isVisible())
        if host_hidden or widget_hidden or self._held or not self._has_media:
            signature: tuple[object, ...] = ("hidden",)
            if signature == self._macos_place_sig:
                return
            if self._hide_macos_window():
                self._macos_place_sig = signature
            else:
                self._macos_place_sig = None
            return
        host = widget.window()
        minimized = self._get("window-minimized") is True
        if host.isFullScreen() or self._no_audio:
            screen = widget.screen()
            if screen is None:
                return
            geo = screen.geometry()
            geometry = f"{geo.width()}x{geo.height()}+{geo.x()}+{geo.y()}"
            signature = ("screen", geometry)
            on_screen = self._macos_window_on_screen(screen)
            if signature == self._macos_place_sig and not minimized and on_screen:
                return
            self._macos_cover_screen(screen, geometry)
            if self._proc is not None:
                macos_ax_place_window(self._proc.pid, geo.x(), geo.y())
            if self._macos_window_on_screen(screen):
                self._macos_place_sig = signature
            else:
                self._macos_place_sig = None
            return
        top_left = widget.mapToGlobal(widget.rect().topLeft())
        scale = float(widget.devicePixelRatioF())
        geometry = macos_mpv_geometry(
            top_left.x(),
            top_left.y(),
            max(widget.width(), 1),
            max(widget.height(), 1),
            scale,
        )
        signature = ("geometry", geometry, top_left.x(), top_left.y())
        if signature == self._macos_place_sig and not minimized:
            return
        self._command("set_property", "window-minimized", False)
        self._command("set_property", "border", False)
        self._command("set_property", "ontop", True)
        self._command("set_property", "fullscreen", False)
        self._command("set_property", "geometry", geometry)
        placed = True
        if self._proc is not None:
            placed = macos_ax_place_window(self._proc.pid, top_left.x(), top_left.y())
            if not placed:
                logger.warning(
                    "Anteprima mpv non spostata su %s,%s (%s)",
                    top_left.x(),
                    top_left.y(),
                    self._role,
                )
        if placed:
            self._macos_place_sig = signature
        else:
            self._macos_place_sig = None

    def _macos_window_on_screen(self, screen: QScreen) -> bool:
        """True se la finestra mpv è già sullo schermo Qt indicato."""
        names = self._get("display-names")
        target = screen.name()
        if not target or not isinstance(names, list):
            return False
        if not any(target in str(name) for name in names):
            return False
        if self._proc is None:
            return False
        origin = macos_ax_window_origin(self._proc.pid)
        if origin is None:
            return False
        geo = screen.geometry()
        # La menu bar può spostare l'origine di circa 30 punti.
        return abs(origin[0] - geo.x()) <= 40 and abs(origin[1] - geo.y()) <= 40

    def _macos_screen_index(self, screen: QScreen) -> int:
        """Indice mpv dello schermo Qt: lo stesso ordine di QApplication.screens()."""
        app = QApplication.instance()
        if app is None:
            return 0
        screens = app.screens()
        try:
            return screens.index(screen)
        except ValueError:
            logger.warning("Schermo Qt non trovato per il piazzamento mpv")
            return 0

    def _macos_cover_screen(self, screen: QScreen, geometry: str) -> None:
        """Copre lo schermo Qt con la finestra mpv, senza fullscreen Cocoa.

        La geometria IPC cambia la misura. La posizione sul televisore
        la sistema Accessibilita, perche dopo uno stop la finestra puo
        rinascere oltre il bordo destro.
        """
        index = self._macos_screen_index(screen)
        self._command("set_property", "window-minimized", False)
        self._command("set_property", "fullscreen", False)
        self._command("set_property", "border", False)
        self._command("set_property", "ontop", True)
        # Sopra la menu bar (24) e le icone di stato (25).
        self._command("set_property", "ontop-level", _MACOS_ONTOP_LEVEL_ABOVE_MENU)
        self._command("set_property", "screen", index)
        self._command("set_property", "geometry", geometry)

    def _ensure_process(self, hwnd: int | None) -> None:
        if self._proc is not None and self._proc.poll() is None:
            if hwnd and hwnd != self._hwnd:
                self._hwnd = hwnd
                self._command(
                    "set_property",
                    "wid",
                    hwnd,
                    timeout=config.MPV_COMMAND_TIMEOUT_SEC,
                )
            self._sync_macos_window()
            if not self._no_audio:
                self._lock_analog_audio()
                if self._audio_lock_thread is None or not self._audio_lock_thread.is_alive():
                    self._start_audio_lock_thread()
            return
        if not self._no_video and not hwnd:
            return
        self._stop_poller()
        self._stop_audio_lock_thread()
        if self._pipe is not None:
            self._pipe.close()
            self._pipe = None
        mpv_bin = mpv_executable()
        log_dir = config.LOG_PATH.parent
        log_dir.mkdir(exist_ok=True)
        args = [
            str(mpv_bin),
            "--no-config",
            "--idle=yes",
            "--keep-open=yes",
            "--force-window=no",
            "--input-default-bindings=no",
            "--input-vo-keyboard=no",
            "--osc=no",
            "--osd-level=0",
            "--ytdl=no",
            "--user-agent=Mozilla/5.0",
            "--referrer=https://www.youtube.com/",
            f"--input-ipc-server={self._pipe_name}",
            f"--log-file={log_dir / f'mpv-{self._role}.log'}",
            "--msg-level=all=warn",
            f"--volume={self._volume}",
        ]
        if sys.platform != "win32":
            socket_path = Path(self._pipe_name)
            if socket_path.exists():
                socket_path.unlink()
        if self._no_video:
            args.append("--no-video")
        else:
            hwdec = "no" if self._hwdec_no else "auto"
            if sys.platform == "darwin":
                # --wid non incorpora. La finestra nasce al loadfile: a vuoto
                # --force-window=immediate lasciava mpv a galleggiare sul desktop.
                video_args = ["--force-window=no", "--vo=gpu", f"--hwdec={hwdec}"]
                if not self._no_audio and self._widget is not None:
                    top_left = self._widget.mapToGlobal(self._widget.rect().topLeft())
                    scale = float(self._widget.devicePixelRatioF())
                    video_args.extend(
                        [
                            "--no-border",
                            "--geometry="
                            + macos_mpv_geometry(
                                top_left.x(),
                                top_left.y(),
                                max(self._widget.width(), 1),
                                max(self._widget.height(), 1),
                                scale,
                            ),
                        ]
                    )
            else:
                video_args = ["--vo=gpu", f"--hwdec={hwdec}", f"--wid={hwnd}"]
            if sys.platform == "win32":
                video_args.insert(1, "--gpu-context=d3d11")
            elif sys.platform == "darwin" and self._no_audio and self._widget is not None:
                screen = self._widget.screen()
                if screen is not None:
                    # --geometry insieme a --screen raddoppia l'origine e porta
                    # la finestra oltre il televisore. La misura arriva dopo, via IPC.
                    video_args.extend(
                        [
                            "--fs=no",
                            f"--screen={self._macos_screen_index(screen)}",
                            "--no-border",
                            "--ontop",
                            f"--ontop-level={_MACOS_ONTOP_LEVEL_ABOVE_MENU}",
                        ]
                    )
            args.extend(video_args)
            if self._no_audio:
                args.extend(
                    [
                        "--framedrop=vo",
                        "--scale=bilinear",
                        "--dscale=bilinear",
                        "--cscale=bilinear",
                        "--dither=no",
                        "--interpolation=no",
                        "--correct-downscaling=no",
                        "--linear-downscaling=no",
                        "--sigmoid-upscaling=no",
                    ]
                )
        if self._no_audio:
            args.append("--no-audio")
        else:
            args.append(f"--audio-buffer={config.MPV_AUDIO_BUFFER_SEC}")
            args.extend(self._analog_audio_args())
        pitch = self._filter() if self._pitch else ""
        self._pitch_filter_on = bool(pitch)
        if pitch:
            args.append(f"--af={pitch}")
        popen_kwargs: dict[str, object] = {
            "stdout": subprocess.DEVNULL,
            "stderr": subprocess.DEVNULL,
        }
        if sys.platform == "win32":
            popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self._proc = subprocess.Popen(args, **popen_kwargs)
        try:
            self._pipe = open_ipc(self._pipe_name)
        except Exception:
            self._proc.kill()
            self._proc = None
            raise
        self._hwnd = hwnd
        self._observe_properties()
        self._start_poller()
        if sys.platform == "darwin" and not self._no_video:
            self._macos_place_timer.start()
            self._sync_macos_window()
        if not self._no_audio:
            self._lock_analog_audio()
            self._audio_lock_timer.start()
            self._start_audio_lock_thread()
        logger.info("mpv avviato, ruolo %s", self._role)

    def _analog_audio_args(self) -> list[str]:
        """Argomenti mpv che fissano l'audio sul jack analogico, mai sul TV."""
        args = ["--audio-fallback-to-null=yes"]
        if sys.platform == "darwin":
            args.append("--ao=coreaudio")
        elif sys.platform == "win32":
            args.append("--ao=wasapi")
        chosen = analog_jack_device(list_mpv_audio_devices())
        self._audio_device = chosen
        # Muto all'avvio: CoreAudio apre prima il default di sistema, che può essere il TV.
        args.append("--mute=yes")
        if chosen is None:
            self._audio_forced_mute = True
            logger.error("Nessun jack analogico: audio muto, non uso TV né altre uscite")
            return args
        self._audio_forced_mute = False
        args.append(f"--audio-device={chosen}")
        logger.info("Uscita audio analogica: %s", chosen)
        return args

    def _ipc_audio_devices(self) -> list[tuple[str, str]]:
        """Legge l'elenco dispositivi dal mpv già avviato."""
        raw = self._get("audio-device-list")
        devices: list[tuple[str, str]] = []
        if not isinstance(raw, list):
            return devices
        for item in raw:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "")
            desc = str(item.get("description") or "")
            if name:
                devices.append((name, desc))
        return devices

    def _start_audio_lock_thread(self) -> None:
        """Controlla spesso l'uscita: il timer UI da solo lasciava mezzo secondo sul TV."""
        self._stop_audio_lock_thread()
        self._audio_lock_stop = threading.Event()
        self._audio_lock_thread = threading.Thread(
            target=self._audio_lock_loop,
            name=f"mpv-audio-{self._role}",
            daemon=True,
        )
        self._audio_lock_thread.start()

    def _stop_audio_lock_thread(self) -> None:
        self._audio_lock_stop.set()
        worker = self._audio_lock_thread
        self._audio_lock_thread = None
        if worker is not None and worker.is_alive() and worker is not threading.current_thread():
            worker.join(timeout=1.0)

    def _audio_lock_loop(self) -> None:
        logger.info("Blocco audio avviato (%s)", self._role)
        while not self._audio_lock_stop.wait(_PIPE_READ_WAIT_SEC):
            if self._pipe is None:
                continue
            try:
                self._apply_analog_lock(refresh_devices=False)
            except Exception as exc:
                logger.warning("Blocco audio %s: %s", self._role, exc)

    def _lock_analog_audio(self) -> None:
        """Riporta l'audio sul jack se mpv o il sistema provano a spostarlo."""
        self._apply_analog_lock(refresh_devices=True)

    def _macos_route_state(self) -> str:
        """Stato dell'uscita reale: ok, wrong oppure unknown se CoreAudio non elenca ancora il flusso."""
        if sys.platform != "darwin":
            return "ok"
        if self._proc is None or self._proc.poll() is not None:
            return "wrong"
        analog = macos_analog_output_ids()
        if not analog:
            return "wrong"
        outputs = macos_process_output_ids(self._proc.pid)
        if not outputs:
            return "unknown"
        if all(device_id in analog for device_id in outputs):
            return "ok"
        return "wrong"

    def _macos_route_ok(self) -> bool:
        """Vero se, su macOS, il processo mpv sta uscendo sul jack analogico."""
        state = self._macos_route_state()
        if state == "ok":
            return True
        if state == "unknown":
            return not self.is_playing()
        return False

    def _apply_analog_lock(self, refresh_devices: bool) -> None:
        """Tiene mpv sul jack. Il controllo rapido non rilegge l'elenco dispositivi."""
        if self._no_audio or self._pipe is None:
            return
        with self._audio_lock_guard:
            if refresh_devices or not self._audio_device:
                devices = self._ipc_audio_devices() or list_mpv_audio_devices()
                chosen = analog_jack_device(devices)
                self._audio_device = chosen
            else:
                chosen = self._audio_device
            if chosen is None:
                if not self._audio_forced_mute:
                    logger.error("Jack analogico assente (%s): audio muto", self._role)
                self._audio_forced_mute = True
                self._command("set_property", "mute", True)
                return
            current = self._get("audio-device")
            default_changed = False
            if sys.platform == "darwin":
                default_id = macos_default_output_id()
                if default_id is not None:
                    default_changed = (
                        self._macos_default_output is not None
                        and default_id != self._macos_default_output
                    )
                    self._macos_default_output = default_id
            route_state = self._macos_route_state()
            route_ok = route_state == "ok" or (route_state == "unknown" and not self.is_playing())
            if route_state == "wrong" or (route_state == "unknown" and self.is_playing()):
                self._command("set_property", "mute", True)
            rebind_due = time.monotonic() - self._audio_rebind_at >= config.MPV_COMMAND_TIMEOUT_SEC
            if current != chosen or default_changed or (route_state == "wrong" and rebind_due):
                self._command("set_property", "mute", True)
                self._audio_unmute_after = time.monotonic() + config.MPV_COMMAND_TIMEOUT_SEC
                self._audio_rebind_at = time.monotonic()
                if current != chosen:
                    self._command("set_property", "audio-device", chosen)
                elif sys.platform == "darwin" and route_state == "wrong":
                    # Stesso jack in mpv: CoreAudio può essere già sul TV, va ricaricato.
                    self._command("ao-reload")
                logger.info("Audio riportato sul jack %s (%s)", chosen, self._role)
                deadline = time.monotonic() + config.MPV_COMMAND_TIMEOUT_SEC
                while time.monotonic() < deadline:
                    current = self._get("audio-device")
                    if current == chosen and self._macos_route_state() == "ok":
                        break
                    time.sleep(_PIPE_OPEN_WAIT_SEC)
                current = self._get("audio-device")
                route_state = self._macos_route_state()
                route_ok = route_state == "ok"
                if current != chosen or not route_ok:
                    return
            if self._audio_forced_mute:
                self._audio_forced_mute = False
            ao_ready = self._get("current-ao") == "coreaudio" or sys.platform != "darwin"
            settled = time.monotonic() >= self._audio_unmute_after
            want_mute = (
                self._muted or not self._has_media or not ao_ready or not settled or not route_ok
            )
            muted = self._get("mute")
            if muted is True and not want_mute:
                self._command("set_property", "mute", False)
            elif muted is False and want_mute:
                self._command("set_property", "mute", True)

    def _command(
        self,
        *args: object,
        timeout: float | None = None,
    ) -> dict | None:
        if self._pipe is None:
            return None
        wait = config.MPV_COMMAND_TIMEOUT_SEC if timeout is None else timeout
        try:
            reply = self._pipe.call(*args, timeout=wait)
        except Exception as exc:
            logger.warning("comando mpv %s fallito (%s): %s", args[:2], self._role, exc)
            return None
        return reply

    def _get(self, name: str) -> object:
        reply = self._command("get_property", name, timeout=config.MPV_GET_TIMEOUT_SEC)
        if not reply or reply.get("error") not in (None, "success"):
            return None
        return reply.get("data")

    def _observe_properties(self) -> None:
        """Chiede a mpv di spingere posizione, durata e fine brano sul canale."""
        replies = [
            self._command("observe_property", _OBSERVE_TIME, "time-pos"),
            self._command("observe_property", _OBSERVE_DURATION, "duration"),
            self._command("observe_property", _OBSERVE_EOF, "eof-reached"),
        ]
        if not self._no_audio:
            replies.append(self._command("observe_property", _OBSERVE_AUDIO, "audio-device"))
        self._observing = all(
            reply is not None and reply.get("error") in (None, "success") for reply in replies
        )
        if not self._observing:
            logger.warning("Osservazione proprietà mpv non attiva (%s)", self._role)

    def _reset_cache(self, start_time: float) -> None:
        with self._cache_lock:
            self._cached_time = max(0.0, float(start_time))
            self._cached_at = time.monotonic()
            self._cached_duration = None
            self._cached_eof = False

    def _advancing(self) -> bool:
        return self._has_media and not self._paused and not self._held and not self._eof

    def _estimated_time(self) -> float | None:
        with self._cache_lock:
            cached_time = self._cached_time
            cached_at = self._cached_at
        return estimated_time(
            cached_time,
            cached_at,
            time.monotonic(),
            self._advancing(),
        )

    def _cache_age(self) -> float | None:
        with self._cache_lock:
            cached_at = self._cached_at
        if cached_at is None:
            return None
        return time.monotonic() - cached_at

    def _start_poller(self) -> None:
        self._stop_poller()
        self._poll_stop = threading.Event()
        self._poller = threading.Thread(
            target=self._poll_loop,
            name=f"mpv-cache-{self._role}",
            daemon=True,
        )
        self._poller.start()

    def _stop_poller(self) -> None:
        self._poll_stop.set()
        poller = self._poller
        self._poller = None
        if poller is not None and poller.is_alive() and poller is not threading.current_thread():
            poller.join(timeout=1.0)

    def _poll_loop(self) -> None:
        while not self._poll_stop.wait(config.MPV_CACHE_POLL_SEC):
            if self._pipe is None or self._held:
                continue
            self._refresh_cache()

    def _refresh_cache(self) -> None:
        if self._observing and self._pipe is not None:
            self._apply_events(self._pipe.take_events())
            age = self._cache_age()
            fresh = age is not None and age < config.MPV_CACHE_FALLBACK_SEC
            with self._cache_lock:
                missing_duration = self._cached_duration is None
            if (fresh or not self._advancing()) and not missing_duration:
                return
        position = self._get("time-pos")
        duration = self._get("duration")
        eof = self._get("eof-reached") is True
        self._store_cache(position, duration, eof)

    def _apply_events(self, events: list[dict]) -> None:
        position: object = None
        duration: object = None
        eof: object = None
        saw_eof = False
        audio_changed = False
        for event in events:
            if event.get("event") != "property-change":
                continue
            name = event.get("name")
            data = event.get("data")
            if name == "time-pos":
                position = data
            elif name == "duration":
                duration = data
            elif name == "eof-reached":
                eof = data
                saw_eof = True
            elif name == "audio-device":
                audio_changed = True
        if audio_changed:
            self._lock_analog_audio()
        if position is None and duration is None and not saw_eof:
            return
        with self._cache_lock:
            current_eof = self._cached_eof
        self._store_cache(
            position,
            duration,
            bool(eof) if saw_eof else current_eof,
        )

    def _store_cache(self, position: object, duration: object, eof: bool) -> None:
        with self._cache_lock:
            if isinstance(position, (int, float)) and position >= 0:
                self._cached_time = float(position)
                self._cached_at = time.monotonic()
            if isinstance(duration, (int, float)) and duration > 0:
                self._cached_duration = float(duration)
            self._cached_eof = eof

    def _emit_position(self) -> None:
        if self._pipe is None or self._held:
            return
        position = self._estimated_time()
        with self._cache_lock:
            duration = self._cached_duration
            eof = self._cached_eof
        if eof and not self._eof:
            self._eof = True
            self._paused = True
        if (
            self._position_callback is not None
            and isinstance(position, (int, float))
            and isinstance(duration, (int, float))
            and duration > 0
        ):
            ratio = max(0.0, min(1.0, float(position) / float(duration)))
            self._position_callback(ratio)
        if eof and not self._eof_sent and self._end_callback is not None:
            self._eof_sent = True
            self._end_callback()

    def _correct_drift(self) -> None:
        leader = self._leader
        if leader is None or self._held or self._paused or not self._has_media:
            return
        if leader._paused or leader._held or not leader._has_media:
            return
        now = time.monotonic()
        if now < self._hold_until or now < self._ready_at:
            return
        here_age = self._cache_age()
        there_age = leader._cache_age()
        if (
            here_age is None
            or there_age is None
            or here_age > config.MPV_CACHE_STALE_SEC
            or there_age > config.MPV_CACHE_STALE_SEC
        ):
            return
        here = self._estimated_time()
        there = leader._estimated_time()
        if not isinstance(here, (int, float)) or not isinstance(there, (int, float)):
            return
        gap = float(there) - float(here)
        if abs(gap) <= config.MPV_DRIFT_LIMIT_SEC:
            self._drift_hits = 0
            return
        self._drift_hits += 1
        if self._drift_hits < self._drift_hits_needed:
            return
        self._command(
            "seek",
            float(there),
            "absolute+exact",
            timeout=config.MPV_COMMAND_TIMEOUT_SEC,
        )
        self._resyncs += 1
        self._drift_hits = 0
        self._hold_until = time.monotonic() + 2.5
        logger.info(
            "Secondo schermo riallineato di %.0f ms (totale %d)",
            gap * 1000,
            self._resyncs,
        )
