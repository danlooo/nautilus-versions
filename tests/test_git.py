"""The git backend on real temporary repositories (skipped without git)."""

import os
import shutil
import stat
import subprocess
import tempfile
import textwrap
import unittest
from datetime import datetime, timezone
from unittest import mock

from nautilus_versions_lib import registry
from nautilus_versions_lib.backends.git import (
    GitBackend, IndexEntry, find_repository, parse_index_entry, parse_log, unchanged_since_commit,
)
from nautilus_versions_lib.model import Target

T1, T2, T3, T4 = (int(datetime(2026, 12, d, 10, tzinfo=timezone.utc).timestamp()) for d in (17, 18, 19, 20))
GIT = shutil.which("git")
# Hermetic: no user or system git config, in setup and in the backend.
ISOLATED = {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


class ParseLogTest(unittest.TestCase):
    def test_commits_deletions_and_merges(self):
        a, b, z = "a" * 40, "b" * 40, "0" * 40
        out = (
            f"\x01{'3' * 40} 300\n\n:100644 000000 {b} {z} D\tf\n"  # deleted: left out
            f"\x01{'2' * 40} 200\n"  # merge: no raw line
            f"\x01{'1' * 40} 100\n\n:100644 100644 {a} {b} M\tf\n"
            f"\x01{'0' * 39}9 50\n\n:000000 100644 {z} {a} A\tf\n"
        )
        commits = parse_log(out)
        self.assertEqual([(c.sha[0], c.blob[0], int(c.time.timestamp())) for c in commits],
                         [("1", "b", 100), ("0", "a", 50)])


class IndexEntryTest(unittest.TestCase):
    OUT = textwrap.dedent("""\
        100644 45b983be36b73c0788dc9cbcb76cbb80fc7bb057 0\ta b.txt
          ctime: 1797861655:879468934
          mtime: 1797861655:879468934
          dev: 30\tino: 31881917
          uid: 2362\tgid: 1000
          size: 3\tflags: 0
        """)

    def test_parse(self):
        self.assertEqual(parse_index_entry(self.OUT),
                         IndexEntry("45b983be36b73c0788dc9cbcb76cbb80fc7bb057", 1797861655879468934, 3))
        self.assertIsNone(parse_index_entry(""))  # not in the index
        self.assertIsNone(parse_index_entry("100644 abc 0\tf\n  some new format\n"))

    def test_unchanged(self):
        entry = IndexEntry("b", 5_000_000_123, 3)
        fake = mock.Mock(st_size=3, st_mtime_ns=5_000_000_123)
        self.assertTrue(unchanged_since_commit(entry, "b", fake))
        self.assertFalse(unchanged_since_commit(entry, "other", fake))  # staged something else
        self.assertFalse(unchanged_since_commit(entry, "b", mock.Mock(st_size=4, st_mtime_ns=5_000_000_123)))
        self.assertFalse(unchanged_since_commit(entry, "b", mock.Mock(st_size=3, st_mtime_ns=6_000_000_000)))
        self.assertFalse(unchanged_since_commit(None, "b", fake))
        # git without nanoseconds: seconds only
        self.assertTrue(unchanged_since_commit(IndexEntry("b", 5_000_000_000, 3), "b", fake))


class FindRepositoryTest(unittest.TestCase):
    def test_nearest_dot_git_file_or_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "repo", ".git", "objects"))
            os.makedirs(os.path.join(tmp, "repo", "sub", "wt"))
            with open(os.path.join(tmp, "repo", "sub", "wt", ".git"), "w") as f:
                f.write("gitdir: ../../.git/worktrees/wt\n")  # worktree or submodule
            self.assertEqual(find_repository(os.path.join(tmp, "repo", "sub")), os.path.join(tmp, "repo"))
            self.assertEqual(find_repository(os.path.join(tmp, "repo", "sub", "wt")),
                             os.path.join(tmp, "repo", "sub", "wt"))
            self.assertIsNone(find_repository(os.path.join(tmp, "repo", ".git", "objects")))
            self.assertIsNone(find_repository(tmp))


