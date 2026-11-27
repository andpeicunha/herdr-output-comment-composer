import curses
import os
import unittest
from unittest import mock

from occ import mouse, settings
from occ.mouse import classify_mouse, click_action, edit_click_action, row_to_line

ROWS = [
    ("line", 0, "a"),
    ("continuation", 0, "a2"),
    ("spacer", 0, ""),
    ("line", 1, "b"),
    ("comment", 1, "c"),
]


class RowToLineTest(unittest.TestCase):
    def test_maps_rows_without_scroll(self):
        self.assertEqual(row_to_line(3, 0, 10, ROWS), 0)
        self.assertEqual(row_to_line(4, 0, 10, ROWS), 0)
        self.assertEqual(row_to_line(6, 0, 10, ROWS), 1)
        self.assertEqual(row_to_line(7, 0, 10, ROWS), 1)

    def test_scroll_offset(self):
        self.assertEqual(row_to_line(3, 3, 2, ROWS), 1)

    def test_spacer_and_out_of_range_ignored(self):
        self.assertIsNone(row_to_line(5, 0, 10, ROWS))  # spacer
        self.assertIsNone(row_to_line(2, 0, 10, ROWS))  # header
        self.assertIsNone(row_to_line(0, 0, 10, ROWS))
        self.assertIsNone(row_to_line(13, 0, 10, ROWS))  # footer area
        self.assertIsNone(row_to_line(8, 0, 10, ROWS))  # past the rows
        self.assertIsNone(row_to_line(5, 3, 2, ROWS))  # beyond available


class ClickActionTest(unittest.TestCase):
    def test_left_click_on_current_line_only_moves(self):
        self.assertEqual(click_action("click", 4), "move")

    def test_left_click_on_other_line_moves(self):
        self.assertEqual(click_action("click", 2), "move")

    def test_right_click_opens_mapped_line(self):
        # Row 6 maps to line 1 with the cursor on line 0: the mapped line opens.
        target = row_to_line(6, 0, 10, ROWS)
        self.assertEqual(target, 1)
        self.assertEqual(click_action("right", target), "open")

    def test_right_click_outside_content_ignored(self):
        # Header row, spacer row and footer rows map to no line.
        for y in (0, 2, 5, 13):
            self.assertEqual(click_action("right", row_to_line(y, 0, 10, ROWS)), "ignore")

    def test_no_target_ignored(self):
        self.assertEqual(click_action("click", None), "ignore")
        self.assertEqual(click_action("right", None), "ignore")


class ModifiedClickTest(unittest.TestCase):
    def test_ctrl_left_click_opens_mapped_line(self):
        bstate = curses.BUTTON1_PRESSED | curses.BUTTON_CTRL
        kind = classify_mouse(bstate)
        self.assertEqual(kind, "modified_click")
        self.assertEqual(click_action(kind, row_to_line(6, 0, 10, ROWS)), "open")

    def test_alt_left_click_opens_mapped_line(self):
        bstate = curses.BUTTON1_PRESSED | curses.BUTTON_ALT
        kind = classify_mouse(bstate)
        self.assertEqual(kind, "modified_click")
        self.assertEqual(click_action(kind, row_to_line(6, 0, 10, ROWS)), "open")

    def test_plain_left_click_only_moves(self):
        for bstate in (curses.BUTTON1_PRESSED, curses.BUTTON1_CLICKED):
            kind = classify_mouse(bstate)
            self.assertEqual(kind, "click")
            self.assertEqual(click_action(kind, row_to_line(6, 0, 10, ROWS)), "move")

    def test_modified_click_release_event_does_not_reopen(self):
        # The CLICKED event for a modified click must not open the editor a second time.
        for modifier in (curses.BUTTON_CTRL, curses.BUTTON_ALT):
            self.assertIsNone(classify_mouse(curses.BUTTON1_CLICKED | modifier))

    def test_modifier_on_non_left_button_is_not_a_comment(self):
        self.assertIsNone(classify_mouse(curses.BUTTON_CTRL))
        self.assertEqual(classify_mouse(curses.BUTTON3_PRESSED | curses.BUTTON_CTRL), "right")

    def test_shift_left_click_only_moves(self):
        # Shift is not a comment modifier (terminals use it to select text).
        self.assertEqual(classify_mouse(curses.BUTTON1_PRESSED | curses.BUTTON_SHIFT), "click")


class EditingClickTest(unittest.TestCase):
    def test_modified_click_on_content_line_opens_it(self):
        for kind in ("modified_click", "right"):
            self.assertEqual(edit_click_action(kind, row_to_line(6, 0, 10, ROWS)), "open")

    def test_plain_click_wheel_and_out_of_content_are_ignored(self):
        target = row_to_line(6, 0, 10, ROWS)
        for kind in ("click", "wheel_up", "wheel_down"):
            self.assertEqual(edit_click_action(kind, target), "ignore")
        for y in (0, 2, 5, 13):  # header, spacer, comment box / footer rows
            self.assertEqual(edit_click_action("modified_click", row_to_line(y, 0, 10, ROWS)), "ignore")

    def test_modified_click_on_plain_click_event_bits(self):
        # Ctrl+click as the editor sees it: modifier bit plus press, mapped to a line.
        kind = classify_mouse(curses.BUTTON1_PRESSED | curses.BUTTON_CTRL)
        self.assertEqual(edit_click_action(kind, row_to_line(4, 0, 10, ROWS)), "open")
        kind = classify_mouse(curses.BUTTON1_PRESSED)
        self.assertEqual(edit_click_action(kind, row_to_line(4, 0, 10, ROWS)), "ignore")


class ClassifyTest(unittest.TestCase):
    def test_states(self):
        self.assertEqual(classify_mouse(curses.BUTTON1_CLICKED), "click")
        self.assertEqual(classify_mouse(curses.BUTTON1_PRESSED), "click")
        self.assertEqual(classify_mouse(curses.BUTTON3_PRESSED), "right")
        self.assertEqual(classify_mouse(curses.BUTTON3_CLICKED), "right")
        self.assertEqual(classify_mouse(curses.BUTTON4_PRESSED), "wheel_up")
        self.assertEqual(classify_mouse(mouse._WHEEL_DOWN), "wheel_down")
        self.assertIsNone(classify_mouse(0))


class WheelDownConstantTest(unittest.TestCase):
    def test_wheel_constants_classify(self):
        self.assertEqual(classify_mouse(mouse._WHEEL_DOWN), "wheel_down")
        self.assertEqual(classify_mouse(mouse._WHEEL_UP), "wheel_up")

    def test_wheel_down_uses_available_ncurses_name(self):
        expected = getattr(curses, "BUTTON5_PRESSED", None)
        if expected is None:
            expected = getattr(curses, "REPORT_MOUSE_POSITION", 0x8000000)
        self.assertEqual(mouse._WHEEL_DOWN, expected)


class MouseSettingTest(unittest.TestCase):
    def check(self, env, wsl):
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(
            settings, "running_on_wsl", return_value=wsl
        ):
            return settings.mouse_enabled()

    def test_default_on(self):
        self.assertTrue(self.check({}, False))

    def test_default_off_on_wsl(self):
        self.assertFalse(self.check({}, True))

    def test_explicit_values(self):
        self.assertFalse(self.check({"OCC_MOUSE": "off"}, False))
        self.assertTrue(self.check({"OCC_MOUSE": "on"}, True))

    def test_wsl_env_detected(self):
        with mock.patch.dict(os.environ, {"WSL_DISTRO_NAME": "Ubuntu"}, clear=True):
            self.assertTrue(settings.running_on_wsl())


if __name__ == "__main__":
    unittest.main()
