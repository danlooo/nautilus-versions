"""restic backend against a real folder tree that stands in for `restic mount`."""

import os
import unittest

from nautilus_versions_lib.backends.mounted import fuse_mounts
from nautilus_versions_lib.backends.restic import ResticBackend, restic_mounts
from nautilus_versions_lib.model import Target
from tests.mounted_cases import MOUNTINFO, MountedCases, put


class ResticMountsTest(unittest.TestCase):
    def test_found_in_mountinfo(self):
        self.assertEqual(restic_mounts(lambda: MOUNTINFO), ["/home/me/restic"])

    def test_not_fuse(self):
        self.assertEqual(fuse_mounts("restic", lambda: "93 22 0:63 / /mnt rw - ext4 restic rw\n"), [])

    def test_time_truncated_to_microseconds(self):
        self.assertEqual(ResticBackend(host="x").time_of(1797836400123456999).microsecond, 123456)


class ResticTest(MountedCases, unittest.TestCase):
    def snapshot_parent(self):
        return os.path.join(self.mount, "hosts", "laptop")

    def backend(self, **kwargs):
        kwargs.setdefault("mounts", lambda: [self.mount])
        return ResticBackend(host="laptop", **kwargs)

    def setUp(self):
        super().setUp()
        os.symlink("s2", os.path.join(self.snapshot_parent(), "latest"))
        put(os.path.join(self.mount, "hosts", "desktop", "s9", self.relative), "other machine")

    def test_other_hosts_are_not_restored_here(self):
        other = os.path.join(self.mount, "hosts", "desktop", "s9", os.path.dirname(self.relative))
        self.assertIsNone(self.backend().original_of(other))

    def test_other_host_only(self):
        backend = ResticBackend(host="desktop", mounts=lambda: [self.mount])
        self.assertEqual(len(backend.versions(Target.from_path(self.file))), 1)


if __name__ == "__main__":
    unittest.main()
