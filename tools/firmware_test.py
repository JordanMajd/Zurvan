"""Tests the firmware on a connected board, without the test app or a lit sensor.

The script stands in for the test app: it watches for the F13 key and sends the `S` byte back.
It checks the commands, the trial loop, stopping a run, and serial round-trip time, and prints
PASS or FAIL for each check. It restores the board's detection threshold when it finishes.

Run it on Windows with nothing else using the board's serial port. Keep the sensor dark or
covered, and don't press F13 during the test.
"""

import argparse
import ctypes
import statistics
import sys
import threading
import time

import serial

from board import DEFAULT_PORT, command, open_board, read_lines

VK_F13 = 0x7C
user32 = ctypes.windll.user32
failures = 0


def check(name: str, ok: bool, detail: object = "") -> None:
    global failures
    failures += not ok
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")


class KeyWatcher:
    """Acts like the test app: sends `S` when F13 goes down, optionally followed by more bytes."""

    def __init__(self, ser: serial.Serial, extra: bytes = b""):
        self.ser, self.extra, self.presses = ser, extra, 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self) -> None:
        was_down = False
        while not self._stop.is_set():
            down = bool(user32.GetAsyncKeyState(VK_F13) & 0x8000)
            if down and not was_down:
                self.ser.write(b"S")
                self.presses += 1
                if self.extra:
                    time.sleep(0.002)
                    self.ser.write(self.extra)
            was_down = down
            time.sleep(0.0005)

    def close(self) -> None:
        self._stop.set()
        self._thread.join()


def trial_rows(lines: list[str]) -> list[list[str]]:
    return [line.split(",") for line in lines if line[:1].isdigit()]


def threshold_of(info: list[str]) -> str | None:
    for line in info:
        for field in line.split(","):
            if field.startswith("threshold="):
                return field.split("=", 1)[1]
    return None


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", default=DEFAULT_PORT, help=f"board serial port (default: {DEFAULT_PORT})")
    args = parser.parse_args()

    with open_board(args.port) as ser:
        info = command(ser, "i")
        original = threshold_of(info)
        check("info responds", original is not None, info)
        if original is None:
            sys.exit(1)

        ser.write(b"SxS")
        info = command(ser, "i")
        check("stray S and x bytes don't break the next command", threshold_of(info) is not None, info)

        rtts = []
        for _ in range(200):
            t0 = time.perf_counter_ns()
            ser.write(b"p\n")
            if ser.readline().startswith(b"pong,"):
                rtts.append((time.perf_counter_ns() - t0) / 1000)
        rtts.sort()
        check("ping", len(rtts) == 200,
              f"round trip us: min {rtts[0]:.0f}, median {statistics.median(rtts):.0f}, "
              f"p95 {rtts[int(len(rtts) * 0.95) - 1]:.0f}, max {rtts[-1]:.0f}" if rtts else "no replies")

        ser.write(b"c\n")
        lines = read_lines(ser, 0.5)
        ser.write(b"x")
        after = read_lines(ser, 0.3)

        def is_reading(line: str) -> bool:
            return line.startswith("check,") and line[6:7].isdigit()

        n_check = sum(map(is_reading, lines))
        check("sensor view streams and stops on x",
              n_check >= 15 and not any(map(is_reading, after[1:])),
              f"{n_check} readings in 0.5 s, {len(after)} lines after x")

        # The highest threshold keeps the sensor "dark" and makes every trial time out, so the
        # trial loop runs without a flash.
        command(ser, "h 4095")
        cal = command(ser, "k", seconds=2.0, until="error")
        check("failed calibration keeps the threshold",
              threshold_of(command(ser, "i")) == "4095", cal[-1:] if cal else "no reply")

        st = command(ser, "t 3", seconds=2.0, until="# Done.")
        check("self-test runs or reports a missing LED",
              any(line.startswith("error,") for line in st) or len(trial_rows(st)) == 3, st[-1:])

        # A newline sent 2 ms after each S arrives in a later USB transfer and must not
        # overwrite the submit time.
        watcher = KeyWatcher(ser, extra=b"\n")
        out = command(ser, "r 5", seconds=8.0, until="# Done.")
        watcher.close()
        rows = trial_rows(out)
        check("5 trial rows", len(rows) == 5, f"{len(rows)} rows")
        check("F13 pressed once per trial", watcher.presses == 5, f"{watcher.presses} presses")
        check("submit recorded in every row", bool(rows) and all(row[2] for row in rows))
        deltas = [int(row[2]) - int(row[1]) for row in rows if row[2]]
        check("press to submit between 0.2 and 5 ms", bool(deltas) and all(200 < d < 5000 for d in deltas),
              f"{deltas} us")

        watcher = KeyWatcher(ser)
        ser.write(b"r 50\n")
        first = read_lines(ser, 5.0, until="2,")
        ser.write(b"x")
        rest = read_lines(ser, 3.0, until="# Done.")
        watcher.close()
        n = len(trial_rows(first + rest))
        check("x stops a run after the current trial", 2 <= n <= 3 and "# Done." in rest, f"{n} rows")

        # A threshold of 0 means it was never set. `h` accepts only 1-4095, so leave it at 4095.
        if original != "0":
            command(ser, f"h {original}")
            check("threshold restored", threshold_of(command(ser, "i")) == original, f"threshold={original}")
        else:
            print("NOTE  The threshold was never set, so it's now 4095. Calibrate before running trials.")

    print(f"\n{failures} failed" if failures else "\nAll checks passed.")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
