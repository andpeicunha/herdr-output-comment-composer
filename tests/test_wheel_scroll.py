import unittest

from occ.layout import cursor_after_scroll, cursor_in_view, wheel_scroll

# Block 0 spans rows 0-1, block 1 is one row, block 2 spans rows 3-4 (after spacers).
ROWS = [
    ("line", 0, "a"),
    ("continuation", 0, "a2"),
    ("spacer", 0, ""),
    ("line", 1, "b"),
    ("spacer", 1, ""),
    ("line", 2, "c"),
    ("continuation", 2, "c2"),
    ("continuation", 2, "c3"),
]


class WheelScrollTest(unittest.TestCase):
    def test_moves_by_delta(self):
        self.assertEqual(wheel_scroll(2, 1, 20, 5), 3)
        self.assertEqual(wheel_scroll(2, -1, 20, 5), 1)

    def test_clamps_at_top(self):
        self.assertEqual(wheel_scroll(0, -1, 20, 5), 0)

    def test_clamps_at_bottom(self):
        self.assertEqual(wheel_scroll(15, 1, 20, 5), 15)
        self.assertEqual(wheel_scroll(14, 3, 20, 5), 15)

    def test_nothing_scrolls_when_everything_fits(self):
        self.assertEqual(wheel_scroll(0, 1, 4, 10), 0)
        self.assertEqual(wheel_scroll(0, 1, 10, 10), 0)


class CursorInViewTest(unittest.TestCase):
    def test_true_when_any_row_of_block_is_shown(self):
        self.assertTrue(cursor_in_view(ROWS, 1, 3, 0))  # only the continuation row of block 0

    def test_false_when_block_is_off_screen(self):
        self.assertFalse(cursor_in_view(ROWS, 3, 2, 0))

    def test_spacers_do_not_count(self):
        self.assertFalse(cursor_in_view(ROWS, 4, 1, 1))


class CursorAfterScrollTest(unittest.TestCase):
    def test_cursor_kept_when_still_visible(self):
        self.assertEqual(cursor_after_scroll(ROWS, 0, 4, 1, 1), 1)

    def test_scrolling_down_moves_to_first_block_shown(self):
        # Block 0 has scrolled out; view starts at block 1's start row.
        self.assertEqual(cursor_after_scroll(ROWS, 3, 3, 0, 1), 1)

    def test_scrolling_up_moves_to_last_block_shown(self):
        # Block 2 has scrolled out below; view ends at block 1's start row.
        self.assertEqual(cursor_after_scroll(ROWS, 0, 4, 2, -1), 1)

    def test_prefers_blocks_with_a_start_row(self):
        # Top row is a continuation of block 0; the first start row shown is block 1.
        self.assertEqual(cursor_after_scroll(ROWS, 1, 3, 2, 1), 1)

    def test_keeps_cursor_when_only_its_continuation_rows_are_shown(self):
        # Only block 2's continuation rows are on screen: the cursor stays on block 2.
        self.assertEqual(cursor_after_scroll(ROWS, 6, 2, 2, 1), 2)

    def test_falls_back_to_continuation_block_when_no_start_row_is_shown(self):
        self.assertEqual(cursor_after_scroll(ROWS, 6, 2, 0, 1), 2)
        self.assertEqual(cursor_after_scroll(ROWS, 6, 2, 0, -1), 2)

    def test_returns_cursor_when_nothing_is_shown(self):
        self.assertEqual(cursor_after_scroll(ROWS, 50, 3, 1, 1), 1)


if __name__ == "__main__":
    unittest.main()
