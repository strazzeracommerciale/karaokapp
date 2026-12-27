"""Smoke test skin UI: registro, menu File e layout Plancia."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from PyQt6.QtWidgets import QApplication

import config
from db import db_core
from services.app_mode_service import AppModeService
from services.library_service import LibraryService
from services.queue_service import QueueService
from ui.main_window import MainWindow
from ui.skin_service import SkinService
from ui.theme_service import ThemeService, load_stylesheet

_app = QApplication.instance() or QApplication([])


def _restore_classic(skin_service: SkinService, theme_service: ThemeService) -> None:
    """Riporta skin e foglio di stile alla Classica, così i test successivi restano stabili."""
    skin_service.set_skin(config.UI_SKIN_CLASSIC)
    theme_service.set_skin(config.UI_SKIN_CLASSIC)
    theme_service.set_theme("dark")


def _make_window(skin_service: SkinService, theme_service: ThemeService) -> MainWindow:
    """Costruisce MainWindow dry-run con skin e tema iniettati."""
    db_core.migrate()
    conn = db_core.get_conn()
    window = MainWindow(
        AppModeService(),
        None,
        None,
        QueueService(conn, 1),
        None,
        library_service=LibraryService(conn),
        theme_service=theme_service,
        skin_service=skin_service,
        dry_run=True,
    )
    window.resize(1366, 768)
    window.show()
    _app.processEvents()
    return window


def test_skin_registry_and_persistence() -> None:
    """Il registro elenca Classica e Plancia, e la scelta resta salvata."""
    skin_service = SkinService()
    theme_service = ThemeService()
    try:
        labels = dict(skin_service.available_skins())
        assert labels["classic"] == "Classica"
        assert labels["plancia"] == "Plancia serata"
        skin_service.set_skin("classic")
        assert skin_service.current_skin() == "classic"
        skin_service.set_skin("plancia")
        assert SkinService().current_skin() == "plancia"
        qss = load_stylesheet("dark", "plancia")
        assert "stageSinger" in qss
        assert "#2b4a6e" in qss.lower()
        light = load_stylesheet("light", "plancia")
        assert "#e8f1fa" in light.lower()
    finally:
        _restore_classic(skin_service, theme_service)


def test_startup_restores_last_skin() -> None:
    """Un nuovo avvio ripresenta la skin salvata alla chiusura precedente."""
    skin_service = SkinService()
    theme_service = ThemeService()
    skin_service.set_skin("plancia")
    skin_service.persist()
    restarted = SkinService()
    theme_restarted = ThemeService()
    theme_restarted.set_skin(restarted.current_skin())
    window = _make_window(restarted, theme_restarted)
    try:
        assert restarted.current_skin() == "plancia"
        assert window._main_splitter.widget(0) is window._stage_panel
        assert window._stage_panel.isVisible()
        assert window._skin_actions["plancia"].isChecked()
    finally:
        window.close()
        _restore_classic(skin_service, theme_service)


def test_file_menu_switches_classic_and_plancia() -> None:
    """File → Skin passa dalla Classica alla Plancia e torna indietro."""
    skin_service = SkinService()
    theme_service = ThemeService()
    skin_service.set_skin("classic")
    theme_service.set_skin("classic")
    theme_service.apply_globally()
    window = _make_window(skin_service, theme_service)
    try:
        assert window._main_splitter.widget(0) is window._video_output
        assert window._video_output.isVisible()
        assert window._video_output.width() >= 200
        assert window._filler_source.parent() is window._top_bar
        window._on_skin_chosen("plancia")
        _app.processEvents()
        window._apply_initial_splitter_sizes()
        _app.processEvents()
        assert skin_service.current_skin() == "plancia"
        assert window._main_splitter.widget(0) is window._stage_panel
        assert window._video_output.parent() is window._stage_panel
        assert window._stage_panel.isVisible()
        assert window._video_output.isVisible()
        assert window._video_output.height() >= 160
        assert window._filler_source.parent() is window.centralWidget()
        assert window._player_widget._time_label.isVisible()
        assert "stageSinger" in _app.styleSheet()
        sizes = window._main_splitter.sizes()
        assert sizes[1] > sizes[0], f"in Plancia il catalogo resta il pannello largo: {sizes}"
        window._on_skin_chosen("classic")
        _app.processEvents()
        assert skin_service.current_skin() == "classic"
        assert window._main_splitter.widget(0) is window._video_output
        assert window._video_output.isVisible()
        assert window._video_output.width() >= 200
        assert window._filler_source.parent() is window._top_bar
        assert not window._player_widget._time_label.isVisible()
        assert "#2b4a6e" in _app.styleSheet().lower()
    finally:
        window.close()
        _restore_classic(skin_service, theme_service)


def test_plancia_fonts_cover_macos_and_windows() -> None:
    """La Plancia usa i font di sistema Apple e tiene Segoe UI come riserva Windows."""
    root = Path(__file__).resolve().parents[2] / "assets"
    for name in ("style_plancia_a.qss", "style_plancia_b.qss"):
        text = (root / name).read_text(encoding="utf-8")
        assert ".AppleSystemUIFont" in text, name
        assert "Helvetica Neue" in text, name
        assert "Segoe UI" in text, name
        assert "sans-serif" not in text, name
    loaded = load_stylesheet("dark", "plancia")
    if sys.platform == "darwin":
        assert ".AppleSystemUIFont" in loaded
        assert "Segoe UI" not in loaded
    elif sys.platform == "win32":
        assert "Segoe UI" in loaded
        assert ".AppleSystemUIFont" not in loaded


def _run_all() -> None:
    """Esegue tutti i test e segnala errori."""
    tests = [
        test_skin_registry_and_persistence,
        test_startup_restores_last_skin,
        test_file_menu_switches_classic_and_plancia,
        test_plancia_fonts_cover_macos_and_windows,
    ]
    failed = 0
    for test in tests:
        name = test.__name__
        try:
            test()
            print(f"OK  {name}")
        except Exception as exc:
            failed += 1
            print(f"FAIL {name}: {exc}")
    if failed:
        raise SystemExit(f"{failed} test falliti")
    print(f"Tutti i {len(tests)} test superati")


if __name__ == "__main__":
    _run_all()
