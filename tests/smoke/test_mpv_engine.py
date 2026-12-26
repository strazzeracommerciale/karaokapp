"""Smoke test del motore mpv: rapporto dei semitoni e interfaccia pubblica."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from PyQt6.QtWidgets import QApplication

from engines.mpv_engine import (
    MpvEngine,
    estimated_time,
    loadfile_command,
    pitch_filter,
    semitone_ratio,
)

_app = QApplication.instance() or QApplication([])


def test_semitone_ratio_matches_equal_temperament() -> None:
    """Un semitono è la dodicesima radice di 2, e zero lascia la frequenza invariata."""
    assert semitone_ratio(0) == 1.0
    assert abs(semitone_ratio(1) - 2 ** (1 / 12)) < 1e-12
    assert abs(semitone_ratio(-5) - 2 ** (-5 / 12)) < 1e-12
    assert abs(semitone_ratio(5) - 2 ** (5 / 12)) < 1e-12


def test_pitch_filter_is_off_at_original_key() -> None:
    """A zero semitoni l'audio non passa da Rubber Band."""
    assert pitch_filter(0) == ""
    shifted = pitch_filter(1)
    assert "rubberband" in shifted
    assert "pitch-scale=1.059463094359" in shifted


def test_start_offset_is_passed_as_mpv_option() -> None:
    """L'offset non deve finire nel campo indice, che mpv rifiuta."""
    assert loadfile_command(r"C:\brani\a.mp4", 0.0) == (
        "loadfile",
        r"C:\brani\a.mp4",
        "replace",
    )
    assert loadfile_command(r"C:\brani\a.mp4", 6.633) == (
        "loadfile",
        r"C:\brani\a.mp4",
        "replace",
        -1,
        "start=6.633",
    )


def test_engine_exposes_the_player_api() -> None:
    """Il motore mpv offre gli stessi metodi usati dal player karaoke."""
    engine = MpvEngine("--karokapp-pitch")
    for name in (
        "clone",
        "load",
        "play",
        "pause",
        "stop",
        "seek",
        "set_volume",
        "set_semitones",
        "semitones",
        "is_playing",
        "shutdown",
    ):
        assert callable(getattr(engine, name))
    engine.set_semitones(6)
    assert engine.semitones() == 5
    engine.set_semitones(-9)
    assert engine.semitones() == -5
    secondary = engine.clone()
    assert secondary.semitones() == 0
    MpvEngine.shutdown_all()


def test_cached_time_survives_a_missing_reply() -> None:
    """Senza risposta di mpv restano gli ultimi millisecondi validi, non zero."""
    engine = MpvEngine("--karokapp-pitch")
    engine._cached_time = 12.5
    engine._cached_duration = 100.0
    assert engine.get_time() == 12500
    assert engine.get_duration() == 100.0
    assert abs(engine.get_position() - 0.125) < 1e-9
    MpvEngine.shutdown_all()


def test_estimated_time_advances_only_while_playing() -> None:
    """In riproduzione la posizione avanza con l'orologio; in pausa resta ferma."""
    advanced = estimated_time(10.0, 100.0, 100.4, True)
    assert advanced is not None and abs(advanced - 10.4) < 1e-9
    assert estimated_time(10.0, 100.0, 100.4, False) == 10.0
    assert estimated_time(None, 100.0, 100.4, True) is None


if __name__ == "__main__":
    test_semitone_ratio_matches_equal_temperament()
    test_pitch_filter_is_off_at_original_key()
    test_start_offset_is_passed_as_mpv_option()
    test_engine_exposes_the_player_api()
    test_cached_time_survives_a_missing_reply()
    test_estimated_time_advances_only_while_playing()
    print("ok")
