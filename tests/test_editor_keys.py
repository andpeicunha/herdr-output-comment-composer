import curses
import unittest

from occ.editor import TextBuffer
from occ.keys import decode_editor_key as d, read_editor_key


def buf(text, row, col):
    b = TextBuffer(text)
    b.row, b.col = row, col
    return b


class WordMovementTests(unittest.TestCase):
    def test_left_skips_separators_then_word(self):
        b = buf("foo  bar, baz", 0, 13)
        b.move_word_left()
        self.assertEqual(b.col, 10)
        b.move_word_left()
        self.assertEqual(b.col, 5)
        b.move_word_left()
        self.assertEqual(b.col, 0)
        b.move_word_left()
        self.assertEqual((b.row, b.col), (0, 0))

    def test_right_skips_separators_then_word(self):
        b = buf("foo  bar, baz", 0, 0)
        b.move_word_right()
        self.assertEqual(b.col, 3)
        b.move_word_right()
        self.assertEqual(b.col, 8)
        b.move_word_right()
        self.assertEqual(b.col, 13)
        b.move_word_right()
        self.assertEqual((b.row, b.col), (0, 13))

    def test_mid_word(self):
        b = buf("hello world", 0, 8)
        b.move_word_left()
        self.assertEqual(b.col, 6)
        b = buf("hello world", 0, 2)
        b.move_word_right()
        self.assertEqual(b.col, 5)

    def test_crosses_lines(self):
        b = buf("one\n  \ntwo", 2, 0)
        b.move_word_left()
        self.assertEqual((b.row, b.col), (0, 0))
        b.move_word_right()
        self.assertEqual((b.row, b.col), (0, 3))
        b.move_word_right()
        self.assertEqual((b.row, b.col), (2, 3))

    def test_empty_buffer_and_underscore(self):
        b = TextBuffer("")
        b.move_word_left()
        b.move_word_right()
        self.assertEqual((b.row, b.col), (0, 0))
        b = buf("a_b c", 0, 0)
        b.move_word_right()
        self.assertEqual(b.col, 3)


class DecodeTests(unittest.TestCase):
    def test_enter_variants(self):
        self.assertEqual(d("\r"), "save")
        self.assertEqual(d(curses.KEY_ENTER), "save")
        self.assertEqual(d("\x1b", list("[13u")), "save")
        self.assertEqual(d("\x13"), "save")

    def test_newline_variants(self):
        self.assertEqual(d("\x1b", list("[13;2u")), "newline")
        self.assertEqual(d("\x1b", ["\r"]), "newline")
        self.assertEqual(d("\n"), "newline")
        self.assertEqual(d("\x1b", list("[106;5u")), "newline")

    def test_escape(self):
        self.assertEqual(d("\x1b"), "cancel")
        self.assertEqual(d("\x1b", list("[27u")), "cancel")

    def test_ctrl_csi(self):
        self.assertEqual(d("\x1b", list("[115;5u")), "save")
        self.assertEqual(d("\x1b", list("[117;5u")), "clear_line")
        self.assertEqual(d("\x1b", list("[120;5u")), "ignore")

    def test_word_arrows(self):
        self.assertEqual(d(curses.KEY_LEFT + 1000, name=b"kLFT5"), "word_left")
        self.assertEqual(d(curses.KEY_RIGHT + 1000, name=b"kRIT5"), "word_right")
        self.assertEqual(d(curses.KEY_LEFT + 1000, name=b"kLFT3"), "word_left")
        self.assertEqual(d(curses.KEY_RIGHT + 1000, name=b"kRIT3"), "word_right")
        for seq, action in (
            ("[1;5D", "word_left"), ("[1;5C", "word_right"),
            ("[1;3D", "word_left"), ("[1;3C", "word_right"),
        ):
            self.assertEqual(d("\x1b", list(seq)), action)
        self.assertEqual(d("\x1b", ["b"]), "word_left")
        self.assertEqual(d("\x1b", ["f"]), "word_right")
        self.assertEqual(d("\x1b", [curses.KEY_LEFT]), "word_left")
        self.assertEqual(d("\x1b", [curses.KEY_RIGHT]), "word_right")

    def test_option_arrows_under_kitty_protocol(self):
        # Ghostty sends Option+Left/Right as Alt+b / Alt+f in kitty CSI-u encoding.
        self.assertEqual(d("\x1b", list("[98;3u")), "word_left")
        self.assertEqual(d("\x1b", list("[102;3u")), "word_right")
        self.assertEqual(d("\x1b", list("[98;5u")), "ignore")

    def test_plain_keys(self):
        self.assertEqual(d(curses.KEY_LEFT), "left")
        self.assertEqual(d("\x7f"), "backspace")
        self.assertEqual(d("\x15"), "clear_line")
        self.assertIsNone(d("a"))

    def test_unknown_sequences_are_ignored(self):
        for seq in ("[99;9u", "[200~", "[1;5Z", "[", "[1;", "x", "OP"):
            self.assertEqual(d("\x1b", list(seq)), "ignore", seq)

    def test_mouse_key_decodes_to_mouse(self):
        self.assertEqual(d(curses.KEY_MOUSE), "mouse")

    def test_raw_mouse_reports_are_ignored_not_cancel(self):
        # SGR report (ESC [ < b ; x ; y M/m) that reached the decoder unparsed.
        self.assertEqual(d("\x1b", list("[<0;10;5M")), "ignore")
        self.assertEqual(d("\x1b", list("[<0;10;5m")), "ignore")
        self.assertEqual(d("\x1b", list("[M")), "ignore")


class _FakeScreen:
    """Feeds queued keys to read_editor_key; get_wch raises curses.error when empty."""

    def __init__(self, keys):
        self.keys = list(keys)

    def timeout(self, _ms):
        pass

    def get_wch(self):
        if not self.keys:
            raise curses.error
        return self.keys.pop(0)


class ReadEditorKeyTests(unittest.TestCase):
    def test_legacy_mouse_report_payload_is_dropped(self):
        # ESC [ M then 3 payload bytes (here " ", "!", "x"); none may become text or cancel.
        screen = _FakeScreen(["\x1b", "[", "M", " ", "!", "x", "a"])
        self.assertEqual(read_editor_key(screen), "ignore")
        self.assertEqual(read_editor_key(screen), "a")

    def test_mouse_key_is_returned_as_action(self):
        self.assertEqual(read_editor_key(_FakeScreen([curses.KEY_MOUSE])), "mouse")


if __name__ == "__main__":
    unittest.main()
