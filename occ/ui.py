"""The curses user interface of the Output Comment Composer."""
from __future__ import annotations

import curses
import contextlib
import os
import termios
import time
import traceback

from herdr_shared_ui import (
    draw_heavy_frame, draw_title_bar, fill_row, initialize_colors, safe_addnstr,
)
from herdr_shared_ui.controls import Button, Modal
from herdr_shared_ui.mermaid import (
    extract_mermaid_source,
    prepare_mermaid_blocks,
    remap_mermaid_comments,
    show_mermaid_viewer,
)

from .editor import TextBuffer, needs_close_confirmation, needs_discard_confirmation
from .refocus import install_redraw_handler, register_pane, unregister_pane
from .keys import ALT_DOWN, ALT_UP, KITTY_DISABLE, KITTY_ENABLE, read_editor_key, read_key
from .mouse import (
    WHEEL_STEP, classify_mouse, click_action, edit_click_action, read_mouse, row_to_line,
    set_mouse,
)
from .help import COMPOSER_HELP, clamp_scroll, help_layout
from .herdr_io import copy_text_to_clipboard, fetch_snapshot, send_comments
from .layout import (
    COMMENT_PREFIX,
    build_display_rows,
    content_rows_available,
    cursor_after_scroll,
    cursor_in_view,
    editor_cursor_position,
    editor_visual_rows,
    page_target,
    scroll_position_label,
    scrollbar_thumb,
    selection_bounds,
    wheel_scroll,
)
from .markdown import (
    bold_segments,
    comment_preview,
    continues_run,
    expand_transcript_blocks,
    format_markdown_lines,
    is_code_frame,
    join_blocks,
    mark_inline_markup,
    split_code_comment,
    split_code_fences,
)
from .transcript import fetch_transcript, load_meta
from .settings import mouse_enabled, next_theme, save_theme, selected_theme


# Open comment box: top divider, three text rows, and the frame's bottom edge.
_COMMENT_BOX_HEIGHT = 5


_EDITOR_ACTIONS = {
    "newline": TextBuffer.newline,
    "backspace": TextBuffer.backspace,
    "clear_line": TextBuffer.clear_line,
    "left": TextBuffer.move_left,
    "right": TextBuffer.move_right,
    "up": TextBuffer.move_up,
    "down": TextBuffer.move_down,
    "word_left": TextBuffer.move_word_left,
    "word_right": TextBuffer.move_word_right,
}


def _write_tty(sequence: str) -> None:
    """Write a control sequence straight to the terminal, bypassing curses' buffer."""
    try:
        os.write(1, sequence.encode())
    except OSError:
        pass


