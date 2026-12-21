"""The real Nautilus extension class, with the Nautilus 4.0 bindings.

Skipped without python3-nautilus, except in live CI runs, where it must run.
"""

import os
import re
import tempfile
import unittest
from datetime import datetime, timezone
from unittest import mock

from tests import live

try:
    import gi

    for version in ("4.0", "4.1"):  # Ubuntu 24.04, Fedora 45
        try:
            gi.require_version("Nautilus", version)
            break
        except ValueError:
            continue
    else:
        raise ValueError("no Nautilus 4.x typelib")
    gi.require_version("Gtk", "4.0")  # for the compare window; CI installs it
    from gi.repository import Gio, Gtk, Nautilus  # noqa: F401
except (ImportError, ValueError):
    if live.FS:
        raise
    gi = None

LABEL = re.compile(r"^(Today|Yesterday) \d{1,2}:\d{2}$")


class FileInfo:
    """The parts of Nautilus.FileInfo the extension uses."""

    def __init__(self, location):
        self.file = Gio.File.new_for_uri(location) if "://" in location else Gio.File.new_for_path(location)

    def get_uri_scheme(self):
        return self.file.get_uri_scheme()

    def get_location(self):
        return self.file

    def get_uri(self):
        return self.file.get_uri()


def show(items):
    """(label, sensitive, submenu labels or None) per item."""
    result = []
    for item in items:
        submenu = item.props.menu
        labels = [i.props.label for i in submenu.get_items()] if submenu else None
        result.append((item.props.label, item.props.sensitive, labels))
    return result


