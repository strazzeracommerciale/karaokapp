"""Smoke test: il secondo schermo riparte dalla posizione corrente."""

import sys
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from PyQt6.QtWidgets import QApplication

from services.player_service import PlayerService

_app = QApplication.instance() or QApplication([])


def test_enable_secondary_loads_at_primary_time() -> None:
    """Riaccendere il monitor esterno non deve ricaricare il brano da zero."""
    primary = MagicMock()
    primary.get_time.return_value = 12500
    primary.is_playing.return_value = True
    primary.get_duration.return_value = 180.0
    primary.get_position.return_value = 0.1
    primary.speed.return_value = 1.0
    secondary = MagicMock()
    service = PlayerService(primary, None, secondary)
    service._current_path = r"C:\brani\festa.mp4"
    service.enable_secondary(True)
    secondary.load.assert_called_once_with(r"C:\brani\festa.mp4", start_time=12.5)
    secondary.play.assert_called_once()
    secondary.seek.assert_not_called()


if __name__ == "__main__":
    test_enable_secondary_loads_at_primary_time()
    print("ok")
