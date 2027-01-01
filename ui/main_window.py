"""Finestra principale operatore."""

import logging
import sys
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING

from PyQt6.QtCore import QEvent, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QActionGroup, QCursor, QShowEvent
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

import config
from services.app_mode_service import AppModeService
from services.karaoke_playback_flow import KaraokePlaybackFlow
from services.queue_service import QueueService
from services.shortcut_service import (
    ACTION_PLAY_PAUSE,
    ACTION_PREVIEW_EXIT,
    ACTION_PREVIEW_TOGGLE,
    ACTION_SEEK_BACK,
    ACTION_SEEK_FORWARD,
    ACTION_VOLUME_DOWN,
    ACTION_VOLUME_UP,
    ShortcutService,
)

if TYPE_CHECKING:
    from services.download_service import DownloadService
    from services.filler_service import FillerService
    from services.library_service import LibraryService
    from services.playlist_service import PlaylistService
    from services.player_service import PlayerService
    from services.search_service import SearchService
    from services.update_service import ReleaseInfo, UpdateService

from ui.filler_source_widget import FillerSourceWidget
from ui.library_browse_window import LibraryBrowseWindow
from ui.library_widget import LibraryWidget
from ui.player_widget import PlayerWidget
from ui.playlist_widget import PlaylistWidget
from ui.queue_widget import QueueWidget
from ui.search_widget import SearchWidget
from ui.skin_service import SkinService
from ui.stage_panel import StagePanel
from ui.theme_service import ThemeService
from ui.track_metadata_dialog import TrackMetadataDialog
from ui.video_output_widget import VideoOutputWidget
from utils.text import clean_title, format_track_display

logger = logging.getLogger(__name__)


