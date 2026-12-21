"""Versions on a real btrfs or zfs filesystem, restic or borg mount or git repository, as a non-root user.

The scenario (see .github/scripts/setup-*.sh) in the data folder:

    notes.txt   v1 -> snapshot 1 -> snapshot 2 (unchanged) -> v2 -> snapshot 3 -> v3 (current)
    stable.txt  never changes
    dir/        in every snapshot
    new.txt     created after the last snapshot

btrfs adds an unrelated subvolume whose snapshot sits next to the others, and
a snapper-style layout. zfs snapshot names sort differently from their order.
restic snapshots are backups s1, s2, s3 (tags) in a mounted repository.
borg snapshots are archives a1, a2, a3 in a mounted repository.
git snapshots are commits c1, c2 (changes another file), c3; new.txt is untracked.
"""

import os
import tempfile
import time
import unittest
from unittest import mock

from nautilus_versions_lib import actions, config, registry, restore
from nautilus_versions_lib.backends.git import GitBackend
from nautilus_versions_lib.model import Target
from tests import live


def lookup(path):
    return registry.lookup(registry.build(config.Config()), Target.from_path(path))


def content(path):
    with open(path, encoding="utf-8") as f:
        return f.read().strip()


def snapshot_name(version):
    relative = os.path.relpath(actions.local_path(version), live.snapshot_root())
    return relative.split(os.sep)[0]


class Scenario:
    """Shared by both filesystems. NOTES_SNAPSHOTS: expected snapshots of notes.txt."""

    NOTES_SNAPSHOTS: list[str] = []

    def snapshot_names(self, versions):
        return [snapshot_name(v) for v in versions]

    def path(self, name):
        return os.path.join(live.data_dir(), name)

    def test_runs_without_root(self):
        self.assertNotEqual(os.geteuid(), 0, "live tests must prove that no root is needed")

    def test_changed_file(self):
        versions = lookup(self.path("notes.txt"))
        self.assertEqual([content(actions.local_path(v)) for v in versions], ["v2", "v1"])
        self.assertEqual(self.snapshot_names(versions), self.NOTES_SNAPSHOTS)
        self.assertGreater(versions[0].time, versions[1].time)
        self.assertTrue(all(v.time.tzinfo is not None and not v.is_dir for v in versions))

    def test_unchanged_file_has_no_other_version(self):
        self.assertEqual(lookup(self.path("stable.txt")), [])

    def test_file_in_no_snapshot(self):
        self.assertEqual(lookup(self.path("new.txt")), [])

    def test_folder_lists_every_snapshot(self):
        versions = lookup(self.path("dir"))
        self.assertEqual(len(versions), 3)
        self.assertTrue(all(v.is_dir for v in versions))

    def test_other_filesystem_has_no_backend(self):
        self.assertIsNone(lookup("/proc/self/status"))

    def test_restore_next_to_the_original(self):
        target = self.path("notes.txt")
        oldest = actions.local_path(lookup(target)[-1])
        [found] = registry.restorables(registry.build(config.Config()), [oldest])
        self.assertEqual(found.original, target)
        restored = restore.restore_now(found)
        self.addCleanup(os.unlink, restored)
        self.assertEqual(os.path.dirname(restored), live.data_dir())
        self.assertRegex(os.path.basename(restored), r"^notes \(\d{4}-\d\d-\d\d \d\d\.\d\d\)\.txt$")
        self.assertEqual((content(restored), content(target)), ("v1", "v3"))
        self.assertTrue(os.access(restored, os.W_OK))

    def test_restore_offered_only_inside_snapshots(self):
        backends = registry.build(config.Config())
        self.assertIsNone(registry.restorables(backends, [self.path("notes.txt")]))

    def test_all_versions_folder(self):
        target = self.path("notes.txt")
        versions = lookup(target)
        with tempfile.TemporaryDirectory() as tmp:
            folder = actions.versions_folder(target, versions, root=tmp)
            links = sorted(os.listdir(folder))
            self.assertEqual(len(links), 2)
            self.assertEqual(sorted(content(os.path.join(folder, l)) for l in links), ["v1", "v2"])


@unittest.skipUnless(live.FS == "btrfs", "no live btrfs (see .github/scripts/setup-btrfs.sh)")
class LiveBtrfsTest(Scenario, unittest.TestCase):
    # data.2 equals data.1: the oldest of the run is kept.
    NOTES_SNAPSHOTS = ["data.3", "data.1"]

    def test_unrelated_snapshot_is_rejected(self):
        foreign = os.path.join(live.snapshot_root(), "other.1", "notes.txt")
        self.assertEqual(content(foreign), "foreign")  # the trap is real ...
        names = [snapshot_name(v) for v in lookup(self.path("notes.txt"))]
        self.assertNotIn("other.1", names)  # ... and verification by parent_uuid avoids it

    def test_versions_inside_a_snapshot(self):
        # data.3 holds v2: the other snapshots, data.1 and data.2 (both v1, the oldest kept);
        # not data.3 itself, not the live file, not the unrelated other.1
        inside = os.path.join(live.snapshot_root(), "data.3", "notes.txt")
        versions = lookup(inside)
        self.assertEqual([snapshot_name(v) for v in versions], ["data.1"])
        self.assertEqual(content(actions.local_path(versions[0])), "v1")
        # data.1 (v1): data.2 is the same, data.3 (v2) differs
        versions = lookup(os.path.join(live.snapshot_root(), "data.1", "notes.txt"))
        self.assertEqual([snapshot_name(v) for v in versions], ["data.3"])

    def test_snapper_layout(self):
        versions = lookup(os.path.join(live.ROOT, "home", "notes.txt"))
        self.assertEqual([content(actions.local_path(v)) for v in versions], ["h1"])
        self.assertIn("/home/.snapshots/1/snapshot/", actions.local_path(versions[0]))


