"""Tono e velocità: reset sul brano nuovo, memoria solo dalla playlist."""

import sqlite3
import sys
from pathlib import Path
from unittest.mock import MagicMock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from PyQt6.QtWidgets import QApplication

from services.player_service import PlayerService
from services.playlist_service import PlaylistService
from services.queue_service import QueueService

_app = QApplication.instance() or QApplication([])


def _conn() -> sqlite3.Connection:
    """DB in memoria con schema, sessione e un brano karaoke."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    schema = (Path(__file__).resolve().parents[2] / "db" / "schema.sql").read_text(
        encoding="utf-8"
    )
    conn.executescript(schema)
    conn.execute(
        "INSERT INTO tracks (title, artist, source, local_path, track_type) "
        "VALUES ('Albachiara', 'Vasco', 'local', '/tmp/x.mp4', 'karaoke')"
    )
    conn.execute("INSERT INTO sessions (name, mode) VALUES ('prova', 'karaoke')")
    conn.commit()
    return conn


def test_playlist_keeps_pitch_and_tempo() -> None:
    """La playlist ricorda tono e velocità del brano."""
    conn = _conn()
    playlists = PlaylistService(conn)
    track_id = conn.execute("SELECT id FROM tracks LIMIT 1").fetchone()["id"]
    playlist_id = playlists.create("Serata")
    assert playlists.add_track(playlist_id, track_id) is True
    playlists.save_playback(playlist_id, track_id, 2, 0.9)
    track = playlists.get_tracks(playlist_id)[0]
    assert track["playlist_id"] == playlist_id
    assert track["pitch_offset"] == 2
    assert abs(track["tempo_ratio"] - 0.9) < 1e-9


def test_queue_from_library_resets_pitch_and_tempo() -> None:
    """Un brano preso dalla libreria entra in coda a tono 0 e velocità originale."""
    conn = _conn()
    queue = QueueService(conn, 1)
    track_id = conn.execute("SELECT id FROM tracks LIMIT 1").fetchone()["id"]
    queue.add(
        {
            "id": track_id,
            "title": "Albachiara",
            "track_type": "karaoke",
            "pitch_offset": 3,
            "tempo_ratio": 1.2,
        },
        "Ospite",
    )
    item = queue.get_queue()[0]
    assert item["pitch_offset"] == 0
    assert abs(float(item["tempo_ratio"]) - 1.0) < 1e-9
    assert item["playlist_id"] is None


def test_queue_from_playlist_keeps_saved_settings() -> None:
    """Un brano richiamato dalla playlist porta in coda tono e velocità salvati."""
    conn = _conn()
    playlists = PlaylistService(conn)
    queue = QueueService(conn, 1)
    track_id = conn.execute("SELECT id FROM tracks LIMIT 1").fetchone()["id"]
    playlist_id = playlists.create("Serata")
    playlists.add_track(playlist_id, track_id)
    playlists.save_playback(playlist_id, track_id, -1, 1.1)
    queue.add(playlists.get_tracks(playlist_id)[0], "Ospite")
    item = queue.get_queue()[0]
    assert item["playlist_id"] == playlist_id
    assert item["pitch_offset"] == -1
    assert abs(float(item["tempo_ratio"]) - 1.1) < 1e-9


def test_new_track_resets_player_when_settings_are_missing() -> None:
    """Caricare un brano senza tono salvato riporta il lettore all'originale."""
    primary = MagicMock()
    primary.semitones.return_value = 0
    primary.speed.return_value = 1.0
    service = PlayerService(primary)
    service.set_semitones(3)
    service.set_speed(1.2)
    service.play_track(
        {
            "id": 1,
            "title": "Albachiara",
            "local_path": __file__,
            "source": "local",
        }
    )
    primary.set_semitones.assert_called_with(0)
    primary.set_speed.assert_called_with(1.0)


def test_playlist_track_applies_saved_player_settings() -> None:
    """Il brano della playlist applica tono e velocità salvati."""
    primary = MagicMock()
    primary.semitones.return_value = -2
    primary.speed.return_value = 0.95
    service = PlayerService(primary)
    service.play_track(
        {
            "id": 1,
            "title": "Albachiara",
            "local_path": __file__,
            "source": "local",
            "playlist_id": 4,
            "pitch_offset": -2,
            "tempo_ratio": 0.95,
        }
    )
    primary.set_semitones.assert_called_with(-2)
    primary.set_speed.assert_called_with(0.95)
