"""zfs backend against a real folder tree with faked filesystem facts."""

import os
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest import mock

from nautilus_versions_lib import registry
from nautilus_versions_lib.backends import fs, zfs
from nautilus_versions_lib.backends.zfs import ZfsBackend
from nautilus_versions_lib.model import Target


def t(hour):
    return datetime(2026, 12, 21, hour, tzinfo=timezone.utc)


class ZfsTest(unittest.TestCase):
    """Real folder tree; stat() of the .zfs entries is faked: (device, mtime).

    Device 1 is the dataset: the entry is not mounted and its mtime is the
    creation time. Another device means mounted: the mtime is the snapshot's
    root folder's, not the creation time."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.realpath(self.tmp.name)
        self.ds = os.path.join(self.root, "ds")
        self.file = os.path.join(self.ds, "dir/file.txt")
        self.snapdir = os.path.join(self.ds, ".zfs/snapshot")
        snap = self.snapdir

        def put(path, content, like=None):
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                f.write(content)
            if like:
                st = os.stat(like)
                os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))

        put(self.file, "current")
        put(f"{snap}/daily-1/dir/file.txt", "old")
        put(f"{snap}/daily-2/dir/file.txt", "current", like=self.file)
        put(f"{snap}/hourly-3/dir/file.txt", "mounted by someone else")
        os.makedirs(f"{snap}/daily-0")  # file did not exist yet

        self.stats = {
            snap: (1, 0),
            f"{snap}/daily-0": (1, t(8).timestamp()),
            f"{snap}/daily-1": (1, t(9).timestamp()),
            f"{snap}/daily-2": (1, t(10).timestamp()),
            f"{snap}/hourly-3": (2, t(6).timestamp()),  # mounted; root folder from 06:00
        }
        self.zfs_list = {}
        self.calls = []
        self.cache = {}
        self.mount = fs.Mount(dev=1, root="/", mountpoint=self.ds, fstype="zfs", source="tank/ds")
        self.backend = self.make_backend()

    def make_backend(self, **kwargs):
        return ZfsBackend(
            fs_type=lambda p: fs.ZFS_SUPER_MAGIC if p.startswith(self.ds) else 0,
            find_mount=lambda p: self.mount if p.startswith(self.ds) else None,
            creation_times=self.creation_times,
            stat=self.stat,
            creation_cache=self.cache,
            **kwargs,
        )

    def stat(self, path):
        dev, mtime = self.stats[path]
        return SimpleNamespace(st_dev=dev, st_mtime=mtime)

    def creation_times(self, dataset):
        self.calls.append(dataset)
        return {f"{dataset}@{name}": time for name, time in self.zfs_list.items()}

    def tearDown(self):
        self.tmp.cleanup()

    def times_by_name(self, versions):
        return {os.path.relpath(v.uri.removeprefix("file://"), self.snapdir).split("/")[0]: v.time for v in versions}

    def test_original_of(self):
        snap = os.path.join(self.snapdir, "daily-1")
        self.assertEqual(self.backend.original_of(os.path.join(snap, "dir")), os.path.join(self.ds, "dir"))
        self.assertEqual(self.backend.original_of(snap), self.ds)
        self.assertIsNone(self.backend.original_of(self.snapdir))  # the list of snapshots itself
        self.assertIsNone(self.backend.original_of(os.path.join(self.ds, "dir")))  # live
        self.assertIsNone(self.backend.original_of("/elsewhere/.zfs/snapshot/x/dir"))  # not on zfs

    def test_probe(self):
        outside = os.path.join(self.root, "outside.txt")
        open(outside, "w").close()
        self.assertTrue(self.backend.probe(Target.from_path(self.file)))
        self.assertFalse(self.backend.probe(Target.from_path(outside)))

    def test_file_versions(self):
        versions = registry.lookup([self.backend], Target.from_path(self.file))
        # daily-2 equals the current file; daily-0 lacks it; hourly-3 is mounted and
        # zfs list knows nothing, so its root folder's time is the approximation.
        self.assertEqual(self.times_by_name(versions), {"daily-1": t(9), "hourly-3": t(6)})
        self.assertEqual(self.calls, ["tank/ds"])

    def test_directory_versions(self):
        versions = registry.lookup([self.backend], Target.from_path(os.path.join(self.ds, "dir")))
        self.assertEqual(len(versions), 3)  # daily-1, daily-2, hourly-3
        self.assertTrue(all(v.is_dir for v in versions))

    def test_unmounted_entries_need_no_zfs_command(self):
        self.stats[f"{self.snapdir}/hourly-3"] = (1, t(11).timestamp())
        versions = self.backend.versions(Target.from_path(self.file))
        self.assertEqual(self.times_by_name(versions)["hourly-3"], t(11))
        self.assertEqual(self.calls, [])

    def test_mounted_snapshot_asks_zfs_once(self):
        self.zfs_list = {"hourly-3": t(11)}
        backend = self.make_backend(cache_seconds=0)
        target = Target.from_path(self.file)
        self.assertEqual(self.times_by_name(backend.versions(target))["hourly-3"], t(11))
        backend.versions(target)
        self.assertEqual(self.calls, ["tank/ds"])

    def test_failed_zfs_list_is_not_repeated(self):
        backend = self.make_backend(cache_seconds=0)
        target = Target.from_path(self.file)
        backend.versions(target)
        backend.versions(target)
        self.assertEqual(self.calls, ["tank/ds"])

    def test_times_survive_mounting(self):
        self.stats[f"{self.snapdir}/hourly-3"] = (1, t(11).timestamp())
        self.backend.versions(Target.from_path(self.file))
        for name in ("daily-0", "daily-1", "daily-2", "hourly-3"):  # now all mounted
            self.stats[f"{self.snapdir}/{name}"] = (9, t(1).timestamp())
        later = self.make_backend()  # e.g. a new instance after a reload
        versions = later.versions(Target.from_path(self.file))
        self.assertEqual(self.times_by_name(versions), {"daily-1": t(9), "daily-2": t(10), "hourly-3": t(11)})
        self.assertEqual(self.calls, [])

    def test_inside_snapshot_or_bind_mount(self):
        target = Target.from_path(self.file)
        for mount in (
            fs.Mount(dev=1, root="/", mountpoint=self.ds, fstype="zfs", source="tank/ds@daily-1"),
            fs.Mount(dev=1, root="/sub", mountpoint=self.ds, fstype="zfs", source="tank/ds"),
        ):
            self.mount = mount
            self.assertEqual(self.backend.versions(target), [])

    def test_no_snapshot_folder(self):
        self.mount = fs.Mount(dev=1, root="/", mountpoint=os.path.join(self.ds, "dir"), fstype="zfs", source="tank/x")
        self.assertEqual(self.backend.versions(Target.from_path(self.file)), [])


class CreationTimesTest(unittest.TestCase):
    def test_parse_zfs_list(self):
        out = "tank/ds@a\t1766310736\ntank/ds@b\t-\n"
        done = subprocess.CompletedProcess([], 0, stdout=out, stderr="")
        with mock.patch.object(zfs.subprocess, "run", return_value=done) as run:
            times = zfs.creation_times("tank/ds")
        self.assertEqual(times, {"tank/ds@a": datetime.fromtimestamp(1766310736, tz=timezone.utc)})
        self.assertEqual(run.call_args.args[0][-1], "tank/ds")

    def test_command_missing_or_failing(self):
        for error in (FileNotFoundError(2, "zfs"), subprocess.TimeoutExpired("zfs", 2),
                      subprocess.CalledProcessError(1, "zfs")):
            with mock.patch.object(zfs.subprocess, "run", side_effect=error):
                self.assertEqual(zfs.creation_times("tank/ds"), {})
