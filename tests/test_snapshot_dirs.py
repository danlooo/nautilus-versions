import os
import tempfile
import unittest

from nautilus_versions_lib.backends.snapshot_dirs import BTRFS_LAYOUTS, ancestors, candidates
from nautilus_versions_lib.config import Location


class SnapshotDirsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        for d in ["vol/.snapshots/home.1", "vol/.snapshots/home.2",
                  "vol/.snapshots/7/snapshot", "vol/sub/.snapshots/a",
                  "elsewhere/home.x", "elsewhere/other"]:
            os.makedirs(os.path.join(self.root, d))
        os.symlink(os.path.join(self.root, "vol/.snapshots/home.1"), os.path.join(self.root, "elsewhere/home.link"))

    def tearDown(self):
        self.tmp.cleanup()

    def rel(self, paths):
        return [os.path.relpath(p, self.root) for p in paths]

    def test_ancestors(self):
        self.assertEqual(list(ancestors("/a/b")), ["/a/b", "/a", "/"])

    def test_layouts_under_root_and_ancestors(self):
        roots = [os.path.join(self.root, "vol/sub"), os.path.join(self.root, "vol")]
        self.assertEqual(self.rel(candidates(roots, BTRFS_LAYOUTS)), [
            "vol/sub/.snapshots/a",
            "vol/.snapshots/7", "vol/.snapshots/home.1", "vol/.snapshots/home.2",
            "vol/.snapshots/7/snapshot",
        ])

    def test_user_locations_and_symlink_dedupe(self):
        roots = [os.path.join(self.root, "vol")]
        locations = [Location(os.path.join(self.root, "elsewhere"), "home.*")]
        result = self.rel(candidates(roots, [".snapshots/home.*"], locations))
        self.assertEqual(result, ["vol/.snapshots/home.1", "vol/.snapshots/home.2", "elsewhere/home.x"])

    def test_unreadable_is_skipped(self):
        self.assertEqual(candidates(["/nonexistent"], BTRFS_LAYOUTS), [])
