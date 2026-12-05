"""An OpenXR session that stays open and draws into the headset, with or without tracking.

The session uses the active OpenXR runtime, such as Virtual Desktop or Meta Link, and renders
with OpenGL. It draws in view space, which follows the headset, so the image stays in front of
the eyes wherever the headset faces, including when it loses tracking in a dark enclosure.
"""

import time
from collections.abc import Callable, Iterator
from ctypes import POINTER, byref, cast

import xr
from OpenGL import GL
from xr.utils.gl import ContextObject
from xr.utils.gl.glfw_util import GLFWOffscreenContextProvider

# Seconds to wait for the runtime to end the session after an exit request.
EXIT_TIMEOUT = 5

# Field of view to use until the runtime reports one, in radians from the view center.
FALLBACK_HALF_FOV = 0.8


# Session states in which the app waits for, draws, and submits frames.
_DRAWING_STATES = (
    xr.SessionState.READY,
    xr.SessionState.SYNCHRONIZED,
    xr.SessionState.VISIBLE,
    xr.SessionState.FOCUSED,
)


class HeadsetUnavailable(Exception):
    """The OpenXR runtime has no headset connected."""


class Headset:
    """An OpenXR session for drawing into the headset.

    Use it as a context manager, then iterate over `frames()` and draw each frame, for example
    with `fill()`:

        with Headset() as headset:
            for frame_state in headset.frames():
                headset.fill(frame_state, 1.0)

    `frames()` yields only while the runtime runs the session. Pass `on_poll` to do work, such as
    reading keys, on every pass of the loop, including while the session waits.
    """

    def __init__(self, on_poll: Callable[[], None] | None = None):
        self._on_poll = on_poll
        self._context: ContextObject | None = None
        self._fovs: list[xr.Fovf] = []
        self._exit_requested_at: float | None = None

    def __enter__(self) -> "Headset":
        self._context = ContextObject(
            context_provider=GLFWOffscreenContextProvider(),
            instance_create_info=xr.InstanceCreateInfo(
                enabled_extension_names=[xr.KHR_OPENGL_ENABLE_EXTENSION_NAME],
            ),
            # View space follows the headset and exists without tracking. The default, stage
            # space, needs tracking.
            reference_space_create_info=xr.ReferenceSpaceCreateInfo(
                reference_space_type=xr.ReferenceSpaceType.VIEW,
            ),
        )
        try:
            self._context.__enter__()
        except xr.FormFactorUnavailableError as error:
            raise HeadsetUnavailable(
                "The headset isn't connected. Connect it through Virtual Desktop or Meta Link, "
                "then try again."
            ) from error
        except (xr.RuntimeUnavailableError, xr.RuntimeFailureError) as error:
            raise HeadsetUnavailable(
                "No VR runtime is available. Start Virtual Desktop Streamer or the Meta Quest Link "
                "app, set it as the active OpenXR runtime, then try again."
            ) from error
        except xr.XrException as error:
            raise HeadsetUnavailable(
                f"The VR runtime couldn't start a session ({error}). Restart Virtual Desktop or "
                "Meta Link, then try again."
            ) from error
        fallback = xr.Fovf(-FALLBACK_HALF_FOV, FALLBACK_HALF_FOV, FALLBACK_HALF_FOV, -FALLBACK_HALF_FOV)
        self._fovs = [fallback for _ in self._context.swapchains]
        self._context.poll_xr_events = self._poll(self._context.poll_xr_events)
        return self

    def __exit__(self, *exc) -> None:
        self._context.__exit__(*exc)

    @property
    def session_running(self) -> bool:
        return self._context.session_is_running

    def frames(
        self, after_submit: Callable[[xr.FrameState], None] | None = None
    ) -> Iterator[xr.FrameState]:
        """Yields the state of each frame to draw, until the session ends.

        Draw the frame before asking for the next one. If you don't draw it, the headset shows
        nothing for that frame.

        Args:
            after_submit: Called with the frame's state right after the frame is handed to the
                runtime with xrEndFrame, before the loop waits for the next frame. Use it for
                anything that must happen as soon as a frame is submitted.
        """
        # The same loop as pyopenxr's ContextObject.frame_loop(), which has no way to run code
        # between xrEndFrame and the next xrWaitFrame.
        context = self._context
        xr.attach_session_action_sets(
            session=context.session,
            attach_info=xr.SessionActionSetsAttachInfo(
                count_action_sets=len(context.action_sets),
                action_sets=(xr.ActionSet * len(context.action_sets))(*context.action_sets),
            ),
        )
        while True:
            context.exit_render_loop = False
            context.poll_xr_events()
            if context.exit_render_loop:
                break
            if not context.session_is_running or context.session_state not in _DRAWING_STATES:
                # xrWaitFrame isn't called, so nothing else paces the loop.
                time.sleep(0.25)
                continue
            frame_state = xr.wait_frame(context.session)
            xr.begin_frame(context.session)
            context.render_layers = []
            context.graphics.make_current()
            yield frame_state
            xr.end_frame(
                context.session,
                frame_end_info=xr.FrameEndInfo(
                    display_time=frame_state.predicted_display_time,
                    environment_blend_mode=context.environment_blend_mode,
                    layers=context.render_layers,
                ),
            )
            if after_submit:
                after_submit(frame_state)
            # pyopenxr clears any GL error the runtime left after xrEndFrame, which some runtimes
            # do. Clear it here too, so it isn't reported by a later GL call.
            GL.glGetError()

    def request_exit(self) -> None:
        """Asks the runtime to end the session. `frames()` stops once it has."""
        if self._exit_requested_at is not None:
            return
        self._exit_requested_at = time.monotonic()
        if self._context.session_is_running:
            xr.request_exit_session(self._context.session)

    def fill(self, frame_state: xr.FrameState, level: float) -> bool:
        """Fills both eyes with one gray level, from 0.0 (black) to 1.0 (white).

        Returns:
            False if the runtime didn't want this frame drawn, for example because the headset
            isn't showing the app. Otherwise True.
        """
        context = self._context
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
            # Without tracking, the runtime may report no pose or field of view. In view space an
            # identity pose still puts the image in front of the eye, and the last good field of
            # view still fits it.
            if view.fov.angle_right > view.fov.angle_left and view.fov.angle_up > view.fov.angle_down:
                self._fovs[i] = view.fov
            swapchain = context.swapchains[i]
            image_index = xr.acquire_swapchain_image(swapchain.handle, xr.SwapchainImageAcquireInfo())
            xr.wait_swapchain_image(swapchain.handle, xr.SwapchainImageWaitInfo(timeout=xr.INFINITE_DURATION))
            layer_view = layer_views[i]
            layer_view.pose = view.pose if orientation_valid else xr.Posef()
            layer_view.fov = self._fovs[i]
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

    def _poll(self, poll_events: Callable[[], None]) -> Callable[[], None]:
        """Wraps the context's event polling, which runs on every pass of the frame loop."""

        def poll() -> None:
            poll_events()
            if self._on_poll:
                self._on_poll()
            if self._exit_requested_at is not None and (
                not self._context.session_is_running
                or time.monotonic() - self._exit_requested_at > EXIT_TIMEOUT
            ):
                self._context.exit_render_loop = True

        return poll
