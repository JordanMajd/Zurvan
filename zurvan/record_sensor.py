"""Records the light sensor for one condition, such as covered or lit, and prints a summary.

Set up the condition first, then run this program. It records the board's sensor readings for a
few seconds and appends the summary to a CSV log, so that you can compare conditions afterward.
"""

import argparse
import pathlib
import sys

from zurvan.board import DEFAULT_PORT, BoardNotFound, open_board
from zurvan.sensor import DEFAULT_LOG, Summary, record, save


def main() -> None:
    parser = argparse.ArgumentParser(prog="record-sensor", description=__doc__.split("\n\n")[0])
    parser.add_argument("label", help="name for this condition, for example covered or flashlight")
    parser.add_argument("seconds", nargs="?", type=float, default=5, help="recording time (default: 5)")
    parser.add_argument("--port", default=DEFAULT_PORT, help=f"board serial port (default: {DEFAULT_PORT})")
    parser.add_argument("--log", type=pathlib.Path, default=DEFAULT_LOG,
                        help="CSV file to append to (default: runs/sensor-readings.csv)")
    args = parser.parse_args()
    if args.seconds <= 0:
        parser.error("seconds must be more than 0")

    try:
        with open_board(args.port) as ser:
            windows = record(ser, args.seconds)
    except BoardNotFound as error:
        sys.exit(str(error))
    if not windows:
        sys.exit("The board sent no sensor readings. Check the USB connection, then try again.")
    summary = Summary.of(args.label, args.seconds, windows)
    print(summary.line())
    if not save(args.log, [summary]):
        sys.exit(1)


if __name__ == "__main__":
    main()
