"""Indicatore download in coda e ricerca locale se YouTube non risponde."""

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from PyQt6.QtWidgets import QApplication

from engines.search_engine import SearchEngine
from services.download_service import is_retryable_download_error
from services.search_service import SearchService
from ui.queue_widget import QueueWidget
from ui.search_widget import SearchWidget

_app = QApplication.instance() or QApplication([])


class _OfflineEngine:
    """Motore finto: locale ok, YouTube assente."""

    def __init__(self) -> None:
        self._failed = False

    def youtube_enabled(self) -> bool:
        return True

    def search_local(self, query: str) -> list[dict]:
        return [
            {
                "id": 1,
                "title": "Brano locale",
                "artist": "Artista",
                "source": "local",
                "local_path": "brano.mp4",
                "youtube_id": "",
            }
        ]

    def search_youtube(self, query: str, limit: int | None = None) -> list[dict]:
        self._failed = True
        return []

    def youtube_search_failed(self) -> bool:
        return self._failed


class _NoDownload:
    def enqueue(self, *args, **kwargs) -> None:
        return None


def test_queue_shows_percent_and_banner() -> None:
    widget = QueueWidget()
    widget.set_queue(
        [
            {
                "queue_id": 1,
                "singer_name": "Ospite",
                "title": "Nuovo brano",
                "artist": "Artista",
                "status": "waiting",
                "ready": False,
                "download_percent": 42,
                "download_state": "downloading",
                "position": 1,
            }
        ]
    )
    assert "42%" in widget._list.item(0).text()
    widget.set_download_banner("Download 42% — Artista — Nuovo brano", 42)
    assert "42%" in widget.download_banner_text()
    widget.set_queue(
        [
            {
                "queue_id": 1,
                "singer_name": "Ospite",
                "title": "Nuovo brano",
                "artist": "Artista",
                "status": "waiting",
                "ready": False,
                "download_state": "error",
                "position": 1,
            }
        ]
    )
    assert "non scaricato" in widget._list.item(0).text()


def test_search_badge_shows_percent() -> None:
    widget = SearchWidget()
    widget.set_results(
        [
            {
                "title": "Nuovo brano",
                "artist": "Artista",
                "source": "youtube",
                "youtube_id": "abc123",
                "origin": "youtube",
            }
        ]
    )
    widget.mark_downloading("abc123", 17)
    assert widget._results_list.item(0).text().startswith("[DL 17%]")


def test_local_results_survive_youtube_outage() -> None:
    engine = _OfflineEngine()
    service = SearchService(engine, _NoDownload())
    seen: list[list[dict]] = []
    unavailable = {"hit": False}

    def _on_results(results: list[dict]) -> None:
        seen.append(results)

    def _on_unavailable() -> None:
        unavailable["hit"] = True

    service.results_ready.connect(_on_results)
    service.youtube_unavailable.connect(_on_unavailable)
    service.search("brano")
    deadline = time.time() + 3
    while time.time() < deadline and not unavailable["hit"]:
        _app.processEvents()
        time.sleep(0.02)
    assert seen, "la ricerca locale deve arrivare subito"
    assert seen[0][0]["title"] == "Brano locale"
    assert unavailable["hit"]
    assert seen[-1][0]["origin"] == "local"


def test_connection_errors_are_retryable() -> None:
    assert is_retryable_download_error("Failed to resolve host: getaddrinfo failed")
    assert is_retryable_download_error("Network is unreachable")


def test_search_engine_exposes_failure_flag() -> None:
    engine = SearchEngine.__new__(SearchEngine)
    engine._youtube_search_failed = True
    assert engine.youtube_search_failed() is True


if __name__ == "__main__":
    test_queue_shows_percent_and_banner()
    test_search_badge_shows_percent()
    test_local_results_survive_youtube_outage()
    test_connection_errors_are_retryable()
    test_search_engine_exposes_failure_flag()
    print("ok")
