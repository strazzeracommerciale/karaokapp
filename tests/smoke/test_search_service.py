"""Smoke test: la ricerca non blocca il thread chiamante."""

import sys
import time
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from PyQt6.QtWidgets import QApplication

from services.search_service import SearchService

_app = QApplication.instance() or QApplication([])


def test_search_returns_local_results_without_waiting_youtube() -> None:
    """I risultati locali arrivano subito, anche se YouTube è lento."""
    engine = MagicMock()
    engine.search_local.return_value = [{"title": "Volare", "artist": "Modugno"}]
    engine.youtube_enabled.return_value = True

    def slow_youtube(query: str, limit: int | None = None) -> list[dict]:
        time.sleep(0.4)
        return [{"title": "YouTube", "youtube_id": "abc", "source": "youtube"}]

    engine.search_youtube.side_effect = slow_youtube
    service = SearchService(engine, MagicMock())
    received: list[list[dict]] = []
    service.results_ready.connect(received.append)
    started = time.perf_counter()
    service.search("volare")
    elapsed = time.perf_counter() - started
    assert elapsed < 0.2
    assert received
    assert received[0][0]["origin"] == "local"
    deadline = time.perf_counter() + 2.0
    while time.perf_counter() < deadline and len(received) < 2:
        _app.processEvents()
        time.sleep(0.02)
    assert len(received) >= 2
    assert any(item.get("origin") == "youtube" for item in received[-1])


if __name__ == "__main__":
    test_search_returns_local_results_without_waiting_youtube()
    print("ok")
