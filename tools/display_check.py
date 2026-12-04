"""Checks that the light sensor can tell a black headset display from a white one.

The script fills both eyes with solid black, then solid white, and repeats. While it does, it
records the board's sensor readings and compares the two colors. The colors fill the whole
view, so the result doesn't depend on where the headset faces.

It renders through the active OpenXR runtime, such as Virtual Desktop or Meta Link. Before you
run it, connect the headset, tape over its proximity sensor, and place the light sensor
against the left lens.
"""

import argparse
import pathlib
import statistics
import sys
import time

import xr
from OpenGL import GL
from xr.utils.gl import ContextObject
from xr.utils.gl.glfw_util import GLFWOffscreenContextProvider

from board import DEFAULT_LOG, DEFAULT_PORT, CheckStream, Summary, append_log, open_board

COLORS = {"black": 0.0, "white": 1.0}

# The firmware refuses a calibration with less contrast than this, in ADC counts.
MIN_CONTRAST = 20

# Seconds to wait for the headset to start showing frames, and for the runtime to end the session.
START_TIMEOUT = 30
EXIT_TIMEOUT = 5


def render(phases: list[str], seconds: float) -> list[tuple[str, float, float, int]]:
    """Shows each color for `seconds`. Returns (color, start, end, frames) per phase, in host time."""
    shown = []
    with ContextObject(
        context_provider=GLFWOffscreenContextProvider(),
        instance_create_info=xr.InstanceCreateInfo(
            enabled_extension_names=[xr.KHR_OPENGL_ENABLE_EXTENSION_NAME],
        ),
    ) as context:
        start = None
        exit_requested = None
        frames = [0] * len(phases)
        deadline = time.monotonic() + START_TIMEOUT

        # frame_loop() yields only while the session runs, so check the start deadline while it
        # polls for events too.
        poll_events = context.poll_xr_events

        def poll_with_deadline():
            poll_events()
            if start is None and time.monotonic() > deadline:
                context.exit_render_loop = True

        context.poll_xr_events = poll_with_deadline

        for frame_state in context.frame_loop():
            now = time.monotonic()
            if start is None:
                if frame_state.should_render:
                    start = now
                elif now > deadline:
                    break
            index = int((now - start) / seconds) if start is not None else 0
            if index >= len(phases):
                if exit_requested is None:
                    xr.request_exit_session(context.session)
                    exit_requested = now
                elif now - exit_requested > EXIT_TIMEOUT:
                    break
                index = len(phases) - 1
            level = COLORS[phases[index]]
            rendered = False
            for _ in context.view_loop(frame_state):
                GL.glClearColor(level, level, level, 1.0)
                GL.glClear(GL.GL_COLOR_BUFFER_BIT)
                rendered = True
            if rendered and exit_requested is None:
                frames[index] += 1
        if start is None:
            raise RuntimeError("The headset never started showing frames. Make sure it's connected and awake.")
        for i, color in enumerate(phases):
            shown.append((color, start + i * seconds, start + (i + 1) * seconds, frames[i]))
    return shown


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cycles", type=int, default=3, help="black/white pairs to show (default: 3)")
    parser.add_argument("--seconds", type=float, default=3, help="time per color (default: 3)")
    parser.add_argument("--settle", type=float, default=1,
                        help="seconds to ignore after each color change (default: 1)")
    parser.add_argument("--port", default=DEFAULT_PORT, help=f"board serial port (default: {DEFAULT_PORT})")
    parser.add_argument("--log", type=pathlib.Path, default=DEFAULT_LOG, help="CSV file to append to")
    args = parser.parse_args()
    if args.settle >= args.seconds:
        parser.error("--settle must be shorter than --seconds")

    phases = ["black", "white"] * args.cycles
    print(f"Showing black, then white, {args.seconds:g} s each. Cycles: {args.cycles}.")
    try:
        with open_board(args.port) as ser, CheckStream(ser) as stream:
            shown = render(phases, args.seconds)
    except xr.FormFactorUnavailableError:
        sys.exit("The headset isn't connected. Connect it through Virtual Desktop or Meta Link, "
                 "then try again.")
    except RuntimeError as error:
        sys.exit(str(error))

    by_color: dict[str, list] = {color: [] for color in COLORS}
    print("phase  color  frames  windows  peak  mean")
    for n, (color, start, end, frames) in enumerate(shown, 1):
        windows = [w for w in stream.windows if start + args.settle <= w.host_time < end]
        by_color[color].extend(windows)
        if windows:
            print(f"{n:5d}  {color:5}  {frames:6d}  {len(windows):7d}  "
                  f"{statistics.median(w.peak for w in windows):4.0f}  "
                  f"{statistics.median(w.mean for w in windows):5.1f}")
        else:
            print(f"{n:5d}  {color:5}  {frames:6d}  no sensor readings")

    summaries = [
        Summary.of(f"display-{color}", (args.seconds - args.settle) * args.cycles, windows)
        for color, windows in by_color.items()
    ]
    append_log(args.log, summaries)
    for summary in summaries:
        print(summary.line())

    black, white = summaries
    contrast = white.peak_median - black.peak_median
    verdict = "enough" if contrast >= MIN_CONTRAST else "not enough"
    print(f"White peak is {contrast:.0f} counts above black: {verdict} "
          f"(the firmware needs at least {MIN_CONTRAST}).")


if __name__ == "__main__":
    main()