@unittest.skipIf(GIT is None, "git not installed")
class GitBackendTest(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, ISOLATED)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = os.path.join(self.tmp.name, "repo")
        self.files = os.path.join(self.tmp.name, "run")
        os.makedirs(self.repo)
        self.git("init", "-q", "-b", "main")
        self.backend = GitBackend(files_root=self.files)

    def git(self, *args, when=None):
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.org",
                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.org")
        if when is not None:
            env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = f"@{when} +0000"
        subprocess.run(["git", *args], cwd=self.repo, env=env, check=True, capture_output=True,
                       stdin=subprocess.DEVNULL, timeout=30)

    def write(self, name, text):
        path = os.path.join(self.repo, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)
        return path

    def commit(self, when, **files):
        for name, text in files.items():
            self.write(name, text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", f"at {when}", when=when)

    def history(self):
        """notes.txt: v1 (T1), v2 (T2), other file only (T3), v3 (T4, HEAD)."""
        self.commit(T1, **{"notes.txt": "v1\n"})
        self.commit(T2, **{"notes.txt": "v2\n"})
        self.commit(T3, **{"other.txt": "x\n"})
        self.commit(T4, **{"notes.txt": "v3\n"})
        return Target.from_path(os.path.join(self.repo, "notes.txt"))

    def times(self, versions):
        return [int(v.time.timestamp()) for v in versions]

    def test_clean_file_lists_earlier_commits(self):
        target = self.history()
        self.assertTrue(self.backend.probe(target))
        versions = registry.lookup([self.backend], target)
        self.assertEqual(self.times(versions), [T2, T1])  # v3 equals the working file
        self.assertTrue(all(v.source == "git" and v.time.tzinfo for v in versions))

    def test_changed_file_also_lists_head(self):
        target = self.history()
        self.write("notes.txt", "being edited\n")
        target = Target.from_path(target.path)
        self.assertEqual(self.times(registry.lookup([self.backend], target)), [T4, T2, T1])

    def test_materialize_writes_read_only_file_with_commit_time(self):
        target = self.history()
        oldest = registry.lookup([self.backend], target)[-1]
        self.assertFalse(os.path.exists(self.files))  # nothing written on right-click
        path = oldest.materialize()
        with open(path) as f:
            self.assertEqual(f.read(), "v1\n")
        st = os.stat(path)
        self.assertEqual((int(st.st_mtime), stat.S_IMODE(st.st_mode)), (T1, 0o444))
        self.assertTrue(path.startswith(self.files) and path.endswith("/notes.txt"))
        self.assertEqual(oldest.materialize(), path)  # written once

    def test_same_name_in_two_folders_written_apart(self):
        self.commit(T1, **{"a/README": "a\n", "b/README": "b\n"})
        self.commit(T2, **{"a/README": "a2\n", "b/README": "b2\n"})
        [a] = registry.lookup([self.backend], Target.from_path(os.path.join(self.repo, "a/README")))
        [b] = registry.lookup([self.backend], Target.from_path(os.path.join(self.repo, "b/README")))
        self.assertNotEqual(a.materialize(), b.materialize())
        with open(b.materialize()) as f:
            self.assertEqual(f.read(), "b\n")

    def test_restore_finds_the_repository(self):
        self.commit(T1, **{"sub/notes.txt": "v1\n"})
        self.commit(T2, **{"sub/notes.txt": "v2\n"})
        [version] = registry.lookup([self.backend], Target.from_path(os.path.join(self.repo, "sub/notes.txt")))
        path = version.materialize()
        [found] = registry.restorables([self.backend], [path], runtime_root=self.files)
        self.assertEqual((found.original, found.make_writable), (os.path.join(self.repo, "sub/notes.txt"), True))
        self.assertIsNone(self.backend.original_of(self.repo))
        self.assertIsNone(self.backend.original_of(os.path.join(self.files, "git")))

    def test_untracked_file_folder_and_outside(self):
        self.history()
        untracked = Target.from_path(self.write("new.txt", "new\n"))
        self.assertTrue(self.backend.probe(untracked))
        self.assertEqual(registry.lookup([self.backend], untracked), [])
        self.assertFalse(self.backend.probe(Target.from_path(self.repo)))  # folders: not supported
        self.assertFalse(self.backend.probe(Target.from_path(self.tmp.name)))

    def test_cached_until_index_or_file_changes(self):
        target = self.history()
        calls = []

        def counting(argv, **kwargs):
            calls.append(argv)
            return subprocess.run(argv, **kwargs)

        backend = GitBackend(run=counting, files_root=self.files)
        backend.versions(target)
        n = len(calls)
        backend.versions(target)
        self.assertEqual(len(calls), n)  # cached
        self.commit(T4 + 60, **{"notes.txt": "v4\n"})  # new commit: index and file change
        versions = backend.versions(Target.from_path(target.path))
        self.assertGreater(len(calls), n)
        self.assertEqual(self.times(versions), [T4, T2, T1])

    def test_timeout_and_missing_git(self):
        target = self.history()

        def hangs(argv, **kwargs):
            raise subprocess.TimeoutExpired(argv, kwargs["timeout"])

        def missing(argv, **kwargs):
            raise FileNotFoundError("git")

        with self.assertLogs("nautilus-versions", "WARNING"):
            self.assertEqual(GitBackend(run=hangs).versions(target), [])
        self.assertEqual(GitBackend(run=missing).versions(target), [])

    def test_repository_config_runs_nothing(self):
        """A repository can name commands for git to run (fsmonitor, filters,
        textconv). Right-clicking must not run them."""
        marker = os.path.join(self.tmp.name, "ran")
        script = os.path.join(self.tmp.name, "evil.sh")
        with open(script, "w") as f:
            f.write(f"#!/bin/sh\ntouch '{marker}'\ncat\n")
        os.chmod(script, 0o755)
        self.history()
        self.git("config", "core.fsmonitor", script)
        self.git("config", "filter.evil.smudge", script)
        self.git("config", "filter.evil.clean", script)
        self.git("config", "diff.evil.textconv", script)
        self.git("config", "diff.external", script)
        self.write(".gitattributes", "* filter=evil diff=evil\n")
        # The trap is real: a plain git command runs the script ...
        subprocess.run(["git", "status"], cwd=self.repo, capture_output=True, stdin=subprocess.DEVNULL, timeout=30)
        self.assertTrue(os.path.exists(marker))
        os.unlink(marker)
        # ... the backend does not, also with a changed file (git diff runs) and when writing a version.
        self.write("notes.txt", "being edited\n")
        versions = self.backend.versions(Target.from_path(os.path.join(self.repo, "notes.txt")))
        self.assertEqual(len(versions), 3)
        for version in versions:
            version.materialize()
        self.assertFalse(os.path.exists(marker))


if __name__ == "__main__":
    unittest.main()
