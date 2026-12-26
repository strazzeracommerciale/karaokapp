"""Palco della skin Plancia: anteprima e chi sta cantando."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QLabel, QSizePolicy, QVBoxLayout, QWidget

from ui.video_output_widget import VideoOutputWidget
from utils.text import format_track_display


class StagePanel(QWidget):
    """Riquadro palco con stato del brano sopra il video nativo."""

    def __init__(self, video: VideoOutputWidget) -> None:
        """Incornicia il widget video già usato dalla finestra principale."""
        super().__init__()
        self.setObjectName("stagePanel")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)
        self._kicker = QLabel("In attesa")
        self._kicker.setObjectName("stageKicker")
        self._singer = QLabel("Nessun cantante")
        self._singer.setObjectName("stageSinger")
        self._song = QLabel("Scegli un brano dalla ricerca o dalla coda")
        self._song.setObjectName("stageSong")
        self._song.setWordWrap(True)
        for label in (self._kicker, self._singer, self._song):
            label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self._kicker)
        layout.addWidget(self._singer)
        layout.addWidget(self._song)
        layout.addWidget(video, stretch=1)

    def set_idle(self) -> None:
        """Riporta il palco allo stato di attesa."""
        self._kicker.setText("In attesa")
        self._singer.setText("Nessun cantante")
        self._song.setText("Scegli un brano dalla ricerca o dalla coda")

    def set_playing(self, title: str, artist: object = None) -> None:
        """Mostra il brano in corso sul palco."""
        artist_name = artist if isinstance(artist, str) else None
        self._kicker.setText("In onda")
        self._song.setText(format_track_display(title, artist_name))

    def set_singer(self, name: str) -> None:
        """Aggiorna il nome del cantante in evidenza."""
        cleaned = (name or "").strip()
        self._singer.setText(cleaned or "Nessun cantante")
