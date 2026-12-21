"""btrfs backend against a real folder tree with faked subvolume metadata."""

import os
import tempfile
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from uuid import uuid4

from nautilus_versions_lib import registry
from nautilus_versions_lib.backends.btrfs import SUBVOL_ROOT_INODE, BtrfsBackend, SubvolInfo
from nautilus_versions_lib.config import Location
from nautilus_versions_lib.model import Target

UUID_A, UUID_B = uuid4(), uuid4()


def t(hour):
    return datetime(2026, 12, 21, hour, tzinfo=timezone.utc)


class FakeBtrfs:
    """Subvolumes by path: path -> (dev, uuid, parent_uuid, otime).

    Snapshots (with a parent_uuid) are read-only, as btrbk and snapper make
    them, unless listed in ``writable``."""

    def __init__(self, subvolumes, writable=()):
        self.subvolumes = subvolumes
        self.writable = set(writable)

    def _owner(self, path):
        path = os.path.abspath(path)
        best = None
        for root in self.subvolumes:
            if path == root or path.startswith(root + "/"):
                if best is None or len(root) > len(best):
                    best = root
        return best

    def stat(self, path):
        real = os.stat(path)
        owner = self._owner(path)
        if owner is None:
            return SimpleNamespace(st_dev=0, st_ino=real.st_ino)
        ino = SUBVOL_ROOT_INODE if os.path.abspath(path) == owner else real.st_ino + 1000
        return SimpleNamespace(st_dev=self.subvolumes[owner][0], st_ino=ino)

    def info(self, path):
        os.stat(path)  # raise like the real ioctl for missing paths
        owner = self._owner(path)
        if owner is None:
            raise OSError(25, "Inappropriate ioctl for device")
        dev, uuid, parent, otime = self.subvolumes[owner]
        read_only = parent is not None and owner not in self.writable
        return SubvolInfo(treeid=dev, uuid=uuid, parent_uuid=parent, otime=otime, flags=1 if read_only else 0)


class BtrfsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        r = self.root = self.tmp.name
        self.vol = os.path.join(r, "vol")
        self.file = os.path.join(self.vol, "dir/file.txt")

        def put(path, content, like=None):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                f.write(content)
            if like:
                st = os.stat(like)
                os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))

        put(self.file, "current")
        put(os.path.join(self.vol, ".snapshots/s1/dir/file.txt"), "old")
        put(os.path.join(self.vol, ".snapshots/s2/dir/file.txt"), "current", like=self.file)
        put(os.path.join(self.vol, ".snapshots/s3/dir/file.txt"), "older!")
        put(os.path.join(self.vol, ".snapshots/other/dir/file.txt"), "foreign")
        put(os.path.join(self.vol, ".snapshots/plain/dir/file.txt"), "not a subvolume")
        put(os.path.join(r, "elsewhere/snapA/dir/file.txt"), "from user location")
        os.makedirs(os.path.join(self.vol, ".snapshots/s4"))  # file did not exist yet

        snaps = os.path.join(self.vol, ".snapshots")
        self.fake = FakeBtrfs({
            self.vol: (1, UUID_A, None, t(0)),
            f"{snaps}/s1": (2, uuid4(), UUID_A, t(10)),
            f"{snaps}/s2": (3, uuid4(), UUID_A, t(11)),
            f"{snaps}/s3": (4, uuid4(), UUID_A, t(9)),
            f"{snaps}/s4": (5, uuid4(), UUID_A, t(8)),
            f"{snaps}/other": (6, uuid4(), UUID_B, t(12)),
            f"{r}/elsewhere/snapA": (7, uuid4(), UUID_A, t(7)),
        })
        self.backend = BtrfsBackend(
            locations=[Location(os.path.join(r, "elsewhere"), "snap*")],
            info=self.fake.info,
            stat=self.fake.stat,
            mountpoints=lambda: [],
        )

    def tearDown(self):
        self.tmp.cleanup()

    def names(self, versions):
        return [os.path.relpath(v.uri.removeprefix("file://"), self.root) for v in versions]

    def test_subvolume_root(self):
        self.assertEqual(self.backend.subvolume_root(os.path.join(self.vol, "dir")), self.vol)

    def test_file_versions_verified_and_distinct(self):
        versions = registry.lookup([self.backend], Target.from_path(self.file))
        # s2 equals the current file; "other" has a foreign parent; "plain" is no subvolume;
        # s4 lacks the file.
        self.assertEqual(self.names(versions), [
            "vol/.snapshots/s1/dir/file.txt",
            "vol/.snapshots/s3/dir/file.txt",
            "elsewhere/snapA/dir/file.txt",
        ])
        self.assertEqual([v.time for v in versions], [t(10), t(9), t(7)])
        self.assertFalse(any(v.is_dir for v in versions))

    def test_directory_versions_never_collapse(self):
        versions = registry.lookup([self.backend], Target.from_path(os.path.join(self.vol, "dir")))
        self.assertEqual(len(versions), 4)  # s1, s2, s3, snapA
        self.assertTrue(all(v.is_dir for v in versions))

    def test_subvolume_root_itself(self):
        versions = registry.lookup([self.backend], Target.from_path(self.vol))
        self.assertEqual(len(versions), 5)  # s1..s4 and snapA

    def test_not_btrfs(self):
        outside = os.path.join(self.root, "outside.txt")
        open(outside, "w").close()
        self.assertIsNone(registry.lookup([self.backend], Target.from_path(outside)))

    def test_applies(self):
        outside = os.path.join(self.root, "outside.txt")
        open(outside, "w").close()
        self.assertTrue(registry.applies([self.backend], Target.from_path(self.file)))
        self.assertFalse(registry.applies([self.backend], Target.from_path(outside)))

    def test_no_versions(self):
        new = os.path.join(self.vol, "new.txt")
        open(new, "w").close()
        self.assertEqual(registry.lookup([self.backend], Target.from_path(new)), [])

    def test_snapshot_list_is_cached(self):
        target = Target.from_path(self.file)
        self.backend.versions(target)
        os.makedirs(os.path.join(self.vol, ".snapshots/s5/dir"))
        calls = []
        info = self.fake.info
        self.backend._info = lambda p: calls.append(p) or info(p)
        self.backend.versions(target)
        self.assertEqual(len(calls), 1)  # only the subvolume root, no rescan


