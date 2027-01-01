"""Coordinamento output HDMI esterno e aggiornamenti annuncio karaoke."""

import json
import logging
import sys
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PyQt6.QtCore import QObject, QTimer
from PyQt6.QtWidgets import QApplication

import config
from engines.display_manager import DisplayManager
from services.queue_service import QueueService

if TYPE_CHECKING:
    from services.player_service import PlayerService

logger = logging.getLogger(__name__)


class ExternalDisplayCoordinator(QObject):
    """Gestisce HdmiWindow, DisplayManager e segnali coda/player per il monitor esterno."""

    def __init__(
        self,
        display_manager: DisplayManager,
        hdmi_window: Any,
        queue_service: QueueService,
        set_external_available: Callable[[bool], None],
        set_external_checked: Callable[[bool], None],
        player_service: "PlayerService | None" = None,
        forced_screen_index: int | None = None,
    ) -> None:
        """Inizializza con dipendenze iniettate (hdmi_window e callback UI da main)."""
        super().__init__()
        self._display = display_manager
        self._hdmi = hdmi_window
        self._queue = queue_service
        self._player = player_service
        self._set_external_available = set_external_available
        self._set_external_checked = set_external_checked
        self._forced_screen_index = forced_screen_index
        self._cover_timer = QTimer(self)
        self._cover_timer.setSingleShot(True)
        self._cover_timer.timeout.connect(self._pin_external_windows)
        self._cover_pass = 0
        self._reveal_timer = QTimer(self)
        self._reveal_timer.setSingleShot(True)
        self._reveal_timer.timeout.connect(self._reveal_external_windows)

    def set_player(self, player_service: "PlayerService | None") -> None:
        """Collega il PlayerService dopo il bootstrap VLC."""
        self._player = player_service

    def connect_signals(
        self,
        app: QApplication,
        external_toggle_requested: Any,
    ) -> None:
        """Collega segnali Qt di coda, player, schermi e toggle esterno."""
        self._queue.queue_updated.connect(self.on_queue_updated)
        self._queue.next_ready.connect(self.on_next_ready)
        external_toggle_requested.connect(self.set_external)
        app.screenAdded.connect(lambda _screen: self.refresh_external_availability())
        app.screenRemoved.connect(lambda _screen: self.refresh_external_availability())
        if self._player is not None:
            self._player.track_started.connect(self._on_track_started)
            self._player.playback_stopped.connect(self._on_playback_stopped)
            self._player.track_ended.connect(self._on_playback_stopped)

    def on_queue_updated(self, queue: list) -> None:
        """Aggiorna HDMI con cantante corrente e prossimo in attesa."""
        playing = [item for item in queue if item.get("status") == "playing"]
        if playing:
            current = playing[0]
            self._hdmi.update_current(
                current.get("singer_name", ""),
                current.get("title", ""),
                current.get("artist"),
            )
        else:
            self._hdmi.show_idle()
        self._hdmi.update_next(queue)
        self._cover_external_chrome()

    def on_next_ready(self, item: dict) -> None:
        """Annuncia esplicitamente il prossimo cantante sullo schermo esterno."""
        self._hdmi.announce(
            item.get("singer_name", ""),
            item.get("title", ""),
            item.get("artist"),
        )
        self._cover_external_chrome()

    def set_external(self, active: bool) -> None:
        """Accende o spegne l'output a schermo intero sul monitor esterno."""
        if not active:
            if self._player is not None:
                self._player.enable_secondary(False)
            self._hdmi.set_external_active(active)
            self._hdmi.hide()
            if self._display.has_external_screen():
                self._write_external_wanted(False)
            return
        if self._forced_screen_index is not None:
            ok = self._display.move_window_to_screen(
                self._hdmi, self._forced_screen_index
            )
        else:
            ok = self._display.set_fullscreen_external(self._hdmi)
        if not ok:
            logger.warning(
                "Attivazione monitor esterno annullata: nessun secondo schermo"
            )
            self._set_external_checked(False)
            self._hdmi.set_external_active(False)
            return
        self._hdmi.set_external_active(True)
        state = self._player.get_state() if self._player is not None else {}
        if self._player is not None:
            self._player.bind_secondary_output(self._hdmi.video_output_widget())
            self._player.enable_secondary(True)
        if state.get("is_playing"):
            self._hdmi.show_video()
        else:
            self.on_queue_updated(self._queue.get_queue())
        self._cover_external_chrome()
        self._write_external_wanted(True)

    def refresh_external_availability(self) -> None:
        """Aggiorna disponibilità del pulsante e disattiva l'esterno se scompare."""
        available = self._display.has_external_screen()
        self._set_external_available(available)
        if not available:
            self.set_external(False)

    def initialize(self) -> None:
        """Ripristina il monitor esterno se era acceso e lo schermo c'è ancora."""
        available = self._display.has_external_screen()
        self._set_external_available(available)
        if available and self._read_external_wanted():
            self.set_external(True)
            self._set_external_checked(bool(self._hdmi.isVisible()))
            return
        self.set_external(False)

    def _read_external_wanted(self) -> bool:
        """Legge se l'ultima serata aveva il televisore acceso."""
        path = config.UI_STATE_PATH
        try:
            if not path.is_file():
                return False
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, TypeError, ValueError) as exc:
            logger.warning("Stato monitor esterno non leggibile: %s", exc)
            return False
        return bool(isinstance(data, dict) and data.get("external_on"))

    def _write_external_wanted(self, active: bool) -> None:
        """Salva se il televisore deve riaccendersi al prossimo avvio."""
        path = config.UI_STATE_PATH
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            current: dict[str, object] = {}
            if path.is_file():
                loaded = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    current = loaded
            current["external_on"] = bool(active)
            path.write_text(json.dumps(current), encoding="utf-8")
        except (OSError, json.JSONDecodeError, TypeError, ValueError) as exc:
            logger.warning("Stato monitor esterno non salvato: %s", exc)

    def _on_track_started(self, _track: dict) -> None:
        """Mostra il video sul monitor esterno all'avvio riproduzione."""
        self._hdmi.show_video()
        self._hdmi.set_transition_hidden(False)
        self._cover_external_chrome()

    def _on_playback_stopped(self) -> None:
        """Rimette il logo sul televisore appena il filmato si ferma."""
        if not self._hdmi.isVisible():
            return
        self._hdmi.show_idle()
        self._hdmi.update_next(self._queue.get_queue())
        self._cover_external_chrome()

    def _cover_external_chrome(self) -> None:
        """Sul Mac tiene HDMI e annuncio sullo schermo esterno, sopra menu bar e icone."""
        self._cover_pass = 0
        self._pin_external_windows()
        if sys.platform == "darwin" and self._hdmi.isVisible():
            self._cover_timer.start(50)
            self._reveal_timer.start(500)

    def _reveal_external_windows(self) -> None:
        """Rende di nuovo visibili HDMI e annuncio quando sono già sul televisore."""
        self._pin_external_windows()
        setter = getattr(self._hdmi, "set_transition_hidden", None)
        if callable(setter):
            setter(False)

    def _pin_external_windows(self) -> None:
        """Riporta HDMI e overlay sullo schermo esterno e sopra la menu bar."""
        if sys.platform != "darwin" or not self._hdmi.isVisible():
            return
        self._cover_pass += 1
        if self._cover_pass < 16:
            self._cover_timer.start(30)
        screen = self._display.get_external_screen()
        if screen is not None:
            above_video = not self._hdmi.is_video_mode()
            self._display.pin_window_to_screen(
                self._hdmi, screen, above_video=above_video
            )
            overlay = self._hdmi.overlay_widget()
            if overlay.isVisible():
                self._display.pin_window_to_screen(
                    overlay, screen, above_video=above_video
                )
            return
        if self._hdmi.is_video_mode():
            self._display.raise_over_system_chrome(self._hdmi)
        else:
            self._display.raise_over_video(self._hdmi)
        overlay = self._hdmi.overlay_widget()
        if overlay.isVisible():
            self._display.raise_over_video(overlay)
