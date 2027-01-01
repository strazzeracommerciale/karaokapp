"""Al riavvio il televisore torna acceso se era rimasto acceso."""

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from PyQt6.QtWidgets import QApplication

import config
from services.external_display_coordinator import ExternalDisplayCoordinator
from ui.hdmi_window import HdmiWindow

_app = QApplication.instance() or QApplication([])


def test_initialize_restores_external_when_it_was_on(tmp_path, monkeypatch) -> None:
    """Se l'ultima serata aveva il TV acceso, l'avvio lo riaccende."""
    state = tmp_path / "ui_state.json"
    state.write_text(json.dumps({"external_on": True}), encoding="utf-8")
    monkeypatch.setattr(config, "UI_STATE_PATH", state)
    window = HdmiWindow()
    queue = MagicMock()
    queue.get_queue.return_value = []
    display = MagicMock()
    display.has_external_screen.return_value = True
    display.get_external_screen.return_value = None

    def _show_fullscreen(target) -> bool:
        target.show()
        return True

    display.set_fullscreen_external.side_effect = _show_fullscreen
    player = MagicMock()
    player.get_state.return_value = {}
    checked: list[bool] = []
    coordinator = ExternalDisplayCoordinator(
        display,
        window,
        queue,
        lambda _available: None,
        checked.append,
        player_service=player,
    )
    try:
        coordinator.initialize()
        _app.processEvents()
        display.set_fullscreen_external.assert_called()
        assert True in checked
    finally:
        window.close()


def test_initialize_keeps_external_off_by_default(tmp_path, monkeypatch) -> None:
    """Senza stato salvato il televisore resta spento all'avvio."""
    monkeypatch.setattr(config, "UI_STATE_PATH", tmp_path / "missing.json")
    window = HdmiWindow()
    queue = MagicMock()
    display = MagicMock()
    display.has_external_screen.return_value = True
    coordinator = ExternalDisplayCoordinator(
        display,
        window,
        queue,
        lambda _available: None,
        lambda _checked: None,
        player_service=MagicMock(),
    )
    try:
        coordinator.initialize()
        display.set_fullscreen_external.assert_not_called()
        assert not window.isVisible()
    finally:
        window.close()


if __name__ == "__main__":
    import tempfile

    class _Monkey:
        def setattr(self, obj, name, value):
            setattr(obj, name, value)

    with tempfile.TemporaryDirectory() as folder:
        test_initialize_restores_external_when_it_was_on(Path(folder), _Monkey())
        test_initialize_keeps_external_off_by_default(Path(folder), _Monkey())
    print("ok")