class MainWindow(QMainWindow):
    """Finestra principale con search, player e coda."""

    external_toggle_requested = pyqtSignal(bool)
    dj_console_toggle_requested = pyqtSignal()
    prep_toggle_requested = pyqtSignal()
    export_library_requested = pyqtSignal()
    import_library_requested = pyqtSignal()

    def __init__(
        self,
        app_mode_service: AppModeService,
        player_service: "PlayerService | None",
        search_service: "SearchService | None",
        queue_service: QueueService | None,
        download_service: "DownloadService | None",
        library_service: "LibraryService | None" = None,
        playlist_service: "PlaylistService | None" = None,
        theme_service: ThemeService | None = None,
        skin_service: SkinService | None = None,
        dry_run: bool = False,
    ) -> None:
        """Costruisce la UI e collega i service."""
        super().__init__()
        self._app_mode = app_mode_service
        self._player = player_service
        self._search = search_service
        self._queue = queue_service
        self._download = download_service
        self._library = library_service
        self._playlist = playlist_service
        self._theme_service = theme_service
        self._skin_service = skin_service
        self._filler: "FillerService | None" = None
        self._library_browse: LibraryBrowseWindow | None = None
        self._update_service: "UpdateService | None" = None
        self._update_manual_check = False
        self._update_btn_default_text = "Aggiorna"
        self._pending_filler_youtube_id: str | None = None
        self._download_banner_timer = QTimer(self)
        self._download_banner_timer.setSingleShot(True)
        self._download_banner_timer.timeout.connect(self._hide_download_banner_if_idle)
        self._dry_run = dry_run
        self._shortcuts = ShortcutService()
        self._karaoke_flow: KaraokePlaybackFlow | None = None
        if queue_service is not None:
            self._karaoke_flow = KaraokePlaybackFlow(
                queue_service,
                app_mode_service,
                player_service,
                search_service,
                library_service=library_service,
            )
        self._last_query = ""
        self._yt_limit = config.YT_SEARCH_LIMIT
        self.setWindowTitle("KaraokeManager")
        self._build_ui()
        if library_service is not None:
            self._library_browse = LibraryBrowseWindow(library_service)
            self._library_browse.delete_requested.connect(
                self._on_library_delete_requested
            )
            self._library_browse.track_chosen.connect(self._on_track_selected)
        self._connect_karaoke_flow_signals()
        self._connect_widget_signals()
        self._connect_service_signals()
        self._app_mode.mode_changed.connect(self._sync_mode_pills)
        self._sync_mode_pills(self._app_mode.get_mode())
        if self._theme_service is not None:
            self._theme_service.theme_changed.connect(self._sync_theme_pills)
            self._sync_theme_pills(self._theme_service.current_theme())
        else:
            self._theme_light_btn.setVisible(False)
            self._theme_dark_btn.setVisible(False)
            self._theme_light_action.setVisible(False)
            self._theme_dark_action.setVisible(False)
        self._refresh_library()
        self._refresh_playlists()
        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)

    def wire_services(
        self,
        player_service: "PlayerService | None",
        search_service: "SearchService | None",
        download_service: "DownloadService | None",
    ) -> None:
        """Collega service aggiunti dopo la costruzione (es. post dry-run)."""
        self._player = player_service
        self._search = search_service
        self._download = download_service
        if self._karaoke_flow is not None:
            self._karaoke_flow.set_player(player_service)
            self._karaoke_flow.set_search(search_service)
        self._connect_service_signals()

    def set_filler_service(self, filler_service: "FillerService | None") -> None:
        """Collega il service di sottofondo e sincronizza i controlli."""
        self._filler = filler_service
        if self._karaoke_flow is not None:
            self._karaoke_flow.set_filler(filler_service)
        if filler_service is not None:
            filler_service.set_volume(self._filler_source.volume())
        self._refresh_filler_playlists()
        self._sync_filler_widget_from_service()

    def set_update_service(self, service: "UpdateService | None") -> None:
        """Collega il controllo aggiornamenti online (Windows standalone)."""
        self._update_service = service
        visible = service is not None
        self._update_btn.setVisible(visible)
        self._update_action.setVisible(visible)
        if service is None:
            return
        service.update_available.connect(self._on_update_available)
        service.check_failed.connect(self._on_update_check_failed)
        service.up_to_date.connect(self._on_update_up_to_date)
        service.download_progress.connect(self._on_update_download_progress)
        service.download_completed.connect(self._on_update_download_completed)
        service.download_failed.connect(self._on_update_download_failed)

    def apply_dj_filler_track(self, track: dict) -> None:
        """Imposta un brano DJ come sottofondo (da consolle DJ o picker)."""
        if self._filler is None:
            QMessageBox.information(
                self,
                "Sottofondo",
                "Il sottofondo non è disponibile in questa modalità.",
            )
            return
        self._filler.set_dj_track(track)
        if not self._filler.has_track():
            QMessageBox.warning(
                self, "Sottofondo", "Brano DJ non disponibile come sottofondo."
            )
            return
        self._filler_source.set_source_mode("dj_track")
        self._sync_filler_widget_from_service()
        self._activate_filler_if_needed()

    def queue_widget(self) -> QueueWidget:
        """Restituisce il widget coda per il wiring esterno."""
        return self._queue_widget

    def _build_menu(self) -> None:
        """Barra classica: File, Visualizza, Aiuto. I pulsanti della serata restano sotto."""
        bar = self.menuBar()
        file_menu = bar.addMenu("File")
        browse = file_menu.addAction("Sfoglia libreria")
        browse.triggered.connect(self._on_browse_library)
        file_menu.addSeparator()
        export_action = file_menu.addAction("Esporta libreria...")
        export_action.triggered.connect(self.export_library_requested.emit)
        import_action = file_menu.addAction("Importa libreria...")
        import_action.triggered.connect(self.import_library_requested.emit)
        file_menu.addSeparator()
        quit_action = file_menu.addAction("Esci")
        quit_action.triggered.connect(self.close)
        file_menu.addSeparator()
        skin_menu = file_menu.addMenu("Skin")
        self._skin_group = QActionGroup(self)
        self._skin_group.setExclusive(True)
        self._skin_actions: dict[str, QAction] = {}
        skins = (
            self._skin_service.available_skins()
            if self._skin_service is not None
            else [("classic", "Classica"), ("plancia", "Plancia serata")]
        )
        current_skin = (
            self._skin_service.current_skin()
            if self._skin_service is not None
            else "classic"
        )
        for skin_id, label in skins:
            action = skin_menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(skin_id == current_skin)
            action.triggered.connect(
                lambda _checked=False, chosen=skin_id: self._on_skin_chosen(chosen)
            )
            self._skin_group.addAction(action)
            self._skin_actions[skin_id] = action

        view_menu = bar.addMenu("Visualizza")
        self._theme_light_action = view_menu.addAction("Tema chiaro")
        self._theme_light_action.setCheckable(True)
        self._theme_light_action.triggered.connect(self._on_theme_light_clicked)
        self._theme_dark_action = view_menu.addAction("Tema scuro")
        self._theme_dark_action.setCheckable(True)
        self._theme_dark_action.triggered.connect(self._on_theme_dark_clicked)
        view_menu.addSeparator()
        self._external_action = view_menu.addAction("Monitor esterno")
        self._external_action.setCheckable(True)
        self._external_action.setEnabled(False)
        self._external_action.toggled.connect(self._on_external_toggled)
        view_menu.addSeparator()
        dj_action = view_menu.addAction("Consolle DJ")
        dj_action.triggered.connect(self._on_dj_console_toggle)
        prep_action = view_menu.addAction("Preparazione")
        prep_action.triggered.connect(self._on_prep_toggle)

        help_menu = bar.addMenu("Aiuto")
        self._update_action = help_menu.addAction("Cerca aggiornamenti")
        self._update_action.setVisible(False)
        self._update_action.triggered.connect(self._on_update_clicked)
        about_action = help_menu.addAction("Informazioni")
        about_action.triggered.connect(self._on_about)

    def _on_about(self) -> None:
        """Mostra nome e versione dell'applicazione."""
        QMessageBox.about(
            self,
            "Informazioni",
            f"<b>{config.APP_NAME}</b><br>Versione {config.APP_VERSION}",
        )

    def _build_ui(self) -> None:
        """Assembla layout principale: anteprima | catalogo | coda + player in basso."""
        self._build_menu()
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        self._root = root
        root.setSpacing(4)
        self._top_bar = QWidget()
        self._top_bar.setObjectName("topBar")
        top_layout = QVBoxLayout(self._top_bar)
        top_layout.setContentsMargins(0, 0, 0, 0)
        top_layout.setSpacing(4)
        tools_row = QHBoxLayout()
        tools_row.setContentsMargins(0, 0, 0, 0)
        self._build_tools_row(tools_row)
        top_layout.addLayout(tools_row)
        filler_row = QHBoxLayout()
        self._filler_row = filler_row
        filler_row.setContentsMargins(0, 0, 0, 0)
        self._filler_source = FillerSourceWidget()
        self._filler_source.choose_requested.connect(self._on_filler_choose)
        self._filler_source.dj_playlist_selected.connect(
            self._on_filler_dj_playlist_selected
        )
        self._filler_source.shuffle_toggled.connect(self._on_filler_shuffle_toggled)
        self._filler_source.enabled_toggled.connect(self._on_filler_enabled)
        self._filler_source.volume_changed.connect(self._on_filler_volume)
        filler_row.addWidget(self._filler_source, stretch=1)
        top_layout.addLayout(filler_row)
        root.addWidget(self._top_bar, stretch=0)

        self._video_output = VideoOutputWidget()
        self._video_output.setMinimumWidth(240)
        self._video_output.clicked.connect(self._toggle_preview)
        self._stage_panel = StagePanel(self._video_output)
        self._stage_panel.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Expanding,
        )

        catalog_panel = QWidget()
        self._catalog_panel = catalog_panel
        catalog_panel.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Expanding,
        )
        catalog = QVBoxLayout(catalog_panel)
        catalog.setContentsMargins(0, 0, 0, 0)
        catalog.setSpacing(4)
        singer_row = QHBoxLayout()
        singer_row.addWidget(QLabel("Cantante:"))
        self._singer_input = QLineEdit()
        self._singer_input.setPlaceholderText("Nome di chi canta")
        singer_row.addWidget(self._singer_input)
        catalog.addLayout(singer_row)
        search_row = QHBoxLayout()
        search_row.addWidget(QLabel("Cerca:"))
        self._search_input = QLineEdit()
        self._search_input.setPlaceholderText("Cerca brani locali o YouTube...")
        self._search_input.textChanged.connect(self._on_search_text_changed)
        search_row.addWidget(self._search_input)
        catalog.addLayout(search_row)
        self._search_debounce = QTimer(self)
        self._search_debounce.setSingleShot(True)
        self._search_debounce.setInterval(config.SEARCH_DEBOUNCE_MS)
        self._search_debounce.timeout.connect(self._dispatch_search)
        self._pending_query = ""
        self._pitch_pending: int | None = None
        self._pitch_timer = QTimer(self)
        self._pitch_timer.setSingleShot(True)
        self._pitch_timer.setInterval(config.PITCH_DEBOUNCE_MS)
        self._pitch_timer.timeout.connect(self._apply_pending_pitch)
        self._search_widget = SearchWidget()
        self._search_widget.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Expanding,
        )
        catalog.addWidget(self._search_widget, stretch=1)
        scaletta_row = QHBoxLayout()
        self._browse_library_btn = QPushButton("Sfoglia libreria")
        self._browse_library_btn.setObjectName("secondaryButton")
        self._browse_library_btn.setToolTip(
            "Apre l'elenco completo della libreria con filtri artista e brano"
        )
        self._browse_library_btn.clicked.connect(self._on_browse_library)
        scaletta_row.addWidget(self._browse_library_btn)
        self._scaletta_btn = QPushButton("Scaletta ▾")
        self._scaletta_btn.setObjectName("secondaryButton")
        self._scaletta_menu = QMenu(self)
        self._scaletta_menu.aboutToShow.connect(self._populate_scaletta_menu)
        self._scaletta_btn.setMenu(self._scaletta_menu)
        scaletta_row.addWidget(self._scaletta_btn)
        scaletta_row.addStretch()
        catalog.addLayout(scaletta_row)
        self._library_widget = LibraryWidget()
        self._library_widget.hide()
        self._playlist_widget = PlaylistWidget()
        self._playlist_widget.hide()

        self._queue_widget = QueueWidget()
        self._queue_widget.setMinimumWidth(180)

        self._main_splitter = QSplitter(Qt.Orientation.Horizontal)
        self._main_splitter.setHandleWidth(10)
        self._main_splitter.addWidget(self._video_output)
        self._main_splitter.addWidget(catalog_panel)
        self._main_splitter.addWidget(self._queue_widget)
        self._video_output.show()
        self._stage_panel.hide()
        self._main_splitter.setStretchFactor(0, 2)
        self._main_splitter.setStretchFactor(1, 6)
        self._main_splitter.setStretchFactor(2, 2)
        root.addWidget(self._main_splitter, stretch=1)

        self._player_widget = PlayerWidget()
        if sys.platform in {"win32", "darwin"}:
            self._player_widget.enable_pitch_controls()
            self._player_widget.enable_speed_controls()
        root.addWidget(self._player_widget, stretch=0)

        self._preview_maximized = False
        self._saved_main_sizes: list[int] | None = None
        self._splitters_initialized = False
        if self._skin_service is not None:
            self._skin_service.skin_changed.connect(self._on_skin_changed)
            self._apply_skin_layout(self._skin_service.current_skin())

    def _build_tools_row(self, bar: QHBoxLayout) -> None:
        """Prima riga barra superiore: modalità, strumenti e monitor esterno."""
        bar.setContentsMargins(0, 0, 0, 0)
        self._mode_karaoke_btn = QPushButton("Karaoke")
        self._mode_karaoke_btn.setObjectName("modeToggle")
        self._mode_karaoke_btn.setCheckable(True)
        self._mode_karaoke_btn.setChecked(True)
        self._mode_karaoke_btn.clicked.connect(self._on_mode_karaoke_clicked)
        bar.addWidget(self._mode_karaoke_btn)
        self._mode_dj_btn = QPushButton("DJ")
        self._mode_dj_btn.setObjectName("modeToggle")
        self._mode_dj_btn.setCheckable(True)
        self._mode_dj_btn.clicked.connect(self._on_mode_dj_clicked)
        bar.addWidget(self._mode_dj_btn)
        bar.addSpacing(12)
        self._theme_light_btn = QPushButton("Chiaro")
        self._theme_light_btn.setObjectName("themeToggle")
        self._theme_light_btn.setCheckable(True)
        self._theme_light_btn.clicked.connect(self._on_theme_light_clicked)
        bar.addWidget(self._theme_light_btn)
        self._theme_dark_btn = QPushButton("Scuro")
        self._theme_dark_btn.setObjectName("themeToggle")
        self._theme_dark_btn.setCheckable(True)
        self._theme_dark_btn.clicked.connect(self._on_theme_dark_clicked)
        bar.addWidget(self._theme_dark_btn)
        self._dj_console_btn = QPushButton("Consolle DJ")
        self._dj_console_btn.setObjectName("secondaryButton")
        self._dj_console_btn.clicked.connect(self._on_dj_console_toggle)
        bar.addWidget(self._dj_console_btn)
        self._prep_btn = QPushButton("Preparazione")
        self._prep_btn.setObjectName("secondaryButton")
        self._prep_btn.clicked.connect(self._on_prep_toggle)
        bar.addWidget(self._prep_btn)
        self._update_btn = QPushButton("Aggiorna")
        self._update_btn.setObjectName("secondaryButton")
        self._update_btn.setToolTip(
            "Scarica e installa l'ultima versione da GitHub (un click)"
        )
        self._update_btn.clicked.connect(self._on_update_clicked)
        self._update_btn.setVisible(False)
        bar.addWidget(self._update_btn)
        bar.addSpacing(12)
        self._external_available = False
        self._external_btn = QPushButton("Monitor esterno: OFF")
        self._external_btn.setCheckable(True)
        self._external_btn.setEnabled(False)
        self._external_btn.setToolTip("Nessun secondo schermo rilevato")
        self._external_btn.toggled.connect(self._on_external_toggled)
        bar.addWidget(self._external_btn)
        bar.addStretch()

    def showEvent(self, event: QShowEvent) -> None:
        """Applica le dimensioni iniziali degli splitter al primo show."""
        super().showEvent(event)
        if not self._splitters_initialized:
            QTimer.singleShot(0, self._apply_initial_splitter_sizes)
            self._splitters_initialized = True

    def _apply_initial_splitter_sizes(self) -> None:
        """Imposta proporzioni iniziali anteprima / catalogo / coda."""
        if self._preview_maximized:
            return
        self._apply_tab_layout()

    def _apply_tab_layout(self) -> None:
        """Adatta lo splitter: anteprima compatta, catalogo ricerca ampio, coda laterale."""
        if self._preview_maximized:
            return
        total = self._main_splitter.width()
        if total <= 0:
            return
        preview = max(260, int(total * 0.28))
        queue = max(180, int(total * 0.22))
        catalog = max(420, total - preview - queue)
        if (
            self._skin_service is not None
            and self._skin_service.current_skin() == "plancia"
        ):
            preview = max(280, int(total * 0.32))
            queue = max(200, int(total * 0.24))
            catalog = max(360, total - preview - queue)
        self._main_splitter.setSizes([preview, catalog, queue])

    def _connect_karaoke_flow_signals(self) -> None:
        """Collega i segnali del flow karaoke agli aggiornamenti UI (idempotente)."""
        flow = self._karaoke_flow
        if flow is None:
            return
        for signal, slot in (
            (flow.player_reset_requested, self._player_widget.reset),
            (flow.player_reset_requested, self._stage_panel.set_idle),
            (flow.track_info_updated, self._player_widget.set_track_info),
            (flow.track_info_updated, self._sync_playback_controls),
            (flow.track_info_updated, self._on_stage_track_info),
            (
                flow.start_save_enabled_changed,
                self._player_widget.set_start_save_enabled,
            ),
            (flow.track_failed, self._on_flow_track_failed),
        ):
            try:
                signal.disconnect(slot)
            except TypeError:
                pass
            signal.connect(slot)

    def _on_skin_chosen(self, skin: str) -> None:
        """Applica la skin scelta dal menu File."""
        if self._skin_service is None:
            self._skin_service = SkinService()
            self._skin_service.skin_changed.connect(self._on_skin_changed)
        self._skin_service.set_skin(skin)
        self._apply_skin_layout(skin)

    def _on_skin_changed(self, skin: str) -> None:
        """Allinea menu, foglio di stile e layout alla skin attiva."""
        action = self._skin_actions.get(skin)
        if action is not None:
            action.setChecked(True)
        if self._theme_service is not None:
            self._theme_service.set_skin(skin)
        self._apply_skin_layout(skin)

    def _apply_skin_layout(self, skin: str) -> None:
        """Dispone gli stessi controlli nella skin classica o nella Plancia."""
        plancia = skin == "plancia"
        self._queue_widget.set_card_mode(plancia)
        self._player_widget.set_stage_mode(plancia)
        self._place_filler(plancia)
        self._place_preview(plancia)
        if plancia:
            self._stage_panel.set_singer(self._singer_input.text())
            self._stage_panel.show()
        else:
            self._stage_panel.hide()
        self._splitters_initialized = False
        if self.isVisible():
            QTimer.singleShot(0, self._apply_initial_splitter_sizes)

    def _place_preview(self, plancia: bool) -> None:
        """Mette l'anteprima nuda o dentro il palco, sempre come primo pannello."""
        current = self._main_splitter.widget(0)
        target = self._stage_panel if plancia else self._video_output
        if current is target:
            return
        # Su macOS il riquadro è un QOpenGLWidget: spostarlo ricrea il contesto.
        # Il renderer mpv va spento prima, altrimenti il thread video crasha.
        client = getattr(self._video_output, "mpv_client", None)
        detach = getattr(self._video_output, "detach_mpv", None)
        attach = getattr(self._video_output, "attach_mpv", None)
        if sys.platform == "darwin" and client is not None and callable(detach):
            detach()
        if plancia:
            stage_layout = self._stage_panel.layout()
            if stage_layout is not None:
                stage_layout.addWidget(self._video_output, stretch=1)
        else:
            self._video_output.setParent(self)
            if current is self._stage_panel:
                current.setParent(self)
                current.hide()
        if self._main_splitter.indexOf(target) < 0:
            self._main_splitter.insertWidget(0, target)
        target.show()
        self._video_output.show()
        if sys.platform == "darwin" and client is not None and callable(attach):
            attach(client)

    def _place_filler(self, plancia: bool) -> None:
        """In Plancia il sottofondo scende nel dock; in Classica resta in alto."""
        self._filler_source.setParent(None)
        if plancia:
            self._root.addWidget(self._filler_source, stretch=0)
        else:
            self._filler_row.addWidget(self._filler_source, stretch=1)
        self._filler_source.show()

    def _on_stage_track_info(self, title: str, artist: object) -> None:
        """Aggiorna il palco quando parte un brano."""
        self._stage_panel.set_singer(self._singer_input.text())
        self._stage_panel.set_playing(title, artist)

    def _connect_widget_signals(self) -> None:
        """Collega segnali interni widget → handler."""
        self._search_widget.track_selected.connect(self._on_track_selected)
        self._search_widget.save_to_library_requested.connect(self._on_save_to_library)
        self._search_widget.load_more_requested.connect(self._on_load_more)
        self._search_widget.set_as_filler_requested.connect(self._on_set_as_filler)
        self._search_widget.add_to_playlist_requested.connect(self._on_add_to_playlist)
        self._library_widget.track_selected.connect(self._on_track_selected)
        self._library_widget.refresh_requested.connect(self._on_library_refresh)
        self._library_widget.add_to_playlist_requested.connect(self._on_add_to_playlist)
        self._library_widget.delete_requested.connect(self._on_library_delete_requested)
        self._library_widget.edit_metadata_requested.connect(
            self._on_library_edit_metadata
        )
        self._library_widget.set_as_filler_requested.connect(self._on_set_as_filler)
        self._playlist_widget.track_selected.connect(self._on_track_selected)
        self._playlist_widget.create_requested.connect(self._on_playlist_create)
        self._playlist_widget.delete_requested.connect(self._on_playlist_delete)
        self._playlist_widget.playlist_changed.connect(self._on_playlist_load_tracks)
        self._playlist_widget.enqueue_all_requested.connect(
            self._on_playlist_enqueue_all
        )
        self._playlist_widget.remove_track_requested.connect(
            self._on_playlist_remove_track
        )
        self._player_widget.play_pause_clicked.connect(self._on_play_pause)
        self._player_widget.stop_clicked.connect(self._on_stop)
        self._player_widget.skip_clicked.connect(self._on_skip)
        self._player_widget.seek_requested.connect(self._on_seek)
        self._player_widget.volume_changed.connect(self._on_volume)
        self._player_widget.set_start_here_clicked.connect(self._on_set_start_here)
        self._player_widget.pitch_delta_requested.connect(self._on_pitch_delta)
        self._player_widget.pitch_reset_requested.connect(self._on_pitch_reset)
        self._player_widget.speed_delta_requested.connect(self._on_speed_delta)
        self._player_widget.speed_reset_requested.connect(self._on_speed_reset)
        self._queue_widget.next_singer_clicked.connect(self._on_next_singer)
        self._queue_widget.reorder_requested.connect(self._on_reorder)
        self._queue_widget.remove_requested.connect(self._on_remove)
        self._queue_widget.play_requested.connect(self._on_queue_play)
        self._queue_widget.requeue_requested.connect(self._on_requeue)
        self._singer_input.textChanged.connect(self._stage_panel.set_singer)

    def _connect_service_signals(self) -> None:
        """Collega segnali service → widget e flow (idempotente)."""
        if self._search is not None:
            try:
                self._search.results_ready.disconnect(self._on_results_ready)
            except TypeError:
                pass
            self._search.results_ready.connect(self._on_results_ready)
            try:
                self._search.youtube_unavailable.disconnect(
                    self._on_youtube_unavailable
                )
            except (TypeError, AttributeError):
                pass
            if hasattr(self._search, "youtube_unavailable"):
                self._search.youtube_unavailable.connect(self._on_youtube_unavailable)
        if self._queue is not None:
            self.refresh_queue_display()
        if self._player is not None:
            if self._karaoke_flow is not None:
                flow = self._karaoke_flow
                try:
                    self._player.track_started.disconnect(flow.on_track_started)
                    self._player.track_ended.disconnect(flow.on_track_ended)
                    self._player.track_failed.disconnect(flow.on_track_failed)
                    self._player.position_updated.disconnect(
                        self._player_widget.update_position
                    )
                except TypeError:
                    pass
                self._player.track_started.connect(flow.on_track_started)
                self._player.track_ended.connect(flow.on_track_ended)
                self._player.track_failed.connect(flow.on_track_failed)
                self._player.position_updated.connect(
                    self._player_widget.update_position
                )
                self._player.set_volume(self._player_widget.volume())
        if self._download is not None:
            try:
                self._download.download_progress.disconnect(self._on_download_progress)
                self._download.download_complete.disconnect(self._on_download_complete)
                self._download.download_error.disconnect(self._on_download_error)
            except TypeError:
                pass
            self._download.download_progress.connect(self._on_download_progress)
            self._download.download_complete.connect(self._on_download_complete)
            self._download.download_error.connect(self._on_download_error)

    def video_output_widget(self) -> QWidget:
        """Restituisce il widget per embed VLC."""
        return self._video_output

    def set_vlc_output_rebind(self, callback: Callable[[QWidget], None]) -> None:
        """Riaggancia l'output VLC al resize del pannello anteprima."""
        self._video_output.set_vlc_resize_callback(callback)

    def _on_search_text_changed(self, text: str) -> None:
        """Avvia il debounce della ricerca/filtro."""
        self._pending_query = text
        self._search_debounce.start()

    def _dispatch_search(self) -> None:
        """Esegue la ricerca unificata locali + YouTube."""
        self._on_search(self._pending_query.strip())

    def _on_search(self, query: str) -> None:
        """Avvia ricerca tramite service, ripartendo dalla prima pagina YouTube."""
        self._last_query = query
        self._yt_limit = config.YT_SEARCH_LIMIT
        if not query:
            self._search_widget.set_results([])
        elif self._search is not None:
            self._search.search(query, self._yt_limit)
        else:
            self._search_widget.set_results([])

    def _on_load_more(self) -> None:
        """Amplia la ricerca YouTube di una pagina e riesegue la query."""
        if self._search is None or not self._last_query:
            return
        self._yt_limit += config.YT_SEARCH_LIMIT
        self._search_widget.set_load_more_busy()
        self._search.search(self._last_query, self._yt_limit)

    def _on_results_ready(self, results: list[dict]) -> None:
        """Mostra i risultati e abilita 'mostra altri' se YouTube può offrirne di più."""
        yt_count = sum(1 for track in results if track.get("source") == "youtube")
        can_load_more = bool(self._last_query) and yt_count >= self._yt_limit
        self._search_widget.set_results(results, can_load_more)

    def _on_track_selected(self, track: dict) -> None:
        """Aggiunge in coda il brano selezionato col nome del cantante."""
        name = self._singer_input.text().strip() or "Ospite"
        if self._queue is not None:
            self._queue.add(track, singer_name=name)

    def _on_save_to_library(self, track: dict) -> None:
        """Avvia il download YouTube senza accodare."""
        if self._search is not None and track.get("source") == "youtube":
            self._search.trigger_download_for_track(track)

    def _on_library_delete_requested(self, track: dict) -> None:
        """Elimina un brano dalla libreria dopo conferma."""
        track_id = track.get("id")
        if track_id is None or self._library is None:
            return
        title = clean_title(track.get("title", "")) or track.get("title", "brano")
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("Elimina")
        box.setText(f"Eliminare «{title}»?\n\nVerrà cancellato anche il file.")
        yes_button = box.addButton("Sì", QMessageBox.ButtonRole.YesRole)
        no_button = box.addButton("No", QMessageBox.ButtonRole.NoRole)
        box.setDefaultButton(no_button)
        box.exec()
        if box.clickedButton() is not yes_button:
            return
        if self._library.delete_track(track_id):
            self._on_library_refresh()
            if self._library_browse is not None:
                self._library_browse.refresh_if_visible()
            self._refresh_playlists()
            if self._queue is not None:
                self.refresh_queue_display()

    def _on_library_edit_metadata(self, track: dict) -> None:
        """Apre il dialog per correggere artista e titolo in libreria."""
        track_id = track.get("id")
        if track_id is None or self._library is None:
            return
        dialog = TrackMetadataDialog(
            track.get("title", ""),
            track.get("artist"),
            parent=self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        title = dialog.title_value()
        if not title:
            QMessageBox.warning(
                self, "Modifica brano", "Il titolo non può essere vuoto."
            )
            return
        if self._library.update_track_metadata(track_id, title, dialog.artist_value()):
            self._on_library_refresh()

    def _on_library_refresh(self, sort: str = "") -> None:
        """Aggiorna la lista della libreria locale."""
        if self._library is None:
            return
        criterion = sort or self._library_widget.current_sort()
        self._library_widget.set_tracks(self._library.list_tracks(criterion))

    def _refresh_library(self) -> None:
        """Popola la libreria all'avvio se il service è disponibile."""
        self._on_library_refresh()

    def _populate_scaletta_menu(self) -> None:
        """Compila il menu rapido per accodare un'intera scaletta."""
        self._scaletta_menu.clear()
        if self._playlist is None:
            action = self._scaletta_menu.addAction("(Non disponibile)")
            action.setEnabled(False)
            return
        playlists = self._playlist.list_playlists(mode="karaoke")
        if not playlists:
            action = self._scaletta_menu.addAction("(Nessuna scaletta)")
            action.setEnabled(False)
            return
        for playlist in playlists:
            name = playlist["name"]
            playlist_id = playlist["id"]
            action = self._scaletta_menu.addAction(f"Accoda «{name}»")
            action.triggered.connect(
                lambda _checked=False, pid=playlist_id: self._on_playlist_enqueue_all(
                    pid
                )
            )

    def _refresh_playlists(self) -> None:
        """Ricarica l'elenco delle playlist karaoke mantenendo la selezione."""
        if self._playlist is None:
            return
        self._playlist_widget.set_playlists(
            self._playlist.list_playlists(mode="karaoke")
        )
        self._refresh_filler_playlists()

    def _refresh_filler_playlists(self) -> None:
        """Aggiorna il combo playlist DJ del widget sottofondo."""
        if self._playlist is None:
            return
        self._filler_source.set_dj_playlists(self._playlist.list_playlists(mode="dj"))

    def _on_playlist_load_tracks(self, playlist_id: int) -> None:
        """Carica i brani della playlist selezionata."""
        if self._playlist is not None:
            self._playlist_widget.set_tracks(self._playlist.get_tracks(playlist_id))

    def _on_playlist_create(self, name: str) -> None:
        """Crea una nuova playlist e la seleziona."""
        if self._playlist is None:
            return
        self._playlist.create(name)
        self._refresh_playlists()

    def _on_playlist_delete(self, playlist_id: int) -> None:
        """Elimina una playlist."""
        if self._playlist is None:
            return
        self._playlist.delete(playlist_id)
        self._refresh_playlists()

    def _on_playlist_enqueue_all(self, playlist_id: int) -> None:
        """Accoda tutti i brani della playlist col cantante corrente."""
        if self._playlist is None or self._queue is None:
            return
        name = self._singer_input.text().strip() or "Ospite"
        for track in self._playlist.get_tracks(playlist_id):
            self._queue.add(track, singer_name=name)

    def _on_playlist_remove_track(self, playlist_id: int, track_id: int) -> None:
        """Rimuove un brano dalla playlist e ricarica la lista."""
        if self._playlist is None:
            return
        self._playlist.remove_track(playlist_id, track_id)
        self._on_playlist_load_tracks(playlist_id)

    def _on_add_to_playlist(self, track: dict) -> None:
        """Mostra un menu per aggiungere il brano a una playlist (o crearne una)."""
        if self._playlist is None or not track.get("id"):
            return
        menu = QMenu(self)
        for playlist in self._playlist.list_playlists(mode="karaoke"):
            action = menu.addAction(playlist["name"])
            action.setData(playlist["id"])
        menu.addSeparator()
        new_action = menu.addAction("Nuova playlist…")
        new_action.setData(-1)
        chosen = menu.exec(QCursor.pos())
        if chosen is None:
            return
        playlist_id = chosen.data()
        if playlist_id == -1:
            name, ok = QInputDialog.getText(
                self, "Nuova playlist", "Nome della playlist:"
            )
            if not ok or not name.strip():
                return
            playlist_id = self._playlist.create(name.strip())
        added = self._playlist.add_track(playlist_id, track["id"])
        self._refresh_playlists()
        if self._playlist_widget.current_playlist_id() == playlist_id:
            self._on_playlist_load_tracks(playlist_id)
        if not added:
            logger.info("Brano già presente nella playlist: %s", track.get("title"))

    def _on_mode_karaoke_clicked(self) -> None:
        """Attiva la modalità karaoke."""
        self._app_mode.set_mode("karaoke")

    def _on_mode_dj_clicked(self) -> None:
        """Attiva la modalità DJ."""
        self._app_mode.set_mode("dj")

    def _on_dj_console_toggle(self) -> None:
        """Richiede a main.py il toggle show/hide della consolle DJ."""
        self.dj_console_toggle_requested.emit()

    def _on_prep_toggle(self) -> None:
        """Richiede a main.py il toggle show/hide della finestra Preparazione."""
        self.prep_toggle_requested.emit()

    def on_library_data_changed(self) -> None:
        """Sincronizza libreria nascosta, scalette e ricerca dopo modifiche in Preparazione."""
        self._refresh_library()
        self._refresh_playlists()
        if self._library_browse is not None:
            self._library_browse.refresh_if_visible()
        query = self._search_input.text().strip()
        if query:
            self._on_search(query)

    def _on_browse_library(self) -> None:
        """Apre la finestra di sfoglio libreria per accodare un brano."""
        if self._library_browse is None:
            QMessageBox.information(
                self,
                "Sfoglia libreria",
                "Libreria non disponibile in questa modalità.",
            )
            return
        self._library_browse.open_browse()

    def _on_update_clicked(self) -> None:
        """Un click: scarica e installa l'aggiornamento se disponibile."""
        if self._update_service is None:
            QMessageBox.information(
                self,
                "Aggiornamenti",
                "Gli aggiornamenti online sono disponibili solo "
                "sull'installazione Windows o macOS.",
            )
            return
        if self._update_service.is_busy:
            return
        self._update_manual_check = True
        self._update_btn.setEnabled(False)
        self._update_service.one_click_update()

    def _on_update_available(self, release: "ReleaseInfo") -> None:
        self._update_btn.setEnabled(True)
        self._update_btn.setText(f"Aggiorna a {release.version}")
        self._update_btn.setToolTip(
            "Clicca una volta per scaricare e installare la versione "
            f"{release.version} (libreria e impostazioni restano invariate)."
        )

    def _reset_update_button(self) -> None:
        self._update_btn.setEnabled(True)
        self._update_btn.setText(self._update_btn_default_text)
        self._update_btn.setToolTip(
            "Scarica e installa l'ultima versione da GitHub (un click)"
        )

    def _on_update_up_to_date(self) -> None:
        self._reset_update_button()
        if self._update_manual_check:
            self._update_manual_check = False
            QMessageBox.information(
                self,
                "Aggiornamenti",
                f"KaraokeManager {config.APP_VERSION} è già aggiornato.",
            )

    def _on_update_check_failed(self, message: str) -> None:
        self._update_manual_check = False
        self._reset_update_button()
        QMessageBox.warning(
            self,
            "Aggiornamenti",
            "Impossibile verificare gli aggiornamenti.\n\n"
            f"Dettaglio: {message}\n\n"
            "Controlla la connessione Internet oppure riprova più tardi.",
        )

    def _on_update_download_progress(self, percent: int) -> None:
        self._update_btn.setText(f"Aggiornamento {percent}%")

    def _on_update_download_completed(self, setup_path: str) -> None:
        if self._update_service is None:
            return
        self._update_btn.setText("Installazione…")
        try:
            self._update_service.apply_downloaded(setup_path)
        except OSError as exc:
            self._reset_update_button()
            QMessageBox.critical(
                self,
                "Aggiornamento",
                f"Impossibile avviare l'installer.\n\n{exc}",
            )
            return
        QApplication.instance().quit()

    def _on_update_download_failed(self, message: str) -> None:
        self._reset_update_button()
        QMessageBox.warning(
            self,
            "Download aggiornamento",
            f"Download non riuscito.\n\n{message}",
        )

    def _sync_mode_pills(self, mode: str) -> None:
        """Aggiorna le pill modalità nella titlebar."""
        karaoke_active = mode == "karaoke"
        self._mode_karaoke_btn.setChecked(karaoke_active)
        self._mode_dj_btn.setChecked(not karaoke_active)
        self._mode_karaoke_btn.setObjectName(
            "modeToggleActive" if karaoke_active else "modeToggle"
        )
        self._mode_dj_btn.setObjectName(
            "modeToggleActive" if not karaoke_active else "modeToggle"
        )
        self._mode_karaoke_btn.style().unpolish(self._mode_karaoke_btn)
        self._mode_karaoke_btn.style().polish(self._mode_karaoke_btn)
        self._mode_dj_btn.style().unpolish(self._mode_dj_btn)
        self._mode_dj_btn.style().polish(self._mode_dj_btn)

    def _sync_theme_pills(self, theme: str) -> None:
        """Aggiorna le pill tema chiaro/scuro nella titlebar."""
        light_active = theme == config.UI_THEME_LIGHT
        self._theme_light_btn.setChecked(light_active)
        self._theme_dark_btn.setChecked(not light_active)
        self._theme_light_action.blockSignals(True)
        self._theme_dark_action.blockSignals(True)
        self._theme_light_action.setChecked(light_active)
        self._theme_dark_action.setChecked(not light_active)
        self._theme_light_action.blockSignals(False)
        self._theme_dark_action.blockSignals(False)
        self._theme_light_btn.setObjectName(
            "themeToggleActive" if light_active else "themeToggle"
        )
        self._theme_dark_btn.setObjectName(
            "themeToggleActive" if not light_active else "themeToggle"
        )
        self._theme_light_btn.style().unpolish(self._theme_light_btn)
        self._theme_light_btn.style().polish(self._theme_light_btn)
        self._theme_dark_btn.style().unpolish(self._theme_dark_btn)
        self._theme_dark_btn.style().polish(self._theme_dark_btn)

    def _on_theme_light_clicked(self) -> None:
        """Passa al tema chiaro (A)."""
        if self._theme_service is not None:
            self._theme_service.set_theme(config.UI_THEME_LIGHT)  # type: ignore[arg-type]

    def _on_theme_dark_clicked(self) -> None:
        """Passa al tema scuro (B)."""
        if self._theme_service is not None:
            self._theme_service.set_theme(config.UI_THEME_DARK)  # type: ignore[arg-type]

    def _on_play_pause(self) -> None:
        """Delega play/pausa al flow karaoke."""
        if self._karaoke_flow is not None:
            self._karaoke_flow.play_pause()

    def _on_stop(self) -> None:
        """Delega stop al flow karaoke."""
        if self._karaoke_flow is not None:
            self._karaoke_flow.stop()

    def _on_skip(self) -> None:
        """Delega skip al flow karaoke."""
        if self._karaoke_flow is not None:
            self._karaoke_flow.skip()

    def _on_seek(self, seconds: float) -> None:
        """Seek nel brano corrente."""
        if self._player is not None:
            self._player.seek(seconds)

    def _on_volume(self, value: int) -> None:
        """Aggiorna il volume di riproduzione."""
        if self._player is not None:
            self._player.set_volume(value)

    def _on_pitch_delta(self, delta: int) -> None:
        """Alza o abbassa il tono di un semitono, applicando il valore dopo una pausa breve."""
        if self._player is None:
            return
        current = (
            self._pitch_pending
            if self._pitch_pending is not None
            else self._player.semitones()
        )
        self._pitch_pending = max(-5, min(5, current + delta))
        self._player_widget.set_pitch_label(self._pitch_pending)
        self._pitch_timer.start()

    def _on_pitch_reset(self) -> None:
        """Riporta il tono all'originale."""
        if self._player is None:
            return
        self._pitch_pending = 0
        self._player_widget.set_pitch_label(0)
        self._pitch_timer.start()

    def _apply_pending_pitch(self) -> None:
        """Applica il tono in sospeso e aggiorna l'etichetta solo se mpv conferma."""
        if self._player is None or self._pitch_pending is None:
            return
        target = self._pitch_pending
        self._pitch_pending = None
        self._player.set_semitones(target)
        self._player_widget.set_pitch_label(self._player.semitones())
        self._persist_playlist_playback()

    def _on_speed_delta(self, delta: int) -> None:
        """Alza o abbassa la velocità di un passo."""
        if self._player is None:
            return
        target = self._player.speed() + (delta * config.TEMPO_STEP)
        self._player.set_speed(target)
        self._player_widget.set_speed_label(self._player.speed())
        self._persist_playlist_playback()

    def _on_speed_reset(self) -> None:
        """Riporta la velocità all'originale."""
        if self._player is None:
            return
        self._player.set_speed(config.TEMPO_DEFAULT_RATIO)
        self._player_widget.set_speed_label(self._player.speed())
        self._persist_playlist_playback()

    def _sync_playback_controls(self, *_args) -> None:
        """Allinea le etichette di tono e velocità al brano appena partito."""
        if self._player is None:
            return
        self._player_widget.set_pitch_label(self._player.semitones())
        self._player_widget.set_speed_label(self._player.speed())

    def _persist_playlist_playback(self) -> None:
        """Salva tono e velocità solo se il brano è partito da una playlist."""
        if self._player is None:
            return
        track = self._player.get_state().get("current_track") or {}
        playlist_id = track.get("playlist_id")
        track_id = track.get("id")
        if playlist_id is None or track_id is None:
            return
        pitch = self._player.semitones()
        tempo = self._player.speed()
        if self._playlist is not None:
            self._playlist.save_playback(int(playlist_id), int(track_id), pitch, tempo)
        queue_id = track.get("queue_id")
        if self._queue is not None and queue_id is not None:
            self._queue.update_playback(int(queue_id), pitch, tempo)
        if self._playlist_widget.current_playlist_id() == int(playlist_id):
            self._on_playlist_load_tracks(int(playlist_id))

    def set_external_available(self, available: bool) -> None:
        """Abilita il pulsante solo se è presente un secondo schermo."""
        self._external_available = available
        self._external_btn.setEnabled(available)
        self._external_action.setEnabled(available)
        self._external_btn.setToolTip(
            "" if available else "Nessun secondo schermo rilevato"
        )
        if not available and self._external_btn.isChecked():
            self._external_btn.setChecked(False)

    def set_external_checked(self, checked: bool) -> None:
        """Allinea lo stato del pulsante senza riemettere richieste ridondanti."""
        if self._external_btn.isChecked() != checked:
            self._external_btn.blockSignals(True)
            self._external_btn.setChecked(checked)
            self._external_btn.blockSignals(False)
            self._external_btn.setText(f"Monitor esterno: {'ON' if checked else 'OFF'}")
        if self._external_action.isChecked() != checked:
            self._external_action.blockSignals(True)
            self._external_action.setChecked(checked)
            self._external_action.blockSignals(False)

    def _on_external_toggled(self, checked: bool) -> None:
        """Accende/spegne il monitor esterno e aggiorna l'etichetta del pulsante."""
        if checked and not self._external_available:
            self.set_external_checked(False)
            return
        self._external_btn.setText(f"Monitor esterno: {'ON' if checked else 'OFF'}")
        if self._external_btn.isChecked() != checked:
            self._external_btn.blockSignals(True)
            self._external_btn.setChecked(checked)
            self._external_btn.blockSignals(False)
        if self._external_action.isChecked() != checked:
            self._external_action.blockSignals(True)
            self._external_action.setChecked(checked)
            self._external_action.blockSignals(False)
        self.external_toggle_requested.emit(checked)

    def _on_filler_choose(self) -> None:
        """Apre il picker appropriato in base alla modalità sorgente selezionata."""
        mode = self._filler_source.current_source_mode()
        if mode == "file":
            path, _ = QFileDialog.getOpenFileName(
                self,
                "Scegli il brano di sottofondo",
                "",
                "Audio/Video (*.mp3 *.m4a *.wav *.flac *.ogg *.aac *.mp4 *.mkv *.webm *.avi)",
            )
            if path:
                self._apply_filler_file_source(path, Path(path).name)
        elif mode == "dj_track":
            self._pick_dj_filler_track()

    def _pick_dj_filler_track(self) -> None:
        """Dialog per scegliere un brano DJ come sottofondo."""
        if self._library is None:
            return
        tracks = self._library.list_tracks(track_type="dj")
        if not tracks:
            QMessageBox.information(self, "Sottofondo", "Nessun brano DJ in libreria.")
            return
        labels: list[str] = []
        for track in tracks:
            labels.append(
                format_track_display(track.get("title", ""), track.get("artist"))
            )
        chosen, ok = QInputDialog.getItem(
            self,
            "Brano DJ sottofondo",
            "Seleziona un brano:",
            labels,
            0,
            False,
        )
        if ok and chosen in labels:
            self.apply_dj_filler_track(tracks[labels.index(chosen)])

    def _apply_filler_file_source(self, path: str, label: str) -> None:
        """Imposta un file singolo come sottofondo karaoke."""
        self._filler_source.set_source_mode("file")
        self._filler_source.set_source_label(label)
        if self._filler is None:
            return
        self._filler.set_file_source(path)
        self._activate_filler_if_needed()

    def _on_filler_dj_playlist_selected(self, playlist_id: int, shuffle: bool) -> None:
        """Carica una playlist DJ come sottofondo continuo."""
        if self._filler is None or self._playlist is None:
            return
        tracks = self._playlist.get_tracks(playlist_id)
        playlist_name = next(
            (
                playlist["name"]
                for playlist in self._playlist.list_playlists(mode="dj")
                if playlist["id"] == playlist_id
            ),
            "Playlist DJ",
        )
        self._filler.set_dj_playlist(
            tracks,
            shuffle=shuffle,
            label=playlist_name,
            playlist_id=playlist_id,
        )
        self._filler_source.set_source_mode("dj_playlist")
        self._sync_filler_widget_from_service()
        self._activate_filler_if_needed()

    def _on_filler_shuffle_toggled(self, checked: bool) -> None:
        """Aggiorna lo shuffle filler indipendente dal runtime DJ."""
        if self._filler is None:
            return
        if self._filler.get_source_mode() != "dj_playlist":
            return
        self._filler.set_playlist_shuffle(checked)
        self._sync_filler_widget_from_service()

    def _sync_filler_widget_from_service(self) -> None:
        """Allinea il widget sottofondo allo stato del FillerService."""
        if self._filler is None:
            return
        self._filler_source.set_source_mode(self._filler.get_source_mode())
        self._filler_source.set_source_label(self._filler.get_source_label())
        self._filler_source.set_shuffle_checked(self._filler.is_playlist_shuffle())

    def _activate_filler_if_needed(self) -> None:
        """Abilita il sottofondo e lo avvia se non c'è un brano in riproduzione."""
        if self._filler is None:
            return
        if not self._filler_source.is_enabled_checked():
            self._filler_source.set_enabled_checked(True)
            self._filler.set_enabled(True)
        if not self._is_track_playing():
            self._filler.start()

    def _on_set_as_filler(self, track: dict) -> None:
        """Imposta come sottofondo un brano da ricerca/libreria (scaricandolo se serve)."""
        if self._filler is None:
            QMessageBox.information(
                self,
                "Sottofondo",
                "Il sottofondo non è disponibile in questa modalità.",
            )
            return
        local_path = track.get("local_path") or ""
        if local_path and Path(local_path).exists():
            self._apply_filler_file_source(
                local_path, clean_title(track.get("title", ""))
            )
            return
        youtube_id = track.get("youtube_id")
        if youtube_id and self._download is not None:
            self._pending_filler_youtube_id = youtube_id
            self._filler_source.set_source_label(
                f"⏳ {clean_title(track.get('title', ''))}"
            )
            self._download.enqueue(youtube_id, track.get("title", ""), trigger="filler")
            QMessageBox.information(
                self,
                "Sottofondo",
                "Scaricamento del brano di sottofondo avviato: sarà impostato al termine.",
            )
        else:
            QMessageBox.warning(
                self, "Sottofondo", "Brano non disponibile come sottofondo."
            )

    def _on_filler_enabled(self, checked: bool) -> None:
        """Abilita/disabilita il sottofondo nelle pause."""
        if self._filler is None:
            return
        self._filler.set_enabled(checked)
        if checked and not self._is_track_playing():
            self._filler.start()

    def _on_filler_volume(self, value: int) -> None:
        """Aggiorna il volume del sottofondo."""
        if self._filler is not None:
            self._filler.set_volume(value)

    def _is_track_playing(self) -> bool:
        """True se è in corso la riproduzione di un brano."""
        if self._karaoke_flow is None:
            return False
        return self._karaoke_flow.is_track_playing()

    def closeEvent(self, event) -> None:
        """Chiudere la finestra principale termina l'intera applicazione."""
        if self._skin_service is not None:
            self._skin_service.persist()
        super().closeEvent(event)
        app = QApplication.instance()
        if app is not None:
            # quit() sincrono da closeEvent, su macOS, chiude il processo
            # senza aboutToQuit e lascia mpv acceso.
            QTimer.singleShot(0, app.quit)

    def _toggle_preview_shortcut(self) -> None:
        """Scorciatoia anteprima a schermo intero (configurabile, default Alt+X)."""
        self._toggle_preview()

    def _handle_playback_shortcut(self, action: str) -> None:
        """Esegue un'azione playback in base al binding configurato."""
        if action == ACTION_PLAY_PAUSE:
            self._on_play_pause()
        elif action == ACTION_SEEK_FORWARD:
            self._seek_relative(5)
        elif action == ACTION_SEEK_BACK:
            self._seek_relative(-5)
        elif action == ACTION_VOLUME_UP:
            self._nudge_volume(5)
        elif action == ACTION_VOLUME_DOWN:
            self._nudge_volume(-5)

    def eventFilter(self, obj, event) -> bool:
        """Scorciatoie globali (anche in campi testo) e playback (solo fuori dai campi)."""
        if (
            event.type() == QEvent.Type.MouseButtonPress
            and event.button() == Qt.MouseButton.LeftButton
            and self._video_output.isVisible()
        ):
            local = self._video_output.mapFromGlobal(event.globalPosition().toPoint())
            if self._video_output.rect().contains(local):
                self._toggle_preview()
                return True
        if event.type() != QEvent.Type.KeyPress:
            return super().eventFilter(obj, event)
        if QApplication.activeModalWidget() is not None:
            return super().eventFilter(obj, event)

        combination = event.keyCombination()
        global_action = self._shortcuts.match_global(
            combination,
            preview_maximized=self._preview_maximized,
        )
        if global_action == ACTION_PREVIEW_TOGGLE:
            self._toggle_preview_shortcut()
            return True
        if global_action == ACTION_PREVIEW_EXIT:
            self._toggle_preview_shortcut()
            return True

        playback_action = self._shortcuts.match_playback(combination)
        pending = (
            self._karaoke_flow is not None
            and self._karaoke_flow.pending_track() is not None
        )
        focus = QApplication.focusWidget()
        if isinstance(focus, QLineEdit) and not (
            pending and playback_action == ACTION_PLAY_PAUSE
        ):
            return super().eventFilter(obj, event)

        if playback_action is not None:
            self._handle_playback_shortcut(playback_action)
            return True

        return super().eventFilter(obj, event)

    def _seek_relative(self, delta_sec: float) -> None:
        """Sposta la posizione di riproduzione di delta_sec secondi."""
        if self._player is None:
            return
        state = self._player.get_state()
        duration = state.get("duration", 0.0)
        position = state.get("position", 0.0)
        target = position + delta_sec
        if duration > 0:
            target = max(0.0, min(target, duration - 1))
        else:
            target = max(0.0, target)
        self._player.seek(target)

    def _nudge_volume(self, delta: int) -> None:
        """Aumenta o diminuisce il volume agendo sullo slider del player."""
        new_value = max(0, min(100, self._player_widget.volume() + delta))
        self._player_widget.set_volume_value(new_value)

    def _toggle_preview(self) -> None:
        """Alterna tra anteprima massimizzata e layout operativo."""
        if not self._preview_maximized:
            self._saved_main_sizes = self._main_splitter.sizes()
            main_total = sum(self._saved_main_sizes)
            self._main_splitter.setSizes([main_total, 0, 0])
            self._player_widget.setVisible(False)
            plancia_active = (
                self._skin_service is not None
                and self._skin_service.current_skin() == "plancia"
            )
            if plancia_active:
                self._filler_source.setVisible(False)
            self._preview_maximized = True
            logger.debug("Anteprima ingrandita")
        else:
            if self._saved_main_sizes is not None:
                self._main_splitter.setSizes(self._saved_main_sizes)
            else:
                self._apply_tab_layout()
            self._player_widget.setVisible(True)
            self._filler_source.setVisible(True)
            self._preview_maximized = False
            logger.debug("Anteprima ripristinata")

    def _on_queue_play(self, queue_id: int) -> None:
        """Riproduce un brano arbitrario richiamato dalla coda."""
        if self._karaoke_flow is not None:
            self._karaoke_flow.queue_play(queue_id)

    def _on_next_singer(self) -> None:
        """Annuncia il prossimo cantante senza avviare il brano."""
        if self._karaoke_flow is not None:
            self._karaoke_flow.advance_next()

    def _on_reorder(self, queue_id: int, new_position: int) -> None:
        """Riordina elementi coda."""
        if self._queue is not None:
            self._queue.reorder(queue_id, new_position)

    def _on_remove(self, queue_id: int) -> None:
        """Rimuove un elemento dalla coda."""
        if self._queue is not None:
            self._queue.remove(queue_id)

    def _on_requeue(self, queue_id: int) -> None:
        """Rimette in coda un brano già eseguito (torna 'waiting', va in fondo)."""
        if self._queue is not None:
            self._queue.requeue(queue_id)

    def _on_set_start_here(self) -> None:
        """Salva la posizione corrente come punto di inizio del brano locale."""
        if self._karaoke_flow is None:
            return
        position = self._karaoke_flow.save_start_offset_here()
        if position is None:
            return
        track = self._karaoke_flow.current_playing_track()
        if track is None:
            return
        minutes, seconds = divmod(int(position), 60)
        QMessageBox.information(
            self,
            "Punto di inizio salvato",
            f"«{clean_title(track.get('title', ''))}» partirà da {minutes}:{seconds:02d}.",
        )

    def _on_flow_track_failed(self, track: dict, reason: str) -> None:
        """Mostra un avviso quando un brano non è riproducibile."""
        title = clean_title(track.get("title", "")) or track.get("title", "brano")
        QMessageBox.warning(
            self,
            "Riproduzione non riuscita",
            f"Impossibile riprodurre «{title}».\n\n{reason}",
        )

    def refresh_queue_display(self, items: list | None = None) -> None:
        """Aggiorna la coda con percentuale e stato dei download in corso."""
        if items is None:
            if self._queue is None:
                return
            items = self._queue.get_queue()
        status_map: dict[str, dict] = {}
        if self._download is not None and hasattr(self._download, "get_queue_status"):
            status_map = {
                str(row.get("youtube_id") or ""): row
                for row in self._download.get_queue_status()
            }
        enriched: list[dict] = []
        active: dict | None = None
        failed: dict | None = None
        for item in items:
            row = dict(item)
            pending = status_map.get(str(row.get("youtube_id") or ""))
            if pending and not row.get("ready"):
                row["download_percent"] = int(pending.get("percent") or 0)
                row["download_state"] = str(pending.get("status") or "pending")
                if active is None and row["download_state"] in {
                    "pending",
                    "downloading",
                }:
                    active = row
                if failed is None and row["download_state"] == "error":
                    failed = row
            enriched.append(row)
        self._queue_widget.set_queue(enriched)
        if active is not None:
            self._download_banner_timer.stop()
            title = format_track_display(active.get("title", ""), active.get("artist"))
            percent = int(active.get("download_percent") or 0)
            self._queue_widget.set_download_banner(
                f"Download {percent}% — {title}",
                percent,
            )
        elif failed is not None and not self._download_banner_timer.isActive():
            self._queue_widget.set_download_banner(
                "Download non riuscito. I brani locali restano disponibili.",
                None,
            )

    def _hide_download_banner_if_idle(self) -> None:
        """Nasconde il banner se non c'è un download ancora in corso."""
        if self._download is None or not hasattr(self._download, "get_queue_status"):
            self._queue_widget.set_download_banner("", visible=False)
            return
        busy = any(
            row.get("status") in {"pending", "downloading"}
            for row in self._download.get_queue_status()
        )
        if not busy:
            self._queue_widget.set_download_banner("", visible=False)

    def _on_youtube_unavailable(self) -> None:
        """Avvisa in coda che YouTube non risponde, senza bloccare la libreria locale."""
        self._queue_widget.set_download_banner(
            "YouTube non raggiungibile. La libreria locale resta disponibile.",
            None,
        )
        self._download_banner_timer.start(config.DOWNLOAD_BANNER_HOLD_MS)

    def _on_download_progress(self, youtube_id: str, percent: int) -> None:
        """Aggiorna badge ricerca e avanzamento in coda."""
        self._search_widget.mark_downloading(youtube_id, percent)
        self.refresh_queue_display()

    def _on_download_complete(self, youtube_id: str, track_dict: dict) -> None:
        """Aggiorna coda e libreria quando un download termina."""
        if self._queue is not None:
            self.refresh_queue_display()
        title = format_track_display(
            track_dict.get("title", ""), track_dict.get("artist")
        )
        self._queue_widget.set_download_banner(f"Pronto — {title}", 100)
        self._download_banner_timer.start(config.DOWNLOAD_BANNER_HOLD_MS)
        self._on_library_refresh()
        self._library_widget.clear_filter()
        if youtube_id == self._pending_filler_youtube_id:
            self._pending_filler_youtube_id = None
            local_path = track_dict.get("local_path") or ""
            if local_path:
                self._apply_filler_file_source(
                    local_path,
                    clean_title(track_dict.get("title", "")),
                )

    def _on_download_error(
        self, youtube_id: str, message: str, trigger: str = "manual"
    ) -> None:
        """Avvisa l'operatore se un download YouTube chiesto a mano fallisce.

        I download automatici della coda restano nel log: in serata il dialogo
        di riproduzione basta, senza una seconda finestra sullo stesso video.
        """
        logger.warning("Download fallito per %s: %s", youtube_id, message)
        if self._queue is not None:
            self.refresh_queue_display()
        self._queue_widget.set_download_banner(
            "Download non riuscito. I brani locali restano disponibili.",
            None,
        )
        self._download_banner_timer.start(config.DOWNLOAD_BANNER_HOLD_MS)
        if trigger == "auto":
            return
        QMessageBox.warning(
            self,
            "Download non riuscito",
            f"Impossibile scaricare il video YouTube ({youtube_id}).\n\n{message}",
        )
