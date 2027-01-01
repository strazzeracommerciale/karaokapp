"""L'overlay HDMI prende colori e corpi dal foglio di stile, non da stili inline."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from PyQt6.QtWidgets import QApplication

from ui.hdmi_window import HdmiWindow
from ui.theme_service import ThemeService, load_stylesheet

_app = QApplication.instance() or QApplication([])


def test_hdmi_overlay_uses_object_names_without_inline_styles() -> None:
    """Finestra, video e annuncio hanno objectName e nessuno stile scritto a mano."""
    window = HdmiWindow()
    try:
        overlay = window._overlay
        assert window.objectName() == "hdmiWindow"
        assert window.video_output_widget().objectName() == "hdmiVideo"
        assert overlay.objectName() == "hdmiOverlay"
        assert overlay._title.objectName() == "hdmiTitle"
        assert overlay._singer.objectName() == "hdmiSinger"
        assert overlay._next.objectName() == "hdmiNext"
        assert overlay._logo.objectName() == "hdmiLogo"
        assert window._logo.objectName() == "hdmiLogo"
        assert not overlay._logo.pixmap().isNull()
        assert window.styleSheet() == ""
        assert window.video_output_widget().styleSheet() == ""
        assert overlay.styleSheet() == ""
        assert overlay._title.styleSheet() == ""
        assert overlay._singer.styleSheet() == ""
        assert overlay._next.styleSheet() == ""
    finally:
        window.close()


def test_hdmi_pin_keeps_overlay_on_given_geometry() -> None:
    """Dopo uno skip l'annuncio torna sulla geometria dello schermo esterno."""
    from PyQt6.QtCore import QRect

    window = HdmiWindow()
    try:
        window.set_external_active(True)
        window.setGeometry(QRect(-1680, -30, 1920, 1080))
        window.announce("Ada", "Albachiara", "Vasco Rossi")
        _app.processEvents()
        target = QRect(1680, 0, 1920, 1080)
        window.pin_to_geometry(target)
        _app.processEvents()
        assert window.geometry() == target
        assert window._overlay.geometry() == target
    finally:
        window.close()


def test_hdmi_overlay_follows_theme_and_skin_stylesheets() -> None:
    """I quattro fogli di stile descrivono overlay, titolo, cantante e prossimo."""
    theme = ThemeService()
    window = HdmiWindow()
    try:
        for skin, mode in (
            ("classic", "light"),
            ("classic", "dark"),
            ("plancia", "light"),
            ("plancia", "dark"),
        ):
            qss = load_stylesheet(mode, skin)
            assert "QWidget#hdmiOverlay" in qss
            assert "QLabel#hdmiTitle" in qss
            assert "QLabel#hdmiSinger" in qss
            assert "QLabel#hdmiNext" in qss
            assert "font-size: 84px" in qss
            theme.set_skin(skin)
            theme.set_theme(mode)
            theme.apply_globally()
            window.set_external_active(True)
            window.announce("Ada", "Albachiara", "Vasco Rossi")
            window.update_next(
                [{"status": "waiting", "singer_name": "Luca", "title": "Centro", "artist": ""}]
            )
            _app.processEvents()
            assert window._overlay._singer.text() == "Ada"
            assert "Albachiara" in window._overlay._title.text()
            assert "Luca" in window._overlay._next.text()
            window.show_idle()
            _app.processEvents()
            assert "attesa" in window._overlay._title.text().lower()
            assert window._overlay.isVisible()
            assert window._overlay._logo.isVisible()
            window.show_video()
            _app.processEvents()
            assert not window._overlay.isVisible()
        applied = _app.styleSheet()
        assert "QWidget#hdmiOverlay" in applied
        assert "#6ec5e8" in applied
    finally:
        window.close()
        theme.set_skin("classic")
        theme.set_theme("dark")
        theme.apply_globally()


if __name__ == "__main__":
    test_hdmi_overlay_uses_object_names_without_inline_styles()
    test_hdmi_pin_keeps_overlay_on_given_geometry()
    test_hdmi_overlay_follows_theme_and_skin_stylesheets()
    print("ok")
