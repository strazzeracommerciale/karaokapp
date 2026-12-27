"""Coda download background con worker thread."""

import logging
import sqlite3
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Literal

from PyQt6.QtCore import QObject, QThread, pyqtSignal, pyqtSlot

import config
from db import db_core
from engines.ytdlp_engine import YtdlpEngine
from services.artist_registry_service import ArtistRegistryService
from services.song_catalog import lookup_song_in_title
from utils.text import build_download_basename
from utils.track_metadata import resolve_artist_title
from utils.win_priority import lower_current_thread_priority, lower_ffmpeg_children

logger = logging.getLogger(__name__)

TrackType = Literal["karaoke", "dj"]
_DOWNLOAD_ATTEMPTS = 3


def is_retryable_download_error(message: str) -> bool:
    """True se l'errore YouTube è spesso transitorio e vale un nuovo tentativo."""
    lowered = message.lower()
    markers = (
        "403",
        "429",
        "timed out",
        "timeout",
        "unable to download",
        "temporarily",
        "network",
        "connection",
        "getaddrinfo",
        "name or service",
        "nodename",
        "unreachable",
        "offline",
        "failed to resolve",
        "temporary failure",
    )
    return any(marker in lowered for marker in markers)


def finalize_download_path(downloaded: Path, basename: str) -> Path:
    """Rinomina il file scaricato nel nome Artista - Titolo [id]."""
    suffix = downloaded.suffix.lower() or ".mp4"
    target = downloaded.parent / f"{basename}{suffix}"
    if downloaded.resolve() == target.resolve():
        return downloaded
    if target.exists():
        target.unlink()
    downloaded.replace(target)
    return target


def download_track_file(
    ytdlp_engine: YtdlpEngine,
    youtube_id: str,
    title: str,
    output_path: Path,
    progress_hook: Callable[[dict], None] | None = None,
    artist_registry: object | None = None,
) -> tuple[str, dict, str, str, bool]:
    """Scarica il brano in un solo passaggio e prepara nome file e metadati.

    Il file arriva prima con il solo id YouTube, poi prende il nome definitivo
    quando titolo e artista sono noti dalla stessa risposta di rete.
    """
    downloaded, metadata = ytdlp_engine.download(
        youtube_id,
        str(output_path),
        progress_hook=progress_hook,
        basename=youtube_id,
    )
    raw_title = metadata.get("title", title) or title
    found = lookup_song_in_title(raw_title)
    if found is not None:
        artist, song_title = found
        metadata_confirmed = True
    else:
        artist, song_title = resolve_artist_title(
            raw_title, metadata, registry=artist_registry
        )
        metadata_confirmed = False
    basename = build_download_basename(artist, song_title, youtube_id)
    final_path = finalize_download_path(Path(downloaded), basename)
    return (
        str(final_path),
        metadata,
        artist,
        song_title or raw_title,
        metadata_confirmed,
    )