class SubvolInfoTest(unittest.TestCase):
    def test_unpack(self):
        import struct
        buf = bytearray(504)
        struct.pack_into("=Q", buf, 0, 257)
        a, b = uuid4(), uuid4()
        buf[296:312] = a.bytes
        buf[312:328] = b.bytes
        struct.pack_into("=QI", buf, 392, 1766310736, 500_000_000)
        info = SubvolInfo.unpack(buf)
        self.assertEqual((info.treeid, info.uuid, info.parent_uuid), (257, a, b))
        self.assertEqual(info.otime, datetime.fromtimestamp(1766310736.5, tz=timezone.utc))

    def test_unpack_nil_parent(self):
        self.assertIsNone(SubvolInfo.unpack(bytearray(504)).parent_uuid)


class InsideSnapshotTest(BtrfsTest):
    """A file inside a snapshot: the same file in the other snapshots of the same subvolume."""

    def inside(self, snapshot):
        return os.path.join(self.vol, ".snapshots", snapshot, "dir/file.txt")

    def test_other_snapshots_without_itself(self):
        versions = registry.lookup([self.backend], Target.from_path(self.inside("s1")))
        # s1 ("old") is the target; s2 equals the live file and is listed (it differs from s1);
        # s3 and snapA from the user location; "other" has a foreign parent; s4 lacks the file.
        self.assertEqual(self.names(versions), [
            "vol/.snapshots/s2/dir/file.txt",
            "vol/.snapshots/s3/dir/file.txt",
            "elsewhere/snapA/dir/file.txt",
        ])

    def test_identical_to_the_right_clicked_copy_are_dropped(self):
        s3 = self.inside("s3")
        with open(self.inside("s1")) as f, open(s3, "w") as g:
            g.write(f.read())
        st = os.stat(self.inside("s1"))
        os.utime(s3, ns=(st.st_atime_ns, st.st_mtime_ns))
        names = self.names(registry.lookup([self.backend], Target.from_path(self.inside("s1"))))
        self.assertNotIn("vol/.snapshots/s3/dir/file.txt", names)

    def test_original_gone(self):
        # the live subvolume was deleted: the snapshots still find each other
        del self.fake.subvolumes[self.vol]
        names = self.names(registry.lookup([self.backend], Target.from_path(self.inside("s1"))))
        self.assertIn("vol/.snapshots/s2/dir/file.txt", names)

    def test_writable_snapshot_counts_as_live(self):
        snap = os.path.join(self.vol, ".snapshots/s1")
        self.fake.writable.add(snap)
        self.assertEqual(registry.lookup([self.backend], Target.from_path(self.inside("s1"))), [])

    def test_snapshot_time(self):
        self.assertEqual(self.backend.snapshot_time(os.path.dirname(self.inside("s3"))), t(9))
        self.assertIsNone(self.backend.snapshot_time(os.path.join(self.vol, "dir")))


class OriginalTest(BtrfsTest):
    """Restore: from a folder inside a snapshot back to the live subvolume."""

    def test_folder_in_snapshot(self):
        snap = os.path.join(self.vol, ".snapshots/s1")
        self.assertEqual(self.backend.original_of(os.path.join(snap, "dir")), os.path.join(self.vol, "dir"))
        self.assertEqual(self.backend.original_of(snap), self.vol)

    def test_live_folder_has_none(self):
        self.assertIsNone(self.backend.original_of(os.path.join(self.vol, "dir")))

    def test_original_next_to_an_ancestor(self):
        # elsewhere/snapA is a snapshot of vol, which is not above it but next to elsewhere/
        snap = os.path.join(self.root, "elsewhere/snapA/dir")
        self.assertEqual(self.backend.original_of(snap), os.path.join(self.vol, "dir"))

    def test_original_from_mountinfo(self):
        mounted = tempfile.TemporaryDirectory()
        self.addCleanup(mounted.cleanup)
        self.fake.subvolumes[mounted.name] = (9, UUID_B, None, t(0))
        self.backend._mountpoints = lambda: [mounted.name]
        other = os.path.join(self.vol, ".snapshots/other/dir")
        self.assertEqual(self.backend.original_of(other), os.path.join(mounted.name, "dir"))

    def test_unknown_original(self):
        self.assertIsNone(self.backend.original_of(os.path.join(self.vol, ".snapshots/other/dir")))

    def test_writable_snapshot_is_live(self):
        # e.g. / after a snapper rollback, or Timeshift: not offered for restore
        snap = os.path.join(self.vol, ".snapshots/s1")
        self.fake.writable.add(snap)
        self.assertIsNone(self.backend.original_of(os.path.join(snap, "dir")))

    def test_not_btrfs(self):
        with self.assertRaises(OSError):
            self.backend.original_of(tempfile.gettempdir() + "/../")

    def test_read_only_flag_is_bit_0(self):
        buf = bytearray(504)
        buf[288] = 1
        self.assertTrue(SubvolInfo.unpack(buf).read_only)
        buf[288] = 2  # BTRFS_SUBVOL_RDONLY of other ioctls: not this one
        self.assertFalse(SubvolInfo.unpack(buf).read_only)
