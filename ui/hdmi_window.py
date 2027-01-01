"""Finestra fullscreen per output HDMI esterno.

Il video è agganciato nativamente al widget `_video_output`: questo lo
trasforma in una finestra nativa che resta SEMPRE sopra gli altri widget Qt della stessa
finestra. Per mostrare l'annuncio del prossimo cantante (testo) sopra/al posto del video
si usa quindi una finestra top-level separata (`_AnnouncementOverlay`), che si sovrappone
in modo affidabile alla superficie video e si nasconde quando la riproduzione parte.
Colori e corpi dell'annuncio arrivano dal foglio di stile della skin attiva.
Su macOS mpv non si incorpora: la finestra HDMI resta sotto, altrimenti il
televisore vede solo il fondo nero.
"""

import logging
import sys

from PyQt6.QtCore import QRect, Qt
from PyQt6.QtGui import QGuiApplication, QPixmap
from PyQt6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget

import config
from engines.display_manager import DisplayManager
from utils.text import clean_title, format_track_display

logger = logging.getLogger(__name__)


def _idle_logo_pixmap() -> QPixmap:
    """Logo di avvio, ridotto per lo sfondo del televisore."""
    pixmap = QPixmap(str(config.TV_IDLE_LOGO_PATH))
    if pixmap.isNull():
        logger.warning("Logo TV non trovato: %s", config.TV_IDLE_LOGO_PATH)
        return pixmap
    size = config.TV_IDLE_LOGO_MAX_PX
    return pixmap.scaled(
        size,
        size,
        Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )


class _VideoOutputWidget(QWidget):
    """Widget nero per embed nativo dell'output video su HDMI."""

    def __init__(self) -> None:
        """Inizializza l'area video."""
        super().__init__()
        self.setObjectName("hdmiVideo")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors, True)


class _AnnouncementOverlay(QWidget):
    """Finestra top-level che mostra l'annuncio del cantante sopra il video."""

    def __init__(self) -> None:
        """Costruisce l'overlay frameless sempre-in-primo-piano."""
        super().__init__(None)
        self.setObjectName("hdmiOverlay")
        flags = Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
        if sys.platform != "darwin":
            # Su Mac la finestra Tool nasce sullo schermo attivo e poi scivola sul TV.
            flags |= Qt.WindowType.Tool
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(60, 60, 60, 60)
        self._logo = QLabel("")
        self._logo.setObjectName("hdmiLogo")
        self._logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._logo.setPixmap(_idle_logo_pixmap())
        self._singer = QLabel("")
        self._singer.setObjectName("hdmiSinger")
        self._singer.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._title = QLabel("KaraokeManager")
        self._title.setObjectName("hdmiTitle")
        self._title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._title.setWordWrap(True)
        self._next = QLabel("")
        self._next.setObjectName("hdmiNext")
        self._next.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addStretch()
        layout.addWidget(self._logo)
        layout.addWidget(self._singer)
        layout.addWidget(self._title)
        layout.addStretch()
        layout.addWidget(self._next)

    def set_current(self, singer_name: str, song: str) -> None:
        """Mostra il cantante in turno e il titolo del brano."""
        self._singer.setText(singer_name or "")
        self._title.setText(song or "")

    def set_idle(self) -> None:
        """Mostra il messaggio di attesa."""
        self._singer.setText("")
        self._title.setText("In attesa del prossimo cantante…")

    def set_next(self, text: str) -> None:
        """Aggiorna la riga del prossimo cantante."""
        self._next.setText(text)