class _DownloadWorker(QThread):
    """Worker thread per download yt-dlp."""

    progress = pyqtSignal(str, int)
    complete = pyqtSignal(str, dict)
    error = pyqtSignal(str, str)

    def __init__(
        self,
        ytdlp_engine: YtdlpEngine,
        db_conn: sqlite3.Connection,
        artist_registry: object | None = None,
    ) -> None:
        """Inizializza il worker con engine e connessione DB."""
        super().__init__()
        self._ytdlp = ytdlp_engine
        self._conn = db_conn
        self._artist_registry = artist_registry
        self._queue: deque[dict] = deque()
        self._active = False

    def enqueue_item(self, item: dict) -> None:
        """Aggiunge un item alla coda interna del worker."""
        self._queue.append(item)

    def run(self) -> None:
        """Processa la coda download fino a svuotamento."""
        lower_current_thread_priority()
        self._conn = db_core.get_conn()
        if self._artist_registry is not None:
            self._artist_registry = ArtistRegistryService(self._conn)
        self._active = True
        while self._queue:
            item = self._queue.popleft()
            youtube_id = item["youtube_id"]
            title = item["title"]
            trigger = item.get("trigger", "manual")
            track_type: TrackType = item.get("track_type", "karaoke")
            try:
                output_path = (
                    config.DJ_DOWNLOAD_DIR
                    if track_type == "dj"
                    else config.DOWNLOAD_DIR
                )
                output_path.mkdir(parents=True, exist_ok=True)

                def hook(d: dict) -> None:
                    if d.get("status") == "downloading":
                        total = (
                            d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                        )
                        downloaded = d.get("downloaded_bytes", 0)
                        percent = int(downloaded * 100 / total) if total > 0 else 0
                        self.progress.emit(youtube_id, percent)
                        lower_ffmpeg_children()

                last_error: Exception | None = None
                track_dict: dict | None = None
                for attempt in range(_DOWNLOAD_ATTEMPTS):
                    try:
                        file_path, metadata, artist, song_title, metadata_confirmed = (
                            download_track_file(
                                self._ytdlp,
                                youtube_id,
                                title,
                                output_path,
                                progress_hook=hook,
                                artist_registry=self._artist_registry,
                            )
                        )
                        raw_title = metadata.get("title", title) or title
                        track_dict = self._save_track(
                            youtube_id,
                            raw_title,
                            metadata,
                            file_path,
                            trigger,
                            track_type,
                            artist=artist or None,
                            song_title=song_title or raw_title,
                            metadata_confirmed=metadata_confirmed,
                        )
                        last_error = None
                        break
                    except Exception as exc:
                        last_error = exc
                        retryable = is_retryable_download_error(str(exc))
                        if attempt + 1 < _DOWNLOAD_ATTEMPTS and retryable:
                            logger.warning(
                                "Download %s tentativo %s non riuscito, riprovo: %s",
                                youtube_id,
                                attempt + 1,
                                exc,
                            )
                            time.sleep(2 * (attempt + 1))
                            continue
                        break
                if last_error is not None or track_dict is None:
                    raise last_error or RuntimeError(
                        f"Download non riuscito: {youtube_id}"
                    )
                self.complete.emit(youtube_id, track_dict)
            except Exception as exc:
                logger.error("Download fallito per %s: %s", youtube_id, exc)
                self.error.emit(youtube_id, str(exc))
        self._active = False

    def _save_track(
        self,
        youtube_id: str,
        title: str,
        metadata: dict,
        file_path: str,
        trigger: str,
        track_type: TrackType,
        artist: str | None = None,
        song_title: str | None = None,
        metadata_confirmed: bool = False,
    ) -> dict:
        """Salva track e log download nel database."""
        db_title = song_title or metadata.get("title", title)
        db_artist = artist or None
        with self._conn:
            existing = self._conn.execute(
                "SELECT id, track_type, metadata_confirmed FROM tracks WHERE youtube_id = ?",
                (youtube_id,),
            ).fetchone()
            if existing:
                if existing["track_type"] != track_type:
                    raise ValueError(
                        f"YouTube id {youtube_id} già registrato come "
                        f"{existing['track_type']}, non come {track_type}"
                    )
                track_id = existing["id"]
                if existing["metadata_confirmed"]:
                    self._conn.execute(
                        "UPDATE tracks SET local_path = ? WHERE id = ?",
                        (file_path, track_id),
                    )
                elif metadata_confirmed:
                    self._conn.execute(
                        "UPDATE tracks SET local_path = ?, title = ?, artist = ?, "
                        "metadata_confirmed = 1, metadata_confirmed_at = CURRENT_TIMESTAMP "
                        "WHERE id = ?",
                        (file_path, db_title, db_artist, track_id),
                    )
                else:
                    self._conn.execute(
                        "UPDATE tracks SET local_path = ?, title = ?, artist = ? WHERE id = ?",
                        (file_path, db_title, db_artist, track_id),
                    )
            else:
                if metadata_confirmed:
                    cursor = self._conn.execute(
                        """INSERT INTO tracks
                           (title, artist, youtube_id, local_path, source, duration_sec,
                            track_type, metadata_confirmed, metadata_confirmed_at)
                           VALUES (?, ?, ?, ?, 'youtube', ?, ?, 1, CURRENT_TIMESTAMP)""",
                        (
                            db_title,
                            db_artist,
                            youtube_id,
                            file_path,
                            metadata.get("duration"),
                            track_type,
                        ),
                    )
                else:
                    cursor = self._conn.execute(
                        """INSERT INTO tracks
                           (title, artist, youtube_id, local_path, source, duration_sec, track_type)
                           VALUES (?, ?, ?, ?, 'youtube', ?, ?)""",
                        (
                            db_title,
                            db_artist,
                            youtube_id,
                            file_path,
                            metadata.get("duration"),
                            track_type,
                        ),
                    )
                track_id = cursor.lastrowid
            self._conn.execute(
                """INSERT INTO download_log (track_id, trigger, status, downloaded_at)
                   VALUES (?, ?, 'complete', CURRENT_TIMESTAMP)""",
                (track_id, trigger),
            )
        return {
            "id": track_id,
            "title": db_title,
            "artist": db_artist,
            "youtube_id": youtube_id,
            "local_path": file_path,
            "source": "youtube",
            "duration_sec": metadata.get("duration"),
            "track_type": track_type,
        }


