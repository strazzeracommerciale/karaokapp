"""Gestione temi UI (chiaro A / scuro B) e fogli di stile per skin."""

import logging
from typing import Literal

from PyQt6.QtCore import QObject, QSettings, pyqtSignal
from PyQt6.QtWidgets import QApplication

import config

logger = logging.getLogger(__name__)

ThemeId = Literal["light", "dark"]
SkinId = Literal["classic", "plancia"]

_THEME_FILES: dict[tuple[str, ThemeId], str] = {
    ("classic", "light"): "style_a.qss",
    ("classic", "dark"): "style_b.qss",
    ("plancia", "light"): "style_plancia_a.qss",
    ("plancia", "dark"): "style_plancia_b.qss",
}


def load_stylesheet(theme: ThemeId, skin: str = config.UI_SKIN_CLASSIC) -> str:
    """Restituisce il contenuto QSS per skin e tema indicati."""
    filename = _THEME_FILES.get((skin, theme))
    if filename is None:
        filename = _THEME_FILES[(config.UI_SKIN_CLASSIC, config.UI_THEME_DEFAULT)]
    path = config.ASSETS_DIR / filename
    if path.exists():
        return path.read_text(encoding="utf-8")
    fallback = config.ASSETS_DIR / "style.qss"
    if fallback.exists():
        logger.warning("QSS %s non trovato, fallback su style.qss", filename)
        return fallback.read_text(encoding="utf-8")
    logger.error("Nessun foglio di stile trovato per skin %s tema %s", skin, theme)
    return ""


class ThemeService(QObject):
    """Carica e applica il foglio di stile selezionato a tutta l'applicazione."""

    theme_changed = pyqtSignal(str)

    def __init__(self) -> None:
        """Ripristina il tema salvato o il default (scuro B)."""
        super().__init__()
        self._settings = QSettings(config.APP_NAME, config.APP_NAME)
        saved = self._settings.value(config.UI_THEME_SETTINGS_KEY, config.UI_THEME_DEFAULT)
        self._theme: ThemeId = (
            saved if saved in ("light", "dark") else config.UI_THEME_DEFAULT
        )  # type: ignore[assignment]
        saved_skin = self._settings.value(config.UI_SKIN_SETTINGS_KEY, config.UI_SKIN_DEFAULT)
        self._skin = saved_skin if saved_skin in ("classic", "plancia") else config.UI_SKIN_DEFAULT

    def current_theme(self) -> ThemeId:
        """Restituisce l'identificatore del tema attivo."""
        return self._theme

    def current_skin(self) -> str:
        """Restituisce la skin usata per scegliere il foglio di stile."""
        return self._skin

    def set_skin(self, skin: str) -> None:
        """Cambia il foglio di stile in base alla skin, senza toccare il tema."""
        if skin not in ("classic", "plancia") or skin == self._skin:
            self.apply_globally()
            return
        self._skin = skin
        self.apply_globally()
        logger.info("Foglio di stile skin: %s", skin)

    def set_theme(self, theme: ThemeId) -> None:
        """Passa al tema richiesto, lo persiste e lo applica."""
        if theme not in ("light", "dark") or theme == self._theme:
            return
        self._theme = theme
        self._settings.setValue(config.UI_THEME_SETTINGS_KEY, theme)
        self.apply_globally()
        self.theme_changed.emit(theme)
        logger.info("Tema UI: %s", theme)

    def apply_globally(self) -> None:
        """Applica il QSS corrente a QApplication (tutte le finestre)."""
        app = QApplication.instance()
        if app is None:
            return
        app.setStyleSheet(load_stylesheet(self._theme, self._skin))