@unittest.skipIf(gi is None, "python3-nautilus not installed")
class LoaderTest(unittest.TestCase):
    def setUp(self):
        from nautilus_versions_lib import i18n

        self.i18n = i18n
        self.tmp = tempfile.TemporaryDirectory()
        env = {"XDG_CONFIG_HOME": self.tmp.name, "XDG_RUNTIME_DIR": self.tmp.name,
               "LANGUAGE": "", "LC_ALL": "", "LC_MESSAGES": "", "LANG": "C.UTF-8"}
        self.env = mock.patch.dict(os.environ, env)
        self.env.start()
        i18n._catalog = None

        import nautilus_versions

        self.ext = nautilus_versions.NautilusVersionsExtension()

    def tearDown(self):
        self.env.stop()
        self.i18n._catalog = None
        self.tmp.cleanup()

    def items(self, *paths):
        return show(self.ext.get_file_items([FileInfo(p) for p in paths]))

    def test_hidden_for_other_schemes_and_filesystems(self):
        self.assertEqual(self.items("trash:///file"), [])
        self.assertEqual(self.items("/proc/self/status"), [])
        self.assertEqual(self.items("/proc/self/status", "/proc/self/stat"), [])

    def test_not_available_on_network_and_cloud_storage(self):
        expected = [("Versions: not available", False, None)]
        # gvfs locations, e.g. Nextcloud through GNOME Online Accounts
        self.assertEqual(self.items("davs://cloud.example.org/remote.php/dav/files/me/notes.txt"), expected)
        self.assertEqual(self.items("sftp://example.org/file", "sftp://example.org/other"), expected)
        # a local path on an rclone, sshfs, NFS, SMB, ... mount
        with mock.patch("nautilus_versions_lib.backends.fs.is_remote", return_value=True):
            self.assertEqual(self.items("/proc/self/status"), expected)
            self.assertEqual(self.items("/proc/self/status", "/proc/self/stat"), expected)
        self.assertEqual(self.ext.get_file_items([]), [])

    def test_restore_inside_a_snapshot(self):
        snap = os.path.join(self.tmp.name, "snap")
        os.makedirs(snap)
        for name in ("a.txt", "b.txt"):
            open(os.path.join(snap, name), "w").close()

        class Snapshots:
            name, title = "fake", "fake snapshots"

            def probe(self, target):
                return False

            def versions(self, target):
                return []

            def original_of(self, directory):
                return "/live" if directory == snap else None

        self.ext.backends = [Snapshots()]
        a, b = os.path.join(snap, "a.txt"), os.path.join(snap, "b.txt")
        self.assertEqual(self.items(a, b), [("Versions", True, ["Restore"])])
        self.assertEqual(self.items(a, self.tmp.name), [])  # every selected item must have an origin
        with mock.patch("nautilus_versions_lib.actions.restore") as restore:
            self.ext.get_file_items([FileInfo(a)])[0].props.menu.get_items()[0].activate()
        items = restore.call_args.args[0]
        self.assertEqual([(r.source, r.original) for r in items], [(a, "/live/a.txt")])

        # many files: ask first
        from nautilus_versions_lib import config

        self.ext.config = config.Config(restore_warn_files=2)
        with mock.patch("nautilus_versions_lib.actions.restore") as restore, \
                mock.patch("nautilus_versions.picker.confirm_restore") as confirm:
            self.ext.get_file_items([FileInfo(a), FileInfo(b)])[0].props.menu.get_items()[0].activate()
        restore.assert_not_called()
        [(items, size, _warn_bytes, _new_window)] = [c.args for c in confirm.call_args_list]
        self.assertEqual((len(items), size.files), (2, 2))

    def test_selection_and_background_items_have_different_names(self):
        # Nautilus makes one action per item name for both menus together: equal
        # names let the folder's actions replace the selected item's.
        def names(items):
            result = []
            for item in items:
                result.append(item.props.name)
                if item.props.menu:
                    result += names(item.props.menu.get_items())
            return result

        repo = os.path.join(self.tmp.name, "repo")
        os.makedirs(repo)
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.org",
                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.org",
                   GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        import subprocess

        notes = os.path.join(repo, "notes.txt")
        for text in ("v1", "v2"):
            with open(notes, "w") as f:
                f.write(text)
            for args in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", text]):
                subprocess.run(["git", *args], cwd=repo, env=env, check=True, capture_output=True)
        with open(notes, "w") as f:
            f.write("edited")
        from nautilus_versions_lib import menu
        from nautilus_versions_lib.model import Target
        from nautilus_versions_lib.registry import lookup_groups

        target = Target.from_path(notes)
        groups = lookup_groups(self.ext.backends, target)
        selection = names([menu.build(target, groups, 15, on_compare=lambda: None, on_restore=lambda: None,
                                      scope=menu.SELECTION)])
        background = names([menu.build(target, groups, 15, on_compare=lambda: None, on_restore=lambda: None,
                                       scope=menu.BACKGROUND)])
        self.assertGreater(len(selection), 4)
        self.assertEqual(len(set(selection)), len(selection))
        self.assertFalse(set(selection) & set(background), set(selection) & set(background))
        self.assertFalse(set(selection) & set(names([menu.unavailable(menu.BACKGROUND)])))

    def test_translated_menu_text(self):
        from nautilus_versions_lib import menu

        os.environ["LANGUAGE"] = "de"
        self.i18n._catalog = None
        self.assertEqual(menu.unavailable().props.label, "Versionen: nicht verfügbar")


    def test_groups_get_headings(self):

        from nautilus_versions_lib import menu
        from nautilus_versions_lib.model import Target, Version
        from nautilus_versions_lib.registry import Group

        def v(day, source):
            return Version(datetime(2026, 12, day, 10, tzinfo=timezone.utc), f"file:///{source}/{day}", source, (day,))

        target = Target.from_path(__file__)
        groups = [Group("git", "git commits", [v(20, "git"), v(19, "git")]),
                  Group("btrfs", "btrfs snapshots", [v(18, "btrfs")])]
        now = datetime(2026, 12, 21, 12, tzinfo=timezone.utc)
        submenu = menu.build(target, groups, max_items=1, now=now).props.menu
        from nautilus_versions_lib.labels import format_label

        def label(group, n):
            return format_label(groups[group].versions[n].time, now)

        self.assertEqual(
            [(i.props.label, i.props.sensitive) for i in submenu.get_items()],
            [("All versions…", True), ("git commits", False), (label(0, 0), True), ("and 1 more", False),
             ("btrfs snapshots", False), (label(1, 0), True)],
        )
        # one group: still with its heading
        single = menu.build(target, groups[1:], max_items=5, now=now).props.menu
        self.assertEqual([(i.props.label, i.props.sensitive) for i in single.get_items()],
                         [("btrfs snapshots", False), (label(1, 0), True)])

    def test_git_commits_in_menu(self):
        import shutil
        import subprocess

        if shutil.which("git") is None:
            self.skipTest("git not installed")
        repo = os.path.join(self.tmp.name, "repo")
        os.makedirs(repo)
        env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
                   GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.org",
                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.org")
        notes = os.path.join(repo, "notes.txt")

        def git(*args):
            subprocess.run(["git", *args], cwd=repo, env=env, check=True, capture_output=True,
                           stdin=subprocess.DEVNULL, timeout=30)

        git("init", "-q")
        for text in ("v1", "v2"):
            with open(notes, "w") as f:
                f.write(text)
            git("add", "-A")
            git("commit", "-q", "-m", text)
        with open(notes, "w") as f:
            f.write("being edited")
        with mock.patch.dict(os.environ, {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}):
            [(label, sensitive, entries)] = self.items(notes)
        self.assertEqual((label, sensitive, entries[:3], len(entries)),
                         ("Versions", True, ["Compare…", "Restore…", "git commits"], 5))
        self.assertTrue(all(LABEL.match(e) for e in entries[3:]), entries)
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "nautilus-versions", "git")))  # nothing written


