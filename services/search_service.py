"""Coordina ricerca locale/YouTube in modo asincrono."""

import logging
from typing import Literal

from PyQt6.QtCore import QObject, QThread, pyqtSignal

from engines.search_engine import SearchEngine
from services.download_service import DownloadService

logger = logging.getLogger(__name__)

TrackType = Literal["karaoke", "dj"]


class _SearchWorker(QThread):
    """Worker thread per la sola ricerca YouTube."""

    finished_with_results = pyqtSignal(int, list)
    youtube_unavailable = pyqtSignal(int)

    def __init__(
        self,
        search_engine: SearchEngine,
        query: str,
        search_id: int,
        yt_limit: int | None = None,
    ) -> None:
        """Inizializza il worker con query, identificativo e limite YouTube."""
        super().__init__()
        self._engine = search_engine
        self._query = query
        self._search_id = search_id
        self._yt_limit = yt_limit

    def run(self) -> None:
        """Esegue search_youtube e emette i risultati della richiesta corrente."""
        try:
            results = self._engine.search_youtube(self._query, limit=self._yt_limit)
        except Exception as exc:
            logger.error("Ricerca fallita per '%s': %s", self._query, exc)
            results = []
            if not self.isInterruptionRequested():
                self.youtube_unavailable.emit(self._search_id)
                self.finished_with_results.emit(self._search_id, results)
            return
        if self.isInterruptionRequested():
            return
        if self._engine.youtube_search_failed():
            self.youtube_unavailable.emit(self._search_id)
        self.finished_with_results.emit(self._search_id, results)


class SearchService(QObject):
    """Service di ricerca con emissione asincrona dei risultati."""

    results_ready = pyqtSignal(list)
    youtube_unavailable = pyqtSignal()

    def __init__(
        self,
        search_engine: SearchEngine,
        download_service: DownloadService,
        track_type: TrackType = "karaoke",
    ) -> None:
        """Inizializza con engine di ricerca, download e tipo brano associato."""
        super().__init__()
        self._engine = search_engine
        self._download = download_service
        self._track_type = track_type
        self._search_id = 0
        self._pending_local: list[dict] = []
        self._workers: list[_SearchWorker] = []

    def search(self, query: str, yt_limit: int | None = None) -> None:
        """Avvia ricerca asincrona; emette results_ready al termine.

        La ricerca locale resta sul thread chiamante. YouTube gira in background
        e una richiesta nuova ignora i risultati della precedente, senza attendere.
        """
        self._search_id += 1
        search_id = self._search_id
        for worker in self._workers:
            if worker.isRunning():
                worker.requestInterruption()
        local_results = self._engine.search_local(query)
        for item in local_results:
            item["origin"] = "local"
        if not self._engine.youtube_enabled():
            self.results_ready.emit(local_results)
            return
        self._pending_local = local_results
        self.results_ready.emit(local_results)
        worker = _SearchWorker(self._engine, query, search_id, yt_limit)
        worker.finished_with_results.connect(self._on_youtube_results)
        worker.youtube_unavailable.connect(self._on_youtube_unavailable)
        worker.finished.connect(lambda current=worker: self._drop_worker(current))
        self._workers.append(worker)
        worker.start()

    def search_sync(self, query: str) -> list[dict]:
        """Versione sincrona per uso interno."""
        return self._engine.search_unified(query)

    def track_type(self) -> TrackType:
        """Restituisce il tipo brano associato a questa istanza di ricerca."""
        return self._track_type

    def trigger_download_for_track(self, track: dict) -> None:
        """Avvia download silenzioso per un risultato YouTube del tipo configurato."""
        youtube_id = track.get("youtube_id")
        if (
            youtube_id
            and track.get("source") == "youtube"
            and not track.get("local_path")
        ):
            self._download.enqueue(
                youtube_id,
                track.get("title", ""),
                trigger="auto",
                track_type=self._track_type,
            )

    def _on_youtube_unavailable(self, search_id: int) -> None:
        """Segnala che YouTube non ha risposto; i risultati locali restano validi."""
        if search_id != self._search_id:
            return
        self.youtube_unavailable.emit()

    def _on_youtube_results(self, search_id: int, youtube_results: list) -> None:
        """Unisce i risultati YouTube a quelli locali se la richiesta è ancora attuale."""
        if search_id != self._search_id:
            return
        merged = list(self._pending_local)
        for item in youtube_results:
            item["origin"] = "youtube"
            item["track_type"] = self._track_type
            merged.append(item)
        self.results_ready.emit(merged)

    def _drop_worker(self, worker: _SearchWorker) -> None:
        """Toglie dalla lista un worker terminato."""
        self._workers = [item for item in self._workers if item is not worker]
