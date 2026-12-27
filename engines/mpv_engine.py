"""Motore mpv con la stessa interfaccia di VlcEngine, usato su Windows.

Il processo non viene chiuso quando si spegne il monitor esterno: resta in pausa
nel widget nascosto e, alla riaccensione, fa un solo salto alla posizione del
brano. Il tono (Rubber Band, da -5 a +5) vive sul lettore che ha l'audio.
La posizione arriva dagli eventi di mpv: la UI usa l'ultimo valore valido,
avanzato con l'orologio se il lettore sta suonando.
"""

from __future__ import annotations

import ctypes
import json
import logging
import subprocess
import threading
import time
from collections.abc import Callable
from ctypes import wintypes
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QWidget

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


def mpv_executable() -> Path:
    """Eseguibile mpv accanto al programma, cartella ``mpv``."""
    bundled = config.INSTALL_DIR / "mpv" / "mpv.exe"
    if bundled.is_file():
        return bundled
    raise RuntimeError(f"mpv non trovato: {bundled}")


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
                json.dumps({"command": list(args), "request_id": request_id}).encode(
                    "utf-8"
                )
                + b"\n"
            )
            written = wintypes.DWORD()
            outgoing = ctypes.create_string_buffer(payload)
            ok = self.kernel.WriteFile(
                self.handle, outgoing, len(payload), ctypes.byref(written), None
            )
            if not ok:
                raise RuntimeError(
                    f"scrittura verso mpv fallita, errore {ctypes.get_last_error()}"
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
        available = wintypes.DWORD()
        self.kernel.PeekNamedPipe(
            self.handle, None, 0, None, ctypes.byref(available), None
        )
        if available.value:
            chunk = ctypes.create_string_buffer(available.value)
            read = wintypes.DWORD()
            self.kernel.ReadFile(
                self.handle, chunk, available.value, ctypes.byref(read), None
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
        self._pipe_name = rf"\\.\pipe\mpv-app-{ctypes.windll.kernel32.GetCurrentProcessId()}-{self._role}"
        self._proc: subprocess.Popen[bytes] | None = None
        self._pipe: _Pipe | None = None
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
        self._command("set_property", "loop-file", "inf" if loop else "no")
        fresh_stop = (
            self._stopped_at > 0 and (time.monotonic() - self._stopped_at) < 0.5
        )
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
        self._has_media = True
        self._paused = False
        self._command(
            "set_property", "audio-files", [audio_url] if audio_url else [], timeout=1.5
        )
        if self._pitch:
            self._apply_pitch(timeout=1.5)
        self._command("set_property", "mute", self._muted, timeout=1.5)
        self._command("set_property", "volume", self._volume, timeout=1.5)
        if self._leader is not None and not self._drift_timer.isActive():
            self._drift_timer.start()
        logger.info(
            "mpv carica %s (start=%.3f, ruolo=%s)", path_or_url, start_time, self._role
        )

    def play(self) -> None:
        self._ensure_process(self._hwnd)
        self._paused = False
        self._held = False
        self._command("set_property", "pause", False)
        if self._position_callback is not None or self._end_callback is not None:
            self._position_timer.start()
        if (
            self._leader is not None
            and self._has_media
            and not self._drift_timer.isActive()
        ):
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
            self._held = True
            self._drift_hits = 0
            self._drift_timer.stop()
            self._command("set_property", "pause", True)
            return
        self._held = False
        self._has_media = False
        self._reset_cache(0.0)
        self._command("stop")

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
            self._command("set_property", "mute", self._muted)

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
            return
        if not self._no_video and not hwnd:
            return
        self._stop_poller()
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
        if self._no_video:
            args.append("--no-video")
        else:
            hwdec = "no" if self._hwdec_no else "auto"
            args.extend(
                [
                    "--vo=gpu",
                    "--gpu-context=d3d11",
                    f"--hwdec={hwdec}",
                    f"--wid={hwnd}",
                ]
            )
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
        pitch = self._filter() if self._pitch else ""
        self._pitch_filter_on = bool(pitch)
        if pitch:
            args.append(f"--af={pitch}")
        self._proc = subprocess.Popen(
            args,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            self._pipe = _Pipe(self._pipe_name)
        except Exception:
            self._proc.kill()
            self._proc = None
            raise
        self._hwnd = hwnd
        self._observe_properties()
        self._start_poller()
        logger.info("mpv avviato, ruolo %s", self._role)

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
        self._observing = all(
            reply is not None and reply.get("error") in (None, "success")
            for reply in replies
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
        if (
            poller is not None
            and poller.is_alive()
            and poller is not threading.current_thread()
        ):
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
