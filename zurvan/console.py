"""Single-key input from the terminal window, for programs that run while the headset shows
something."""

import msvcrt

# getwch() returns one of these before the code of a key that has no character, such as an arrow
# or a function key. The board's F13 presses arrive this way when the terminal has focus.
_SPECIAL_KEY_PREFIXES = ("\x00", "\xe0")


def read_keys() -> list[str]:
    """Returns the character keys pressed since the last call, in lower case, without waiting.

    Keys without a character, such as F13, are skipped.
    """
    keys = []
    while msvcrt.kbhit():
        key = msvcrt.getwch()
        if key in _SPECIAL_KEY_PREFIXES:
            msvcrt.getwch()
            continue
        keys.append(key.lower())
    return keys
