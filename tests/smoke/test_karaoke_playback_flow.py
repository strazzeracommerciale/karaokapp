"""Smoke test KaraokePlaybackFlow."""

import sys
from pathlib import Path

from PyQt6.QtCore import QObject

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from services.karaoke_playback_flow import KaraokePlaybackFlow


class _MockMode:
    """Modalità karaoke fissa."""

    def get_mode(self) -> str:
        """Restituisce sempre karaoke."""
        return "karaoke"


class _MockPlayer(QObject):
    """Player fittizio con stato play/pausa."""

    def __init__(self) -> None:
        """Inizializza idle."""
        super().__init__()
        self.pause_resume_count = 0
        self._is_playing = False
        self._current_track: dict | None = None

    def pause_resume(self) -> None:
        """Alterna pausa e ripresa."""
        self.pause_resume_count += 1
        self._is_playing = not self._is_playing

    def get_state(self) -> dict:
        """Restituisce lo stato corrente."""
        return {"is_playing": self._is_playing, "current_track": self._current_track}


class _MockFiller(QObject):
    """Filler fittizio che conta start e interrupt."""

    def __init__(self) -> None:
        """Inizializza i contatori."""
        super().__init__()
        self.start_count = 0
        self.interrupt_count = 0

    def start(self) -> None:
        """Simula avvio sottofondo."""
        self.start_count += 1

    def interrupt(self) -> None:
        """Simula interruzione sottofondo."""
        self.interrupt_count += 1


class _MockQueue:
    """Coda vuota: il flow idle non la usa."""


def test_idle_play_pause_does_not_interrupt_filler() -> None:
    """Play/Pause a riposo non deve spegnere il sottofondo."""
    player = _MockPlayer()
    filler = _MockFiller()
    flow = KaraokePlaybackFlow(_MockQueue(), _MockMode(), player, filler_service=filler)

    flow.play_pause()

    assert player.pause_resume_count == 0
    assert filler.interrupt_count == 0
    assert filler.start_count == 0


def test_pause_during_playback_resumes_filler() -> None:
    """Pausa di un brano in corso riavvia il sottofondo."""
    player = _MockPlayer()
    player._is_playing = True
    player._current_track = {"id": 1, "title": "Brano"}
    filler = _MockFiller()
    flow = KaraokePlaybackFlow(_MockQueue(), _MockMode(), player, filler_service=filler)

    flow.play_pause()

    assert player.pause_resume_count == 1
    assert filler.start_count == 1
    assert filler.interrupt_count == 0


if __name__ == "__main__":
    test_idle_play_pause_does_not_interrupt_filler()
    test_pause_during_playback_resumes_filler()
    print("OK")
