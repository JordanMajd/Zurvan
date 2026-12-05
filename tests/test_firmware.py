"""Hardware tests for the firmware, run against a connected board.

The tests stand in for the test app: they watch for the F13 key and send the `S` byte back.
They don't need the test app or a lit sensor. Keep the sensor dark or covered, and don't press
F13 while they run.
"""

import ctypes
import statistics
import sys
import threading
import time

import pytest
import serial

from zurvan.board import command, info, parse_sensor_line, parse_trial, read_lines

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="watches F13 with the Windows API")

VK_F13 = 0x7C


class KeyWatcher:
    """Acts like the test app: sends `S` when F13 goes down, optionally followed by more bytes."""

    def __init__(self, ser: serial.Serial, extra: bytes = b""):
        self.ser, self.extra, self.presses = ser, extra, 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def __enter__(self) -> "KeyWatcher":
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self._stop.set()
        self._thread.join()

    def _run(self) -> None:
        get_key_state = ctypes.windll.user32.GetAsyncKeyState
        was_down = False
        while not self._stop.is_set():
            down = bool(get_key_state(VK_F13) & 0x8000)
            if down and not was_down:
                self.ser.write(b"S")
                self.presses += 1
                if self.extra:
                    time.sleep(0.002)
                    self.ser.write(self.extra)
            was_down = down
            time.sleep(0.0005)


def trials(lines: list[str]) -> list:
    return [t for t in map(parse_trial, lines) if t]


@pytest.fixture
def trials_without_flash(board):
    """Sets the highest threshold, so the sensor always reads dark and every trial times out."""
    command(board, "h 4095")
    return board


def test_info(board):
    fields = info(board)
    assert "firmware" in fields
    assert "threshold" in fields
    assert fields.get("submit_led") == "GP14"


def test_stray_submit_and_stop_bytes_are_ignored(board):
    board.write(b"SxS")
    assert "firmware" in info(board)


def test_ping_round_trip(board):
    rtts = []
    missed = 0
    for _ in range(200):
        start = time.perf_counter_ns()
        board.write(b"p\n")
        if board.readline().startswith(b"pong,"):
            rtts.append((time.perf_counter_ns() - start) / 1000)
        else:
            # Wait out a late pong and discard it, so it isn't paired with the next ping.
            missed += 1
            time.sleep(0.2)
            board.reset_input_buffer()
    assert missed == 0, f"{missed} of 200 pings got no reply within 50 ms"
    rtts.sort()
    print(f"round trip in us: min {rtts[0]:.0f}, median {statistics.median(rtts):.0f}, "
          f"p95 {rtts[189]:.0f}, max {rtts[-1]:.0f}")
    assert statistics.median(rtts) < 2000


def test_sensor_stream_stops_on_x(board):
    board.write(b"c\n")
    lines = read_lines(board, 0.5)
    board.write(b"x")
    after = read_lines(board, 0.3)
    readings = [line for line in lines if parse_sensor_line(line, 0)]
    assert len(readings) >= 15, "expected a reading every 20 ms"
    # One reading may already be on its way when x arrives.
    assert len([line for line in after if parse_sensor_line(line, 0)]) <= 1


def test_failed_calibration_keeps_threshold(trials_without_flash):
    board = trials_without_flash
    reply = command(board, "k", seconds=2.0, until="error")
    assert any(line.startswith("error,") for line in reply)
    assert info(board)["threshold"] == "4095"


def test_self_test_runs_or_reports_missing_led(board):
    reply = command(board, "t 3", seconds=2.0, until="# Done.")
    assert any(line.startswith("error,") for line in reply) or len(trials(reply)) == 3


def test_trials_record_submit(trials_without_flash):
    board = trials_without_flash
    # A newline 2 ms after each S arrives in a later USB transfer and must not overwrite the
    # submit time.
    with KeyWatcher(board, extra=b"\n") as watcher:
        rows = trials(command(board, "r 5", seconds=8.0, until="# Done."))
    assert len(rows) == 5
    assert watcher.presses == 5
    assert all(row.submit_us is not None for row in rows)
    delays = [row.submit_us - row.press_us for row in rows]
    assert all(200 < d < 5000 for d in delays), f"press to submit in us: {delays}"


def test_closing_the_port_stops_a_run(trials_without_flash):
    board = trials_without_flash
    get_key_state = ctypes.windll.user32.GetAsyncKeyState
    board.write(b"r 50\n")
    read_lines(board, 2.0, until="1,")
    # Close the port the way a crashed program would, without sending x, then count presses.
    board.close()
    presses, was_down, end = 0, False, time.monotonic() + 3.0
    while time.monotonic() < end:
        down = bool(get_key_state(VK_F13) & 0x8000)
        presses += down and not was_down
        was_down = down
        time.sleep(0.0005)
    board.open()
    board.dtr = True
    time.sleep(0.3)
    board.reset_input_buffer()
    # The trial in progress may still finish, so allow one press.
    assert presses <= 1, f"F13 was pressed {presses} times after the port closed"
    assert "firmware" in info(board)


def test_x_stops_a_run_after_the_current_trial(trials_without_flash):
    board = trials_without_flash
    with KeyWatcher(board):
        board.write(b"r 50\n")
        first = read_lines(board, 5.0, until="2,")
        board.write(b"x")
        rest = read_lines(board, 3.0, until="# Done.")
    assert 2 <= len(trials(first + rest)) <= 3
    assert "# Done." in rest