class Composer:
    def __init__(self, source_pane: str, meta: dict[str, str] | None = None):
        self.lines = ["Loading snapshot…"]
        self.block_kinds = ["assistant"]
        self.block_starts = [True]
        # Code role per block ("", "fence", "code", "code_gap"); see split_code_fences.
        self.block_code = [""]
        self.source_pane = source_pane
        self.meta = meta or {}
        self.cursor = 0
        self.comments: dict[int, str] = {}
        self.selection_anchor: int | None = None
        self.comment_spans: dict[int, int] = {}
        self.span_end: int | None = None
        self.status = ""
        self.sent = False
        self.colors: dict[str, int] = {}
        self.theme = selected_theme()
        # Typing state for the open comment box; None while it is closed.
        self.editor: TextBuffer | None = None
        self.edit_top = 0
        # Layout from the last draw, used to page by screen rows.
        self.display_rows: list[tuple[str, int, str]] = []
        self.visible_rows = 1
        self.top = 0
        # Viewport top set by the wheel; None means the view centres on the cursor.
        self.scroll_top: int | None = None
        self.mouse = mouse_enabled()
        self.mermaid_cursor_targets: list[int] = []

    def run(self, screen: curses.window) -> None:
        curses.curs_set(0)
        screen.keypad(True)
        self.mouse_on(True)
        self.setup_colors()
        self.draw_loading(screen)
        started = time.perf_counter()
        transcript = fetch_transcript(self.meta)
        if transcript:
            expanded = expand_transcript_blocks(transcript)
            self.block_kinds = [kind for kind, _text, _start, _code in expanded]
            self.lines = [text for _kind, text, _start, _code in expanded]
            self.block_starts = [start for _kind, _text, start, _code in expanded]
            self.block_code = [code for _kind, _text, _start, code in expanded]
            source = "transcript"
        else:
            snapshot = split_code_fences(fetch_snapshot(self.source_pane))
            self.lines = [text for text, _code in snapshot]
            self.block_code = [code for _text, code in snapshot]
            self.block_kinds = ["assistant"] * len(self.lines)
            self.block_starts = [index == 0 for index in range(len(self.lines))]
            source = "pane fallback"
        self.cursor = max(0, len(self.lines) - 1)
        self.status = (
            f"Loaded {len(self.lines)} blocks from {source} "
            f"in {time.perf_counter() - started:.2f}s"
        )
        while True:
            self.draw(screen)
            key = read_key(screen)
            if key == curses.KEY_MOUSE:
                self.handle_mouse(screen)
                continue
            # Keyboard input recentres the view on the cursor, as before the wheel scrolled it.
            self.scroll_top = None
            if key in (ord("q"), 27):
                with self.mouse_paused():
                    closing = self.request_close(screen, escape=key == 27)
                if closing:
                    return
                continue
            if key in (curses.KEY_SR, curses.KEY_SF):
                self.extend_selection(-1 if key == curses.KEY_SR else 1)
            elif key in (curses.KEY_UP, ord("k")):
                self.clear_selection()
                self.cursor = max(0, self.cursor - 1)
            elif key in (curses.KEY_DOWN, ord("j")):
                self.clear_selection()
                self.cursor = min(len(self.lines) - 1, self.cursor + 1)
            elif key in (
                ALT_UP,
                ALT_DOWN,
                curses.KEY_PPAGE,
                curses.KEY_NPAGE,
                ord("u"),
                ord("d"),
            ):
                # Alt+arrows, PgUp/PgDn and u/d move half a screen.
                self.clear_selection()
                page = max(1, self.visible_rows // 2)
                if key in (ALT_UP, curses.KEY_PPAGE, ord("u")):
                    page = -page
                visual_cursor = self.mermaid_cursor_targets[self.cursor]
                self.cursor = page_target(self.display_rows, visual_cursor, page)
            elif key == ord("g"):
                self.cursor = 0
            elif key == ord("G"):
                self.cursor = len(self.lines) - 1
            elif key == ord("c"):
                self.open_comment(screen)
            elif key == ord("y"):
                self.copy_selection()
            elif key == ord("t"):
                self.cycle_theme()
            elif key == ord("m"):
                source = extract_mermaid_source(self.lines, self.block_code, self.cursor)
                if source is None:
                    self.status = "Current block is not inside a Mermaid diagram"
                else:
                    height, width = screen.getmaxyx()
                    with self.mouse_paused():
                        show_mermaid_viewer(
                            screen,
                            source,
                            width=max(1, width - 4),
                            style={
                                "border": self.style("pane_border"),
                                "title": self.style("pane_title"),
                                "muted": self.style("muted"),
                            },
                        )
            elif key == ord("?"):
                with self.mouse_paused():
                    self.show_help(screen)
            elif key == ord("s"):
                with self.mouse_paused():
                    sent = self.submit(screen)
                if sent:
                    return

    def mouse_on(self, on: bool) -> None:
        if self.mouse:
            set_mouse(on)

    @contextlib.contextmanager
    def mouse_paused(self):
        """Mouse reporting off (editor, modals); back on afterwards."""
        self.mouse_on(False)
        try:
            yield
        finally:
            self.mouse_on(True)

    def handle_mouse(self, screen: curses.window) -> None:
        event = read_mouse()
        if event is None or not self.mouse:
            return
        _x, y, bstate = event
        kind = classify_mouse(bstate)
        if kind in ("wheel_up", "wheel_down"):
            self.clear_selection()
            step = -WHEEL_STEP if kind == "wheel_up" else WHEEL_STEP
            new_top = wheel_scroll(self.top, step, len(self.display_rows), self.visible_rows)
            self.scroll_top = new_top
            visual = self.mermaid_cursor_targets[self.cursor]
            moved = cursor_after_scroll(self.display_rows, new_top, self.visible_rows, visual, step)
            if moved != visual:
                self.cursor = self.cursor_for_visual(moved)
            return
        # Clicks recentre the view on the cursor, as they did before the wheel scrolled it.
        self.scroll_top = None
        if kind not in ("click", "right", "modified_click"):
            return
        # Map the row with the layout on screen now, before the cursor moves.
        visual = row_to_line(y, self.top, self.visible_rows, self.display_rows)
        target = None if visual is None else self.cursor_for_visual(visual)
        action = click_action(kind, target)
        if action == "ignore":
            return
        self.clear_selection()
        self.cursor = target
        if action == "open":
            self.open_comment(screen)

    def cursor_for_visual(self, visual: int) -> int:
        """Block index whose visual (Mermaid-remapped) line is ``visual``."""
        return next(
            (i for i, t in enumerate(self.mermaid_cursor_targets) if t == visual),
            min(visual, len(self.lines) - 1),
        )

    @property
    def has_selection(self) -> bool:
        return self.selection_anchor is not None

    def clear_selection(self) -> bool:
        """Drop the selection; return True when there was one."""
        had_selection = self.has_selection
        self.selection_anchor = None
        return had_selection

    def copy_selection(self) -> None:
        """Copy the selected blocks (or the current one) and end the selection."""
        start, end = self.current_selection()
        copy_text_to_clipboard(join_blocks(self.lines, self.block_code, start, end))
        self.selection_anchor = None
        self.status = f"Copied {end - start + 1} block(s)"

    def request_close(self, screen: curses.window, escape: bool) -> bool:
        """Return True when the composer should close.

        Esc first ends a selection; closing then asks first when comments are unsent.
        """
        if escape and self.clear_selection():
            return False
        if not needs_close_confirmation(self.comments):
            return True
        return self.confirm_close(screen)

    def current_selection(self) -> tuple[int, int]:
        return selection_bounds(self.cursor, self.selection_anchor, None)

    def extend_selection(self, step: int) -> None:
        """Shift+arrow: start a selection on this block, then grow it with the cursor."""
        if self.selection_anchor is None:
            self.selection_anchor = self.cursor
        self.cursor = min(max(0, self.cursor + step), len(self.lines) - 1)
        start, end = self.current_selection()
        self.status = f"Selected {end - start + 1} block(s) · c comment · y copy · Esc clears"

    def setup_colors(self) -> None:
        color_count = getattr(curses, "COLORS", 0)
        self.colors = initialize_colors(curses, {
            "prompt": (curses.COLOR_WHITE, -1),
            "tool": (245 if color_count >= 256 else curses.COLOR_BLUE, -1),
            "comment_badge": (curses.COLOR_BLACK, curses.COLOR_YELLOW),
        }, theme=self.theme)

    def cycle_theme(self) -> None:
        self.theme = next_theme(self.theme)
        self.setup_colors()
        self.status = f"Theme: {self.theme}" if save_theme(self.theme) else f"Theme: {self.theme} (not saved)"

    def style(self, name: str, fallback: int = 0) -> int:
        return self.colors.get(name, fallback)

    def draw_loading(self, screen: curses.window) -> None:
        screen.erase()
        height, width = screen.getmaxyx()
        border_attr = self.style("pane_border", curses.A_BOLD) | curses.A_BOLD
        self.draw_frame(screen, border_attr)
        safe_addnstr(screen, 1, 1, " Output Comment Composer ", width - 2, self.style("muted"))
        message = "Loading snapshot…"
        x = max(0, (width - len(message)) // 2)
        safe_addnstr(screen, max(1, height // 2), x, message, width - x - 1, curses.A_BOLD)
        screen.refresh()

    def draw(self, screen: curses.window) -> None:
        screen.erase()
        height, width = screen.getmaxyx()
        box_height = _COMMENT_BOX_HEIGHT if self.editor is not None else 0
        viewer_height = height - box_height
        if viewer_height < 8 or width < 30:
            safe_addnstr(screen, 0, 0, "Pane too small", width - 1, curses.A_BOLD)
            screen.refresh()
            return

        # While typing, the comment box's divider closes the viewer instead of the frame.
        inner_bottom = viewer_height - 1 if box_height else height - 2
        inner_width = width - 2
        border_attr = self.style("pane_border", curses.A_BOLD) | curses.A_BOLD
        self.draw_frame(screen, border_attr)

        markdown, rows = self.layout_rows(max(1, width - 6))
        visual_cursor = self.mermaid_cursor_targets[self.cursor]
        selected_row = next(
            index
            for index, (kind, line_index, _) in enumerate(rows)
            if kind == "line" and line_index == visual_cursor
        )
        available = content_rows_available(height, box_height)
        self.display_rows = rows
        self.visible_rows = available
        if self.scroll_top is not None and cursor_in_view(
            rows, self.scroll_top, available, visual_cursor
        ):
            top = self.scroll_top
        else:
            self.scroll_top = None
            top = max(0, selected_row - available // 2)
        top = min(max(0, top), max(0, len(rows) - available))
        self.top = top

        self.draw_header(screen, len(rows), available, top, inner_width)
        self.draw_scrollbar(screen, len(rows), available, top, border_attr)
        self.draw_rows(screen, markdown, rows, top, available, inner_width)
        self.draw_footer(screen, inner_bottom, inner_width)
        if box_height:
            self.draw_comment_box(screen, viewer_height, border_attr)
        screen.refresh()

    def draw_frame(self, screen: curses.window, border_attr: int) -> None:
        """Bright frame and filled title bar for the open pane."""
        width = screen.getmaxyx()[1]
        draw_heavy_frame(screen, border_attr)
        title_attr = self.style("pane_title", curses.A_REVERSE) | curses.A_BOLD
        badge = " ✎ COMMENTS "
        open_label = " PANE ABERTA "
        if width < len(badge) + len(open_label) + 6:
            open_label = ""
        draw_title_bar(screen, badge, title_attr, open_label)
        safe_addnstr(screen, 2, 1, "─" * (width - 2), width - 2, self.style("muted"))

    def layout_rows(
        self, content_width: int
    ) -> tuple[list[tuple[str, str]], list[tuple[str, int, str]]]:
        """Format every block and wrap it into display rows."""
        display_lines, display_code, hidden, cursor_targets = prepare_mermaid_blocks(
            self.lines, self.block_code, content_width
        )
        self.mermaid_cursor_targets = cursor_targets
        markdown = format_markdown_lines(display_lines, content_width, display_code)
        rendered_blocks = []
        for index, (text, _kind) in enumerate(markdown):
            block_kind = self.block_kinds[index]
            # Assistant blocks and code lines keep the formatted text.
            if block_kind == "tool":
                text = self.lines[index]
            elif block_kind == "user" and not display_code[index]:
                text = mark_inline_markup(self.lines[index])
            rendered_blocks.append(text)
        compact_after = {
            index
            for index in range(len(markdown) - 1)
            if (
                markdown[index][1] == "bullet"
                and markdown[index + 1][1] == "bullet"
                and not self.block_starts[index + 1]
            )
            or continues_run(display_code[index], display_code[index + 1])
            or display_code[index].startswith("mermaid_")
            and display_code[index + 1].startswith("mermaid_")
            and display_code[index + 1] != "mermaid_tail"
        }
        rows = build_display_rows(
            rendered_blocks,
            remap_mermaid_comments(self.displayed_comments(), cursor_targets),
            width=content_width,
            spacing=True,
            compact_after=compact_after,
            no_wrap={
                index
                for index, (_text, kind) in enumerate(markdown)
                if kind in ("table", "record") and self.block_kinds[index] == "assistant"
            },
            preserve_space={index for index, (_text, kind) in enumerate(markdown) if kind == "code"},
            hidden=hidden,
        )
        return markdown, rows

    def draw_header(
        self, screen: curses.window, total_rows: int, available: int, top: int, inner_width: int
    ) -> None:
        position = f"block {self.cursor + 1}/{len(self.lines)}"
        if self.has_selection:
            start, end = self.current_selection()
            count = end - start + 1
            position += f" · {count} selected (Esc clears)"
        scroll_label = scroll_position_label(total_rows, available, top)
        if scroll_label:
            position += f" · {scroll_label}"
        meta = f" source {self.source_pane}  ·  {len(self.comments)} comment(s)  ·  {position} "
        safe_addnstr(screen, 1, 1, meta, inner_width, self.style("muted"))

    def draw_scrollbar(
        self, screen: curses.window, total_rows: int, available: int, top: int, border_attr: int
    ) -> None:
        """Scrollbar in the free column just inside the right frame edge."""
        thumb = scrollbar_thumb(total_rows, available, top)
        if thumb is None:
            return
        x = screen.getmaxyx()[1] - 2
        thumb_start, thumb_size = thumb
        for offset in range(available):
            if thumb_start <= offset < thumb_start + thumb_size:
                safe_addnstr(screen, 3 + offset, x, "┃", 1, border_attr)
            else:
                safe_addnstr(screen, 3 + offset, x, "│", 1, self.style("muted"))

    def draw_rows(
        self,
        screen: curses.window,
        markdown: list[tuple[str, str]],
        rows: list[tuple[str, int, str]],
        top: int,
        available: int,
        inner_width: int,
    ) -> None:
        selected_start, selected_end = self.current_selection()
        cursor_targets = (
            self.mermaid_cursor_targets
            if len(self.mermaid_cursor_targets) == len(self.lines)
            else list(range(len(self.lines)))
        )
        selected_visual = {
            cursor_targets[index]
            for index in range(selected_start, selected_end + 1)
        }
        visual_cursor = cursor_targets[self.cursor]
        # Bold state at the start of each row, so a bold span wrapped over rows stays bold.
        bold_at_row: list[bool] = []
        bold = False
        for kind, _line_index, text in rows:
            if kind == "line":
                bold = False
            bold_at_row.append(bold)
            if kind in ("line", "continuation"):
                _segments, bold = bold_segments(text, bold)

        for y, (kind, line_index, text) in enumerate(rows[top : top + available], 3):
            if kind == "spacer":
                continue
            if kind in ("comment", "comment_continuation"):
                prefix = COMMENT_PREFIX if kind == "comment" else " " * len(COMMENT_PREFIX)
                safe_addnstr(
                    screen,
                    y,
                    1,
                    prefix + text,
                    inner_width,
                    self.style("comment", curses.A_BOLD) | curses.A_BOLD,
                )
                continue
            block_kind = self.block_kinds[line_index]
            if kind == "line":
                if self.block_starts[line_index]:
                    prefix = {"user": "❯ ", "assistant": "● ", "tool": "  "}.get(
                        block_kind, "● "
                    )
                else:
                    prefix = "  "
            else:
                prefix = "  "
            _rendered, markdown_kind = markdown[line_index]
            is_selected = line_index in selected_visual
            if self.has_selection and line_index == visual_cursor:
                # The cursor stays visible: a stronger highlight than the selection's.
                content_attr = self.style("active_cursor", curses.A_REVERSE) | curses.A_BOLD
                gutter_attr = content_attr
            elif is_selected:
                content_attr = self.style("selected", curses.A_REVERSE)
                gutter_attr = content_attr
            else:
                if block_kind == "user":
                    content_attr = self.style("prompt", curses.A_BOLD)
                elif block_kind == "tool":
                    content_attr = self.style("tool")
                else:
                    fallback = curses.A_BOLD if markdown_kind == "heading" else 0
                    content_attr = self.style(markdown_kind, fallback)
                gutter_attr = self.style("marker" if block_kind != "tool" else "tool")
            if is_selected:
                fill_row(screen, y, 1, inner_width, content_attr)
            safe_addnstr(screen, y, 1, prefix, len(prefix), gutter_attr)
            x = 1 + len(prefix)
            if markdown_kind == "code" and not is_selected:
                if is_code_frame(text):
                    content_attr = self.style("code_frame", content_attr)
                elif content_attr == self.style("code"):
                    self.draw_code_line(screen, y, x, text, inner_width)
                    continue
            segments, _bold = bold_segments(text, bold_at_row[top + y - 3])
            for segment, is_bold in segments:
                room = inner_width - (x - 1)
                if room <= 0:
                    break
                attr = content_attr | curses.A_BOLD if is_bold else content_attr
                safe_addnstr(screen, y, x, segment, room, attr)
                x += len(segment)

    def draw_code_line(
        self, screen: curses.window, y: int, x: int, text: str, inner_width: int
    ) -> None:
        """Code on a filled background so the block reads as a box; comments are dimmer."""
        code_attr = self.style("code")
        room = inner_width - (x - 1)
        fill_row(screen, y, x, room, code_attr)
        code, comment = split_code_comment(text)
        safe_addnstr(screen, y, x, code, room, code_attr)
        if comment:
            safe_addnstr(
                screen, y, x + len(code), comment, room - len(code), self.style("code_comment", code_attr)
            )

    def draw_footer(self, screen: curses.window, inner_bottom: int, inner_width: int) -> None:
        safe_addnstr(
            screen,
            inner_bottom - 2,
            1,
            "─" * inner_width,
            inner_width,
            self.style("muted"),
        )
        status_attr = self.style("error") if self.status.startswith("Error") else self.style("success")
        safe_addnstr(screen, inner_bottom - 1, 2, self.status, inner_width - 1, status_attr)
        footer = " ↑/↓ move · ⇧↑/↓ select · c comment · s send · q close · ? help "
        safe_addnstr(
            screen,
            inner_bottom,
            1,
            footer.ljust(inner_width),
            inner_width,
            self.style("footer", curses.A_REVERSE),
        )

    def draw_comment_box(self, screen: curses.window, top: int, border_attr: int) -> None:
        """Draw the open comment editor at the bottom of the frame."""
        height, width = screen.getmaxyx()
        inner_height = _COMMENT_BOX_HEIGHT - 2
        inner_width = width - 4
        # Divider joined to the pane frame; the frame supplies the sides and bottom.
        safe_addnstr(screen, top, 0, "┣" + "━" * (width - 2) + "┫", width, border_attr)
        badge = " ✎ COMMENT "
        safe_addnstr(
            screen,
            top,
            2,
            badge,
            width - 4,
            self.style("comment_badge", curses.A_REVERSE) | curses.A_BOLD,
        )
        label_x = 2 + len(badge)
        safe_addnstr(
            screen,
            top,
            label_x,
            f" {comment_preview(self.lines[self.cursor])} ",
            width - label_x - 2,
            border_attr,
        )

        editor = self.editor or TextBuffer()
        visual_rows = editor_visual_rows(editor.lines, inner_width)
        cursor_row, cursor_col = editor_cursor_position(visual_rows, editor.row, editor.col)
        if cursor_row < self.edit_top:
            self.edit_top = cursor_row
        elif cursor_row >= self.edit_top + inner_height:
            self.edit_top = cursor_row - inner_height + 1
        for offset, (_logical, _start, text) in enumerate(
            visual_rows[self.edit_top : self.edit_top + inner_height], 1
        ):
            safe_addnstr(screen, top + offset, 2, text, inner_width)
        help_text = " Enter save · Shift+Enter newline · Ctrl+U clear · Esc cancel "
        safe_addnstr(screen, height - 1, 2, help_text, width - 4, self.style("muted"))
        try:
            screen.move(top + 1 + cursor_row - self.edit_top, 2 + min(cursor_col, inner_width - 1))
        except curses.error:
            pass

    def displayed_comments(self) -> dict[int, str]:
        """Comments by the block they are drawn under (a range comment sits under its last block)."""
        shown: dict[int, str] = {}
        for start, text in sorted(self.comments.items()):
            end = self.comment_spans.get(start)
            if end is not None and end > start:
                shown[end] = f"[blocks {start + 1}–{end + 1}] {text}"
            else:
                shown.setdefault(start, text)
        return shown

    def open_editor(self) -> str:
        """Start typing on the current block; return its saved comment."""
        original = self.comments.get(self.cursor, "")
        self.span_end = self.comment_spans.get(self.cursor)
        self.editor = TextBuffer(original)
        self.edit_top = 0
        return original

    def save_editor(self) -> None:
        text = self.editor.text.strip() if self.editor else ""
        if text:
            self.comments[self.cursor] = text
            end = self.span_end
            if end is not None and end > self.cursor:
                self.comment_spans[self.cursor] = end
                self.status = f"Comment saved on blocks {self.cursor + 1}–{end + 1}"
            else:
                self.comment_spans.pop(self.cursor, None)
                self.status = f"Comment saved on block {self.cursor + 1}"
        elif self.comments.pop(self.cursor, None) is not None:
            self.comment_spans.pop(self.cursor, None)
            self.status = f"Comment removed from block {self.cursor + 1}"

    def open_comment(self, screen: curses.window) -> None:
        """Edit the current block; a modified click inside the box moves to the clicked block."""
        target = self.edit_comment(screen)
        while target is not None:
            self.cursor = target
            target = self.edit_comment(screen)

    def edit_comment(self, screen: curses.window) -> int | None:
        """Run the comment box. Return the block to open next, or None when the box closes."""
        selection = self.current_selection() if self.has_selection else None
        if selection:
            self.cursor = selection[0]
        original = self.open_editor()
        if selection:
            self.span_end = selection[1]
        self.selection_anchor = None
        # Mouse stays on: a modified click saves and moves; the modals turn it off themselves.
        curses.curs_set(1)
        curses.nonl()  # Enter must arrive as "\r", distinct from Ctrl+J ("\n")
        _write_tty(KITTY_ENABLE)
        try:
            while True:
                self.draw(screen)
                key = read_editor_key(screen)
                editor = self.editor
                if key == "save":
                    self.save_editor()
                    return None
                if key == "mouse":
                    target = self.editor_click_target()
                    if target is not None:
                        self.save_editor()
                        return target
                    continue
                if key == "cancel":
                    if needs_discard_confirmation(original, editor.text):
                        curses.curs_set(0)
                        _write_tty(KITTY_DISABLE)  # the confirm modal reads legacy keys
                        with self.mouse_paused():
                            confirmed = self.confirm_discard(screen)
                        _write_tty(KITTY_ENABLE)
                        if not confirmed:
                            curses.curs_set(1)
                            continue
                    self.status = "Comment edit cancelled"
                    return None
                action = _EDITOR_ACTIONS.get(key)
                if action is not None:
                    action(editor)
                elif len(key) == 1:
                    editor.insert(key)
        finally:
            _write_tty(KITTY_DISABLE)
            curses.nl()
            self.editor = None
            curses.curs_set(0)
            self.mouse_on(True)

    def editor_click_target(self) -> int | None:
        """Block to open for a mouse event while the comment box is open; None to ignore it."""
        event = read_mouse() if self.mouse else None
        if event is None:
            return None
        _x, y, bstate = event
        kind = classify_mouse(bstate)
        if kind is None:
            return None
        # Layout of the last draw, which already has the comment box on screen.
        visual = row_to_line(y, self.top, self.visible_rows, self.display_rows)
        target = None if visual is None else self.cursor_for_visual(visual)
        return target if edit_click_action(kind, target) == "open" else None

    def show_help(self, screen: curses.window) -> None:
        """Modal listing every shortcut; it scrolls when the pane is short."""
        height, width = screen.getmaxyx()
        modal_width = max(30, min(width - 2, 72))
        rows, indent = help_layout(COMPOSER_HELP, modal_width - 4)
        visible = max(1, min(len(rows), height - 4))
        modal_height = visible + 2
        modal = curses.newwin(
            modal_height, modal_width, max(0, (height - modal_height) // 2), max(0, (width - modal_width) // 2)
        )
        modal.keypad(True)
        border_attr = self.style("comment", curses.A_BOLD) | curses.A_BOLD
        offset = 0
        while True:
            modal.erase()
            draw_heavy_frame(modal, border_attr)
            safe_addnstr(
                modal, 0, 2, " Shortcuts ", modal_width - 4,
                self.style("comment_badge", curses.A_REVERSE) | curses.A_BOLD,
            )
            compact = modal_width < 44
            hint = " ? close " if compact else " ? / Esc / q close "
            if len(rows) > visible:
                span = f"{offset + 1}-{offset + visible}"
                hint += (
                    f"· ↑/↓ {span}/{len(rows)} "
                    if compact
                    else f"· ↑/↓ scroll ({span} of {len(rows)}) "
                )
            safe_addnstr(modal, modal_height - 1, 2, hint, modal_width - 4, self.style("muted"))
            for y, (kind, keys, text) in enumerate(rows[offset : offset + visible], 1):
                if kind == "section":
                    safe_addnstr(modal, y, 2, keys, modal_width - 4, self.style("heading", curses.A_BOLD) | curses.A_BOLD)
                elif kind == "key":
                    safe_addnstr(modal, y, 2, keys, modal_width - 4, self.style("comment", curses.A_BOLD) | curses.A_BOLD)
                    safe_addnstr(modal, y, 2 + indent, text, modal_width - 4 - indent)
            modal.refresh()
            key = modal.get_wch()
            if key in ("?", "\x1b", "q", "\n", "\r", curses.KEY_ENTER):
                return
            if key in (curses.KEY_UP, "k"):
                offset = clamp_scroll(offset - 1, len(rows), visible)
            elif key in (curses.KEY_DOWN, "j"):
                offset = clamp_scroll(offset + 1, len(rows), visible)
            elif key == curses.KEY_PPAGE:
                offset = clamp_scroll(offset - visible, len(rows), visible)
            elif key == curses.KEY_NPAGE:
                offset = clamp_scroll(offset + visible, len(rows), visible)

    def confirm_discard(self, screen: curses.window) -> bool:
        """Return True only when the user explicitly confirms discard."""
        return self.confirm_modal(
            screen, " Unsaved comment ", "Discard the changes to this comment?", "y: discard"
        )

    def confirm_close(self, screen: curses.window) -> bool:
        """Return True only when the user confirms closing with unsent comments."""
        return self.confirm_modal(
            screen,
            " Close without sending? ",
            f"{len(self.comments)} unsent comment(s) will be lost.",
            "y: close",
        )

    def confirm_modal(self, screen: curses.window, title: str, message: str, yes_label: str) -> bool:
        """Modal where only the yes key confirms; Enter, n and Esc all go back."""
        height, width = screen.getmaxyx()
        modal_width = max(38, min(width - 4, 64))
        modal_height = 7
        modal_y = max(0, (height - modal_height) // 2)
        modal_x = max(0, (width - modal_width) // 2)
        modal = curses.newwin(modal_height, modal_width, modal_y, modal_x)
        modal.keypad(True)
        controls = Modal(
            [Button("Back", "back"), Button(yes_label, "confirm")],
            {"back": lambda: False, "confirm": lambda: True},
        )
        while True:
            modal.erase()
            modal.box()
            safe_addnstr(
                modal,
                0,
                2,
                title,
                modal_width - 4,
                self.style("error", curses.A_BOLD) | curses.A_BOLD,
            )
            safe_addnstr(
                modal,
                2,
                3,
                message,
                modal_width - 6,
            )
            controls.draw_buttons(
                modal, 4, max(2, (modal_width - len(yes_label) - 18) // 2),
                self.style("comment", curses.A_BOLD),
                self.style("active_cursor", curses.A_REVERSE) | curses.A_BOLD,
            )
            safe_addnstr(
                modal,
                5,
                3,
                "Esc also goes back",
                modal_width - 6,
                self.style("muted"),
            )
            modal.refresh()
            key = modal.get_wch()
            if key in ("y", "Y"):
                return True
            if key in ("n", "N", "\x1b"):
                return False
            action = controls.handle_key(key)
            if action is not None:
                return action

    def submit(self, screen: curses.window) -> bool:
        if not self.comments:
            self.status = "Error: add at least one comment before sending"
            curses.beep()
            return False
        self.status = f"Sending {len(self.comments)} comment(s)…"
        self.draw(screen)
        success, error = send_comments(
            self.source_pane, self.lines, self.comments, self.comment_spans
        )
        if not success:
            self.status = f"Error: {error[:120]}"
            curses.beep()
            return False
        self.status = f"Sent {len(self.comments)} comment(s)"
        self.draw(screen)
        curses.napms(350)
        self.sent = True
        return True


def main() -> None:
    meta = load_meta()
    source_pane = meta.get("SOURCE_PANE_ID") or os.environ.get("HERDR_PANE_ID", "unknown")
    original_termios = None
    if os.isatty(0):
        try:
            original_termios = termios.tcgetattr(0)
            attrs = termios.tcgetattr(0)
            attrs[0] &= ~(termios.IXON | termios.IXOFF)
            termios.tcsetattr(0, termios.TCSANOW, attrs)
        except termios.error:
            original_termios = None
    own_pane = os.environ.get("HERDR_PANE_ID", "")
    install_redraw_handler()
    register_pane(own_pane)
    try:
        curses.set_escdelay(25)
        curses.wrapper(Composer(source_pane, meta).run)
    finally:
        unregister_pane(own_pane)
        if original_termios is not None:
            try:
                termios.tcsetattr(0, termios.TCSANOW, original_termios)
            except termios.error:
                pass


def log_crash() -> None:
    """Append the current traceback to crash.log in the plugin state dir."""
    state_dir = os.environ.get("HERDR_PLUGIN_STATE_DIR") or os.path.join(
        os.environ.get("TMPDIR", "/tmp"), "output-comment-composer"
    )
    try:
        os.makedirs(state_dir, exist_ok=True)
        with open(os.path.join(state_dir, "crash.log"), "a", encoding="utf-8") as log:
            log.write(
                f"pid={os.getpid()} TERM={os.environ.get('TERM', '')!r} "
                f"tty_in={os.isatty(0)} tty_out={os.isatty(1)}\n"
            )
            log.write(traceback.format_exc())
            log.write("\n")
    except OSError:
        pass
