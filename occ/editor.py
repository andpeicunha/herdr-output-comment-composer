"""The comment editor's text model."""
from __future__ import annotations


def _is_word(char: str) -> bool:
    return char.isalnum() or char == "_"


class TextBuffer:
    """Multi-line text with a cursor; the comment editor's pure editing model."""

    def __init__(self, text: str = "") -> None:
        self.lines = text.splitlines() or [""]
        self.row = len(self.lines) - 1
        self.col = len(self.lines[self.row])

    @property
    def text(self) -> str:
        return "\n".join(self.lines)

    def insert(self, text: str) -> None:
        line = self.lines[self.row]
        self.lines[self.row] = line[: self.col] + text + line[self.col :]
        self.col += len(text)

    def newline(self) -> None:
        line = self.lines[self.row]
        self.lines[self.row] = line[: self.col]
        self.lines.insert(self.row + 1, line[self.col :])
        self.row += 1
        self.col = 0

    def backspace(self) -> None:
        if self.col > 0:
            line = self.lines[self.row]
            self.lines[self.row] = line[: self.col - 1] + line[self.col :]
            self.col -= 1
        elif self.row > 0:
            previous_length = len(self.lines[self.row - 1])
            self.lines[self.row - 1] += self.lines.pop(self.row)
            self.row -= 1
            self.col = previous_length

    def clear_line(self) -> None:
        """Erase the whole current line (Ctrl+U)."""
        self.lines[self.row] = ""
        self.col = 0

    def move_left(self) -> None:
        if self.col > 0:
            self.col -= 1
        elif self.row > 0:
            self.row -= 1
            self.col = len(self.lines[self.row])

    def move_right(self) -> None:
        if self.col < len(self.lines[self.row]):
            self.col += 1
        elif self.row + 1 < len(self.lines):
            self.row += 1
            self.col = 0

    def move_word_left(self) -> None:
        """Readline-like: skip separators, then the word; crosses lines."""
        while True:
            line = self.lines[self.row]
            while self.col > 0 and not _is_word(line[self.col - 1]):
                self.col -= 1
            if self.col > 0:
                while self.col > 0 and _is_word(line[self.col - 1]):
                    self.col -= 1
                return
            if self.row == 0:
                return
            self.row -= 1
            self.col = len(self.lines[self.row])

    def move_word_right(self) -> None:
        """Readline-like: skip separators, then the word; crosses lines."""
        while True:
            line = self.lines[self.row]
            while self.col < len(line) and not _is_word(line[self.col]):
                self.col += 1
            if self.col < len(line):
                while self.col < len(line) and _is_word(line[self.col]):
                    self.col += 1
                return
            if self.row + 1 >= len(self.lines):
                return
            self.row += 1
            self.col = 0

    def move_up(self) -> None:
        if self.row > 0:
            self.row -= 1
            self.col = min(self.col, len(self.lines[self.row]))

    def move_down(self) -> None:
        if self.row + 1 < len(self.lines):
            self.row += 1
            self.col = min(self.col, len(self.lines[self.row]))


def needs_close_confirmation(comments: dict[int, str]) -> bool:
    """Closing loses every comment that was not sent yet, so it needs a confirmation."""
    return any(text.strip() for text in comments.values())


def needs_discard_confirmation(original: str, current: str) -> bool:
    return original.strip() != current.strip()
