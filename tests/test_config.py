import os
import tempfile
import unittest

from nautilus_versions_lib import config


class ConfigTest(unittest.TestCase):
    def test_missing_file_gives_defaults(self):
        self.assertEqual(config.load("/nonexistent/config.toml"), config.Config())

    def test_parse(self):
        with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as f:
            f.write('max_menu_items = 5\n[[location]]\npath = "~/snaps"\npattern = "home.*"\n'
                    '[[location]]\npath = "/mnt/s"\n')
        try:
            c = config.load(f.name)
        finally:
            os.unlink(f.name)
        self.assertEqual(c.max_menu_items, 5)
        self.assertEqual(c.locations, (
            config.Location(os.path.expanduser("~/snaps"), "home.*"),
            config.Location("/mnt/s", "*"),
        ))

    def test_broken_file_gives_defaults(self):
        with tempfile.NamedTemporaryFile("w", suffix=".toml", delete=False) as f:
            f.write("max_menu_items = = 3\n")
        try:
            with self.assertLogs("nautilus-versions", "WARNING"):
                self.assertEqual(config.load(f.name), config.Config())
        finally:
            os.unlink(f.name)

    def test_compare_settings(self):
        c = config.parse({"compare_tool": "meld", "compare_warn_mb": 2.5})
        self.assertEqual((c.compare_tool, c.compare_warn_mb), ("meld", 2.5))
        self.assertEqual(config.parse({"compare_warn_mb": -1}).compare_warn_mb, 0.0)
        self.assertEqual(config.Config().compare_warn_mb, 10.0)

    def test_warnings_for_many_files(self):
        c = config.Config()
        self.assertEqual((c.compare_warn_files, c.restore_warn_mb, c.restore_warn_files), (2000, 1000.0, 10000))
        c = config.parse({"compare_warn_files": 0, "restore_warn_mb": 50, "restore_warn_files": -3})
        self.assertEqual((c.compare_warn_files, c.restore_warn_mb, c.restore_warn_files), (0, 50.0, 0))

    def test_open_with(self):
        self.assertEqual(config.Config().open_with, "nautilus")
        self.assertEqual(config.parse({"open_with": "xdg-open"}).open_with, "xdg-open")
        self.assertEqual(config.parse({"open_with": "code {path}"}).open_with, "code {path}")
        self.assertEqual(config.parse({"open_with": "  "}).open_with, "nautilus")
        with self.assertLogs("nautilus-versions", "WARNING"):
            self.assertEqual(config.parse({"open_with": "code '{path}"}).open_with, "nautilus")

    def test_open_in_new_window(self):
        self.assertTrue(config.Config().open_in_new_window)
        self.assertFalse(config.parse({"open_in_new_window": False}).open_in_new_window)
