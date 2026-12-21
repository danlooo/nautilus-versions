"""borg backend against a real folder tree that stands in for `borg mount`."""

import os
import unittest
from datetime import datetime, timezone

from nautilus_versions_lib import config, registry
from nautilus_versions_lib.backends.borg import BorgBackend, borg_mounts
from nautilus_versions_lib.model import Target
from tests.mounted_cases import MOUNTINFO, MountedCases, t


class BorgMountsTest(unittest.TestCase):
    def test_found_in_mountinfo(self):
        # fstype "fuse" (llfuse) or "fuse.borgfs"
        self.assertEqual(borg_mounts(lambda: MOUNTINFO), ["/home/me/borg", "/home/me/borg2"])


class BorgTest(MountedCases, unittest.TestCase):
    def snapshot_parent(self):
        return self.mount

    def backend(self, **kwargs):
        kwargs.setdefault("mounts", lambda: [self.mount])
        return BorgBackend(**kwargs)

    def test_archive_glob(self):
        backend = BorgBackend(archives="s1", mounts=lambda: [self.mount])
        # s1 is the newest archive shown; its folder also gives the backed-up top folders
        self.assertEqual([v.time for v in backend.versions(Target.from_path(self.file))], [t(9)])

    def test_archives_outside_the_glob_are_not_restored(self):
        backend = BorgBackend(archives="s2", mounts=lambda: [self.mount])
        self.assertIsNone(backend.original_of(os.path.join(self.mount, "s1", "tmp")))
        self.assertEqual(backend.original_of(os.path.join(self.mount, "s2", "tmp")), "/tmp")

    def test_time_rounded_to_microseconds(self):
        archive = datetime(2026, 12, 21, 7, 0, 0, 2, tzinfo=timezone.utc)
        mtime_ns = int(archive.timestamp() * 1e9)  # as borg sets it
        self.assertEqual(mtime_ns % 10**6, 1792)  # 1792 ns: below the archive's 2 µs
        self.assertEqual(BorgBackend().time_of(mtime_ns), archive)

    def test_config(self):
        self.assertEqual(config.Config().borg_archives, "*")
        self.assertEqual(config.parse({"borg_archives": "laptop-*"}).borg_archives, "laptop-*")
        backend = next(b for b in registry.build(config.parse({"borg_archives": "x-*"})) if b.name == "borg")
        self.assertEqual(backend.archives, "x-*")


if __name__ == "__main__":
    unittest.main()
