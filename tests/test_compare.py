import unittest
from datetime import datetime, timedelta, timezone

import subprocess

from nautilus_versions_lib.compare import (
    Choice, choices, find_tool, git_preference, git_tool, largest_file, missing_message, ordered, parse_git_config,
)
from nautilus_versions_lib.labels import DateFormats
from nautilus_versions_lib.model import Version
from nautilus_versions_lib.registry import Group

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=timezone(timedelta(hours=1)))


def installed(*names):
    return lambda name: f"/usr/bin/{name}" if name in names else None


class FindToolTest(unittest.TestCase):
    def test_preference_order(self):
        self.assertEqual(find_tool(False, which=installed("code", "meld")).name, "meld")
        self.assertEqual(find_tool(False, which=installed("code", "kdiff3")).name, "code")

    def test_folders_need_a_folder_capable_tool(self):
        self.assertIsNone(find_tool(True, which=installed("code", "codium")))
        self.assertEqual(find_tool(True, which=installed("code", "kdiff3")).name, "kdiff3")

    def test_configured_tool_first(self):
        self.assertEqual(find_tool(False, "code", which=installed("code", "meld")).name, "code")

    def test_configured_tool_missing_or_unknown(self):
        self.assertEqual(find_tool(False, "kdiff3", which=installed("meld")).name, "meld")
        with self.assertLogs("nautilus-versions", "WARNING"):
            self.assertEqual(find_tool(False, "vimdiff", which=installed("meld")).name, "meld")

    def test_nothing_installed(self):
        self.assertIsNone(find_tool(False, which=installed()))

    def test_command(self):
        tool = find_tool(False, which=installed("code"))
        self.assertEqual(tool.command("/old", "/new"), ["/usr/bin/code", "--diff", "/old", "/new"])


class ChoicesTest(unittest.TestCase):
    def test_current_first_then_versions(self):
        versions = [
            Version(NOW - timedelta(hours=1), "file:///snap/2/a%20b.txt", "t", None),
            Version(NOW - timedelta(days=3), "file:///snap/1/a%20b.txt", "t", None),
            Version(NOW, "sftp://host/a", "t", None),  # not local: left out
        ]
        result = choices("/home/a b.txt", [Group("btrfs", "btrfs snapshots", versions)], DateFormats(), now=NOW, tz=NOW.tzinfo)
        self.assertEqual([c.label for c in result], ["Current version", "Today 11:00", "18 Dec 2026 12:00"])
        self.assertEqual([c.path for c in result], ["/home/a b.txt", "/snap/2/a b.txt", "/snap/1/a b.txt"])
        self.assertEqual([c.group for c in result], ["", "btrfs snapshots", "btrfs snapshots"])

    def test_git_versions_written_only_when_compared(self):
        written = []

        def materialize():
            written.append(1)
            return "/run/git/abc/f"

        version = Version(NOW - timedelta(hours=2), "file:///run/git/abc/f", "git", ("git", "abc"),
                          materialize=materialize)
        snap = Version(NOW - timedelta(hours=1), "file:///snap/2/f", "btrfs", None)
        result = choices("/home/f", [Group("git", "git commits", [version]), Group("btrfs", "btrfs snapshots", [snap])],
                         DateFormats(), now=NOW, tz=NOW.tzinfo)
        self.assertEqual([c.group for c in result], ["", "git commits", "btrfs snapshots"])
        self.assertEqual((result[1].path, written), ("", []))
        self.assertEqual(result[1].local_path(), "/run/git/abc/f")
        self.assertEqual(result[2].local_path(), "/snap/2/f")
        self.assertEqual(written, [1])

    def test_ordered_older_first(self):
        old, new = Choice("old", "/o", NOW - timedelta(1)), Choice("new", "/n", NOW)
        self.assertEqual(ordered(new, old), (old, new))
        self.assertEqual(ordered(old, new), (old, new))


class MissingMessageTest(unittest.TestCase):
    def test_names_tools_that_would_work(self):
        self.assertIn("Visual Studio Code", missing_message(folders=False))
        self.assertNotIn("Visual Studio Code", missing_message(folders=True))
        self.assertIn("KDiff3", missing_message(folders=True))


def git_output(*entries):
    return "".join(f"{key}\n{value}\0" for key, value in entries)


class GitTest(unittest.TestCase):
    def test_parse_later_wins_and_bare_keys(self):
        out = git_output(("diff.tool", "kdiff3"), ("user.name", "A\nB"), ("diff.tool", "meld")) + "core.flag\0"
        self.assertEqual(parse_git_config(out), {"diff.tool": "meld", "user.name": "A\nB", "core.flag": ""})

    def test_builtin_names(self):
        self.assertEqual(git_tool({"diff.tool": "meld"}), "meld")
        self.assertEqual(git_tool({"diff.tool": "vscode"}), "code")
        self.assertEqual(git_tool({"diff.tool": "vscodium"}), "codium")

    def test_guitool_before_tool(self):
        self.assertEqual(git_tool({"diff.tool": "vimdiff", "diff.guitool": "kdiff3"}), "kdiff3")
        # an unknown guitool falls through to diff.tool
        self.assertEqual(git_tool({"diff.guitool": "bc", "diff.tool": "meld"}), "meld")

    def test_custom_cmd(self):
        config = {"diff.tool": "default-difftool",
                  "difftool.default-difftool.cmd": "code --wait --diff $LOCAL $REMOTE"}
        self.assertEqual(git_tool(config), "code")
        config["difftool.default-difftool.cmd"] = "/usr/bin/meld \"$LOCAL\" \"$REMOTE\""
        self.assertEqual(git_tool(config), "meld")

    def test_unknown_or_unset(self):
        self.assertEqual(git_tool({}), "")
        self.assertEqual(git_tool({"diff.tool": "vimdiff"}), "")
        self.assertEqual(git_tool({"diff.tool": "x", "difftool.x.cmd": "broken 'quote"}), "")

    def test_runs_git_config(self):
        calls = []

        def run(argv, **kwargs):
            calls.append((argv, kwargs["timeout"]))
            return subprocess.CompletedProcess(argv, 0, git_output(("diff.tool", "meld")), "")

        self.assertEqual(git_preference(run), "meld")
        self.assertEqual(calls, [(["git", "config", "--list", "-z"], 2)])

    def test_no_git_or_failure(self):
        def missing(argv, **kwargs):
            raise FileNotFoundError(argv[0])

        def hangs(argv, **kwargs):
            raise subprocess.TimeoutExpired(argv, kwargs["timeout"])

        def fails(argv, **kwargs):
            return subprocess.CompletedProcess(argv, 128, "", "fatal")

        for run in (missing, hangs, fails):
            self.assertEqual(git_preference(run), "")

    def test_real_git_does_not_fail(self):
        self.assertIn(git_preference(), ("", "meld", "code", "codium", "kdiff3"))


class LargestFileTest(unittest.TestCase):
    def test_files_only_and_missing_ignored(self):
        import os
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            small, big = os.path.join(tmp, "small"), os.path.join(tmp, "big")
            with open(small, "wb") as f:
                f.write(b"x" * 10)
            with open(big, "wb") as f:
                f.truncate(5000)
            self.assertEqual(largest_file([small, big, tmp, os.path.join(tmp, "gone")]), 5000)
            self.assertEqual(largest_file([tmp]), 0)
