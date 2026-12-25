"""Smoke test database layer."""

import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from db.db_core import close, get_conn, migrate


def test_migrate() -> None:
    """Verifica migrazione schema."""
    migrate()
    conn = get_conn()
    tables = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
    ).fetchall()
    names = {row[0] for row in tables}
    assert "tracks" in names
    assert "queue" in names


def test_worker_thread_gets_its_own_connection() -> None:
    """Un thread di lavoro non condivide l'oggetto connessione della UI."""
    migrate()
    main_conn = get_conn()
    seen: dict[str, object] = {}

    def worker() -> None:
        seen["conn"] = get_conn()
        seen["count"] = seen["conn"].execute("SELECT COUNT(*) FROM tracks").fetchone()[0]

    thread = threading.Thread(target=worker)
    thread.start()
    thread.join(timeout=5)
    assert seen["conn"] is not main_conn
    assert isinstance(seen["count"], int)
    close()


if __name__ == "__main__":
    test_migrate()
    test_worker_thread_gets_its_own_connection()
    print("DB smoke test OK")
