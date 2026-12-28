import os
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
            self.view.replace(edit, region, formatted)

        sublime.status_message("[DFormat] Formatting finished")
