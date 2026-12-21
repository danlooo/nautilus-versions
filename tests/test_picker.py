"""The compare window, with a real GTK 4 window that is never shown.

Needs a display; skipped without one (e.g. in CI)."""

import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

try:
    import gi

    gi.require_version("Gtk", "4.0")
    from gi.repository import Gdk, Gtk

    # Gtk.init_check() alone is not enough: PyGObject already called it on
    # import, and GTK 4 answers True to a second call even without a display.
    DISPLAY = Gtk.init_check() and Gdk.Display.get_default() is not None
except (ImportError, ValueError):
    DISPLAY = False

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)


@unittest.skipUnless(DISPLAY, "needs GTK 4 and a display")
class PickerTest(unittest.TestCase):
    def setUp(self):
        from nautilus_versions_lib import picker
        from nautilus_versions_lib.compare import Choice, DiffTool

        self.picker = picker
        self.choices = [
            Choice("Current version", "/home/f", NOW),
            Choice("Today 11:00", "/snap/2/f", NOW - timedelta(hours=1)),
            Choice("Yesterday 9:00", "/snap/1/f", NOW - timedelta(days=1)),
        ]
        self.tool = DiffTool("meld", "Meld", (), folders=True, executable="/usr/bin/meld")
        self.window = picker.ComparePicker("/home/f", self.choices, self.tool)

    def tearDown(self):
        self.window.destroy()

    def test_current_and_newest_preselected(self):
        self.assertEqual([c.get_active() for c in self.window.checks], [True, True, False])
        self.assertTrue(self.window.button.get_sensitive())

    def test_needs_exactly_two(self):
        self.window.checks[2].set_active(True)
        self.assertFalse(self.window.button.get_sensitive())
        self.window.checks[0].set_active(False)
        self.assertTrue(self.window.button.get_sensitive())
        self.window.checks[1].set_active(False)
        self.assertFalse(self.window.button.get_sensitive())

    def test_missing_tool(self):
        window = self.picker.ComparePicker("/home/f", self.choices, None, folders=True)
        try:
            self.assertTrue(window.error.get_visible())
            self.assertIn("KDiff3", window.error.get_label())
            self.assertFalse(window.button.get_sensitive())
        finally:
            window.destroy()

    def test_launch_failure_is_shown_and_window_stays(self):
        self.window.present()
        self.assertFalse(self.window.error.get_visible())
        with mock.patch.object(self.picker.actions, "launch", return_value=False):
            self.window.button.emit("clicked")
        self.assertEqual(self.window.error.get_label(), "Could not start Meld.")
        self.assertTrue(self.window.get_visible())

    def test_closes_after_launch(self):
        self.window.present()
        with mock.patch.object(self.picker.actions, "launch", return_value=True):
            self.window.button.emit("clicked")
        self.assertFalse(self.window.get_visible())

    def test_big_file_needs_confirmation(self):
        window = self.picker.ComparePicker("/home/f", self.choices, self.tool, warn_bytes=1000)
        try:
            with mock.patch.object(self.picker, "largest_file", return_value=2_500_000_000) as size, \
                    mock.patch.object(self.picker.actions, "launch", return_value=True) as launch:
                window.button.emit("clicked")
                launch.assert_not_called()
                size.assert_called_once_with(["/snap/2/f", "/home/f"])
                self.assertTrue(window.warning.get_visible())
                from gi.repository import GLib

                self.assertIn(GLib.format_size(2_500_000_000), window.warning.get_label())
                self.assertIn("Meld", window.warning.get_label())
                self.assertEqual(window.button.get_label(), "Compare Anyway")
                # changing the selection asks again
                window.checks[2].set_active(True)
                window.checks[0].set_active(False)
                self.assertFalse(window.warning.get_visible())
                self.assertEqual(window.button.get_label(), "Compare")
                window.button.emit("clicked")
                launch.assert_not_called()
                self.assertEqual(size.call_count, 2)
                # confirmed: starts the tool
                window.button.emit("clicked")
                launch.assert_called_once()
        finally:
            window.destroy()

    def test_small_file_or_disabled_launches_at_once(self):
        for warn_bytes, size in ((1000, 999), (0, 10**12)):
            window = self.picker.ComparePicker("/home/f", self.choices, self.tool, warn_bytes=warn_bytes)
            try:
                with mock.patch.object(self.picker, "largest_file", return_value=size), \
                        mock.patch.object(self.picker.actions, "launch", return_value=True) as launch:
                    window.button.emit("clicked")
                launch.assert_called_once()
                self.assertFalse(window.warning.get_visible())
            finally:
                window.destroy()

    def test_group_headings_and_git_written_on_compare(self):
        from nautilus_versions_lib.compare import Choice

        written = []
        choices = [
            Choice("Current version", "/home/f", NOW),
            Choice("Today 10:00", "", NOW - timedelta(hours=2), "git commits",
                   lambda: written.append(1) or "/run/git/f"),
            Choice("Yesterday 9:00", "/snap/1/f", NOW - timedelta(days=1), "btrfs snapshots"),
        ]
        window = self.picker.ComparePicker("/home/f", choices, self.tool)
        try:
            rows = []
            listbox = window.checks[0].get_parent().get_parent()
            child = listbox.get_first_child()
            while child is not None:
                rows.append(type(child.get_child()).__name__ + ":" + (child.get_child().get_label() or ""))
                child = child.get_next_sibling()
            self.assertEqual(rows, ["CheckButton:Current version", "Label:git commits", "CheckButton:Today 10:00",
                                    "Label:btrfs snapshots", "CheckButton:Yesterday 9:00"])
            self.assertEqual(written, [])  # nothing written when the window opens
            with mock.patch.object(self.picker.actions, "launch", return_value=True) as launch:
                window.button.emit("clicked")
            launch.assert_called_once_with(["/usr/bin/meld", "/run/git/f", "/home/f"])
            self.assertEqual(written, [1])
        finally:
            window.destroy()

    def test_unreadable_version_is_shown(self):
        from nautilus_versions_lib.compare import Choice

        def fails():
            raise OSError("git cat-file failed")

        choices = [Choice("Current version", "/home/f", NOW),
                   Choice("Today 10:00", "", NOW - timedelta(hours=2), "git commits", fails)]
        window = self.picker.ComparePicker("/home/f", choices, self.tool)
        try:
            with mock.patch.object(self.picker.actions, "launch") as launch, \
                    self.assertLogs("nautilus-versions", "WARNING"):
                window.button.emit("clicked")
            launch.assert_not_called()
            self.assertEqual(window.error.get_label(), "Could not read the selected version.")
        finally:
            window.destroy()

    def test_compare_launches_older_left(self):
        self.window.checks[0].set_active(False)
        self.window.checks[2].set_active(True)
        with mock.patch.object(self.picker.actions, "launch") as launch:
            self.window.button.emit("clicked")
        launch.assert_called_once_with(["/usr/bin/meld", "/snap/1/f", "/snap/2/f"])


