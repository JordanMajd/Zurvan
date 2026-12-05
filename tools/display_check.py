"""Shows solid black or white in the headset and measures the light sensor on demand.

The script keeps the headset in one OpenXR session until you quit, so you can set up the sensor
once and measure as many times as you need. A measurement alternates black and white, records the
board's sensor readings, and reports whether the difference is large enough for the firmware to
detect a flash.

The colors fill the whole view and stay locked to the headset, and the script keeps drawing when
the headset loses tracking, such as in a dark enclosure. It renders through the active OpenXR
runtime, such as Virtual Desktop or Meta Link.

Run it in its own terminal window, because it reads single key presses:

  b  Show black.
  w  Show white.
  m  Measure: alternate black and white and compare the sensor readings.
  q  Quit.
"""

import argparse
import msvcrt
import pathlib
import statistics
import sys
import time
from ctypes import POINTER, byref, cast

import xr
from OpenGL import GL
from xr.utils.gl import ContextObject
from xr.utils.gl.glfw_util import GLFWOffscreenContextProvider

from board import DEFAULT_LOG, DEFAULT_PORT, CheckStream, Summary, append_log, open_board

COLORS = {"black": 0.0, "white": 1.0}

# The firmware refuses a calibration with less contrast than this, in ADC counts.
MIN_CONTRAST = 20

# Seconds to wait for the runtime to end the session after you quit.
EXIT_TIMEOUT = 5

# Field of view to use if the runtime reports none, in radians from the view center.
FALLBACK_HALF_FOV = 0.8

KEYS_HELP = "Keys: b black, w white, m measure, q quit."


class Measurement:
    """Alternates black and white for a set time per color while recording the sensor."""

    def __init__(self, ser, cycles: int, seconds: float, settle: float):
        self.phases = ["black", "white"] * cycles
        self.seconds, self.settle = seconds, settle
        self.frames = [0] * len(self.phases)
        self.stream = CheckStream(ser).__enter__()
        self.start = time.monotonic()

    def color_at(self, now: float) -> str | None:
        """Returns the color to show now, or None when the measurement is over."""
        index = int((now - self.start) / self.seconds)
        return self.phases[index] if index < len(self.phases) else None

    def count_frame(self, now: float) -> None:
        index = int((now - self.start) / self.seconds)
        if index < len(self.frames):
            self.frames[index] += 1

    def cancel(self) -> None:
        self.stream.__exit__(None, None, None)

    def finish(self, log: pathlib.Path) -> None:
        self.stream.__exit__(None, None, None)
        by_color: dict[str, list] = {color: [] for color in COLORS}
        print("phase  color  frames  windows  peak  mean")
        for n, color in enumerate(self.phases):
            start = self.start + n * self.seconds
            windows = [w for w in self.stream.windows
                       if start + self.settle <= w.host_time < start + self.seconds]
            by_color[color].extend(windows)
            peak = f"{statistics.median(w.peak for w in windows):4.0f}" if windows else "   -"
            mean = f"{statistics.median(w.mean for w in windows):5.1f}" if windows else "    -"
            print(f"{n + 1:5d}  {color:5}  {self.frames[n]:6d}  {len(windows):7d}  {peak}  {mean}")
        if any(frames == 0 for frames in self.frames):
            print("Some colors weren't shown in the headset. Check that the display is on, then "
                  "measure again.")
        if not all(by_color.values()):
            print("The board sent no sensor readings. Check the USB connection, then measure again.")
            return
        seconds = (self.seconds - self.settle) * len(self.phases) / 2
        summaries = [Summary.of(f"display-{color}", seconds, windows) for color, windows in by_color.items()]
        append_log(log, summaries)
        for summary in summaries:
            print(summary.line())
        black, white = summaries
        contrast = white.peak_median - black.peak_median
        verdict = "enough" if contrast >= MIN_CONTRAST else "not enough"
        print(f"White peak is {contrast:.0f} counts above black: {verdict} "
              f"(the firmware needs at least {MIN_CONTRAST}).")


