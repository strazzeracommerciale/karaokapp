"""La ricerca locale mostra solo file presenti e scarta i fuzzy deboli."""

import sqlite3
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from engines.search_engine import SearchEngine, _query_tokens_covered


def _make_db(folder: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.execute("""CREATE TABLE tracks (
            id INTEGER PRIMARY KEY,
            title TEXT,
            artist TEXT,
            local_path TEXT,
            source TEXT,
            duration_sec INTEGER,
            track_type TEXT,
            youtube_id TEXT
        )""")
    occhi = folder / "occhi.mp4"
    donna = folder / "donna.mp4"
    come = folder / "come.mp4"
    raf = folder / "raf.mp4"
    for path in (occhi, donna, come, raf):
        path.write_bytes(b"fake")
    rows = [
        (
            1,
            "Occhi di gatto",
            "Cristina D'Avena",
            str(occhi),
            "youtube",
            "karaoke",
            "aaa",
        ),
        (2, "Gente di Mare", "Raf e Tozzi", str(raf), "youtube", "karaoke", "bbb"),
        (
            3,
            "Roberto Vecchioni   Voglio una donna   karaoke",
            "Karaoke Basi mp3 mario giannotta",
            None,
            "youtube",
            "karaoke",
            "CqOxrO0hN1s",
        ),
        (
            4,
            "Roberto Vecchioni Voglio una donna",
            "",
            str(donna),
            "youtube",
            "karaoke",
            "ccc",
        ),
        (5, "Come Mai", "883", str(come), "youtube", "karaoke", "ddd"),
        (
            6,
            "Karaoke Basi mp3 mario giannotta — Max Pezzali karaoke",
            "Karaoke Basi",
            str(raf),
            "youtube",
            "karaoke",
            "eee",
        ),
    ]
    conn.executemany(
        """INSERT INTO tracks
           (id, title, artist, local_path, source, duration_sec, track_type, youtube_id)
           VALUES (?, ?, ?, ?, ?, 180, ?, ?)""",
        rows,
    )
    return conn


def test_search_skips_tracks_without_file() -> None:
    """Una riga senza file non compare come risultato locale."""
    with tempfile.TemporaryDirectory() as tmp:
        engine = SearchEngine(_make_db(Path(tmp)), enable_youtube=False)
        results = engine.search_local("Voglio una donna")
        titles = [item["title"] for item in results]
        assert "Roberto Vecchioni Voglio una donna" in titles
        assert all(item.get("local_path") for item in results)
        assert "Roberto Vecchioni   Voglio una donna   karaoke" not in titles


def test_search_rejects_unrelated_fuzzy_hits() -> None:
    """Le query della serata non tirano dentro brani di altri artisti."""
    with tempfile.TemporaryDirectory() as tmp:
        engine = SearchEngine(_make_db(Path(tmp)), enable_youtube=False)
        occhi = [item["title"] for item in engine.search_local("Occhi di gatto")]
        assert occhi == ["Occhi di gatto"]
        come = [item["title"] for item in engine.search_local("883 Come mai karaoke")]
        assert come == ["Come Mai"]


def test_token_coverage_requires_significant_words() -> None:
    """Le parole corte o di rumore non bastano a far passare un titolo estraneo."""
    assert _query_tokens_covered("Occhi di gatto", "Cristina D'Avena Occhi di gatto")
    assert not _query_tokens_covered("Occhi di gatto", "Raf e Tozzi Gente di Mare")
    assert not _query_tokens_covered("883 Come mai karaoke", "Max Pezzali karaoke")


def test_search_keeps_match_beyond_default_fuzzy_limit() -> None:
    """Il brano giusto resta visibile anche se altri titoli occupano i primi posti fuzzy."""
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        conn = _make_db(folder)
        for index in range(8):
            path = folder / f"decoy{index}.mp4"
            path.write_bytes(b"fake")
            conn.execute(
                """INSERT INTO tracks
                   (title, artist, local_path, source, duration_sec, track_type, youtube_id)
                   VALUES (?, ?, ?, 'youtube', 180, 'karaoke', ?)""",
                (
                    f"Canzone di prova {index}",
                    "Artista di prova",
                    str(path),
                    f"d{index}",
                ),
            )
        conn.commit()
        engine = SearchEngine(conn, enable_youtube=False)
        titles = [item["title"] for item in engine.search_local("occhi di gatto")]
        assert titles == ["Occhi di gatto"]


if __name__ == "__main__":
    test_search_skips_tracks_without_file()
    test_search_rejects_unrelated_fuzzy_hits()
    test_token_coverage_requires_significant_words()
    test_search_keeps_match_beyond_default_fuzzy_limit()
    print("ok")
