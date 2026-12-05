"""Flashes the headset display when the board presses F13, and runs the board's timed trials.

The program keeps the headset in one OpenXR session until you quit. The headset shows dark gray.
When the board presses F13, the headset shows white for a moment. Right after the first white
frame is submitted to the runtime, the program sends the `S` byte to the board, which records
when it arrived and lights its submit LED. A camera that films the lens and that LED can then
time the flash.

There's no light sensor in this setup, so the program sets the board's threshold to 4095. Every
trial then runs its full 300 ms.

Run it in its own terminal window, because it reads single key presses:

  r  Run the trials.
  q  Quit.
"""

import argparse
import ctypes
import pathlib
import statistics
import sys
import time
from dataclasses import dataclass

import serial

from zurvan.board import DEFAULT_PORT, BoardNotFound, TrialRun, command, info, open_board
from zurvan.console import read_keys
from zurvan.headset import Headset, HeadsetUnavailable
from zurvan.runs import RUNS_DIR, new_run_path, write_rows

GRAY = 0.1
WHITE = 1.0
VK_F13 = 0x7C

# With no sensor, the highest threshold keeps the board's dark check passing.
NO_SENSOR_THRESHOLD = 4095

KEYS_HELP = "Keys: r run, q quit."


def f13_down() -> bool:
    return bool(ctypes.windll.user32.GetAsyncKeyState(VK_F13) & 0x8000)


@dataclass
class Flash:
    """A flash as the PC saw it: which trial it belongs to, when its first frame was submitted,
    and when the runtime predicted that frame would be displayed."""

    trial: int
    frame: int
    submit_pc_ns: int  # time.perf_counter_ns() right after xrEndFrame returned.
    predicted_display_time_ns: int  # The runtime's XrTime for the frame.


