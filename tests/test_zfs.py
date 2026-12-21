"""zfs backend against a real folder tree with faked filesystem facts."""

import os
import subprocess
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock

from nautilus_versions_lib import registry
from nautilus_versions_lib.backends import fs, zfs
from nautilus_versions_lib.backends.zfs import ZfsBackend
from nautilus_versions_lib.model import Target


def t(hour):
    return datetime(2026, 12, 21, hour, tzinfo=timezone.utc)


class ZfsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.realpath(self.tmp.name)
        self.ds = os.path.join(self.root, "ds")
        self.file = os.path.join(self.ds, "dir/file.txt")
        snap = os.path.join(self.ds, ".zfs/snapshot")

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
        put(f"{snap}/hourly-3/dir/file.txt", "no creation time known")
        os.makedirs(f"{snap}/daily-0")  # file did not exist yet
        self.fallback_time = datetime.fromtimestamp(os.stat(f"{snap}/hourly-3").st_mtime, tz=timezone.utc)

        self.mount = fs.Mount(dev=1, root="/", mountpoint=self.ds, fstype="zfs", source="tank/ds")
        self.calls = []
        self.backend = ZfsBackend(
            fs_type=lambda p: fs.ZFS_SUPER_MAGIC if p.startswith(self.ds) else 0,
            find_mount=lambda p: self.mount if p.startswith(self.ds) else None,
            creation_times=self.creation_times,
        )

    def creation_times(self, dataset):
        self.calls.append(dataset)
        return {f"{dataset}@daily-0": t(8), f"{dataset}@daily-1": t(9), f"{dataset}@daily-2": t(10)}

    def tearDown(self):
        self.tmp.cleanup()

    def names(self, versions):
        return [os.path.relpath(v.uri.removeprefix("file://"), self.ds) for v in versions]

    def test_probe(self):
        outside = os.path.join(self.root, "outside.txt")
        open(outside, "w").close()
        self.assertTrue(self.backend.probe(Target.from_path(self.file)))
        self.assertFalse(self.backend.probe(Target.from_path(outside)))

    def test_file_versions(self):
        versions = registry.lookup([self.backend], Target.from_path(self.file))
        # daily-2 equals the current file; daily-0 lacks it; hourly-3 uses the fallback time.
        by_name = dict(zip(self.names(versions), (v.time for v in versions)))
        self.assertEqual(by_name, {
            ".zfs/snapshot/daily-1/dir/file.txt": t(9),
            ".zfs/snapshot/hourly-3/dir/file.txt": self.fallback_time,
        })

    def test_directory_versions(self):
        versions = registry.lookup([self.backend], Target.from_path(os.path.join(self.ds, "dir")))
        self.assertEqual(len(versions), 3)  # daily-1, daily-2, hourly-3
        self.assertTrue(all(v.is_dir for v in versions))

    def test_creation_times_asked_once_per_new_snapshot(self):
        backend = ZfsBackend(
            cache_seconds=0,
            fs_type=lambda p: fs.ZFS_SUPER_MAGIC,
            find_mount=lambda p: self.mount,
            creation_times=self.creation_times,
        )
        target = Target.from_path(self.file)
        backend.versions(target)
        backend.versions(target)
        self.assertEqual(self.calls, ["tank/ds"])  # hourly-3 stays unknown, not asked again
        os.makedirs(os.path.join(self.ds, ".zfs/snapshot/daily-4"))
        backend.versions(target)
        self.assertEqual(self.calls, ["tank/ds", "tank/ds"])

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