class Display:
    """Draws a solid color into each eye's swapchain, with or without valid tracking."""

    def __init__(self, context: ContextObject):
        self.context = context
        fallback = xr.Fovf(-FALLBACK_HALF_FOV, FALLBACK_HALF_FOV, FALLBACK_HALF_FOV, -FALLBACK_HALF_FOV)
        self.fovs = [fallback for _ in context.swapchains]

    def draw(self, frame_state, level: float) -> bool:
        """Draws one frame. Returns False if the runtime didn't want this frame drawn."""
        context = self.context
        if not frame_state.should_render:
            return False
        view_state, views = xr.locate_views(
            session=context.session,
            view_locate_info=xr.ViewLocateInfo(
                view_configuration_type=context.view_configuration_type,
                display_time=frame_state.predicted_display_time,
                space=context.space,
            ),
        )
        orientation_valid = view_state.view_state_flags & xr.VIEW_STATE_ORIENTATION_VALID_BIT
        layer = xr.CompositionLayerProjection(space=context.space)
        layer_views = tuple(xr.CompositionLayerProjectionView() for _ in views)
        for i, view in enumerate(views):
            # The space is the headset's own view space, so an identity pose keeps the image in
            # front of each eye when the runtime can't report one. Keep the last good field of
            # view for the same reason.
            if view.fov.angle_right > view.fov.angle_left and view.fov.angle_up > view.fov.angle_down:
                self.fovs[i] = view.fov
            swapchain = context.swapchains[i]
            image_index = xr.acquire_swapchain_image(swapchain.handle, xr.SwapchainImageAcquireInfo())
            xr.wait_swapchain_image(swapchain.handle, xr.SwapchainImageWaitInfo(timeout=xr.INFINITE_DURATION))
            layer_view = layer_views[i]
            layer_view.pose = view.pose if orientation_valid else xr.Posef()
            layer_view.fov = self.fovs[i]
            layer_view.sub_image.swapchain = swapchain.handle
            layer_view.sub_image.image_rect.offset[:] = [0, 0]
            layer_view.sub_image.image_rect.extent[:] = [swapchain.width, swapchain.height]
            image_ptr = context.swapchain_image_ptr_buffers[i][image_index]
            image = cast(image_ptr, POINTER(xr.SwapchainImageOpenGLKHR)).contents
            context.graphics.begin_frame(layer_view, image.image)
            GL.glClearColor(level, level, level, 1.0)
            GL.glClear(GL.GL_COLOR_BUFFER_BIT)
            context.graphics.end_frame()
            xr.release_swapchain_image(swapchain.handle, xr.SwapchainImageReleaseInfo())
        layer.views = layer_views
        context.render_layers.append(byref(layer))
        return True


def read_keys() -> list[str]:
    keys = []
    while msvcrt.kbhit():
        keys.append(msvcrt.getwch().lower())
    return keys


def run(args) -> None:
    with open_board(args.port) as ser, ContextObject(
        context_provider=GLFWOffscreenContextProvider(),
        instance_create_info=xr.InstanceCreateInfo(
            enabled_extension_names=[xr.KHR_OPENGL_ENABLE_EXTENSION_NAME],
        ),
        # View space follows the headset and exists even without tracking.
        reference_space_create_info=xr.ReferenceSpaceCreateInfo(
            reference_space_type=xr.ReferenceSpaceType.VIEW,
        ),
    ) as context:
        display = Display(context)
        color = "black"
        measurement: Measurement | None = None
        pending_keys: list[str] = []
        quit_time = None

        # frame_loop() yields only while the session runs. Read keys while it polls for events
        # too, so that q works even when the headset isn't showing the app.
        poll_events = context.poll_xr_events

        def poll_with_keys():
            nonlocal quit_time
            poll_events()
            for key in read_keys():
                if key == "q" and quit_time is None:
                    quit_time = time.monotonic()
                    print("Quitting...")
                    if context.session_is_running:
                        xr.request_exit_session(context.session)
                    else:
                        context.exit_render_loop = True
                else:
                    pending_keys.append(key)
            if quit_time is not None and time.monotonic() - quit_time > EXIT_TIMEOUT:
                context.exit_render_loop = True

        context.poll_xr_events = poll_with_keys

        print("Waiting for the headset. Put it on or cover its proximity sensor if nothing appears.")
        print(KEYS_HELP)
        started = False
        for frame_state in context.frame_loop():
            now = time.monotonic()
            for key in pending_keys:
                if quit_time is not None:
                    break
                if measurement is not None:
                    print("Wait for the measurement to finish, or press q to quit.")
                elif key in ("b", "w"):
                    color = "black" if key == "b" else "white"
                    print(f"Showing {color}.")
                elif key == "m":
                    total = args.seconds * 2 * args.cycles
                    print(f"Measuring for {total:g} seconds. Don't touch the sensor or its wires.")
                    measurement = Measurement(ser, args.cycles, args.seconds, args.settle)
                else:
                    print(KEYS_HELP)
            pending_keys.clear()

            shown = color
            if measurement is not None:
                if quit_time is not None:
                    measurement.cancel()
                    measurement = None
                elif (phase_color := measurement.color_at(now)) is None:
                    measurement.finish(args.log)
                    measurement = None
                    print(f"Showing {color}. {KEYS_HELP}")
                else:
                    shown = phase_color
            if display.draw(frame_state, COLORS[shown]):
                if not started:
                    started = True
                    print(f"Showing {color}.")
                if measurement is not None:
                    measurement.count_frame(now)
        if measurement is not None:
            measurement.cancel()


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Keys while running:\n" + __doc__.split("reads single key presses:\n")[1],
    )
    parser.add_argument("--cycles", type=int, default=3, help="black/white pairs per measurement (default: 3)")
    parser.add_argument("--seconds", type=float, default=3, help="time per color (default: 3)")
    parser.add_argument("--settle", type=float, default=1,
                        help="seconds to ignore after each color change (default: 1)")
    parser.add_argument("--port", default=DEFAULT_PORT, help=f"board serial port (default: {DEFAULT_PORT})")
    parser.add_argument("--log", type=pathlib.Path, default=DEFAULT_LOG, help="CSV file to append to")
    args = parser.parse_args()
    if args.settle >= args.seconds:
        parser.error("--settle must be shorter than --seconds")
    try:
        run(args)
    except xr.FormFactorUnavailableError:
        sys.exit("The headset isn't connected. Connect it through Virtual Desktop or Meta Link, "
                 "then try again.")
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
