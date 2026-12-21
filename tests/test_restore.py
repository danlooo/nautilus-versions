"""Restore: copying a version back next to its original, with real files and cp."""

import os
import stat
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock

from nautilus_versions_lib import registry, restore
from nautilus_versions_lib.restore import Restorable

WHEN = datetime(2026, 12, 18, 18, 0, tzinfo=timezone.utc)


def put(path, content, mtime=WHEN):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(content)
    os.utime(path, (mtime.timestamp(), mtime.timestamp()))


def read(path):
    with open(path) as f:
        return f.read()


def dated(name):
    """The dated name restore gives, in this machine's time zone."""
    stem, ext = restore.split_name(name, False)
    return f"{stem} ({WHEN.astimezone():%Y-%m-%d %H.%M}){ext}"


class NamesTest(unittest.TestCase):
    def test_split(self):
        self.assertEqual(restore.split_name("notes.txt", False), ("notes", ".txt"))
        self.assertEqual(restore.split_name("a.tar.gz", False), ("a", ".tar.gz"))
        self.assertEqual(restore.split_name(".bashrc", False), (".bashrc", ""))
        self.assertEqual(restore.split_name("Makefile", False), ("Makefile", ""))
        self.assertEqual(restore.split_name("photos.2025", True), ("photos.2025", ""))

    def test_candidates(self):
        names = restore.candidate_names("notes.txt", WHEN, False)
        local = WHEN.astimezone()
        self.assertEqual([next(names) for _ in range(4)], [
            "notes.txt",
            f"notes ({local:%Y-%m-%d %H.%M}).txt",
            f"notes ({local:%Y-%m-%d %H.%M}) (2).txt",
            f"notes ({local:%Y-%m-%d %H.%M}) (3).txt",
        ])


class RestoreTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.snap = os.path.join(self.root, "snap")
        self.live = os.path.join(self.root, "live")
        put(os.path.join(self.snap, "notes.txt"), "old")
        put(os.path.join(self.live, "notes.txt"), "current", mtime=datetime(2026, 12, 21, tzinfo=timezone.utc))

    def restorable(self, name, **kwargs):
        return Restorable(os.path.join(self.snap, name), os.path.join(self.live, name), **kwargs)

    def listing(self):
        return sorted(os.listdir(self.live))

    def test_next_to_the_original_never_replacing_it(self):
        path = restore.restore_now(self.restorable("notes.txt"))
        self.assertEqual(path, os.path.join(self.live, dated("notes.txt")))
        self.assertEqual((read(path), read(os.path.join(self.live, "notes.txt"))), ("old", "current"))
        self.assertEqual(os.stat(path).st_mtime, WHEN.timestamp())  # cp -a keeps times: dedupe sees it as that version
        self.assertEqual(self.listing(), [dated("notes.txt"), "notes.txt"])

    def test_again_gets_another_name(self):
        first = restore.restore_now(self.restorable("notes.txt"))
        second = restore.restore_now(self.restorable("notes.txt"))
        self.assertNotEqual(first, second)
        self.assertTrue(second.endswith(" (2).txt"), second)

    def test_deleted_original_gets_its_name_back(self):
        put(os.path.join(self.snap, "gone.txt"), "deleted later")
        path = restore.restore_now(self.restorable("gone.txt"))
        self.assertEqual(path, os.path.join(self.live, "gone.txt"))

    def test_deleted_folder_is_created(self):
        put(os.path.join(self.snap, "old", "deep.txt"), "x")
        r = Restorable(os.path.join(self.snap, "old", "deep.txt"), os.path.join(self.live, "old", "deep.txt"))
        self.assertEqual(restore.restore_now(r), os.path.join(self.live, "old", "deep.txt"))

    def test_folder_with_contents_and_links(self):
        put(os.path.join(self.snap, "dir", "a.txt"), "a")
        os.symlink("a.txt", os.path.join(self.snap, "dir", "link"))
        os.makedirs(os.path.join(self.live, "dir"))
        os.utime(os.path.join(self.snap, "dir"), (WHEN.timestamp(), WHEN.timestamp()))
        path = restore.restore_now(self.restorable("dir"))
        self.assertEqual(os.path.basename(path), f"dir ({WHEN.astimezone():%Y-%m-%d %H.%M})")
        self.assertEqual(read(os.path.join(path, "a.txt")), "a")
        self.assertEqual(os.readlink(os.path.join(path, "link")), "a.txt")
        self.assertEqual(os.listdir(os.path.join(self.live, "dir")), [])  # the live folder is untouched

    def test_read_only_git_copy_becomes_writable(self):
        os.chmod(os.path.join(self.snap, "notes.txt"), 0o444)
        path = restore.restore_now(self.restorable("notes.txt", make_writable=True))
        self.assertTrue(os.stat(path).st_mode & stat.S_IWUSR)

    def test_read_only_snapshot_file_stays_read_only(self):
        os.chmod(os.path.join(self.snap, "notes.txt"), 0o444)
        path = restore.restore_now(self.restorable("notes.txt"))
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o444)

    def test_failed_copy_leaves_nothing(self):
        with self.assertRaises(OSError):
            restore.restore_now(self.restorable("missing.txt"))
        self.assertEqual(self.listing(), ["notes.txt"])

    def test_cp_failure_is_cleaned_up(self):
        def failing(argv, **kwargs):
            put(argv[-1], "half")
            return mock.Mock(returncode=1, stderr="cp: No space left on device\n")

        with self.assertRaisesRegex(OSError, "No space left"):
            restore.restore_now(self.restorable("notes.txt"), run=failing)
        self.assertEqual(self.listing(), ["notes.txt"])

    def test_name_taken_while_copying(self):
        p = restore.plan(self.restorable("notes.txt"))
        put(p.temporary, "copied")
        put(os.path.join(self.live, dated("notes.txt")), "appeared meanwhile")
        path = restore.finish(p)
        self.assertTrue(path.endswith(" (2).txt"), path)
        self.assertEqual(read(os.path.join(self.live, dated("notes.txt"))), "appeared meanwhile")

    def test_rename_no_replace(self):
        a, b = os.path.join(self.root, "a"), os.path.join(self.live, "notes.txt")
        put(a, "a")
        with self.assertRaises(FileExistsError):
            restore.rename_no_replace(a, b)
        self.assertEqual(read(b), "current")

    def test_rename_no_replace_without_renameat2(self):
        a, b = os.path.join(self.root, "a"), os.path.join(self.live, "notes.txt")
        put(a, "a")
        with mock.patch.object(restore, "_renameat2", None):
            with self.assertRaises(FileExistsError):
                restore.rename_no_replace(a, b)
            restore.rename_no_replace(a, os.path.join(self.live, "new"))
        self.assertEqual(read(os.path.join(self.live, "new")), "a")


