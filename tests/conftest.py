"""Shared fixtures for the hardware tests.

Tests that use the `board` fixture need a board running the Zurvan firmware. They're skipped
when the board's port can't be opened.
"""

import pytest

from zurvan import board as protocol
from zurvan.board import DEFAULT_PORT, BoardNotFound, open_board


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption("--port", default=DEFAULT_PORT, help=f"board serial port (default: {DEFAULT_PORT})")


@pytest.fixture(scope="session")
def board(request: pytest.FixtureRequest):
    """The board's open serial port. Restores the detection threshold after the tests."""
    port = request.config.getoption("--port")
    try:
        ser = open_board(port)
    except BoardNotFound:
        pytest.skip(f"No board on {port}.")
    with ser:
        original = protocol.info(ser).get("threshold")
        yield ser
        # 0 means the threshold was never set, and `h` accepts only 1 to 4095.
        if original and original != "0":
            protocol.command(ser, f"h {original}")
