"""The restic backend on a folder tree shaped like a ``restic mount``."""

import os
import tempfile
import unittest
from datetime import datetime, timezone

from nautilus_versions_lib import registry
from nautilus_versions_lib.backends.restic import ResticBackend, restic_mounts
from nautilus_versions_lib.model import Target, Version

HOST = "myhost"
T1, T2, T3 = (datetime(2026, 12, d, 10, 0, 0, 123456, tzinfo=timezone.utc) for d in (18, 19, 20))


def ns(when):
    return int(when.timestamp()) * 10**9 + when.microsecond * 1000


class Tree:
    """A live folder and a fake restic mount with snapshots of it."""

    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.live = os.path.join(self.tmp.name, "live")
        self.mount = os.path.join(self.tmp.name, "mnt")
        os.makedirs(self.live)
        os.makedirs(os.path.join(self.mount, "hosts", HOST))

    def write(self, root, name, text, mtime_ns):
        path = os.path.join(root, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)
        os.utime(path, ns=(mtime_ns, mtime_ns))
        return path

    def snapshot(self, when, files, host=HOST):
        """files: {name: (text, mtime_ns)} at their live path inside the snapshot."""
        folder = os.path.join(self.mount, "hosts", host, when.strftime("%Y-%m-%dT%H:%M:%S"))
        root = folder + self.live  # full original path below the snapshot folder
        os.makedirs(root, exist_ok=True)
        for name, (text, mtime) in files.items():
            self.write(root, name, text, mtime)
        os.utime(folder, ns=(ns(when), ns(when)))  # restic: the snapshot time
        return folder

    def cleanup(self):
        self.tmp.cleanup()


class ResticTest(unittest.TestCase):
    def setUp(self):
        self.tree = Tree()
        self.addCleanup(self.tree.cleanup)
        self.mounts = [self.tree.mount]
        self.backend = ResticBackend(host=HOST, mounts=lambda: self.mounts)

    def target(self, name):
        return Target.from_path(os.path.join(self.tree.live, name))

    def scenario(self):
        t = self.tree
        t.snapshot(T1, {"notes.txt": ("v1", 1000), "stable.txt": ("s", 500)})
        t.snapshot(T2, {"notes.txt": ("v1", 1000), "stable.txt": ("s", 500)})  # unchanged
        t.snapshot(T3, {"notes.txt": ("v2", 2000), "stable.txt": ("s", 500)})
        t.write(t.live, "notes.txt", "v3", 3000)
        t.write(t.live, "stable.txt", "s", 500)

    def test_versions_with_snapshot_times(self):
        self.scenario()
        versions = registry.lookup([self.backend], self.target("notes.txt"))
        self.assertEqual([v.time for v in versions], [T3, T1])  # T2 equals T1: oldest kept
        self.assertTrue(all(v.source == "restic" and v.time.tzinfo for v in versions))
        self.assertTrue(versions[0].uri.endswith("/live/notes.txt"))
        self.assertEqual(registry.lookup([self.backend], self.target("stable.txt")), [])

    def test_other_hosts_and_latest_link_ignored(self):
        self.scenario()
        other = datetime(2026, 12, 21, tzinfo=timezone.utc)
        self.tree.snapshot(other, {"notes.txt": ("elsewhere", 4000)}, host="laptop")
        host_dir = os.path.join(self.tree.mount, "hosts", HOST)
        os.symlink(sorted(os.listdir(host_dir))[-1], os.path.join(host_dir, "latest"))
        versions = self.backend.versions(self.target("notes.txt"))
        self.assertEqual(sorted(v.time for v in versions), [T1, T2, T3])

    def test_probe(self):
        self.scenario()
        self.assertTrue(self.backend.probe(self.target("notes.txt")))
        # outside the backed-up tree: /proc is not in the snapshots
        self.assertFalse(self.backend.probe(Target.from_path("/proc/self/status")))
        # inside the mount itself
        inside = os.path.join(self.tree.mount, "hosts", HOST)
        self.assertFalse(self.backend.probe(Target.from_path(inside)))

    def test_no_mount_or_unreadable_mount(self):
        self.scenario()
        self.assertFalse(ResticBackend(host=HOST, mounts=lambda: []).probe(self.target("notes.txt")))
        gone = ResticBackend(host=HOST, mounts=lambda: [os.path.join(self.tree.tmp.name, "gone")])
        self.assertFalse(gone.probe(self.target("notes.txt")))
        other_host = ResticBackend(host="laptop", mounts=lambda: self.mounts)
        self.assertFalse(other_host.probe(self.target("notes.txt")))

    def test_time_budget_keeps_newest(self):
        self.scenario()
        ticks = iter(range(100))
        backend = ResticBackend(host=HOST, mounts=lambda: self.mounts, budget_seconds=2.5,  # deadline 2.5; checks at 1, 2, then 3 stops
                                clock=lambda: next(ticks))
        with self.assertLogs("nautilus-versions", "WARNING"):
            versions = backend.versions(self.target("notes.txt"))
        self.assertEqual([v.time for v in versions], [T3, T2])

    def test_folder_versions(self):
        self.scenario()
        self.tree.write(self.tree.live, "dir/a.txt", "a", 100)
        for when in (T1, T2):
            self.tree.snapshot(when, {"dir/a.txt": ("a", 100)})
        versions = registry.lookup([self.backend], self.target("dir"))
        self.assertEqual([(v.time, v.is_dir) for v in versions], [(T2, True), (T1, True)])


class ResticMountsTest(unittest.TestCase):
    def test_only_restic_fuse_mounts(self):
        text = "\n".join([
            "36 25 0:32 / /mnt/restic rw,nosuid,nodev,relatime - fuse restic ro,user_id=1000,group_id=1000",
            "37 25 0:33 / /mnt/r\\040two rw - fuse.restic restic ro",
            "38 25 0:34 / /run/user/1000/gvfs rw - fuse.gvfsd-fuse gvfsd-fuse rw",
            "39 25 0:35 / /data rw - ext4 restic rw",
        ])
        self.assertEqual(restic_mounts(lambda: text), ["/mnt/restic", "/mnt/r two"])


class Fake:
    def __init__(self, name, applies, versions):
        self.name, self.applies, self.found = name, applies, versions

    def probe(self, target):
        return self.applies

    def versions(self, target):
        return self.found


class MergedLookupTest(unittest.TestCase):
    def test_every_backend_that_applies_answers(self):
        target = Target.from_path(__file__)
        snap = Version(T1, "file:///snap/f", "btrfs", (1, 1))
        backup = Version(T2, "file:///restic/f", "restic", (1, 1))  # same content, later
        other = Version(T3, "file:///restic/g", "restic", (2, 2))
        backends = [Fake("btrfs", True, [snap]), Fake("zfs", False, []), Fake("restic", True, [backup, other])]
        self.assertEqual(registry.lookup(backends, target), [other, snap])

    def test_none_only_if_nothing_applies(self):
        target = Target.from_path(__file__)
        self.assertIsNone(registry.lookup([Fake("a", False, [])], target))
        self.assertEqual(registry.lookup([Fake("a", False, []), Fake("b", True, [])], target), [])
