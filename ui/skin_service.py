"""Registro delle skin UI, con persistenza e segnale di cambio."""

import logging
from typing import Literal

from PyQt6.QtCore import QObject, QSettings, pyqtSignal

import config

logger = logging.getLogger(__name__)

SkinId = Literal["classic", "plancia"]

SKIN_LABELS: dict[SkinId, str] = {
    "classic": "Classica",
    "plancia": "Plancia serata",
}


class SkinService(QObject):
    """Tiene la skin attiva e permette di aggiungerne altre in seguito."""

    skin_changed = pyqtSignal(str)

    def __init__(self) -> None:
        """Ripristina la skin salvata all'ultima chiusura, altrimenti la classica."""
        super().__init__()
        self._settings = QSettings(config.APP_NAME, config.APP_NAME)
        saved = str(
            self._settings.value(config.UI_SKIN_SETTINGS_KEY, config.UI_SKIN_DEFAULT) or ""
        ).strip()
        self._skin: SkinId = (
            saved if saved in SKIN_LABELS else config.UI_SKIN_DEFAULT
        )  # type: ignore[assignment]
        logger.info("Skin UI ripristinata: %s", self._skin)

    def available_skins(self) -> list[tuple[SkinId, str]]:
        """Elenco ordinato delle skin selezionabili."""
        return [(skin_id, SKIN_LABELS[skin_id]) for skin_id in SKIN_LABELS]

    def current_skin(self) -> SkinId:
        """Identificatore della skin attiva."""
        return self._skin

    def set_skin(self, skin: str) -> None:
        """Passa alla skin richiesta, la persiste e notifica la UI."""
        if skin not in SKIN_LABELS or skin == self._skin:
            return
        self._skin = skin  # type: ignore[assignment]
        self.persist()
        self.skin_changed.emit(skin)
        logger.info("Skin UI: %s", skin)

    def persist(self) -> None:
        """Salva subito la skin attiva, così al prossimo avvio riparte da questa."""
        self._settings.setValue(config.UI_SKIN_SETTINGS_KEY, self._skin)
        self._settings.sync()
