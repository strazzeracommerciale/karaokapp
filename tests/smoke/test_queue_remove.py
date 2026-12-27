"""Rimuovi in coda funziona anche se nessuna riga è selezionata."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from PyQt6.QtWidgets import QApplication

from ui.queue_widget import QueueWidget

_app = QApplication.instance() or QApplication([])


def test_remove_without_selection_uses_first_item() -> None:
    """Senza selezione, Rimuovi toglie il primo brano in coda."""
    widget = QueueWidget()
    widget.set_queue(
        [
            {
                "queue_id": 11,
                "status": "waiting",
                "singer_name": "Ospite",
                "title": "Occhi di gatto",
                "artist": "Cristina D'Avena",
                "ready": True,
                "position": 1,
            }
        ]
    )
    removed: list[int] = []
    widget.remove_requested.connect(removed.append)
    widget._list.setCurrentItem(None)
    widget._on_remove_clicked()
    assert removed == [11]


if __name__ == "__main__":
    test_remove_without_selection_uses_first_item()
    print("ok")
