"""Tests for run files and for joining the test app's flashes to the board's trial rows. They
don't need the board or the headset."""

import time

from zurvan.board import Trial
from zurvan.runs import new_run_path, write_rows
from zurvan.test_app import Flash, Run


class FakeSerial:
    """Accepts writes and never has anything to read."""

    def __init__(self):
        self.written = b""

    def write(self, data: bytes) -> None:
        self.written += data

    def readline(self) -> bytes:
        time.sleep(0.01)
        return b""


def test_run_paths_dont_overwrite(tmp_path):
    first = new_run_path("vd hotspot", tmp_path)
    write_rows(first, [{"a": 1}])
    second = new_run_path("vd hotspot", tmp_path)
    assert first.name.endswith("_vd-hotspot.csv")
    assert second != first and not second.exists()


def test_flashes_join_trials_by_number():
    run = Run(FakeSerial(), 3, "test")
    try:
        assert run.current_trial() == 1
        run.flashes.append(Flash(1, 10, 1000, 2000))
        # Trial 2 got no flash. Trial 3's flash must stay on trial 3.
        run.flashes.append(Flash(3, 30, 3000, 4000))
        run.trials.trials.extend(Trial(n, n * 100, n * 100 + 5, None, True) for n in (1, 2, 3))
        rows = run.rows()
    finally:
        run.trials.done.set()
        run.stop()
    assert [row["frame"] for row in rows] == [10, "", 30]
    assert run.trials.ser.written == b"r 3\n"
