"""La documentazione descrive mpv su Windows e il tono dal vivo."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

_DOCS = (
    ROOT / "README.md",
    ROOT / "docs" / "ARCHITECTURE.md",
    ROOT / "docs" / "PITCH_SHIFT_ROADMAP.md",
    ROOT / "docs" / "BUILD_MACOS.md",
)


def test_docs_describe_windows_mpv_and_live_pitch() -> None:
    """README, architettura e nota sul tono citano mpv e il pitch dal vivo."""
    for path in _DOCS:
        text = path.read_text(encoding="utf-8")
        assert "mpv" in text.lower(), f"{path.name} non cita mpv"
        assert (
            "tono" in text.lower() or "pitch" in text.lower()
        ), f"{path.name} non cita il tono"


def test_pitch_doc_is_live_not_offline_preprocess() -> None:
    """La nota sul tono descrive Rubber Band a brano partito."""
    text = (ROOT / "docs" / "PITCH_SHIFT_ROADMAP.md").read_text(encoding="utf-8")
    assert "Rubber Band" in text
    assert "durante la riproduzione" in text
    assert "km_proc_" in text
    assert "non vale più" in text


def test_architecture_names_windows_and_macos_engines() -> None:
    """L'architettura indica mpv su Windows e macOS."""
    text = (ROOT / "docs" / "ARCHITECTURE.md").read_text(encoding="utf-8")
    assert "mpv_engine.py" in text
    assert "vlc_engine.py" in text
    assert "Su Windows e macOS la riproduzione usa mpv" in text
    assert "--no-audio" in text


if __name__ == "__main__":
    test_docs_describe_windows_mpv_and_live_pitch()
    test_pitch_doc_is_live_not_offline_preprocess()
    test_architecture_names_windows_and_macos_engines()
    print("ok")
