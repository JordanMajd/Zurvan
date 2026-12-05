"""Shows solid black or white in the headset and sweeps between them to test the light sensor.

The program keeps the headset in one OpenXR session until you quit, so you can set up the sensor
once and sweep as many times as you need. A sweep alternates black and white, records the board's
sensor readings, and reports whether the difference is large enough for the firmware to detect a
flash.

Run it in its own terminal window, because it reads single key presses:

  b  Show black.
  w  Show white.
  s  Sweep: alternate black and white and compare the sensor readings.
  q  Quit.
"""

import argparse
import msvcrt
import pathlib
import statistics
import sys
import time

import serial

from zurvan.board import DEFAULT_PORT, BoardNotFound, SensorStream, open_board
from zurvan.headset import Headset, HeadsetUnavailable
from zurvan.sensor import DEFAULT_LOG, Summary, save

LEVELS = {"black": 0.0, "white": 1.0}

# The firmware refuses a calibration with less contrast than this, in ADC counts. It measures
# contrast as the highest flash reading minus the highest dark reading.
MIN_CONTRAST = 20

KEYS_HELP = "Keys: b black, w white, s sweep, q quit."


class Sweep:
    """Alternates black and white for a set time per color while recording the sensor."""

    def __init__(self, ser: serial.Serial, cycles: int, seconds: float, settle: float):
        self.colors = ["black", "white"] * cycles
        self.seconds, self.settle = seconds, settle
        self.frames = [0] * len(self.colors)
        self.stream = SensorStream(ser).__enter__()
        self.start = time.monotonic()

    def color_at(self, now: float) -> str | None:
        """Returns the color to show at `now`, or None when the sweep is over."""
        step = int((now - self.start) / self.seconds)
        return self.colors[step] if step < len(self.colors) else None

    def count_frame(self, now: float) -> None:
        step = int((now - self.start) / self.seconds)
        if step < len(self.frames):
            self.frames[step] += 1

    def stop(self) -> None:
        self.stream.__exit__(None, None, None)

    def report(self, log: pathlib.Path) -> None:
        """Prints a row per step and the verdict, then appends a summary per color to `log`."""
        by_color: dict[str, list] = {color: [] for color in LEVELS}
        print("step  color  frames  windows  peak  mean")
        for n, color in enumerate(self.colors):
            start = self.start + n * self.seconds
            windows = self.stream.between(start + self.settle, start + self.seconds)
            by_color[color].extend(windows)
            peak = f"{statistics.median(w.peak for w in windows):4.0f}" if windows else "   -"
            mean = f"{statistics.median(w.mean for w in windows):5.1f}" if windows else "    -"
            print(f"{n + 1:4d}  {color:5}  {self.frames[n]:6d}  {len(windows):7d}  {peak}  {mean}")
        if any(frames == 0 for frames in self.frames):
            print("Some colors weren't shown in the headset, so this sweep isn't saved. Check that "
                  "the display is on, then sweep again.")
            return
        if not all(by_color.values()):
            print("The board sent no sensor readings. Check the USB connection, then sweep again.")
            return
        seconds = (self.seconds - self.settle) * len(self.colors) / 2
        summaries = [Summary.of(f"display-{color}", seconds, windows) for color, windows in by_color.items()]
        for summary in summaries:
            print(summary.line())
        black, white = summaries
        # Calibration subtracts the highest dark reading from the highest flash reading, so a
        # single bright spike in the dark counts against it. Comparing the typical white peak
        # with the highest black peak is at least as strict, so "enough" here means that
        # calibration should pass too.
        contrast = white.peak_median - black.peak_highest
        verdict = "enough" if contrast >= MIN_CONTRAST else "not enough"
        print(f"Typical white peak is {contrast:.1f} counts above the highest black peak: {verdict} "
              f"(calibration needs at least {MIN_CONTRAST}).")
        save(log, summaries)


def read_keys() -> list[str]:
    keys = []
    while msvcrt.kbhit():
        keys.append(msvcrt.getwch().lower())
    return keys


def run(args: argparse.Namespace) -> None:
    keys: list[str] = []
    quitting = False

    def on_poll() -> None:
        # Handle q here, so that it works even while the headset isn't showing the app.
        nonlocal quitting
        for key in read_keys():
            if key == "q" and not quitting:
                quitting = True
                print("Quitting...")
                headset.request_exit()
            else:
                keys.append(key)

    with open_board(args.port) as ser, Headset(on_poll) as headset:
        color = "black"
        sweep: Sweep | None = None
        started = False
        print("Waiting for the headset. If nothing appears, cover its proximity sensor.")
        print(KEYS_HELP)
        for frame_state in headset.frames():
            now = time.monotonic()
            for key in keys if not quitting else []:
                if sweep is not None:
                    print("Wait for the sweep to finish, or press q to quit.")
                elif key in ("b", "w"):
                    color = "black" if key == "b" else "white"
                    print(f"Showing {color}.")
                elif key == "s":
                    print(f"Sweeping for {args.seconds * 2 * args.cycles:g} seconds. Don't touch "
                          "the sensor or its wires.")
                    sweep = Sweep(ser, args.cycles, args.seconds, args.settle)
                else:
                    print(KEYS_HELP)
            keys.clear()

            shown = color
            if sweep is not None:
                if quitting:
                    sweep.stop()
                    sweep = None
                elif (step_color := sweep.color_at(now)) is None:
                    sweep.stop()
                    sweep.report(args.log)
                    sweep = None
                    print(f"Showing {color}. {KEYS_HELP}")
                else:
                    shown = step_color
            if headset.fill(frame_state, LEVELS[shown]):
                if not started:
                    started = True
                    print(f"Showing {color}.")
                if sweep is not None:
                    sweep.count_frame(now)
        if sweep is not None:
            sweep.stop()


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="display-sweep",
        description=__doc__.split("\n\n")[0],
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="keys while running:\n" + __doc__.split("reads single key presses:\n")[1],
    )
    parser.add_argument("--cycles", type=int, default=3, help="black/white pairs per sweep (default: 3)")
    parser.add_argument("--seconds", type=float, default=3, help="time per color (default: 3)")
    parser.add_argument("--settle", type=float, default=1,
                        help="seconds to ignore after each color change (default: 1)")
    parser.add_argument("--port", default=DEFAULT_PORT, help=f"board serial port (default: {DEFAULT_PORT})")
    parser.add_argument("--log", type=pathlib.Path, default=DEFAULT_LOG,
                        help="CSV file to append to (default: runs/sensor-readings.csv)")
    args = parser.parse_args()
    if args.cycles < 1:
        parser.error("--cycles must be at least 1")
    if args.seconds <= 0:
        parser.error("--seconds must be more than 0")
    if args.settle < 0:
        parser.error("--settle can't be negative")
    if args.settle >= args.seconds:
        parser.error("--settle must be shorter than --seconds")
    try:
        run(args)
    except (BoardNotFound, HeadsetUnavailable) as error:
        sys.exit(str(error))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
