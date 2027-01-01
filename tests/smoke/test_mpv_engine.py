"""Smoke test del motore mpv: rapporto dei semitoni e interfaccia pubblica."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from PyQt6.QtWidgets import QApplication

from engines.mpv_engine import (
    MpvEngine,
    analog_jack_device,
    estimated_time,
    loadfile_command,
    macos_analog_output_ids,
    macos_device_is_analog,
    macos_ax_hide_window,
    macos_ax_place_window,
    macos_ax_window_origin,
    macos_cg_window_bounds,
    macos_default_output_id,
    macos_mpv_geometry,
    macos_process_output_ids,
    parse_mpv_audio_device_help,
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
        "set_speed",
        "speed",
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


def test_analog_jack_device_never_picks_tv_or_auto() -> None:
    """Il jack vince su altoparlanti; Apple TV, HDMI e auto restano fuori."""
    mac = [
        ("auto", "Autoselect device"),
        ("coreaudio/tv-screen", "Apple TV"),
        ("coreaudio/BuiltInSpeakerDevice", "Altoparlanti MacBook Air"),
        ("avfoundation/BuiltInSpeakerDevice", "Altoparlanti MacBook Air"),
    ]
    assert analog_jack_device(mac) == "coreaudio/BuiltInSpeakerDevice"
    with_jack = mac + [("coreaudio/BuiltInHeadphoneDevice", "Cuffie")]
    assert analog_jack_device(with_jack) == "coreaudio/BuiltInHeadphoneDevice"
    windows = [
        ("auto", "Autoselect device"),
        ("wasapi/{hdmi}", "LG TV HDMI"),
        ("wasapi/{jack}", "Speakers (Realtek(R) Audio)"),
    ]
    assert analog_jack_device(windows) == "wasapi/{jack}"
    assert analog_jack_device([("auto", "Autoselect device"), ("coreaudio/tv", "Apple TV")]) is None


def test_macos_default_output_id_is_mac_only() -> None:
    """Su Windows non si interroga CoreAudio."""
    if sys.platform != "darwin":
        assert macos_default_output_id() is None
        assert macos_analog_output_ids() == set()
        assert macos_process_output_ids(1) == []


def test_macos_headphone_output_is_analog() -> None:
    """Le cuffie del Mac restano un'uscita analogica, anche con UID OutputDevice."""
    assert macos_device_is_analog("BuiltInHeadphoneOutputDevice", "Cuffie")
    assert macos_device_is_analog("BuiltInSpeakerDevice", "Altoparlanti MacBook Air")
    assert not macos_device_is_analog("HDMI", "SONY TV")


def test_macos_analog_and_process_output_are_mac_only() -> None:
    """Fuori dal Mac il controllo del jack reale non inventa dispositivi."""
    if sys.platform != "darwin":
        assert macos_analog_output_ids() == set()
        assert macos_process_output_ids(0) == []
        assert macos_ax_place_window(1, 10, 10) is False
        assert macos_ax_hide_window(1, 320) is False
        assert macos_ax_window_origin(1) is None
        assert macos_cg_window_bounds(1) is None


def test_macos_mpv_geometry_uses_retina_pixels() -> None:
    """Sul Retina la geometria mpv raddoppia punti Qt, altrimenti la finestra nasce a metà."""
    assert macos_mpv_geometry(492, 280, 320, 519, 1.0) == "320x519+492+280"
    assert macos_mpv_geometry(492, 280, 320, 519, 2.0) == "640x1038+984+560"


def test_macos_preview_uses_libmpv() -> None:
    """Il client libmpv espone call/take_events come il canale IPC."""
    from engines.mpv_lib import LibMpvClient, mpv_bundle_paths, reexec_with_mpv_libs

    assert hasattr(LibMpvClient, "call")
    assert hasattr(LibMpvClient, "take_events")
    assert callable(mpv_bundle_paths)
    assert callable(reexec_with_mpv_libs)


def test_macos_engine_pins_preview_and_fullscreens_tv() -> None:
    """Su macOS l'anteprima è libmpv nel widget Qt; il televisore copre lo schermo esterno."""
    text = (
        Path(__file__)
        .resolve()
        .parents[2]
        .joinpath("engines", "mpv_engine.py")
        .read_text(encoding="utf-8")
    )
    lib_text = (
        Path(__file__)
        .resolve()
        .parents[2]
        .joinpath("engines", "mpv_lib.py")
        .read_text(encoding="utf-8")
    )
    assert "_ensure_libmpv" in text
    assert "LibMpvClient" in text
    assert "wid" in lib_text
    assert "vo\": \"libmpv\"" in text or '"vo": "libmpv"' in text
    assert "user-agent" in text
    assert "create_renderer" in lib_text
    assert "mpv_set_property" in lib_text
    assert "_set_property_list" in lib_text
    assert "--fs=no" in text
    assert "--fs-screen=" in text
    assert 'set_property", "fullscreen", False' in text
    assert 'set_property", "fullscreen", True' not in text


def test_parse_mpv_audio_device_help_reads_names() -> None:
    """L'elenco help di mpv diventa coppie nome/descrizione."""
    text = (
        "List of detected audio devices:\n"
        "  'auto' (Autoselect device)\n"
        "  'coreaudio/BuiltInSpeakerDevice' (Altoparlanti MacBook Air)\n"
    )
    assert parse_mpv_audio_device_help(text) == [
        ("auto", "Autoselect device"),
        ("coreaudio/BuiltInSpeakerDevice", "Altoparlanti MacBook Air"),
    ]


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
    test_analog_jack_device_never_picks_tv_or_auto()
    test_macos_default_output_id_is_mac_only()
    test_macos_headphone_output_is_analog()
    test_macos_analog_and_process_output_are_mac_only()
    test_macos_mpv_geometry_uses_retina_pixels()
    test_macos_engine_pins_preview_and_fullscreens_tv()
    test_macos_preview_uses_libmpv()
    test_parse_mpv_audio_device_help_reads_names()
    test_estimated_time_advances_only_while_playing()
    print("ok")
