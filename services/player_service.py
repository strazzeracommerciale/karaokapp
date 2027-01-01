"""Coordina la riproduzione VLC nativa su due monitor.

Un unico file viene riprodotto da due player VLC (stessa istanza libvlc): il primario,
embeddato nel pannello operatore, porta anche l'audio; il secondario, embeddato nella
finestra HDMI fullscreen, è muto per non duplicare il suono verso l'impianto. VLC
gestisce internamente la sincronia audio/video di ciascun player. Tono e velocità
si applicano a ogni nuovo brano: originali, oppure quelli salvati in playlist.
"""

import logging
from pathlib import Path

from PyQt6.QtCore import QObject, pyqtSignal

import config
from engines.vlc_engine import VlcEngine
from engines.ytdlp_engine import YtdlpEngine
from services.youtube_resolve import YoutubeResolveWorker

logger = logging.getLogger(__name__)


class PlayerService(QObject):
    """Service di riproduzione con segnali verso la UI."""

    track_started = pyqtSignal(dict)
    track_ended = pyqtSignal()
    track_failed = pyqtSignal(dict, str)
    position_updated = pyqtSignal(float, float)
    playback_stopped = pyqtSignal()

    def __init__(
        self,
        vlc_engine: VlcEngine,
        ytdlp_engine: YtdlpEngine | None = None,
        vlc_engine_secondary: VlcEngine | None = None,
    ) -> None:
        """Inizializza il player con i motori VLC primario e (opzionale) secondario."""
        super().__init__()
        self._vlc = vlc_engine
        self._ytdlp = ytdlp_engine
        self._vlc2 = vlc_engine_secondary
        self._current_track: dict | None = None
        self._current_path: str | None = None
        self._secondary_active = False
        self._volume = 100
        self._last_resolve_error = ""
        self._play_token = 0
        self._resolve_workers: list[YoutubeResolveWorker] = []
        self._vlc.set_position_callback(self._on_position_changed)
        self._vlc.set_end_callback(self._on_playback_ended)

    def play_track(self, track: dict, *_ignored, **_kwargs) -> None:
        """Carica e riproduce un brano sui due monitor.

        Tono e velocità arrivano dal dict del brano: 0 e 1.0 se mancano.
        Se serve risolvere uno stream YouTube, lo fa in background.
        """
        self._play_token += 1
        token = self._play_token
        path, audio_url = self._local_or_cached_playback(track)
        if path:
            self._begin_playback(track, path, audio_url)
            return
        if track.get("source") == "youtube" and self._ytdlp is not None:
            youtube_id = track.get("youtube_id", "")
            logger.info("Risoluzione stream URL per %s", youtube_id)
            worker = YoutubeResolveWorker(self._ytdlp, youtube_id, token)
            worker.succeeded.connect(
                lambda current, resolved, audio, item=track: self._on_stream_resolved(
                    current, item, resolved, audio
                )
            )
            worker.failed.connect(
                lambda current, detail, item=track: self._on_stream_failed(
                    current, item, detail
                )
            )
            worker.finished.connect(lambda current=worker: self._drop_resolve_worker(current))
            self._resolve_workers.append(worker)
            worker.start()
            return
        logger.error("Track senza path o stream_url: %s", track.get("title"))
        self.track_failed.emit(track, self._resolve_failure_reason(track))

    def bind_secondary_output(self, widget: object) -> None:
        """(Ri)collega l'output video del deck secondario al widget HDMI.

        Il secondario usa --no-audio per costruzione: nessun mute
        runtime necessario.
        """
        if self._vlc2 is not None:
            self._vlc2.set_output_widget(widget)

    def enable_secondary(self, active: bool) -> None:
        """Attiva/disattiva il deck secondario (monitor esterno).

        Quando il monitor esterno è spento il player secondario NON deve riprodurre:
        renderizzerebbe verso una finestra nascosta e VLC fallirebbe ripetutamente la
        creazione dell'output video. All'accensione, se un brano è in corso, lo
        sincronizza alla posizione corrente del primario.
        """
        self._secondary_active = active
        if self._vlc2 is None:
            return
        if not active:
            self._vlc2.stop()
            return
        media = False
        checker = getattr(self._vlc, "has_media", None)
        if callable(checker):
            media = bool(checker())
        playing = self._vlc.is_playing()
        logger.info(
            "Secondo schermo acceso: path=%s playing=%s media=%s",
            bool(self._current_path),
            playing,
            media,
        )
        if self._current_path and (playing or media):
            start_time = max(0.0, self._vlc.get_time() / 1000.0)
            self._vlc2.load(self._current_path, start_time=start_time)
            self._apply_speed_to_engines(self.speed())
            if playing or media:
                self._vlc2.play()

    def _local_or_cached_playback(self, track: dict) -> tuple[str, str | None]:
        """File locale, oppure URL già noto. Lo stream YouTube si risolve dopo."""
        local_path = track.get("local_path", "")
        if local_path and Path(local_path).exists():
            return local_path, None
        stream_url = track.get("stream_url", "") or ""
        if stream_url:
            return stream_url, track.get("audio_url") or None
        return "", None

    def _begin_playback(self, track: dict, path: str, audio_url: str | None) -> None:
        """Avvia il file o lo stream già risolto sui monitor attivi."""
        start_time = 0.0
        if path == track.get("local_path"):
            start_time = float(track.get("start_offset_sec") or 0.0)

        self.stop()
        self._current_track = track
        self._current_path = path
        pitch, tempo = self._track_playback_settings(track)
        self.set_semitones(pitch)
        self.set_speed(tempo)
        self._vlc.set_end_callback(self._on_playback_ended)
        self._vlc.set_mute(False)
        self._vlc.load(path, start_time=start_time, audio_url=audio_url)
        self._vlc.play()
        self._vlc.set_mute(False)
        self._vlc.set_volume(self._volume)
        if self._vlc2 is not None and self._secondary_active:
            self._vlc2.load(path, start_time=start_time)
            self._apply_speed_to_engines(tempo)
            self._vlc2.play()
        self.track_started.emit(track)
        logger.info("Riproduzione avviata: %s", track.get("title"))

    def _on_stream_resolved(
        self, token: int, track: dict, path: str, audio_url: object
    ) -> None:
        """Avvia la riproduzione se la risoluzione YouTube è ancora quella richiesta."""
        if token != self._play_token:
            return
        if not path:
            self._last_resolve_error = "Nessuno stream URL"
            self.track_failed.emit(track, self._resolve_failure_reason(track))
            return
        audio = audio_url if isinstance(audio_url, str) and audio_url else None
        self._begin_playback(track, path, audio)

    def _on_stream_failed(self, token: int, track: dict, detail: str) -> None:
        """Segnala il fallimento solo se la richiesta non è stata sostituita."""
        if token != self._play_token:
            return
        self._last_resolve_error = detail
        self.track_failed.emit(track, self._resolve_failure_reason(track))

    def _drop_resolve_worker(self, worker: YoutubeResolveWorker) -> None:
        """Toglie dalla lista un worker di risoluzione terminato."""
        self._resolve_workers = [item for item in self._resolve_workers if item is not worker]

    def _resolve_failure_reason(self, track: dict) -> str:
        """Messaggio d'errore leggibile quando la riproduzione non parte."""
        if track.get("source") == "youtube":
            detail = getattr(self, "_last_resolve_error", "")
            if detail:
                return (
                    "Impossibile aprire lo stream YouTube.\n"
                    f"Dettaglio: {detail}\n\n"
                    "Attendi che il download in background termini oppure "
                    "riprova tra qualche secondo."
                )
            return "Video YouTube non disponibile (rimosso o privato)."
        return "File non trovato o non riproducibile."

    def pause_resume(self) -> None:
        """Alterna tra pausa e ripresa su entrambi i monitor."""
        if self._vlc.is_playing():
            self._vlc.pause()
            if self._vlc2 is not None and self._secondary_active:
                self._vlc2.pause()
        else:
            self._vlc.play()
            if self._vlc2 is not None and self._secondary_active:
                self._vlc2.play()

    def stop(self) -> None:
        """Ferma la riproduzione corrente su entrambi i monitor."""
        self._play_token += 1
        self._vlc.set_end_callback(None)
        self._current_track = None
        self._current_path = None
        # Il televisore deve mostrare il logo prima che mpv sparisca.
        self.playback_stopped.emit()
        self._vlc.stop()
        if self._vlc2 is not None:
            self._vlc2.stop()

    def seek(self, seconds: float) -> None:
        """Salta alla posizione indicata in secondi su entrambi i monitor."""
        self._vlc.seek(seconds)
        if self._vlc2 is not None and self._secondary_active:
            self._vlc2.seek(seconds)

    def set_volume(self, volume: int) -> None:
        """Imposta il volume dell'audio (player primario)."""
        self._volume = max(0, min(100, int(volume)))
        self._vlc.set_mute(False)
        self._vlc.set_volume(self._volume)

    def set_semitones(self, steps: int) -> bool:
        """Sposta il tono del brano, se il motore lo supporta.

        Restituisce True se il motore ha accettato il nuovo valore.
        """
        if hasattr(self._vlc, "set_semitones"):
            result = self._vlc.set_semitones(steps)
            return True if result is None else bool(result)
        return False

    def semitones(self) -> int:
        """Semitoni correnti rispetto all'originale, oppure 0."""
        if hasattr(self._vlc, "semitones"):
            return int(self._vlc.semitones())
        return 0

    def set_speed(self, ratio: float) -> bool:
        """Imposta la velocità su primario e secondario, se il motore la supporta."""
        target = max(config.TEMPO_MIN_RATIO, min(config.TEMPO_MAX_RATIO, float(ratio)))
        return self._apply_speed_to_engines(target)

    def speed(self) -> float:
        """Velocità corrente rispetto all'originale, oppure 1.0."""
        if hasattr(self._vlc, "speed"):
            return float(self._vlc.speed())
        return config.TEMPO_DEFAULT_RATIO

    def _track_playback_settings(self, track: dict) -> tuple[int, float]:
        """Tono e velocità da applicare al brano. Senza valori salvati: 0 e 1.0."""
        pitch = int(track.get("pitch_offset") or 0)
        pitch = max(config.PITCH_MIN_SEMITONES, min(config.PITCH_MAX_SEMITONES, pitch))
        tempo = float(track.get("tempo_ratio") or config.TEMPO_DEFAULT_RATIO)
        tempo = max(config.TEMPO_MIN_RATIO, min(config.TEMPO_MAX_RATIO, tempo))
        return pitch, tempo

    def _apply_speed_to_engines(self, ratio: float) -> bool:
        """Propaga la velocità ai motori che la espongono."""
        applied = False
        if hasattr(self._vlc, "set_speed"):
            result = self._vlc.set_speed(ratio)
            applied = True if result is None else bool(result)
        if self._vlc2 is not None and hasattr(self._vlc2, "set_speed"):
            self._vlc2.set_speed(ratio)
        return applied

    def current_local_path(self) -> str | None:
        """Restituisce il path del file locale in riproduzione, o None se stream remoto."""
        if not self._current_path:
            return None
        if self._current_path.startswith(("http://", "https://")):
            return None
        path = Path(self._current_path)
        return self._current_path if path.exists() else None

    def get_state(self) -> dict:
        """Restituisce lo stato corrente del player."""
        duration = self._vlc.get_duration()
        position_ratio = self._vlc.get_position()
        position_sec = position_ratio * duration if duration > 0 else 0.0
        return {
            "is_playing": self._vlc.is_playing(),
            "current_track": self._current_track,
            "position": position_sec,
            "duration": duration,
        }

    def _on_position_changed(self, ratio: float) -> None:
        """Propaga aggiornamenti posizione alla UI."""
        duration = self._vlc.get_duration()
        position_sec = ratio * duration if duration > 0 else 0.0
        self.position_updated.emit(position_sec, duration)

    def _on_playback_ended(self) -> None:
        """Gestisce la fine naturale del brano."""
        self._current_track = None
        self.track_ended.emit()
