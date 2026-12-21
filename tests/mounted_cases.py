"""Shared cases for backends of FUSE-mounted backups (restic, borg): a real
folder tree stands in for the mount. Not a test module itself."""

import os
import tempfile
from datetime import datetime, timezone

from nautilus_versions_lib import config, registry
from nautilus_versions_lib.model import Target

MOUNTINFO = """\
22 1 0:21 / / rw,relatime shared:1 - btrfs /dev/nvme0n1p2 rw
90 22 0:60 / /home/me/restic rw,nosuid,nodev,relatime shared:50 - fuse restic rw,user_id=1000
91 22 0:61 / /home/me/borg rw,nosuid,nodev,relatime shared:51 - fuse borgfs rw,user_id=1000
92 22 0:62 / /home/me/borg2 rw,nosuid,nodev,relatime shared:52 - fuse.borgfs borgfs rw,user_id=1000
93 22 0:63 / /mnt/restic rw,relatime shared:53 - ext4 restic rw
"""


def t(hour):
    return datetime(2026, 12, 21, hour, tzinfo=timezone.utc)


def put(path, content, like=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(content)
    if like:
        st = os.stat(like)
        os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))


def stamp(path, when):
    os.utime(path, (when.timestamp(), when.timestamp()))


class MountedCases:
    """A live file and a fake mount holding three snapshots of it.

    Snapshots, oldest first: s0 08:00 without the file, s1 09:00 "old", s2 10:00
    "current". Subclasses give ``snapshot_parent()``, the folder holding the
    snapshots, and ``backend(**kwargs)``."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = os.path.realpath(tmp.name)
        self.mount = os.path.join(root, "mnt")
        self.file = os.path.join(root, "live", "dir", "file.txt")
        put(self.file, "current")
        self.relative = self.file.lstrip("/")
        os.makedirs(os.path.join(self.snapshot_parent(), "s0", root.lstrip("/")))
        stamp(os.path.join(self.snapshot_parent(), "s0"), t(8))
        put(os.path.join(self.snapshot_parent(), "s1", self.relative), "old")
        stamp(os.path.join(self.snapshot_parent(), "s1"), t(9))
        put(os.path.join(self.snapshot_parent(), "s2", self.relative), "current", like=self.file)
        stamp(os.path.join(self.snapshot_parent(), "s2"), t(10))

    def lookup(self, backend, path=None):
        return registry.lookup([backend], Target.from_path(path or self.file))

    def test_versions_with_snapshot_times(self):
        backend = self.backend()
        self.assertTrue(backend.probe(Target.from_path(self.file)))
        versions = backend.versions(Target.from_path(self.file))
        self.assertEqual([v.time for v in versions], [t(10), t(9)])  # newest first
        self.assertEqual([v.source for v in versions], [backend.name] * 2)
        self.assertTrue(versions[1].uri.endswith("/s1/" + self.relative))

    def test_unchanged_copy_is_dropped(self):
        versions = self.lookup(self.backend())
        self.assertEqual([v.time for v in versions], [t(9)])

    def test_folder(self):
        versions = self.lookup(self.backend(), os.path.dirname(self.file))
        self.assertEqual([v.time for v in versions], [t(10), t(9)])
        self.assertTrue(all(v.is_dir for v in versions))

    def test_no_mount(self):
        self.assertFalse(self.backend(mounts=lambda: []).probe(Target.from_path(self.file)))

    def test_other_top_folder_is_not_backed_up(self):
        # /proc is not in the newest snapshot: not probed, no lookups in the mount
        self.assertFalse(self.backend().probe(Target.from_path("/proc/self/status")))

    def test_file_inside_the_mount_is_ignored(self):
        inside = os.path.join(self.snapshot_parent(), "s1", self.relative)
        self.assertFalse(self.backend().probe(Target.from_path(inside)))

    def test_unmounted_folder(self):
        backend = self.backend(mounts=lambda: [os.path.join(self.mount, "gone")])
        self.assertFalse(backend.probe(Target.from_path(self.file)))

    def test_time_budget_keeps_newest(self):
        ticks = iter(range(100))
        backend = self.backend(clock=lambda: next(ticks), budget_seconds=1.5)
        with self.assertLogs("nautilus-versions", "WARNING"):
            versions = backend.versions(Target.from_path(self.file))
        self.assertEqual([v.time for v in versions], [t(10)])

    def test_original_of(self):
        backend = self.backend()
        snap = os.path.join(self.snapshot_parent(), "s1")
        folder = os.path.dirname(self.relative)
        self.assertEqual(backend.original_of(os.path.join(snap, folder)), "/" + folder)
        self.assertEqual(backend.original_of(snap), "/")
        self.assertIsNone(backend.original_of(self.snapshot_parent()))  # the list of snapshots
        self.assertIsNone(backend.original_of(os.path.dirname(self.file)))  # live

    def test_registered_by_default(self):
        self.assertIn(self.backend().name, config.DEFAULT_BACKENDS)
        backends = registry.build(config.Config())
        self.assertIn(self.backend().title, [b.title for b in backends])
