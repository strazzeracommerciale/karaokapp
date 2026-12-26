"""Smoke live del motore mpv: cache, seek, tono e secondo schermo."""

from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from PyQt6.QtWidgets import QApplication, QWidget

from engines.mpv_engine import MpvEngine

_app = QApplication.instance() or QApplication([])
_MEDIA = Path(__file__).resolve().parents[2] / "media" / "downloads" / "883 - Come Mai [Wjw2Od8PIDI].mp4"


def _pump(seconds: float) -> None:
    deadline = time.perf_counter() + seconds
    while time.perf_counter() < deadline:
        _app.processEvents()
        time.sleep(0.02)


def test_live_playback_cache_pitch_and_secondary() -> None:
    """Riproduce un file locale e verifica cache, tono e salto del secondo schermo."""
    if not _MEDIA.is_file():
        raise AssertionError(f"File di prova mancante: {_MEDIA}")
    primary_widget = QWidget()
    primary_widget.resize(320, 180)
    primary_widget.show()
    secondary_widget = QWidget()
    secondary_widget.resize(320, 180)
    secondary_widget.show()
    _app.processEvents()

    engine = MpvEngine("--karokapp-pitch")
    secondary = engine.clone()
    engine.set_output_widget(primary_widget)
    secondary.set_output_widget(secondary_widget)
    engine.load(str(_MEDIA))
    engine.play()
    _pump(1.6)
    started = engine.get_time()
    assert started > 200, f"posizione iniziale ferma: {started}"
    duration = engine.get_duration()
    assert duration > 1.0, f"durata mpv non arrivata in cache: {duration}"

    samples = []
    t0 = time.perf_counter()
    for _ in range(40):
        samples.append(engine.get_time())
        _app.processEvents()
    elapsed_ms = (time.perf_counter() - t0) * 1000
    assert elapsed_ms < 80, f"lettura posizione troppo lenta: {elapsed_ms:.1f} ms"
    assert max(samples) >= started

    target = (engine.get_time() / 1000.0) + 5.0
    engine.seek(target)
    _pump(0.4)
    after_seek = engine.get_time() / 1000.0
    assert after_seek >= target - 1.0, f"seek +5 non raggiunto: {after_seek:.2f} vs {target:.2f}"

    assert engine.set_semitones(1) is True
    assert engine.semitones() == 1
    assert engine.set_semitones(2) is True
    assert engine.semitones() == 2
    assert engine.set_semitones(0) is True
    assert engine.semitones() == 0

    secondary.load(str(_MEDIA), start_time=after_seek)
    secondary.play()
    _pump(1.2)
    secondary_time = secondary.get_time() / 1000.0
    assert secondary_time > 1.0, f"secondo schermo partito da zero: {secondary_time:.2f}"
    assert abs(secondary_time - (engine.get_time() / 1000.0)) < 2.5

    engine.shutdown()
    secondary.shutdown()
    primary_widget.close()
    secondary_widget.close()


if __name__ == "__main__":
    test_live_playback_cache_pitch_and_secondary()
    print("ok")
