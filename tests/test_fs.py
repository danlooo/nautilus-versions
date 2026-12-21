import os
import unittest

from nautilus_versions_lib.backends import fs

MOUNTINFO = r"""22 1 0:21 / / rw,relatime shared:1 - btrfs /dev/nvme0n1p2 rw,ssd
40 22 0:45 / /tank/my\040data rw,xattr shared:20 - zfs tank/my\040data rw,xattr,posixacl
41 22 0:45 /sub /srv/bind rw shared:20 - zfs tank/my\040data rw
42 40 0:46 / /tank/my\040data/.zfs/snapshot/daily rw master:3 - zfs tank/my\040data@daily rw
broken line without separator
"""


class MountinfoTest(unittest.TestCase):
    def test_parse(self):
        mounts = fs.parse_mountinfo(MOUNTINFO)
        self.assertEqual(len(mounts), 4)
        m = mounts[1]
        self.assertEqual((m.dev, m.root, m.mountpoint, m.fstype, m.source),
                         (os.makedev(0, 45), "/", "/tank/my data", "zfs", "tank/my data"))
        self.assertEqual(mounts[2].root, "/sub")
        self.assertEqual(mounts[3].source, "tank/my data@daily")

    def test_find_mount_real(self):
        m = fs.find_mount("/proc/self")
        self.assertEqual((m.fstype, m.mountpoint), ("proc", "/proc"))


class FsTypeTest(unittest.TestCase):
    def test_proc(self):
        self.assertEqual(fs.fs_type("/proc"), 0x9FA0)  # PROC_SUPER_MAGIC

    def test_missing_path(self):
        with self.assertRaises(FileNotFoundError):
            fs.fs_type("/nonexistent/path")

    def test_root_type_matches_mountinfo(self):
        root = next(m for m in fs.parse_mountinfo(fs._read_mountinfo()) if m.mountpoint == "/")
        magic = {"btrfs": fs.BTRFS_SUPER_MAGIC, "zfs": fs.ZFS_SUPER_MAGIC}.get(root.fstype)
        if magic is None:
            self.skipTest(f"/ is {root.fstype}")
        self.assertEqual(fs.fs_type("/"), magic)


class IsRemoteTest(unittest.TestCase):
    def mountinfo(self, fstype, source="remote"):
        dev = os.stat("/").st_dev
        return f"30 1 {os.major(dev)}:{os.minor(dev)} / / rw - {fstype} {source} rw\n"

    def test_network_and_cloud_mounts(self):
        for fstype in ("fuse.rclone", "fuse.sshfs", "nfs4", "cifs", "davfs"):
            with self.subTest(fstype):
                self.assertTrue(fs.is_remote("/", lambda: self.mountinfo(fstype)))

    def test_local_and_other_fuse_mounts(self):
        for fstype in ("ext4", "btrfs", "fuseblk", "fuse.restic", "fuse"):
            with self.subTest(fstype):
                self.assertFalse(fs.is_remote("/", lambda: self.mountinfo(fstype)))

    def test_missing_path(self):
        self.assertFalse(fs.is_remote("/nonexistent/path", lambda: ""))
