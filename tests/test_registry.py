"""Grouping and merging of the versions every applicable backend found."""

import unittest
from datetime import datetime, timezone

from nautilus_versions_lib import registry
from nautilus_versions_lib.model import Target, Version

T1, T2, T3, T4 = (datetime(2026, 12, d, 10, tzinfo=timezone.utc) for d in (17, 18, 19, 20))


class Fake:
    def __init__(self, name, group, applies, versions):
        self.name, self.group, self.applies, self.found = name, group, applies, versions

    def probe(self, target):
        return self.applies

    def versions(self, target):
        return self.found


def version(when, source, identity):
    return Version(when, f"file:///{source}/{when:%d}", source, identity)


class LookupGroupsTest(unittest.TestCase):
    def setUp(self):
        self.target = Target.from_path(__file__)

    def test_groups_in_backend_order_duplicates_only_within_a_group(self):
        commit = version(T4, "git", ("git", "b1"))
        snap = version(T1, "btrfs", (1, 1))
        snap_same = version(T2, "btrfs", (1, 1))  # same content: collapses into snap
        backup = version(T3, "restic", (1, 1))  # same content as snap, other group: stays
        backends = [
            Fake("git", "git", True, [commit]),
            Fake("btrfs", "snapshots", True, [snap_same, snap]),
            Fake("zfs", "snapshots", False, []),
            Fake("restic", "backups", True, [backup]),
        ]
        groups = registry.lookup_groups(backends, self.target)
        self.assertEqual([(g.name, g.versions) for g in groups],
                         [("git", [commit]), ("snapshots", [snap]), ("backups", [backup])])
        self.assertEqual([g.title for g in groups], ["Git commits", "Snapshots", "Backups"])
        self.assertEqual(registry.lookup(backends, self.target), [commit, snap, backup])

    def test_two_backends_of_one_group_merge(self):
        a, b = version(T1, "btrfs", (1, 1)), version(T2, "zfs", (2, 2))
        backends = [Fake("btrfs", "snapshots", True, [a]), Fake("zfs", "snapshots", True, [b])]
        [group] = registry.lookup_groups(backends, self.target)
        self.assertEqual(group.versions, [b, a])

    def test_order_follows_config(self):
        backends = [Fake("restic", "backups", True, [version(T1, "restic", (1, 1))]),
                    Fake("git", "git", True, [version(T2, "git", ("git", "x"))])]
        self.assertEqual([g.name for g in registry.lookup_groups(backends, self.target)], ["backups", "git"])

    def test_none_only_if_nothing_applies(self):
        self.assertIsNone(registry.lookup_groups([Fake("a", "git", False, [])], self.target))
        both = [Fake("a", "git", False, []), Fake("b", "snapshots", True, [])]
        self.assertEqual(registry.lookup_groups(both, self.target), [])
        self.assertEqual(registry.lookup(both, self.target), [])

    def test_empty_groups_are_left_out(self):
        current = self.target.identity
        same = version(T1, "btrfs", current)  # identical to the current file
        backends = [Fake("btrfs", "snapshots", True, [same]),
                    Fake("restic", "backups", True, [version(T2, "restic", (9, 9))])]
        self.assertEqual([g.name for g in registry.lookup_groups(backends, self.target)], ["backups"])