class Fake:
    name = "fake"

    def __init__(self, mapping, read_only_copies=False):
        self.mapping = mapping
        self.read_only_copies = read_only_copies
        self.asked = []

    def original_of(self, directory):
        self.asked.append(directory)
        return self.mapping.get(directory)


class RestorablesTest(unittest.TestCase):
    def test_every_path_needs_an_origin(self):
        backend = Fake({"/snap/1/home": "/home"})
        found = registry.restorables([backend], ["/snap/1/home/a", "/snap/1/home/b"], runtime_root="/run/x")
        self.assertEqual([(r.source, r.original) for r in found], [("/snap/1/home/a", "/home/a"), ("/snap/1/home/b", "/home/b")])
        self.assertEqual(backend.asked, ["/snap/1/home"])  # once per folder
        self.assertIsNone(registry.restorables([backend], ["/snap/1/home/a", "/home/a"], runtime_root="/run/x"))

    def test_first_backend_with_an_answer(self):
        backends = [Fake({}), Fake({"/g/repo-1/abc": "/repo"}, read_only_copies=True)]
        [found] = registry.restorables(backends, ["/g/repo-1/abc/f"], runtime_root="/run/x")
        self.assertEqual((found.original, found.make_writable), ("/repo/f", True))

    def test_broken_backend_is_skipped(self):
        class Broken(Fake):
            def original_of(self, directory):
                raise OSError("ENOTTY")

        self.assertIsNone(registry.restorables([Broken({})], ["/x/y"], runtime_root="/run/x"))

    def test_all_versions_links_are_followed(self):
        with tempfile.TemporaryDirectory() as tmp:
            put(os.path.join(tmp, "snap", "home", "a.txt"), "a")
            runtime = os.path.join(tmp, "runtime")
            os.makedirs(os.path.join(runtime, "a-1234"))
            link = os.path.join(runtime, "a-1234", "2026-12-18 18.00 a.txt")
            os.symlink(os.path.join(tmp, "snap", "home", "a.txt"), link)
            backend = Fake({os.path.join(tmp, "snap", "home"): "/home"})
            [found] = registry.restorables([backend], [link], runtime_root=runtime)
            self.assertEqual((found.source, found.original), (os.path.join(tmp, "snap", "home", "a.txt"), "/home/a.txt"))

    def test_links_inside_snapshots_stay_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "snap"))
            os.symlink("/etc/hostname", os.path.join(tmp, "snap", "link"))
            backend = Fake({os.path.join(tmp, "snap"): "/live"})
            [found] = registry.restorables([backend], [os.path.join(tmp, "snap", "link")], runtime_root="/run/x")
            self.assertEqual(found.source, os.path.join(tmp, "snap", "link"))


if __name__ == "__main__":
    unittest.main()
