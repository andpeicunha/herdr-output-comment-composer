"""Mouse support for the review view: pure helpers plus the curses mask."""
from __future__ import annotations

import curses

# Rows above the transcript: top border, title bar, divider.
CONTENT_TOP = 3

_WHEEL_UP = getattr(curses, "BUTTON4_PRESSED", 0x10000)
# ncurses 6 (mouse v2) reports wheel-down as BUTTON5_PRESSED (0x200000). The macOS system
# ncurses 6.0 (mouse v1 ABI, used by Apple CLT python3) has no BUTTON5 name, and 0x200000 there
# is BUTTON4_DOUBLE_CLICKED, so wheel-down arrives as REPORT_MOUSE_POSITION (0x8000000).
_WHEEL_DOWN = (
    curses.BUTTON5_PRESSED
    if hasattr(curses, "BUTTON5_PRESSED")
    else getattr(curses, "REPORT_MOUSE_POSITION", 0x8000000)
)
_CLICK = (
    getattr(curses, "BUTTON1_PRESSED", 0x2)
    | getattr(curses, "BUTTON1_CLICKED", 0x4)
)
_RIGHT = getattr(curses, "BUTTON3_PRESSED", 0) | getattr(curses, "BUTTON3_CLICKED", 0)
# Only the press is requested: a right click also sends a CLICKED event on release, which
# would arrive after the editor closes and reopen it.
_RIGHT_MASK = getattr(curses, "BUTTON3_PRESSED", 0)
# Ctrl or Alt/Option + left click opens the comment. Herdr captures right click, so this is
# the path that reaches OCC. The modifier bits are requested in the mask so ncurses reports them.
_MODIFIERS = getattr(curses, "BUTTON_CTRL", 0) | getattr(curses, "BUTTON_ALT", 0)
_LEFT_PRESSED = getattr(curses, "BUTTON1_PRESSED", 0x2)


def row_to_line(
    y: int, top: int, available: int, rows: list[tuple[str, int, str]]
) -> int | None:
    """Visual line index under screen row ``y``, or None outside the content/spacers."""
    if not 0 <= y - CONTENT_TOP < available:
        return None
    index = top + y - CONTENT_TOP
    if not 0 <= index < len(rows):
        return None
    kind, line_index, _text = rows[index]
    return None if kind == "spacer" else line_index


def wheel_allowed(now: float, last: float | None, interval: float) -> bool:
    """True when a wheel event at ``now`` is at least ``interval`` seconds after the last accepted one."""
    return last is None or now - last >= interval


def click_action(kind: str, target: int | None) -> str:
    """"ignore", "move" or "open" for a click of ``kind`` on ``target`` (the line index).

    Left click moves the cursor. Right click, and Ctrl/Alt + left click, move it and open
    the comment editor.
    """
    if target is None:
        return "ignore"
    return "open" if kind in ("right", "modified_click") else "move"


def edit_click_action(kind: str, target: int | None) -> str:
    """"open" or "ignore" for a click while the comment box is open.

    Only a modified click (or right click) on a content line counts: it saves the open
    comment and opens the clicked line. Plain clicks, wheel and clicks outside the content
    never change the text or the cursor.
    """
    if target is None:
        return "ignore"
    return "open" if kind in ("right", "modified_click") else "ignore"


def classify_mouse(bstate: int) -> str | None:
    """"wheel_up", "wheel_down", "right", "modified_click", "click" or None for a button state."""
    if bstate & _WHEEL_UP:
        return "wheel_up"
    if bstate & _WHEEL_DOWN:
        return "wheel_down"
    if bstate & _RIGHT:
        return "right"
    # Checked before the plain click so a modified click never reads as a plain move.
    # Only the press opens: the CLICKED event for the same click is dropped, so the
    # editor is not reopened after it closes.
    if bstate & _MODIFIERS:
        return "modified_click" if bstate & _LEFT_PRESSED else None
    if bstate & _CLICK:
        return "click"
    return None


def set_mouse(on: bool) -> None:
    """Turn mouse reporting on or off; never raises (the terminal may lack support)."""
    try:
        if on:
            curses.mouseinterval(0)  # no click latency
            curses.mousemask(_CLICK | _RIGHT_MASK | _MODIFIERS | _WHEEL_UP | _WHEEL_DOWN)
        else:
            curses.mousemask(0)
    except curses.error:
        pass


def read_mouse() -> tuple[int, int, int] | None:
    """(x, y, bstate) of the pending mouse event; None when it cannot be read."""
    try:
        _id, x, y, _z, bstate = curses.getmouse()
    except curses.error:
        return None
    return x, y, bstate
