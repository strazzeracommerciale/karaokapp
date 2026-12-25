"""Risoluzione stream YouTube fuori dal thread UI."""

import logging

from PyQt6.QtCore import QThread, pyqtSignal

from engines.ytdlp_engine import YtdlpEngine

logger = logging.getLogger(__name__)


class YoutubeResolveWorker(QThread):
    """Esegue resolve_stream in background e riporta l'esito con un token."""

    succeeded = pyqtSignal(int, str, object)
    failed = pyqtSignal(int, str)

    def __init__(self, ytdlp_engine: YtdlpEngine, youtube_id: str, token: int) -> None:
        """Inizializza il worker con motore, id YouTube e token della richiesta."""
        super().__init__()
        self._ytdlp = ytdlp_engine
        self._youtube_id = youtube_id
        self._token = token

    def run(self) -> None:
        """Risolve gli URL di riproduzione senza bloccare l'interfaccia."""
        try:
            path, audio_url = self._ytdlp.resolve_stream(self._youtube_id)
        except Exception as exc:  # noqa: BLE001 - errore di rete, log e segnale
            logger.error("Stream URL non risolvibile: %s", exc)
            self.failed.emit(self._token, str(exc))
            return
        self.succeeded.emit(self._token, path, audio_url)
