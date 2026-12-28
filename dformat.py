import os
import re
import shutil
import subprocess
import sys
import tempfile
from io import open

import sublime
import sublime_plugin


def _run_dfmt(name):
    # CREATE_NO_WINDOW is not exposed by older versions of subprocess.
    flags = 0x08000000 if sys.platform == "win32" else 0
    process = subprocess.Popen(
        ["dfmt", "--inplace", name],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=flags
    )
    stdout, stderr = process.communicate()
    if process.returncode:
        print("[DFormat] dfmt output: %r" % (stderr or stdout))
        raise RuntimeError("dfmt exited with code %d" % process.returncode)


def _format_text(text, config_path):
    tmpdir = tempfile.mkdtemp(prefix="_dfmt_temp_")
    try:
        name = os.path.join(tmpdir, "sublime_dfmt_tmp.d")
        if config_path and os.path.isfile(config_path):
            shutil.copy(config_path, tmpdir)

        with open(name, "w", encoding="utf-8") as source:
            source.write(text)

        _run_dfmt(name)

        with open(name, "r", encoding="utf-8") as result:
            formatted = result.read()

        if text.strip() and not formatted.strip():
            raise RuntimeError("dfmt returned empty output")

        return formatted
    finally:
        try:
            shutil.rmtree(tmpdir)
        except (IOError, OSError) as error:
            print("[DFormat] Could not remove temporary directory: %r" % error)


# Match words and punctuation separately so "x=1" and "x = 1" align.
_TOKEN = re.compile(r"\w+|[^\w\s]", re.UNICODE)


def _map_points(text, formatted, points, ends):
    """Match selection endpoints in one pass, ignoring whitespace changes."""
    pending = sorted(points, reverse=True)
    tokens = _TOKEN.finditer(formatted)
    mapped = {}
    old_end = new_end = 0
    for old in _TOKEN.finditer(text):
        new = next(tokens, None)
        if new is None or old.group() != new.group():
            return None

        while pending and pending[-1] < old.end():
            point = pending.pop()
            if point < old.start():
                # Keep the offset within a gap, clamped to the new gap.
                target = min(new_end + point - old_end, new.start())
            elif point == old.start() == old_end and point in ends:
                # An inserted space after a selection is not part of it.
                target = new_end
            else:
                target = new.start() + point - old.start()
            mapped[point] = target
        if not pending:
            return mapped
        old_end, new_end = old.end(), new.end()

    if next(tokens, None) is not None:
        return None
    for point in pending:
        mapped[point] = min(new_end + point - old_end, len(formatted))
    return mapped


def _replace_preserving_selection(view, edit, region, text, formatted):
    selections = [(s.a, s.b) for s in view.sel()]
    points = set(p for pair in selections for p in pair)
    ends = set(max(a, b) for a, b in selections if a != b)
    x, y = view.viewport_position()
    visible = view.visible_region()
    anchor = next((b for a, b in selections if visible.contains(b)), visible.begin())
    points.add(anchor)
    offset = view.text_to_layout(anchor)[1] - y

    mapped = None
    if len(text) == region.size():
        mapped = _map_points(text, formatted, points, ends)
    if mapped is None:
        # Fall back to row and column if tokens or offset units differ.
        positions = dict((p, view.rowcol(p)) for p in points)

    view.replace(edit, region, formatted)

    if mapped is None:
        mapped = {}
        last_row = view.rowcol(view.size())[0]
        for point, (row, col) in positions.items():
            if row > last_row:
                mapped[point] = view.size()
                continue
            line = view.line(view.text_point(row, 0))
            mapped[point] = min(line.begin() + col, line.end())

    selection = view.sel()
    selection.clear()
    for a, b in selections:
        if a != b and min(a, b) == 0 and max(a, b) == region.size():
            # Preserve Select All even if dfmt appended a final newline.
            start, end = 0, view.size()
            if a > b:
                start, end = end, start
        else:
            start, end = mapped[a], mapped[b]
        selection.add(sublime.Region(start, end))
    new_y = view.text_to_layout(mapped[anchor])[1] - offset
    view.set_viewport_position((x, max(0, new_y)), False)


class dformat(sublime_plugin.TextCommand):
    def run(self, edit):
        settings = sublime.load_settings("dformat.sublime-settings")
        config_path = self.view.settings().get(
            "config_path", settings.get("config_path", "")
        )
        region = sublime.Region(0, self.view.size())
        text = self.view.substr(region)

        try:
            # Python 2 io.open requires Unicode in text mode.
            if isinstance(text, bytes):
                text = text.decode("utf-8")
            formatted = _format_text(text, config_path)
        except (IOError, OSError, UnicodeError, RuntimeError) as error:
            print("[DFormat] Formatting failed: %r" % error)
            sublime.status_message("[DFormat] Formatting failed. See console for details.")
            return

        # Leave the original buffer untouched until the result is ready.
        if formatted != text:
            _replace_preserving_selection(self.view, edit, region, text, formatted)

        sublime.status_message("[DFormat] Formatting finished")
