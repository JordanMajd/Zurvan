"""Records the light sensor for one condition, such as covered or lit, and prints a summary.

Set up the condition first, then run this script. It streams the board's `c` readings for a few
seconds and appends the summary to a CSV log, so that you can compare conditions afterward.
"""

import argparse
import pathlib
import time

from board import DEFAULT_LOG, DEFAULT_PORT, CheckStream, Summary, append_log, open_board


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("label", help="name for this condition, for example covered or flashlight")
    parser.add_argument("seconds", nargs="?", type=float, default=5, help="recording time (default: 5)")
    parser.add_argument("--port", default=DEFAULT_PORT, help=f"board serial port (default: {DEFAULT_PORT})")
    parser.add_argument("--log", type=pathlib.Path, default=DEFAULT_LOG, help="CSV file to append to")
    args = parser.parse_args()

    with open_board(args.port) as ser, CheckStream(ser) as stream:
        time.sleep(args.seconds)
    summary = Summary.of(args.label, args.seconds, stream.windows)
    append_log(args.log, [summary])
    print(summary.line())


if __name__ == "__main__":
    main()
