"""Runs the real ioctl. Skipped unless / is btrfs with readable snapshots."""

import unittest

from nautilus_versions_lib.backends.btrfs import BtrfsBackend, subvol_info
from nautilus_versions_lib.model import Target


def _snapshots_of_root():
    try:
        backend = BtrfsBackend()
        return backend, backend.snapshots_of("/", subvol_info("/").uuid)
    except OSError:
        return None, []


BACKEND, SNAPSHOTS = _snapshots_of_root()


@unittest.skipUnless(SNAPSHOTS, "/ is not btrfs or has no readable snapshots")
class LiveBtrfsTest(unittest.TestCase):
    def test_hostname_in_snapshots(self):
        versions = BACKEND.versions(Target.from_path("/etc/hostname"))
        self.assertTrue(versions)
        self.assertTrue(all(v.uri.endswith("/etc/hostname") for v in versions))

    def test_snapshot_times_are_aware(self):
        self.assertTrue(all(s.otime.tzinfo is not None for s in SNAPSHOTS))
