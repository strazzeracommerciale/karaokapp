"""Smoke test: la priorità del thread download si abbassa davvero su Windows."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from utils.win_priority import current_thread_priority, lower_current_thread_priority

_THREAD_PRIORITY_BELOW_NORMAL = -1


def test_lower_current_thread_priority_on_windows() -> None:
    """Su Windows il thread corrente deve passare sotto la priorità normale."""
    if sys.platform != "win32":
        return
    lower_current_thread_priority()
    assert current_thread_priority() == _THREAD_PRIORITY_BELOW_NORMAL


if __name__ == "__main__":
    test_lower_current_thread_priority_on_windows()
    print("ok")
