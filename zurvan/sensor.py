"""Sensor recordings: summaries of the board's sensor windows, and the CSV log they go to."""

import csv
import pathlib
import statistics
import time
from dataclasses import dataclass

import serial

from zurvan.board import SensorStream, SensorWindow

# runs/ in the repository, wherever the program runs from.
DEFAULT_LOG = pathlib.Path(__file__).resolve().parent.parent / "runs" / "sensor-readings.csv"


def record(ser: serial.Serial, seconds: float) -> list[SensorWindow]:
    """Streams sensor windows for `seconds` and returns them."""
    with SensorStream(ser) as stream:
        time.sleep(seconds)
    return stream.windows


@dataclass
class Summary:
    """Statistics over a set of sensor windows, in ADC counts.

    The peak values matter most, because the firmware detects a flash when a reading crosses
    the threshold, and the headset's display backlight flashes once per frame.
    """

    label: str
    seconds: float
    windows: int
    mean_median: float
    peak_median: float
    peak_highest: int
    low_median: float
    low_lowest: int

    @classmethod
    def of(cls, label: str, seconds: float, windows: list[SensorWindow]) -> "Summary":
        """Summarizes `windows`, recorded over `seconds` under the condition named `label`.

        Raises:
            ValueError: `windows` is empty.
        """
        if not windows:
            raise ValueError(f"No sensor readings for {label}.")
        return cls(
            label=label,
            seconds=round(float(seconds), 2),
            windows=len(windows),
            mean_median=round(statistics.median(w.mean for w in windows), 1),
            peak_median=float(statistics.median(w.peak for w in windows)),
            peak_highest=max(w.peak for w in windows),
            low_median=float(statistics.median(w.low for w in windows)),
            low_lowest=min(w.low for w in windows),
        )

    def line(self) -> str:
        """Returns the summary as one line of text."""
        return (f"{self.label}: mean {self.mean_median}, peak {self.peak_median:.0f} "
                f"(highest {self.peak_highest}), low {self.low_median:.0f} (lowest {self.low_lowest}), "
                f"{self.windows} windows")


def append_log(path: pathlib.Path, summaries: list[Summary]) -> None:
    """Appends summaries to a CSV file with the current time, and writes a header if the file
    is new."""
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y-%m-%dT%H:%M:%S")
    rows = [{"time": stamp, **vars(s)} for s in summaries]
    new = not path.exists()
    with path.open("a", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        if new:
            writer.writeheader()
        writer.writerows(rows)


def save(path: pathlib.Path, summaries: list[Summary]) -> bool:
    """Appends summaries to the log like `append_log()`, but prints a warning instead of raising
    if the file can't be written, for example because another program has it open.

    Returns:
        True if the summaries were saved.
    """
    try:
        append_log(path, summaries)
    except OSError as error:
        print(f"Couldn't save to {path}: {error.strerror or error}. If the file is open in another "
              "program, close it. The results above weren't saved.")
        return False
    return True