class HdmiWindow(QWidget):
    """Finestra HDMI: video a tutto schermo + overlay di annuncio."""

    def __init__(self) -> None:
        """Costruisce la finestra HDMI."""
        super().__init__()
        self.setObjectName("hdmiWindow")
        self.setWindowTitle("Karaoke HDMI")
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._overlay = _AnnouncementOverlay()
        self._external_active = False
        self._video_mode = False
        self._build_ui()

    def _build_ui(self) -> None:
        """Assembla il layout: la sola area video riempie la finestra."""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self._logo = QLabel("")
        self._logo.setObjectName("hdmiLogo")
        self._logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._logo.setPixmap(_idle_logo_pixmap())
        layout.addWidget(self._logo)
        self._video_output = _VideoOutputWidget()
        layout.addWidget(self._video_output)
        self._video_output.hide()

    def video_output_widget(self) -> QWidget:
        """Restituisce il widget per l'embed del video HDMI."""
        return self._video_output

    def overlay_widget(self) -> QWidget:
        """Restituisce la finestra di annuncio sopra il televisore."""
        return self._overlay

    def is_video_mode(self) -> bool:
        """True se il televisore sta mostrando il filmato."""
        return self._video_mode

    def set_external_active(self, active: bool) -> None:
        """Abilita/disabilita l'output esterno; se spento nasconde subito l'overlay."""
        self._external_active = active
        if not active:
            self._overlay.hide()
            self.set_transition_hidden(False)

    def set_transition_hidden(self, hidden: bool) -> None:
        """Nasconde HDMI e annuncio durante lo Skip, mentre Cocoa sposta le finestre."""
        opacity = 0.0 if hidden else 1.0
        self.setWindowOpacity(opacity)
        self._overlay.setWindowOpacity(opacity)

    def show_video(self) -> None:
        """Nasconde l'overlay e porta in primo piano la superficie video.

        Imposta la modalità video: finché è attiva, i normali aggiornamenti della
        coda NON ripresentano l'overlay annuncio sopra il video (era la causa dello
        schermo 2 che restava sull'annuncio invece di mostrare il brano). Il
        raise_() forza Windows a ricomporre la superficie video dopo che l'overlay,
        rimasto a lungo in primo piano, l'aveva coperta.
        """
        self._video_mode = True
        self._overlay.hide()
        self._logo.hide()
        self._video_output.show()
        if self._external_active and self.isVisible():
            if sys.platform == "darwin":
                # mpv è una finestra propria: raise_() la coprirebbe di nero.
                self._pin_macos_external()
                self.lower()
            else:
                self.raise_()
                self._video_output.raise_()

    def announce(self, singer_name: str, title: str, artist: str | None = None) -> None:
        """Forza la modalità annuncio e mostra cantante + brano sullo schermo esterno.

        Chiamato esplicitamente da 'prossimo cantante' (segnale next_ready), così
        l'annuncio compare anche se prima era in corso un video.
        """
        self._video_mode = False
        self._video_output.hide()
        self._logo.show()
        self.update_current(singer_name, title, artist)

    def pin_to_geometry(self, geometry: QRect) -> None:
        """Riporta finestra HDMI e annuncio sulla geometria dello schermo esterno."""
        self.setGeometry(geometry)
        if self._overlay.isVisible():
            self._overlay.setGeometry(geometry)

    def _target_geometry(self) -> QRect:
        """Geometria su cui posizionare l'overlay sullo schermo esterno."""
        primary = QGuiApplication.primaryScreen()
        for screen in QGuiApplication.screens():
            if screen != primary:
                return screen.geometry()
        if self.isVisible():
            return self.geometry()
        return primary.geometry() if primary else self.geometry()

    def _show_overlay(self) -> None:
        """Posiziona e mostra l'overlay sopra il video.

        Non fa nulla se l'esterno è spento o se è in corso un video (modalità
        video): evita che un aggiornamento della coda ricopra il brano in onda.
        """
        if not self._external_active or self._video_mode:
            return
        self._overlay.setGeometry(self._target_geometry())
        self._overlay.winId()
        self._pin_macos_external()
        self._overlay.show()
        self._raise_idle_windows()
        self._pin_macos_external()

    def _pin_macos_external(self) -> None:
        """Su macOS fissa HDMI e annuncio al frame Cocoa dello schermo esterno."""
        if sys.platform != "darwin" or not self._external_active:
            return
        display = DisplayManager()
        screen = display.get_external_screen()
        if screen is None:
            return
        above_video = not self._video_mode
        if self.isVisible():
            display.pin_window_to_screen(self, screen, above_video=above_video)
        display.pin_window_to_screen(self._overlay, screen, above_video=above_video)
        app = QApplication.instance()
        if app is not None:
            app.processEvents()
            if self.isVisible():
                display.pin_window_to_screen(self, screen, above_video=above_video)
            display.pin_window_to_screen(self._overlay, screen, above_video=above_video)

    def update_current(
        self, singer_name: str, title: str, artist: str | None = None
    ) -> None:
        """Annuncia cantante e brano sullo schermo esterno (senza avviare il video)."""
        self._overlay.set_current(
            singer_name, format_track_display(clean_title(title), artist)
        )
        if self._video_mode:
            return
        self._video_output.hide()
        self._logo.show()
        self._show_overlay()
        if self._external_active and self.isVisible():
            self._raise_idle_windows()

    def update_next(self, queue: list[dict]) -> None:
        """Mostra il prossimo cantante in attesa."""
        waiting = [item for item in queue if item.get("status") == "waiting"]
        if waiting:
            next_item = waiting[0]
            song = format_track_display(
                clean_title(next_item.get("title", "")),
                next_item.get("artist"),
            )
            self._overlay.set_next(
                f"Prossimo: {next_item.get('singer_name', '')} — {song}"
            )
        else:
            self._overlay.set_next("")

    def show_idle(self) -> None:
        """Mostra il logo e la schermata di attesa quando non c'è un filmato."""
        self._video_mode = False
        self._video_output.hide()
        self._logo.show()
        self._overlay.set_idle()
        self._show_overlay()
        if self._external_active and self.isVisible():
            self._raise_idle_windows()

    def _raise_idle_windows(self) -> None:
        """Porta logo e annuncio sopra il televisore, senza cambiare Space sul Mac."""
        if sys.platform == "darwin":
            display = DisplayManager()
            display.order_front(self)
            display.order_front(self._overlay)
            display.raise_over_video(self)
            display.raise_over_video(self._overlay)
            return
        self.raise_()
        self._overlay.raise_()

    def moveEvent(self, event) -> None:
        """Mantiene l'overlay allineato alla finestra HDMI."""
        if self._overlay.isVisible():
            self._overlay.setGeometry(self.geometry())
        super().moveEvent(event)

    def resizeEvent(self, event) -> None:
        """Mantiene l'overlay allineato quando la finestra cambia dimensione."""
        if self._overlay.isVisible():
            self._overlay.setGeometry(self.geometry())
        super().resizeEvent(event)

    def closeEvent(self, event) -> None:
        """Chiude anche l'overlay con la finestra HDMI."""
        self._overlay.close()
        super().closeEvent(event)
