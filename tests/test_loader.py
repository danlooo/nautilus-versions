"""The real Nautilus extension class, with the Nautilus 4.0 bindings.

Skipped without python3-nautilus, except in live CI runs, where it must run.
"""

import os
import re
import tempfile
import unittest
from unittest import mock

from tests import live

try:
    import gi

    gi.require_version("Nautilus", "4.0")
    gi.require_version("Gtk", "4.0")  # for the compare window; CI installs it
    from gi.repository import Gio, Gtk, Nautilus  # noqa: F401
except (ImportError, ValueError):
    if live.FS:
        raise
    gi = None

LABEL = re.compile(r"^(Today|Yesterday) \d{1,2}:\d{2}$")


class FileInfo:
    """The parts of Nautilus.FileInfo the extension uses."""

    def __init__(self, location):
        self.file = Gio.File.new_for_uri(location) if "://" in location else Gio.File.new_for_path(location)

    def get_uri_scheme(self):
        return self.file.get_uri_scheme()

    def get_location(self):
        return self.file

    def get_uri(self):
        return self.file.get_uri()


def show(items):
    """(label, sensitive, submenu labels or None) per item."""
    result = []
    for item in items:
        submenu = item.props.menu
        labels = [i.props.label for i in submenu.get_items()] if submenu else None
        result.append((item.props.label, item.props.sensitive, labels))
    return result


@unittest.skipIf(gi is None, "python3-nautilus not installed")
class LoaderTest(unittest.TestCase):
    def setUp(self):
        from nautilus_versions_lib import i18n

        self.i18n = i18n
        self.tmp = tempfile.TemporaryDirectory()
        env = {"XDG_CONFIG_HOME": self.tmp.name, "XDG_RUNTIME_DIR": self.tmp.name,
               "LANGUAGE": "", "LC_ALL": "", "LC_MESSAGES": "", "LANG": "C.UTF-8"}
        self.env = mock.patch.dict(os.environ, env)
        self.env.start()
        i18n._catalog = None

        import nautilus_versions

        self.ext = nautilus_versions.NautilusVersionsExtension()

    def tearDown(self):
        self.env.stop()
        self.i18n._catalog = None
        self.tmp.cleanup()

    def items(self, *paths):
        return show(self.ext.get_file_items([FileInfo(p) for p in paths]))

    def test_hidden_for_other_schemes_and_filesystems(self):
        self.assertEqual(self.items("sftp://example.org/file"), [])
        self.assertEqual(self.items("/proc/self/status"), [])
        self.assertEqual(self.items("/proc/self/status", "/proc/self/stat"), [])
        self.assertEqual(self.ext.get_file_items([]), [])

    def test_translated_menu_text(self):
        from nautilus_versions_lib import menu

        os.environ["LANGUAGE"] = "de"
        self.i18n._catalog = None
        self.assertEqual(menu.unavailable().props.label, "Versionen: nicht verfügbar")


@unittest.skipIf(gi is None or not live.FS, "no live filesystem")
class LiveLoaderTest(LoaderTest):
    def path(self, name):
        return os.path.join(live.data_dir(), name)

    def test_versions_submenu(self):
        [(label, sensitive, entries)] = self.items(self.path("notes.txt"))
        # Compare… is always there; without a diff tool its window says what to install
        self.assertEqual((label, sensitive, len(entries), entries[-1]), ("Versions", True, 3, "Compare…"))
        self.assertTrue(all(LABEL.match(e) for e in entries[:-1]), entries)

    def test_all_versions_entry(self):
        from nautilus_versions_lib import config

        self.ext.config = config.Config(max_menu_items=1)
        [(_, _, entries)] = self.items(self.path("notes.txt"))
        self.assertEqual(entries[1:], ["All versions…", "Compare…"])

    def test_not_available(self):
        expected = [("Versions: not available", False, None)]
        self.assertEqual(self.items(self.path("stable.txt")), expected)
        self.assertEqual(self.items(self.path("notes.txt"), self.path("stable.txt")), expected)

    def test_background_of_folder(self):
        [(label, _, entries)] = show(self.ext.get_background_items(FileInfo(self.path("dir"))))
        self.assertEqual((label, len(entries), entries[-1]), ("Versions", 4, "Compare…"))

    def installed(self, *names):
        return mock.patch(
            "nautilus_versions_lib.compare.shutil.which",
            lambda name: f"/usr/bin/{name}" if name in names else None,
        )

    def click_compare(self, path):
        """The tool the compare window would open with, and whether it is for folders."""
        file = FileInfo(path)
        [item] = self.ext.get_background_items(file) if os.path.isdir(path) else self.ext.get_file_items([file])
        [entry] = [i for i in item.props.menu.get_items() if i.props.label == "Compare…"]
        with mock.patch("nautilus_versions.picker.open_picker") as open_picker, \
                mock.patch("nautilus_versions_lib.compare.git_preference", return_value=""):
            entry.activate()
        [(_, _, tool, folders)] = [c.args for c in open_picker.call_args_list]
        return tool, folders

    def test_compare_entry_finds_tool_on_click(self):
        with self.installed("code"):
            tool, folders = self.click_compare(self.path("notes.txt"))
            self.assertEqual((tool.name, folders), ("code", False))
            # VS Code can't compare folders: the window says what to install
            tool, folders = self.click_compare(self.path("dir"))
            self.assertEqual((tool, folders), (None, True))
        with self.installed("meld"):
            tool, _ = self.click_compare(self.path("dir"))
            self.assertEqual(tool.name, "meld")

    def test_compare_entry_without_tool(self):
        with self.installed():
            tool, _ = self.click_compare(self.path("notes.txt"))
            self.assertIsNone(tool)
