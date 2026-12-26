"""Il download YouTube ricava i metadati dalla stessa richiesta del file."""

import sys
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from engines.ytdlp_engine import YtdlpEngine, metadata_from_info
from services.download_service import download_track_file, finalize_download_path
from utils.text import build_download_basename


def test_metadata_from_info_fills_missing_fields() -> None:
    """I campi assenti diventano stringhe vuote, senza perdere la durata."""
    metadata = metadata_from_info({"title": "Albachiara", "duration": 214})
    assert metadata["title"] == "Albachiara"
    assert metadata["artist"] == ""
    assert metadata["duration"] == 214
    assert metadata["thumbnail_url"] == ""


def test_download_uses_one_extract_info() -> None:
    """Il download chiama extract_info una sola volta, con download=True."""
    info = {
        "title": "Vasco Rossi - Albachiara",
        "artist": "Vasco Rossi",
        "track": "Albachiara",
        "duration": 214,
        "uploader": "Karaoke",
        "thumbnail": "https://example/thumb.jpg",
    }
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "abc12345678.mp4"

        class FakeYDL:
            def __init__(self, opts: dict) -> None:
                self.opts = opts

            def __enter__(self) -> "FakeYDL":
                return self

            def __exit__(self, *args: object) -> None:
                return None

            def extract_info(self, url: str, download: bool = False) -> dict:
                assert download is True
                assert "abc12345678" in url
                target.write_bytes(b"video")
                return info

            def download(self, urls: list[str]) -> None:
                raise AssertionError("download() rifarebbe extract_info")

        with patch("engines.ytdlp_engine.yt_dlp.YoutubeDL", FakeYDL):
            path, metadata = YtdlpEngine().download("abc12345678", tmp)

        assert Path(path) == target
        assert target.is_file()
        assert metadata["title"] == "Vasco Rossi - Albachiara"
        assert metadata["artist"] == "Vasco Rossi"
        assert metadata["track"] == "Albachiara"
        assert metadata["duration"] == 214


def test_download_track_file_renames_without_second_metadata_call() -> None:
    """Dopo il download il file prende il nome definitivo, senza extract_metadata."""
    engine = MagicMock()
    engine.extract_metadata.side_effect = AssertionError("metadati chiesti due volte")

    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        downloaded = folder / "abc12345678.mp4"

        def fake_download(
            youtube_id: str,
            output_path: str,
            progress_hook: object | None = None,
            basename: str | None = None,
        ) -> tuple[str, dict]:
            assert youtube_id == "abc12345678"
            assert basename == "abc12345678"
            downloaded.write_bytes(b"video")
            return str(downloaded), {
                "title": "Vasco Rossi - Albachiara",
                "artist": "Vasco Rossi",
                "track": "Albachiara",
                "creator": "",
                "uploader": "",
                "duration": 214,
                "thumbnail_url": "",
            }

        engine.download.side_effect = fake_download
        with patch("services.download_service.lookup_song_in_title", return_value=None):
            path, metadata, artist, song_title, confirmed = download_track_file(
                engine,
                "abc12345678",
                "titolo di ricerca",
                folder,
            )

        expected = folder / (
            build_download_basename("Vasco Rossi", "Albachiara", "abc12345678") + ".mp4"
        )
        assert Path(path) == expected
        assert expected.is_file()
        assert not downloaded.exists()
        assert artist == "Vasco Rossi"
        assert song_title == "Albachiara"
        assert confirmed is False
        assert metadata["duration"] == 214
        engine.extract_metadata.assert_not_called()
        engine.download.assert_called_once()


def test_finalize_download_path_replaces_existing_target() -> None:
    """Se il nome definitivo esiste già, il file nuovo lo sostituisce."""
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        downloaded = folder / "abc12345678.mp4"
        target = folder / "Vasco Rossi - Albachiara [abc12345678].mp4"
        downloaded.write_bytes(b"nuovo")
        target.write_bytes(b"vecchio")
        result = finalize_download_path(downloaded, "Vasco Rossi - Albachiara [abc12345678]")
        assert result == target
        assert target.read_bytes() == b"nuovo"
        assert not downloaded.exists()


if __name__ == "__main__":
    test_metadata_from_info_fills_missing_fields()
    test_download_uses_one_extract_info()
    test_download_track_file_renames_without_second_metadata_call()
    test_finalize_download_path_replaces_existing_target()
    print("ok")
