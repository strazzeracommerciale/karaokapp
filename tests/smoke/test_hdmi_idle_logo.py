"""Stop e attesa HDMI: il logo resta sul televisore, senza schermo nero."""

import sys
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from PyQt6.QtWidgets import QApplication

from services.external_display_coordinator import ExternalDisplayCoordinator
from ui.hdmi_window import HdmiWindow

_app = QApplication.instance() or QApplication([])


def test_stop_shows_idle_logo_on_hdmi() -> None:
    """Dopo lo stop del player il televisore torna al logo, non al nero."""
    window = HdmiWindow()
    queue = MagicMock()
    queue.get_queue.return_value = []
    display = MagicMock()
    display.get_external_screen.return_value = None
    player = MagicMock()
    coordinator = ExternalDisplayCoordinator(
        display,
        window,
        queue,
        lambda _available: None,
        lambda _checked: None,
        player_service=player,
    )
    try:
        window.set_external_active(True)
        window.show()
        window.show_video()
        _app.processEvents()
        assert not window._overlay.isVisible()
        coordinator._on_playback_stopped()
        _app.processEvents()
        assert window._overlay.isVisible()
        assert window._logo.isVisible()
        assert not window.is_video_mode()
        assert "attesa" in window._overlay._title.text().lower()
        assert not window._overlay._logo.pixmap().isNull()
    finally:
        window.close()


def test_stop_emits_before_hiding_players() -> None:
    """Il segnale di stop arriva prima che i lettori nascondano il filmato."""
    from services.player_service import PlayerService

    order: list[str] = []
    vlc = MagicMock()
    vlc2 = MagicMock()
    vlc.stop.side_effect = lambda: order.append("primary")
    vlc2.stop.side_effect = lambda: order.append("secondary")
    player = PlayerService(vlc, vlc_engine_secondary=vlc2)
    player.playback_stopped.connect(lambda: order.append("signal"))
    player.stop()
    assert order == ["signal", "primary", "secondary"]
