"""Key reading that also understands Alt+arrows.

curses has no constant for Alt+Up/Down. Depending on the terminal they arrive as
a named key (terminfo kUP3/kDN3), as ESC followed by the arrow, or as the raw
sequence ESC [ 1 ; 3 A. read_key turns all of them into the ALT_* codes below.
"""

from __future__ import annotations

import curses

from .refocus import consume_redraw

ALT_UP = 0x10001
ALT_DOWN = 0x10002

_NAMED = {
    b"kUP3": ALT_UP,
    b"kDN3": ALT_DOWN,
    b"kUP2": curses.KEY_SR,
    b"kDN2": curses.KEY_SF,
}
_SEQUENCES = {
    "[1;3A": ALT_UP,
    "[1;3B": ALT_DOWN,
    "[1;2A": curses.KEY_SR,
    "[1;2B": curses.KEY_SF,
}


def decode_escape(rest: list[int]) -> int:
    """Map the keys that followed an ESC to one key code; plain ESC (27) if unknown."""
    if rest == [curses.KEY_UP]:
        return ALT_UP
    if rest == [curses.KEY_DOWN]:
        return ALT_DOWN
    text = "".join(chr(code) for code in rest if 0 <= code < 256)
    return _SEQUENCES.get(text, 27)


def read_key(screen: curses.window, wait_ms: int = -1) -> int:
    """Read one key; wait_ms is the usual curses timeout (-1 blocks)."""
    screen.timeout(wait_ms)
    key = screen.getch()
    if consume_redraw():
        # The plugin pane became visible again: repaint every cell on the next refresh.
        screen.clearok(True)
        if key == -1:
            return curses.KEY_RESIZE
    if key > 255:
        try:
            name = curses.keyname(key)
        except (curses.error, ValueError):
            name = b""
        return _NAMED.get(name, key)
    if key != 27:
        return key
    rest: list[int] = []
    screen.timeout(40)
    while len(rest) < 8:
        extra = screen.getch()
        if extra == -1:
            break
        rest.append(extra)
    screen.timeout(wait_ms)
    return decode_escape(rest)


# --- Comment editor keys -----------------------------------------------------
#
# The editor turns on the kitty keyboard protocol (flag 1) so Shift+Enter can be
# told apart from Enter. Under it Esc, Ctrl+letters and Shift+Enter arrive as
# CSI "codepoint;modifiers u". decode_editor_key maps every encoding to an action
# name and is pure, so it can be tested without a terminal.

KITTY_ENABLE = "\x1b[>1u"
KITTY_DISABLE = "\x1b[<u"

_SHIFT, _ALT, _CTRL = 1, 2, 4
_CTRL_LETTERS = {"s": "save", "u": "clear_line", "j": "newline"}
_ARROWS = {"A": "up", "B": "down", "C": "right", "D": "left"}
_NAMED_ACTIONS = {
    b"kLFT5": "word_left",
    b"kRIT5": "word_right",
    b"kLFT3": "word_left",
    b"kRIT3": "word_right",
}
_PLAIN_ACTIONS = {
    "\x13": "save",
    "\x15": "clear_line",
    "\n": "newline",  # Ctrl+J (Enter is "\r" because the editor turns nl() off)
    "\r": "save",
    curses.KEY_ENTER: "save",
    "\b": "backspace",
    "\x7f": "backspace",
    curses.KEY_BACKSPACE: "backspace",
    curses.KEY_LEFT: "left",
    curses.KEY_RIGHT: "right",
    curses.KEY_UP: "up",
    curses.KEY_DOWN: "down",
}


def _decode_csi(body: str) -> str:
    """Action for the CSI sequence ESC [ body (body ends with its final byte)."""
    params, final = body[:-1], body[-1:]
    fields = params.split(";")
    try:
        first = int(fields[0]) if fields[0] else 1
        mods = (int(fields[1].split(":")[0]) if len(fields) > 1 and fields[1] else 1) - 1
    except ValueError:
        return "ignore"
    if mods < 0:
        return "ignore"
    if final in _ARROWS:
        name = _ARROWS[final]
        if final in "CD" and mods & (_CTRL | _ALT):
            return "word_left" if final == "D" else "word_right"
        return name if mods == 0 else "ignore"
    if final != "u":
        return "ignore"
    if first == 27:
        return "cancel"
    if first == 13:
        return "newline" if mods & (_SHIFT | _ALT) else "save"
    if first == 127:
        return "backspace" if mods == 0 else "ignore"
    if mods == _ALT and first in (98, 102):  # Option+Left/Right: Alt+b / Alt+f
        return "word_left" if first == 98 else "word_right"
    if mods & _CTRL and not mods & ~_CTRL and 0 <= first < 128:
        return _CTRL_LETTERS.get(chr(first).lower(), "ignore")
    return "ignore"


def decode_editor_key(key: str | int, rest: list[str | int] | tuple = (), name: bytes = b"") -> str | None:
    """Map a key from get_wch (plus what followed an ESC) to an editor action.

    Returns "save", "cancel", "newline", "clear_line", "backspace", "left", "right",
    "up", "down", "word_left", "word_right", "ignore", or None when the key is not
    special (printable text, which the caller inserts). `name` is curses.keyname of an
    integer key (e.g. b"kLFT5").
    """
    rest = list(rest)
    if key == curses.KEY_MOUSE:
        return "mouse"
    if key != "\x1b":
        if isinstance(key, int) and name in _NAMED_ACTIONS:
            return _NAMED_ACTIONS[name]
        return _PLAIN_ACTIONS.get(key)
    if not rest:
        return "cancel"
    head = rest[0]
    if rest == [curses.KEY_LEFT]:
        return "word_left"
    if rest == [curses.KEY_RIGHT]:
        return "word_right"
    if head == "[":
        body = "".join(c for c in rest[1:] if isinstance(c, str))
        return _decode_csi(body) if body and 0x40 <= ord(body[-1]) <= 0x7E else "ignore"
    if rest == ["\r"] or rest == ["\n"]:
        return "newline"  # Option/Alt+Enter
    if rest == ["b"]:
        return "word_left"
    if rest == ["f"]:
        return "word_right"
    if head == "\x1b":
        return "cancel"
    return "ignore"


def read_editor_key(screen: curses.window) -> str | None:
    """Block for one editor key and return its action, or the text to insert.

    Returns an action name (see decode_editor_key, always longer than one
    character) or a single printable character to insert.
    """
    key = screen.get_wch()
    name = b""
    if isinstance(key, int) and key > 255:
        try:
            name = curses.keyname(key)
        except (curses.error, ValueError):
            name = b""
    rest: list[str | int] = []
    if key == "\x1b":
        screen.timeout(40)
        try:
            while len(rest) < 24:
                try:
                    extra = screen.get_wch()
                except curses.error:
                    break
                rest.append(extra)
                if len(rest) == 1 and extra not in ("[", "O"):
                    break
                if extra == "O" and len(rest) == 1:
                    continue
                if len(rest) > 1 and rest[0] == "O":
                    break
                if len(rest) > 1 and isinstance(extra, str) and 0x40 <= ord(extra) <= 0x7E:
                    break
            if rest == ["[", "M"]:
                # Legacy X10 mouse report (ESC [ M + 3 bytes) that ncurses did not parse:
                # drop its payload so the bytes are never read as text or as a cancel.
                for _ in range(3):
                    try:
                        screen.get_wch()
                    except curses.error:
                        break
                return "ignore"
        finally:
            screen.timeout(-1)
    action = decode_editor_key(key, rest, name)
    if action is None:
        if isinstance(key, str) and key.isprintable():
            return key
        return "ignore"
    return action
