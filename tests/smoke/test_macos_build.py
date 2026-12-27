"""La build macOS include mpv e ffmpeg, non VLC."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_macos_build_script_bundles_mpv() -> None:
    """Lo script di build copia mpv.app e ffmpeg, senza richiedere VLC."""
    text = (ROOT / "build" / "build_macos.sh").read_text(encoding="utf-8")
    assert "mpv.app" in text
    assert "bin/ffmpeg" in text or "BIN/ffmpeg" in text
    assert "apply_update_mac.sh" in text
    assert "Copia librerie VLC" not in text
    assert "libvlc.dylib" not in text


def test_macos_docs_describe_mpv_bundle() -> None:
    """Le guide Mac descrivono mpv nel pacchetto."""
    for name in ("docs/BUILD_MACOS.md", "docs/INSTALL_MACOS.md"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "mpv" in text.lower(), name


if __name__ == "__main__":
    test_macos_build_script_bundles_mpv()
    test_macos_docs_describe_mpv_bundle()
    print("ok")
