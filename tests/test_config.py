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