@unittest.skipUnless(live.FS == "zfs", "no live zfs (see .github/scripts/setup-zfs.sh)")
class LiveZfsTest(Scenario, unittest.TestCase):
    # Created in the order zeta, alpha, mid; alpha equals zeta.
    NOTES_SNAPSHOTS = ["mid", "zeta"]

    def test_creation_times_without_root(self):
        # NV_ZFS_CREATION comes from zfs list run as root in the setup script.
        self.assertEqual(set(live.ZFS_CREATION), {"zeta", "alpha", "mid"})
        versions = lookup(self.path("notes.txt"))
        self.assertEqual(
            [int(v.time.timestamp()) for v in versions],
            [live.ZFS_CREATION["mid"], live.ZFS_CREATION["zeta"]],
        )

    def test_times_survive_mounting(self):
        lookup(self.path("dir"))  # mounts every snapshot
        versions = lookup(self.path("notes.txt"))  # a new backend instance
        self.assertEqual([snapshot_name(v) for v in versions], self.NOTES_SNAPSHOTS)

    def test_hidden_snapshot_folder(self):
        self.assertNotIn(".zfs", os.listdir(live.ROOT))  # snapdir=hidden, still reachable
        self.assertEqual(sorted(os.listdir(live.snapshot_root())), ["alpha", "mid", "zeta"])


@unittest.skipUnless(live.FS == "restic", "no live restic mount (see .github/scripts/setup-restic.sh)")
class LiveResticTest(Scenario, unittest.TestCase):
    # Backups s1, s2 (unchanged), s3; folder names are times, so tags name them here.
    NOTES_SNAPSHOTS = ["s3", "s1"]

    def snapshot_names(self, versions):
        tags = {when: tag for tag, when in live.RESTIC_TIMES.items()}
        return [tags.get(v.time, str(v.time)) for v in versions]

    def test_times_are_restic_snapshot_times(self):
        self.assertEqual(set(live.RESTIC_TIMES), {"s1", "s2", "s3"})
        versions = lookup(self.path("dir"))
        self.assertEqual(sorted(v.time for v in versions), sorted(live.RESTIC_TIMES.values()))
        self.assertTrue(all(v.source == "restic" for v in versions))

    def test_found_in_mountinfo(self):
        from nautilus_versions_lib.backends.restic import restic_mounts

        self.assertEqual(restic_mounts(), [live.RESTIC_MOUNT])


@unittest.skipUnless(live.FS == "borg", "no live borg mount (see .github/scripts/setup-borg.sh)")
class LiveBorgTest(Scenario, unittest.TestCase):
    # Archives a1, a2 (unchanged), a3; the archive names are the folder names.
    NOTES_SNAPSHOTS = ["a3", "a1"]

    def test_times_are_borg_archive_times(self):
        self.assertEqual(set(live.BORG_TIMES), {"a1", "a2", "a3"})
        versions = lookup(self.path("dir"))
        self.assertEqual({snapshot_name(v): v.time for v in versions}, live.BORG_TIMES)
        self.assertTrue(all(v.source == "borg" for v in versions))

    def test_found_in_mountinfo(self):
        from nautilus_versions_lib.backends.borg import borg_mounts

        self.assertEqual(borg_mounts(), [live.BORG_MOUNT])


@unittest.skipUnless(live.FS == "git", "no live git repository (see .github/scripts/setup-git.sh)")
class LiveGitTest(Scenario, unittest.TestCase):
    # c2 did not touch notes.txt, so git log never lists it; v3 is uncommitted.
    NOTES_SNAPSHOTS = ["c3", "c1"]

    def setUp(self):
        # Versions are written to $XDG_RUNTIME_DIR when used: a fresh one per test.
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": tmp.name})
        env.start()
        self.addCleanup(env.stop)

    def snapshot_names(self, versions):
        names = {seconds: name for name, seconds in live.GIT_TIMES.items()}
        return [names.get(int(v.time.timestamp()), str(v.time)) for v in versions]

    def test_folder_lists_every_snapshot(self):
        # git versions are files only (another backend may apply, e.g. when /tmp is on btrfs)
        self.assertFalse(GitBackend().probe(Target.from_path(self.path("dir"))))
        self.assertTrue(GitBackend().probe(Target.from_path(self.path("notes.txt"))))

    def test_files_written_only_when_used(self):
        versions = lookup(self.path("notes.txt"))
        self.assertTrue(all(v.materialize is not None for v in versions))
        for v in versions:
            path = v.uri[len("file://"):]
            self.assertFalse(os.path.exists(path), path)
        self.assertEqual(content(actions.local_path(versions[-1])), "v1")
        self.assertEqual(int(os.stat(actions.local_path(versions[-1])).st_mtime), live.GIT_TIMES["c1"])

    def long(self, name):
        start = time.monotonic()
        versions = lookup(os.path.join(live.GIT_LONG, name))
        print(f"\n  {name} in {live.GIT_LONG_COMMITS} commits: {len(versions)} versions "
              f"in {(time.monotonic() - start) * 1000:.0f} ms", end=" ")
        return versions

    def test_long_history_capped(self):
        # changed in every commit: the newest 100 commits, minus the one equal to the file
        versions = self.long("hot.txt")
        self.assertEqual(len(versions), 99)
        self.assertEqual(content(actions.local_path(versions[0])), f"hot {live.GIT_LONG_COMMITS - 1}")

    def test_rarely_changed_file_walks_whole_history_in_time(self):
        # changed only in the first commit: git walks all of them, within the 1 s limit
        versions = self.long("rare.txt")
        self.assertEqual(len(versions), 1)
        self.assertEqual(content(actions.local_path(versions[0])), "rare, committed once")
