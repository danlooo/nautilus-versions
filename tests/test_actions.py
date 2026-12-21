import os
import tempfile
import time
import unittest
from datetime import datetime, timezone
from unittest import mock

from nautilus_versions_lib import actions
from nautilus_versions_lib.model import Version


class VersionsFolderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_symlinks_named_by_date(self):
        when = datetime(2026, 12, 21, 9, 52, tzinfo=timezone.utc)
        versions = [
            Version(when, "file:///snap/a/my%20file.txt", "t", None),
            Version(when, "file:///snap/b/my%20file.txt", "t", None),
            Version(when, "sftp://host/x", "t", None),  # not local: skipped
        ]
        folder = actions.versions_folder("/home/u/my file.txt", versions, root=self.root)
        names = sorted(os.listdir(folder))
        stem = f"{when.astimezone():%Y-%m-%d %H.%M} my file.txt"
        self.assertEqual(names, [stem, f"{stem} (2)"])
        self.assertEqual(os.readlink(os.path.join(folder, stem)), "/snap/a/my file.txt")

    def test_recreated_on_each_call(self):
        v = Version(datetime.now(timezone.utc), "file:///x", "t", None)
        folder = actions.versions_folder("/f", [v, v], root=self.root)
        self.assertEqual(len(os.listdir(folder)), 2)
        folder = actions.versions_folder("/f", [v], root=self.root)
        self.assertEqual(len(os.listdir(folder)), 1)

    def test_root_path_name(self):
        folder = actions.versions_folder("/", [], root=self.root)
        self.assertTrue(os.path.basename(folder).startswith("root-"))

    def test_cleanup_removes_only_old_folders(self):
        old = actions.versions_folder("/old", [], root=self.root)
        new = actions.versions_folder("/new", [], root=self.root)
        past = time.time() - 2 * actions.MAX_FOLDER_AGE
        os.utime(old, (past, past))
        actions.cleanup_old_folders(root=self.root)
        self.assertFalse(os.path.exists(old))
        self.assertTrue(os.path.exists(new))

    def test_cleanup_without_root_folder(self):
        actions.cleanup_old_folders(root=os.path.join(self.root, "missing"))


class RevealTest(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self._orig = actions._file_manager
        actions._file_manager = lambda method, uris: self.calls.append((method, uris))

    def tearDown(self):
        actions._file_manager = self._orig

    def test_file_is_shown_selected_in_its_folder(self):
        actions.reveal(Version(datetime.now(timezone.utc), "file:///snap/etc/hosts", "t", None))
        self.assertEqual(self.calls, [("ShowItems", ["file:///snap/etc/hosts"])])

    def test_folder_is_opened_itself(self):
        actions.reveal(Version(datetime.now(timezone.utc), "file:///snap/etc", "t", None, is_dir=True))
        self.assertEqual(self.calls, [("ShowFolders", ["file:///snap/etc"])])

    def test_same_window(self):
        opened = []
        with mock.patch.object(actions, "_open_in_active_window", lambda uri: opened.append(uri) or True):
            actions.reveal(Version(datetime.now(timezone.utc), "file:///snap/etc/hosts", "t", None), new_window=False)
        self.assertEqual((opened, self.calls), (["file:///snap/etc/hosts"], []))

    def test_same_window_falls_back_to_new_window(self):
        with mock.patch.object(actions, "_open_in_active_window", return_value=False):
            actions.reveal(Version(datetime.now(timezone.utc), "file:///snap/etc", "t", None, is_dir=True),
                           new_window=False)
        self.assertEqual(self.calls, [("ShowFolders", ["file:///snap/etc"])])

    def test_new_window_by_default_never_touches_the_window(self):
        with mock.patch.object(actions, "_open_in_active_window") as here:
            actions.reveal(Version(datetime.now(timezone.utc), "file:///snap/etc/hosts", "t", None))
        here.assert_not_called()

    def test_open_with_command(self):
        launched = []
        version = Version(datetime.now(timezone.utc), "file:///snap/my%20notes.txt", "t", None)
        with mock.patch.object(actions, "launch", launched.append):
            actions.reveal(version, open_with="xdg-open")
            actions.reveal(version, open_with="code --new-window {path}")
        self.assertEqual(launched, [["xdg-open", "/snap/my notes.txt"],
                                    ["code", "--new-window", "/snap/my notes.txt"]])
        self.assertEqual(self.calls, [])

    def test_open_with_nautilus(self):
        with mock.patch.object(actions, "launch") as launch:
            actions.reveal(Version(datetime.now(timezone.utc), "file:///snap/etc", "t", None, is_dir=True),
                           open_with="nautilus")
        launch.assert_not_called()
        self.assertEqual(self.calls, [("ShowFolders", ["file:///snap/etc"])])

    def test_outside_nautilus_there_is_no_window(self):
        self.assertFalse(actions._open_in_active_window("file:///snap/etc"))


class OpenCommandTest(unittest.TestCase):
    def test_nautilus(self):
        self.assertIsNone(actions.open_command("nautilus", "/a"))
        self.assertIsNone(actions.open_command("", "/a"))

    def test_path_appended_without_placeholder(self):
        self.assertEqual(actions.open_command("xdg-open", "/s/a b.txt"), ["xdg-open", "/s/a b.txt"])

    def test_placeholder_is_one_argument_and_never_a_shell(self):
        path = "/s/$(rm -rf ~) 'x\".txt"
        self.assertEqual(actions.open_command("gedit --new-window {path}", path), ["gedit", "--new-window", path])
        self.assertEqual(actions.open_command("sh -c 'less \"$1\"' sh {path}", "/a"), ["sh", "-c", 'less "$1"', "sh", "/a"])
        self.assertEqual(actions.open_command("tool --file={path} {path}", "/a"), ["tool", "--file=/a", "/a"])