@unittest.skipUnless(DISPLAY, "needs GTK 4 and a display")
class RestorePickerTest(unittest.TestCase):
    def setUp(self):
        from nautilus_versions_lib import picker
        from nautilus_versions_lib.compare import Choice

        self.picker = picker
        self.git_written = []
        self.choices = [
            Choice("Today 11:00", "/snap/2/f", NOW - timedelta(hours=1), "btrfs snapshots"),
            Choice("Yesterday 9:00", "", NOW - timedelta(days=1), "git commits",
                   materialize=lambda: self.git_written.append(1) or "/run/git/abc/f"),
        ]
        self.window = picker.RestorePicker("/home/f", self.choices)

    def tearDown(self):
        self.window.destroy()

    def test_one_at_a_time_newest_first(self):
        self.assertEqual([c.get_active() for c in self.window.checks], [True, False])
        self.window.checks[1].set_active(True)
        self.assertEqual([c.get_active() for c in self.window.checks], [False, True])
        self.assertTrue(self.window.button.get_sensitive())
        self.assertEqual(self.window.button.get_label(), "Restore")

    def test_restores_picked_version_and_closes(self):
        self.window.present()
        self.window.checks[1].set_active(True)
        with mock.patch.object(self.picker.actions, "restore") as restore:
            self.window.button.emit("clicked")
        [(items, new_window)] = [c.args for c in restore.call_args_list]
        self.assertEqual([(i.source, i.original, i.make_writable) for i in items],
                         [("/run/git/abc/f", "/home/f", True)])
        self.assertEqual(self.git_written, [1])  # written only on click
        self.assertFalse(self.window.get_visible())

    def test_unreadable_version_is_shown(self):
        self.window.present()
        self.window.checks[1].set_active(True)
        with mock.patch.object(self.picker.actions, "restore") as restore, \
                mock.patch.object(type(self.choices[1]), "local_path", side_effect=OSError("git failed")):
            self.window.button.emit("clicked")
        restore.assert_not_called()
        self.assertEqual(self.window.error.get_label(), "Could not read the selected version.")
        self.assertTrue(self.window.get_visible())