class DownloadService(QObject):
    """Service di download con coda e segnali di progresso."""

    download_progress = pyqtSignal(str, int)
    download_complete = pyqtSignal(str, dict)
    download_error = pyqtSignal(str, str, str)

    def __init__(
        self,
        ytdlp_engine: YtdlpEngine,
        db_conn: sqlite3.Connection,
        artist_registry: object | None = None,
    ) -> None:
        """Inizializza il service e il worker thread."""
        super().__init__()
        self._ytdlp = ytdlp_engine
        self._conn = db_conn
        self._artist_registry = artist_registry
        self._pending: list[dict] = []
        self._worker: _DownloadWorker | None = None
        config.DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
        config.DJ_DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)

    def enqueue(
        self,
        youtube_id: str,
        title: str,
        trigger: str = "manual",
        track_type: TrackType = "karaoke",
    ) -> None:
        """Aggiunge un download alla coda e avvia il worker se necessario."""
        existing = self._conn.execute(
            "SELECT track_type FROM tracks WHERE youtube_id = ?",
            (youtube_id,),
        ).fetchone()
        if existing is not None and existing["track_type"] != track_type:
            logger.warning(
                "Download rifiutato: %s già registrato come %s, richiesto %s",
                youtube_id,
                existing["track_type"],
                track_type,
            )
            return
        item = {
            "youtube_id": youtube_id,
            "title": title,
            "trigger": trigger,
            "track_type": track_type,
        }
        self._pending = [
            row for row in self._pending if row["youtube_id"] != youtube_id
        ]
        self._pending.append({**item, "percent": 0, "status": "pending"})
        if self._worker is None or not self._worker.isRunning():
            self._start_worker()
        if self._worker is not None:
            self._worker.enqueue_item(item)
        self.download_progress.emit(youtube_id, 0)
        logger.info("Download in coda: %s (type=%s)", youtube_id, track_type)

    def get_queue_status(self) -> list[dict]:
        """Restituisce lo stato della coda download."""
        return list(self._pending)

    def _start_worker(self) -> None:
        """Avvia un nuovo worker thread per i download."""
        self._worker = _DownloadWorker(self._ytdlp, self._conn, self._artist_registry)
        self._worker.progress.connect(self._on_progress)
        self._worker.complete.connect(self._on_complete)
        self._worker.error.connect(self._on_error)
        self._worker.start()

    @pyqtSlot(str, int)
    def _on_progress(self, youtube_id: str, percent: int) -> None:
        """Aggiorna percentuale e emette segnale."""
        for item in self._pending:
            if item["youtube_id"] == youtube_id:
                item["percent"] = percent
                item["status"] = "downloading"
        self.download_progress.emit(youtube_id, percent)

    @pyqtSlot(str, dict)
    def _on_complete(self, youtube_id: str, track_dict: dict) -> None:
        """Rimuove dalla coda pending e emette complete."""
        self._pending = [p for p in self._pending if p["youtube_id"] != youtube_id]
        self.download_complete.emit(youtube_id, track_dict)

    @pyqtSlot(str, str)
    def _on_error(self, youtube_id: str, message: str) -> None:
        """Segna errore e emette segnale con il trigger del download."""
        trigger = "manual"
        for item in self._pending:
            if item["youtube_id"] == youtube_id:
                item["status"] = "error"
                trigger = str(item.get("trigger") or "manual")
        self.download_error.emit(youtube_id, message, trigger)
