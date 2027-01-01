"""Widget controlli player: play/pausa, stop, skip e seek."""



import logging

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from utils.text import format_track_display



logger = logging.getLogger(__name__)



_PLAYER_BTN_MIN_HEIGHT = 34





class PlayerWidget(QWidget):

    """Controlli play/pause, stop, skip e seek."""



    play_pause_clicked = pyqtSignal()

    stop_clicked = pyqtSignal()

    skip_clicked = pyqtSignal()

    seek_requested = pyqtSignal(float)

    volume_changed = pyqtSignal(int)

    set_start_here_clicked = pyqtSignal()

    pitch_delta_requested = pyqtSignal(int)

    pitch_reset_requested = pyqtSignal()

    speed_delta_requested = pyqtSignal(int)

    speed_reset_requested = pyqtSignal()



    def __init__(self) -> None:

        """Costruisce i controlli del player."""

        super().__init__()

        self.setObjectName("playerWidget")

        self._duration = 0.0

        self._seeking = False

        self._build_ui()

        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)



    def _build_ui(self) -> None:

        """Assembla layout controlli."""

        layout = QVBoxLayout(self)

        layout.setContentsMargins(0, 0, 0, 0)

        layout.setSpacing(6)

        layout.setSizeConstraint(QVBoxLayout.SizeConstraint.SetMinimumSize)

        title_row = QHBoxLayout()

        self._title_label = QLabel("Nessun brano in riproduzione")

        self._time_label = QLabel("0:00 / 0:00")

        self._time_label.setObjectName("playerTime")

        self._time_label.setVisible(False)

        title_row.addWidget(self._title_label, stretch=1)

        title_row.addWidget(self._time_label)

        layout.addLayout(title_row)

        self._progress = QSlider()

        self._progress.setOrientation(Qt.Orientation.Horizontal)

        self._progress.setRange(0, 1000)

        self._progress.setFixedHeight(22)

        self._progress.sliderPressed.connect(self._on_seek_start)

        self._progress.sliderReleased.connect(self._on_seek)

        layout.addWidget(self._progress)

        controls = QHBoxLayout()

        controls.setSpacing(6)

        self._play_btn = QPushButton("Play/Pause")

        self._play_btn.clicked.connect(self.play_pause_clicked.emit)

        self._stop_btn = QPushButton("Stop")

        self._stop_btn.setObjectName("secondaryButton")

        self._stop_btn.clicked.connect(self.stop_clicked.emit)

        self._skip_btn = QPushButton("Skip")

        self._skip_btn.clicked.connect(self.skip_clicked.emit)

        self._set_start_btn = QPushButton("Inizia da qui")

        self._set_start_btn.setObjectName("secondaryButton")

        self._set_start_btn.setToolTip(

            "Memorizza la posizione attuale come punto di inizio del brano locale "

            "(salta l'intro). Verrà usata automaticamente alle prossime riproduzioni."

        )

        self._set_start_btn.setEnabled(False)

        self._set_start_btn.clicked.connect(self.set_start_here_clicked.emit)

        for btn in (

            self._play_btn,

            self._stop_btn,

            self._skip_btn,

            self._set_start_btn,

        ):

            self._configure_transport_button(btn)

        controls.addWidget(self._play_btn)

        controls.addWidget(self._stop_btn)

        controls.addWidget(self._skip_btn)

        controls.addWidget(self._set_start_btn)

        controls.addStretch()

        vol_label = QLabel("Vol.")

        vol_label.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

        controls.addWidget(vol_label)

        self._volume = QSlider()

        self._volume.setOrientation(Qt.Orientation.Horizontal)

        self._volume.setRange(0, 100)

        self._volume.setValue(100)

        self._volume.setMinimumWidth(72)

        self._volume.setMaximumWidth(120)

        self._volume.setFixedHeight(22)

        self._volume.valueChanged.connect(self.volume_changed.emit)

        controls.addWidget(self._volume)

        layout.addLayout(controls)



    @staticmethod

    def _configure_transport_button(button: QPushButton) -> None:

        """Impedisce la compressione verticale del testo nei pulsanti transport."""

        button.setMinimumHeight(_PLAYER_BTN_MIN_HEIGHT)

        button.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)



    def _on_seek_start(self) -> None:

        """Sospende l'aggiornamento della barra mentre l'utente trascina."""

        self._seeking = True



    def _on_seek(self) -> None:

        """Emette seek in secondi dalla posizione slider."""

        self._seeking = False

        if self._duration > 0:

            ratio = self._progress.value() / self._progress.maximum()

            self.seek_requested.emit(ratio * self._duration)



    def volume(self) -> int:

        """Restituisce il volume corrente impostato (0-100)."""

        return self._volume.value()



    def set_volume_value(self, value: int) -> None:

        """Imposta il valore dello slider volume (emette volume_changed)."""

        self._volume.setValue(max(0, min(100, int(value))))



    def set_track_info(self, title: str, artist: str | None = None) -> None:

        """Aggiorna etichetta brano corrente."""

        self._title_label.setText(format_track_display(title, artist))



    def set_start_save_enabled(self, enabled: bool) -> None:

        """Abilita il pulsante 'Inizia da qui' (solo per brani locali)."""

        self._set_start_btn.setEnabled(bool(enabled))



    def update_position(self, position_sec: float, duration_sec: float) -> None:

        """Aggiorna la barra di progresso (sospesa durante il seek manuale)."""

        self._duration = duration_sec

        self._time_label.setText(
            f"{self._format_clock(position_sec)} / {self._format_clock(duration_sec)}"
        )

        if self._seeking:

            return

        if duration_sec > 0:

            self._progress.setValue(int((position_sec / duration_sec) * 1000))



    def reset(self) -> None:

        """Resetta stato visuale del player."""

        self._title_label.setText("Nessun brano in riproduzione")

        self._time_label.setText("0:00 / 0:00")

        self._progress.setValue(0)

        self._set_start_btn.setEnabled(False)

        self.set_pitch_label(0)

        self.set_speed_label(1.0)

    def set_stage_mode(self, enabled: bool) -> None:
        """Nella skin Plancia mostra il tempo e il Play come comando principale."""
        self._time_label.setVisible(bool(enabled))
        self._play_btn.setObjectName("playButton" if enabled else "")
        self._play_btn.style().unpolish(self._play_btn)
        self._play_btn.style().polish(self._play_btn)

    @staticmethod
    def _format_clock(seconds: float) -> str:
        total = max(0, int(seconds))
        return f"{total // 60}:{total % 60:02d}"

    def enable_pitch_controls(self) -> None:
        """Aggiunge i pulsanti del tono, da -5 a +5 semitoni."""
        if getattr(self, "_pitch_label", None) is not None:
            return
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(QLabel("Tono"))
        down = QPushButton("−")
        up = QPushButton("+")
        home = QPushButton("Originale")
        for button in (down, up):
            button.setFixedWidth(40)
        down.clicked.connect(lambda: self.pitch_delta_requested.emit(-1))
        up.clicked.connect(lambda: self.pitch_delta_requested.emit(1))
        home.clicked.connect(self.pitch_reset_requested.emit)
        self._pitch_label = QLabel("0  originale")
        self._pitch_label.setMinimumWidth(140)
        row.addWidget(down)
        row.addWidget(self._pitch_label)
        row.addWidget(up)
        row.addWidget(home)
        row.addStretch(1)
        layout = self.layout()
        if layout is not None:
            layout.addLayout(row)

    def set_pitch_label(self, steps: int) -> None:
        """Mostra lo spostamento di tono corrente."""
        label = getattr(self, "_pitch_label", None)
        if label is None:
            return
        steps = max(-5, min(5, int(steps)))
        if steps == 0:
            label.setText("0  originale")
            return
        sign = "+" if steps > 0 else ""
        unit = "semitono" if abs(steps) == 1 else "semitoni"
        label.setText(f"{sign}{steps}  {unit}")

    def enable_speed_controls(self) -> None:
        """Aggiunge i pulsanti della velocità, a passi intorno al 100%."""
        if getattr(self, "_speed_label", None) is not None:
            return
        row = QHBoxLayout()
        row.setSpacing(6)
        row.addWidget(QLabel("Velocità"))
        down = QPushButton("−")
        up = QPushButton("+")
        home = QPushButton("Originale")
        for button in (down, up):
            button.setFixedWidth(40)
        down.clicked.connect(lambda: self.speed_delta_requested.emit(-1))
        up.clicked.connect(lambda: self.speed_delta_requested.emit(1))
        home.clicked.connect(self.speed_reset_requested.emit)
        self._speed_label = QLabel("100%")
        self._speed_label.setMinimumWidth(140)
        row.addWidget(down)
        row.addWidget(self._speed_label)
        row.addWidget(up)
        row.addWidget(home)
        row.addStretch(1)
        layout = self.layout()
        if layout is not None:
            layout.addLayout(row)

    def set_speed_label(self, ratio: float) -> None:
        """Mostra la velocità corrente in percentuale."""
        label = getattr(self, "_speed_label", None)
        if label is None:
            return
        percent = int(round(float(ratio) * 100))
        label.setText(f"{percent}%")


