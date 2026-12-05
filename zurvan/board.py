"""Serial protocol for the Zurvan board: a Pico running the firmware in `firmware/`.

The board accepts one command per line and replies with comma-separated lines. For the
commands and output format, see the firmware reference in README.md.
"""

import threading
import time
from dataclasses import dataclass

import serial

DEFAULT_PORT = "COM7"
BAUD_RATE = 115200


class BoardNotFound(Exception):
    """The board's serial port can't be opened."""


def open_board(port: str = DEFAULT_PORT) -> serial.Serial:
    """Opens the board's serial port and discards anything the board sent before it opened.

    Raises:
        BoardNotFound: The port doesn't exist or another program is using it.
    """
    try:
        ser = serial.Serial(port, BAUD_RATE, timeout=0.05)
    except serial.SerialException as error:
        raise BoardNotFound(
            f"Can't open {port}. Check that the board is connected and that no other program "
            "is using the port."
        ) from error
    ser.dtr = True
    time.sleep(0.3)
    ser.reset_input_buffer()
    return ser


def read_lines(ser: serial.Serial, seconds: float, until: str | None = None) -> list[str]:
    """Returns the lines received within `seconds`, stopping early after a line that starts
    with `until`."""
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


def info(ser: serial.Serial) -> dict[str, str]:
    """Returns the fields of the board's `info` line, such as `firmware` and `threshold`.

    Returns an empty dictionary if the board doesn't reply.
    """
    for line in command(ser, "i"):
        if line.startswith("info,"):
            return dict(field.split("=", 1) for field in line.split(",")[1:] if "=" in field)
    return {}


@dataclass
class SensorWindow:
    """Sensor statistics for one 20 ms window, in ADC counts, from the board's `c` command.

    `host_time` is when the line arrived, from `time.monotonic()` on the PC.
    """

    host_time: float
    low: int
    peak: int
    mean: float


def parse_sensor_line(line: bytes | str, host_time: float) -> SensorWindow | None:
    """Parses a `check,<min>,<max>,<mean>` line. Returns None for the header and other lines."""
    if isinstance(line, bytes):
        line = line.decode(errors="replace")
    parts = line.strip().split(",")
    if len(parts) != 4 or parts[0] != "check":
        return None
    # The serial read can time out partway through a line, so a fragment such as
    # `check,370,398,` must not raise.
    try:
        return SensorWindow(host_time, int(parts[1]), int(parts[2]), float(parts[3]))
    except ValueError:
        return None


class LineReader:
    """Reads complete lines from the board in a background thread.

    Subclasses override `handle()`, which runs on the reader thread for each line, with the
    time the line arrived from `time.monotonic()`. Call `start()` and `stop()`, or use a
    subclass as a context manager.
    """

    def __init__(self, ser: serial.Serial):
        self.ser = ser
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._thread.join()

    def handle(self, line: str, host_time: float) -> None:
        raise NotImplementedError

    def _run(self) -> None:
        # readline() returns part of a line when its timeout runs out first. Keep the part and
        # handle only complete lines, so that a line cut inside a number isn't misread.
        pending = b""
        while not self._stop.is_set():
            pending += self.ser.readline()
            if not pending.endswith(b"\n"):
                continue
            line = pending.decode(errors="replace").rstrip()
            pending = b""
            self.handle(line, time.monotonic())


class SensorStream(LineReader):
    """Streams sensor windows with the board's `c` command, in a background thread.

    Use it as a context manager. Windows collect in `windows` until the block exits, which
    stops the stream. Don't send other commands to the board while the stream runs.
    """

    def __init__(self, ser: serial.Serial):
        super().__init__(ser)
        self.windows: list[SensorWindow] = []

    def __enter__(self) -> "SensorStream":
        self.ser.write(b"c\n")
        self.start()
        return self

    def __exit__(self, *exc) -> None:
        self.stop()
        self.ser.write(b"x")
        read_lines(self.ser, 0.3)

    def between(self, start: float, end: float) -> list[SensorWindow]:
        """Returns the windows that arrived at or after `start` and before `end`, in host time."""
        return [w for w in self.windows if start <= w.host_time < end]

    def handle(self, line: str, host_time: float) -> None:
        window = parse_sensor_line(line, host_time)
        if window:
            self.windows.append(window)


@dataclass
class Trial:
    """One trial row from the board's `r` command. Times are from the board's clock, in µs."""

    trial: int
    press_us: int
    submit_us: int | None
    detect_us: int | None
    timeout: bool


def parse_trial(line: str) -> Trial | None:
    """Parses a `trial,press_us,submit_us,detect_us,timeout` row. Returns None for other lines."""
    parts = line.strip().split(",")
    if len(parts) != 5 or not parts[0].isdigit():
        return None
    try:
        return Trial(
            trial=int(parts[0]),
            press_us=int(parts[1]),
            submit_us=int(parts[2]) if parts[2] else None,
            detect_us=int(parts[3]) if parts[3] else None,
            timeout=parts[4] == "1",
        )
    except ValueError:
        return None


class TrialRun(LineReader):
    """Runs trials with the board's `r` command and collects the rows, in a background thread.

    Use it as a context manager. `done` is set when the board finishes or reports an error.
    Leaving the block early sends `x`, which stops the run after the current trial. While the
    run lasts, send only the `S` byte to the board.
    """

    def __init__(self, ser: serial.Serial, count: int):
        super().__init__(ser)
        self.count = count
        self.trials: list[Trial] = []
        self.errors: list[str] = []
        self.done = threading.Event()

    def __enter__(self) -> "TrialRun":
        self.ser.write(f"r {self.count}\n".encode())
        self.start()
        return self

    def request_stop(self) -> None:
        """Asks the board to stop after the current trial, without waiting."""
        if not self.done.is_set():
            self.ser.write(b"x")

    def __exit__(self, *exc) -> None:
        if not self.done.is_set():
            self.request_stop()
            # The current trial takes at most about 1.3 s: the longest wait, the dark check, and
            # the trial timeout.
            self.done.wait(3)
        self.stop()

    def handle(self, line: str, host_time: float) -> None:
        trial = parse_trial(line)
        if trial:
            self.trials.append(trial)
        elif line.startswith("error,"):
            self.errors.append(line.removeprefix("error,"))
            self.done.set()
        elif line.startswith("# Done."):
            self.done.set()
