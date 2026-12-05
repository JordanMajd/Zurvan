"""Serial helpers shared by the scripts in this folder.

The board is the Pico running the Zurvan firmware. It accepts one command per line and replies
with comma-separated lines. See the firmware reference in README.md.
"""

import csv
import pathlib
import statistics
import sys
import threading
import time
from dataclasses import dataclass

import serial

DEFAULT_PORT = "COM7"
DEFAULT_LOG = pathlib.Path(__file__).resolve().parent.parent / "runs" / "sensor-checks.csv"


def open_board(port: str) -> serial.Serial:
    """Opens the board's serial port and discards anything it sent before the port opened."""
    try:
        ser = serial.Serial(port, 115200, timeout=0.05)
    except serial.SerialException:
        sys.exit(f"Can't open {port}. Check that the board is connected and that no other program "
                 "is using the port.")
    ser.dtr = True
    time.sleep(0.3)
    ser.reset_input_buffer()
    return ser


def read_lines(ser: serial.Serial, seconds: float, until: str | None = None) -> list[str]:
    """Returns the lines received within `seconds`, stopping early at a line that starts with `until`."""
    end = time.monotonic() + seconds
    lines = []
    while time.monotonic() < end:
        raw = ser.readline()
        if raw:
            line = raw.decode(errors="replace").rstrip()
            lines.append(line)
            if until and line.startswith(until):
                break
    return lines


def command(ser: serial.Serial, text: str, seconds: float = 0.3, until: str | None = None) -> list[str]:
    """Sends one command line and returns the reply lines."""
    ser.write((text + "\n").encode())
    return read_lines(ser, seconds, until)


@dataclass
class CheckWindow:
    """One `check` line: sensor statistics for a 20 ms window, stamped with the host's arrival time."""

    host_time: float
    low: int
    peak: int
    mean: float


def parse_check(line: bytes | str, host_time: float) -> CheckWindow | None:
    """Parses a `check,min,max,mean` data line. Returns None for the header and other lines."""
    if isinstance(line, bytes):
        line = line.decode(errors="replace")
    parts = line.strip().split(",")
    if len(parts) != 4 or parts[0] != "check" or not parts[1].isdigit():
        return None
    return CheckWindow(host_time, int(parts[1]), int(parts[2]), float(parts[3]))


class CheckStream:
    """Runs the `c` command in a background thread and collects every window it reports."""

    def __init__(self, ser: serial.Serial):
        self.ser = ser
        self.windows: list[CheckWindow] = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def __enter__(self) -> "CheckStream":
        self.ser.write(b"c\n")
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self._stop.set()
        self._thread.join()
        self.ser.write(b"x")
        read_lines(self.ser, 0.3)

    def _run(self) -> None:
        while not self._stop.is_set():
            raw = self.ser.readline()
            window = parse_check(raw, time.monotonic()) if raw else None
            if window:
                self.windows.append(window)


@dataclass
class Summary:
    """Statistics over a set of windows. Peak values matter most: detection uses the peak."""

    label: str
    seconds: float
    windows: int
    mean_median: float
    peak_median: float
    peak_highest: int
    low_median: float
    low_lowest: int

    @classmethod
    def of(cls, label: str, seconds: float, windows: list[CheckWindow]) -> "Summary":
        if not windows:
            raise ValueError(f"No sensor readings for {label}.")
        return cls(
            label=label,
            seconds=round(seconds, 2),
            windows=len(windows),
            mean_median=round(statistics.median(w.mean for w in windows), 1),
            peak_median=float(statistics.median(w.peak for w in windows)),
            peak_highest=max(w.peak for w in windows),
            low_median=float(statistics.median(w.low for w in windows)),
            low_lowest=min(w.low for w in windows),
        )

    def line(self) -> str:
        return (f"{self.label}: mean {self.mean_median}, peak {self.peak_median:.0f} "
                f"(highest {self.peak_highest}), low {self.low_median:.0f} (lowest {self.low_lowest}), "
                f"{self.windows} windows")


def append_log(path: pathlib.Path, summaries: list[Summary]) -> None:
    """Appends summaries to a CSV file, with a timestamp. Writes a header if the file is new."""
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S")
    rows = [{"time": stamp, **vars(s)} for s in summaries]
    new = not path.exists()
    with path.open("a", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        if new:
            writer.writeheader()
        writer.writerows(rows)
