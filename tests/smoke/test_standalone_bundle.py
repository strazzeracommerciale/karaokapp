"""Il controllo del pacchetto frozen distingue Windows/VLC e macOS/mpv."""

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import config
import main


def test_dev_copy_skips_bundle_check() -> None:
    """In sviluppo non si controlla il pacchetto frozen."""
    assert main._verify_standalone_bundle() is None


def test_frozen_macos_requires_mpv_and_ffmpeg() -> None:
    """Su macOS frozen mancano mpv.app e ffmpeg, non le DLL VLC."""
    original_frozen = getattr(sys, "frozen", False)
    original_platform = sys.platform
    original_install = config.INSTALL_DIR
    original_bundle = config.BUNDLE_DIR
    try:
        sys.frozen = True  # type: ignore[attr-defined]
        sys.platform = "darwin"
        with tempfile.TemporaryDirectory() as raw:
            tmp_path = Path(raw)
            config.INSTALL_DIR = tmp_path
            config.BUNDLE_DIR = tmp_path
            message = main._verify_standalone_bundle()
            assert message is not None
            assert "mpv.app" in message
            assert "bin/ffmpeg" in message
            assert "apply_update_mac.sh" in message
            assert "libvlc.dll" not in message
            assert "KaraokeManager.app" in message

            mpv = tmp_path / "mpv.app" / "Contents" / "MacOS" / "mpv"
            mpv.parent.mkdir(parents=True)
            mpv.write_bytes(b"mpv")
            ffmpeg = tmp_path / "bin" / "ffmpeg"
            ffmpeg.parent.mkdir()
            ffmpeg.write_bytes(b"ffmpeg")
            (tmp_path / "apply_update_mac.sh").write_text("#!/bin/bash\n", encoding="utf-8")
            plugin = tmp_path / "PyQt6" / "Qt6" / "plugins" / "platforms" / "libqcocoa.dylib"
            plugin.parent.mkdir(parents=True)
            plugin.write_bytes(b"qt")
            assert main._verify_standalone_bundle() is None
    finally:
        if original_frozen:
            sys.frozen = True  # type: ignore[attr-defined]
        elif hasattr(sys, "frozen"):
            delattr(sys, "frozen")
        sys.platform = original_platform
        config.INSTALL_DIR = original_install
        config.BUNDLE_DIR = original_bundle


def test_frozen_windows_still_requires_vlc() -> None:
    """Su Windows frozen restano richiesti VLC, ffmpeg.exe e il plugin Qt."""
    original_frozen = getattr(sys, "frozen", False)
    original_platform = sys.platform
    original_install = config.INSTALL_DIR
    original_bundle = config.BUNDLE_DIR
    try:
        sys.frozen = True  # type: ignore[attr-defined]
        sys.platform = "win32"
        with tempfile.TemporaryDirectory() as raw:
            tmp_path = Path(raw)
            config.INSTALL_DIR = tmp_path
            config.BUNDLE_DIR = tmp_path
            message = main._verify_standalone_bundle()
            assert message is not None
            assert "libvlc.dll" in message
            assert "ffmpeg.exe" in message
            assert "KaraokeManager-Setup.exe" in message
    finally:
        if original_frozen:
            sys.frozen = True  # type: ignore[attr-defined]
        elif hasattr(sys, "frozen"):
            delattr(sys, "frozen")
        sys.platform = original_platform
        config.INSTALL_DIR = original_install
        config.BUNDLE_DIR = original_bundle


if __name__ == "__main__":
    test_dev_copy_skips_bundle_check()
    test_frozen_macos_requires_mpv_and_ffmpeg()
    test_frozen_windows_still_requires_vlc()
    print("ok")
