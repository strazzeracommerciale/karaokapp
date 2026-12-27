"""Il segnale di download fallito porta il trigger automatico o manuale."""

import sys
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from PyQt6.QtWidgets import QApplication

from services.download_service import DownloadService

_app = QApplication.instance() or QApplication([])


def test_download_error_keeps_auto_trigger() -> None:
    """Un download partito dalla coda segnala trigger=auto."""
    service = DownloadService.__new__(DownloadService)
    service._pending = [
        {"youtube_id": "abc", "title": "x", "trigger": "auto", "status": "pending"}
    ]
    received: list[tuple[str, str, str]] = []
    service.download_error = MagicMock()
    service.download_error.emit.side_effect = lambda *args: received.append(args)
    service._on_error("abc", "Video unavailable")
    assert received == [("abc", "Video unavailable", "auto")]


if __name__ == "__main__":
    test_download_error_keeps_auto_trigger()
    print("ok")