class Run:
    """One run of trials, and the flashes and frame timing the app saw during it."""

    def __init__(self, ser: serial.Serial, trials: int, setup: str):
        self.setup = setup
        self.trials = TrialRun(ser, trials).__enter__()
        self.flashes: list[Flash] = []
        self.frame_periods_ns: list[int] = []
        self._last_display_time: int | None = None
        self.reported = 0

    def current_trial(self) -> int:
        """The number of the trial in progress.

        The board prints a trial's row after it releases F13, at least 300 ms after the press and
        long after the flash, so the trial in progress is one more than the rows received.
        """
        return len(self.trials.trials) + 1

    def count_frame(self, predicted_display_time: int) -> None:
        if self._last_display_time is not None:
            self.frame_periods_ns.append(predicted_display_time - self._last_display_time)
        self._last_display_time = predicted_display_time

    def stop(self) -> None:
        """Stops the board's run, if it's still going, and waits for the current trial to end."""
        self.trials.__exit__(None, None, None)

    def frame_rate(self) -> float | None:
        periods = [p for p in self.frame_periods_ns if p > 0]
        return 1e9 / statistics.median(periods) if periods else None

    def rows(self) -> list[dict]:
        """Trial rows from the board, each joined with the flash recorded for the same trial."""
        flashes = {flash.trial: flash for flash in self.flashes}
        rows = []
        for trial in self.trials.trials:
            flash = flashes.get(trial.trial)
            rows.append({
                "trial": trial.trial,
                "press_us": trial.press_us,
                "submit_us": trial.submit_us if trial.submit_us is not None else "",
                "detect_us": trial.detect_us if trial.detect_us is not None else "",
                "timeout": int(trial.timeout),
                "frame": flash.frame if flash else "",
                "submit_pc_ns": flash.submit_pc_ns if flash else "",
                "predicted_display_time_ns": flash.predicted_display_time_ns if flash else "",
            })
        return rows

    def report(self, directory: pathlib.Path) -> None:
        """Prints a summary and saves the rows."""
        trials = self.trials.trials
        for error in self.trials.errors:
            print(f"The board stopped the run: {error}")
        trial_numbers = {t.trial for t in trials}
        flashed = {f.trial for f in self.flashes}
        missing_submit = sum(1 for t in trials if t.submit_us is None)
        rate = self.frame_rate()
        print(f"Trials: {len(trials)}. Without a flash: {len(trial_numbers - flashed)}. "
              f"Without S: {missing_submit}. Display: {f'{rate:.1f} Hz' if rate else 'unknown'}.")
        if not trials:
            print("No trials ran, so nothing was saved.")
            return
        path = new_run_path(self.setup, directory)
        try:
            write_rows(path, self.rows())
        except OSError as error:
            print(f"Couldn't save to {path}: {error.strerror or error}. The results above weren't saved.")
            return
        print(f"Saved {path}. You can stop the camera.")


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
                # Stop the board now, and keep drawing while the session ends. The run is saved
                # once the loop finishes.
                if current is not None:
                    current.trials.request_stop()
                headset.request_exit()
            else:
                keys.append(key)

    with open_board(args.port) as ser, Headset(on_poll) as headset:
        original_threshold = info(ser).get("threshold")
        command(ser, f"h {NO_SENSOR_THRESHOLD}")
        current: Run | None = None
        frame = 0
        was_down = False
        flash_until = 0.0
        flash_pending = False  # A flash started, and its first frame hasn't been drawn yet.
        send_on_submit = False  # The frame being drawn is a flash's first frame.

        def after_submit(frame_state) -> None:
            nonlocal send_on_submit
            if send_on_submit:
                submit_ns = time.perf_counter_ns()
                ser.write(b"S")
                send_on_submit = False
                if current is not None:
                    current.flashes.append(Flash(current.current_trial(), frame, submit_ns,
                                                 frame_state.predicted_display_time))
            if current is not None:
                current.count_frame(frame_state.predicted_display_time)

        try:
            print("Waiting for the headset. If nothing appears, cover its proximity sensor.")
            started = False
            for frame_state in headset.frames(after_submit):
                frame += 1
                now = time.monotonic()

                for key in keys if not quitting else []:
                    if current is not None:
                        print("Trials are running. Press q to stop them and quit.")
                    elif key == "r":
                        print(f"Running {args.trials} trials. Don't move the headset or the camera.")
                        current = Run(ser, args.trials, args.setup)
                    else:
                        print(KEYS_HELP)
                keys.clear()

                down = f13_down()
                if down and not was_down:
                    flash_until = now + args.flash_ms / 1000
                    flash_pending = True
                was_down = down
                white = now < flash_until

                if headset.fill(frame_state, WHITE if white else GRAY):
                    if not started:
                        started = True
                        print(f"Ready. Start the camera recording, then press r to run {args.trials} "
                              "trials. Press q to quit.")
                    if white and flash_pending:
                        send_on_submit = True
                        flash_pending = False

                # A finished run stops without waiting. A run cut short by q is stopped after the
                # loop, because stopping it waits for the board and would stall the headset.
                if current is not None:
                    done = len(current.trials.trials)
                    if done // 10 > current.reported // 10:
                        print(f"Trial {done} of {args.trials}")
                    current.reported = done
                    if current.trials.done.is_set():
                        current.stop()
                        current.report(args.runs_dir)
                        current = None
                        if not quitting:
                            print(KEYS_HELP)
        finally:
            # Also on Ctrl+C or an error: stop the board's run so it doesn't keep pressing F13,
            # save what it collected, and put the threshold back.
            if current is not None:
                current.stop()
                current.report(args.runs_dir)
            if original_threshold and original_threshold != "0":
                command(ser, f"h {original_threshold}")
            else:
                print(f"The board's threshold is now {NO_SENSOR_THRESHOLD}. Calibrate it before "
                      "you use a light sensor.")


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="test-app",
        description=__doc__.split("\n\n")[0],
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="keys while running:\n" + __doc__.split("reads single key presses:\n")[1],
    )
    parser.add_argument("--setup", required=True,
                        help="name of the connection setup being measured, for example vd-vdxr-hotspot")
    parser.add_argument("--trials", type=int, default=100, help="trials per run (default: 100)")
    parser.add_argument("--flash-ms", type=float, default=100, help="how long each flash lasts (default: 100)")
    parser.add_argument("--port", default=DEFAULT_PORT, help=f"board serial port (default: {DEFAULT_PORT})")
    parser.add_argument("--runs-dir", type=pathlib.Path, default=RUNS_DIR,
                        help="folder for run files (default: runs/)")
    args = parser.parse_args()
    if args.trials < 1:
        parser.error("--trials must be at least 1")
    if args.flash_ms <= 0:
        parser.error("--flash-ms must be more than 0")
    try:
        run(args)
    except (BoardNotFound, HeadsetUnavailable) as error:
        sys.exit(str(error))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