@unittest.skipIf(gi is None or not live.FS, "no live filesystem")
class LiveLoaderTest(LoaderTest):
    def path(self, name):
        return os.path.join(live.data_dir(), name)

    def test_versions_submenu(self):
        [(label, sensitive, entries)] = self.items(self.path("notes.txt"))
        # a heading even for one source; Compare… is always there (without a diff
        # tool its window says what to install)
        self.assertEqual((label, sensitive, entries[:3], len(entries)),
                         ("Versions", True, ["Compare…", "Restore…", self.heading()], 5))
        self.assertTrue(all(LABEL.match(e) for e in entries[3:]), entries)

    def heading(self):
        return {"btrfs": "btrfs snapshots", "zfs": "zfs snapshots", "restic": "restic backups", "borg": "borg backups",
                "git": "git commits"}[live.FS]

    def test_all_versions_entry(self):
        from nautilus_versions_lib import config

        self.ext.config = config.Config(max_menu_items=1)
        [(_, _, entries)] = self.items(self.path("notes.txt"))
        self.assertEqual(entries[:4], ["Compare…", "Restore…", "All versions…", self.heading()])
        self.assertEqual(len(entries), 6)
        self.assertRegex(entries[5], r"^and \d+ more$")

    def test_inside_a_snapshot(self):
        if live.FS != "btrfs":
            self.skipTest("versions inside snapshots: btrfs only")
        inside = os.path.join(live.snapshot_root(), "data.3", "notes.txt")
        [(label, _, entries)] = self.items(inside)
        self.assertEqual((label, entries[:3], len(entries)), ("Versions", ["Compare…", "Restore", "btrfs snapshots"], 4))
        with mock.patch("nautilus_versions.picker.open_picker") as open_picker, \
                mock.patch("nautilus_versions_lib.compare.git_preference", return_value=""):
            [item] = self.ext.get_file_items([FileInfo(inside)])
            item.props.menu.get_items()[0].activate()
        choices = open_picker.call_args.args[1]
        # the right-clicked copy first, by its snapshot's time, not as "Current version"
        self.assertEqual(choices[0].path, inside)
        self.assertTrue(LABEL.match(choices[0].label), choices[0].label)
        # sorted by its snapshot's time (data.3, after data.1), not as "now"
        data1 = next(c for c in choices[1:] if "/data.1/" in c.path)
        self.assertLess(data1.time, choices[0].time)
        self.assertLess(choices[0].time, datetime.now(timezone.utc))

    def test_not_available(self):
        expected = [("Versions: not available", False, None)]
        self.assertEqual(self.items(self.path("stable.txt")), expected)
        self.assertEqual(self.items(self.path("notes.txt"), self.path("stable.txt")), expected)

    def test_background_of_folder(self):
        if live.FS == "git":  # git versions are files only; another backend may still apply
            items = show(self.ext.get_background_items(FileInfo(self.path("dir"))))
            self.assertNotIn("git commits", [e for _, _, entries in items for e in entries or []])
            return
        [(label, _, entries)] = show(self.ext.get_background_items(FileInfo(self.path("dir"))))
        self.assertEqual((label, entries[:3], len(entries)), ("Versions", ["Compare…", "Restore…", self.heading()], 6))

    def installed(self, *names):
        return mock.patch(
            "nautilus_versions_lib.compare.shutil.which",
            lambda name: f"/usr/bin/{name}" if name in names else None,
        )

    def click_compare(self, path):
        """The tool the compare window would open with, and whether it is for folders."""
        file = FileInfo(path)
        [item] = self.ext.get_background_items(file) if os.path.isdir(path) else self.ext.get_file_items([file])
        [entry] = [i for i in item.props.menu.get_items() if i.props.label == "Compare…"]
        with mock.patch("nautilus_versions.picker.open_picker") as open_picker, \
                mock.patch("nautilus_versions_lib.compare.git_preference", return_value=""):
            entry.activate()
        [(_, _, tool, folders)] = [c.args for c in open_picker.call_args_list]
        return tool, folders

    def test_restore_entry_copies_the_picked_version_back(self):
        from nautilus_versions_lib import restore

        target = self.path("notes.txt")
        [item] = self.ext.get_file_items([FileInfo(target)])
        [entry] = [i for i in item.props.menu.get_items() if i.props.label == "Restore…"]
        with mock.patch("nautilus_versions.picker.open_restore") as open_restore:
            entry.activate()
        [args] = [c.args for c in open_restore.call_args_list]
        path, choices = args[:2]
        self.assertEqual((path, [c.group for c in choices]), (target, [self.heading()] * 2))  # no "Current version"
        oldest = choices[-1]
        found = restore.Restorable(oldest.local_path(), target, make_writable=oldest.materialize is not None)
        restored = restore.restore_now(found)
        self.addCleanup(os.unlink, restored)
        with open(restored) as f:
            self.assertEqual(f.read().strip(), "v1")
        self.assertEqual(os.path.dirname(restored), live.data_dir())

    def test_compare_entry_finds_tool_on_click(self):
        with self.installed("code"):
            tool, folders = self.click_compare(self.path("notes.txt"))
            self.assertEqual((tool.name, folders), ("code", False))
            if live.FS == "git":  # no folder versions in git
                return
            # VS Code can't compare folders: the window says what to install
            tool, folders = self.click_compare(self.path("dir"))
            self.assertEqual((tool, folders), (None, True))
        with self.installed("meld"):
            tool, _ = self.click_compare(self.path("dir"))
            self.assertEqual(tool.name, "meld")

    def test_compare_entry_without_tool(self):
        with self.installed():
            tool, _ = self.click_compare(self.path("notes.txt"))
            self.assertIsNone(tool)
