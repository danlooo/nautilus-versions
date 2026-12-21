"""Grouping and merging of the versions every applicable backend found."""

import unittest
from datetime import datetime, timezone

from nautilus_versions_lib import registry
from nautilus_versions_lib.model import Target, Version

T1, T2, T3, T4 = (datetime(2026, 12, d, 10, tzinfo=timezone.utc) for d in (17, 18, 19, 20))


class Fake:
    def __init__(self, name, title, applies, versions):
        self.name, self.title, self.applies, self.found = name, title, applies, versions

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
            Fake("git", "git commits", True, [commit]),
            Fake("btrfs", "btrfs snapshots", True, [snap_same, snap]),
            Fake("zfs", "zfs snapshots", False, []),
            Fake("restic", "restic backups", True, [backup]),
        ]
        groups = registry.lookup_groups(backends, self.target)
        self.assertEqual([(g.name, g.versions) for g in groups],
                         [("git", [commit]), ("btrfs", [snap]), ("restic", [backup])])
        self.assertEqual([g.title for g in groups], ["git commits", "btrfs snapshots", "restic backups"])
        self.assertEqual(registry.lookup(backends, self.target), [commit, snap, backup])

    def test_real_backends_name_themselves(self):
        from nautilus_versions_lib import config

        titles = {b.name: b.title for b in registry.build(config.Config())}
        self.assertEqual(titles, {"git": "git commits", "btrfs": "btrfs snapshots",
                                  "zfs": "zfs snapshots", "restic": "restic backups",
                                  "borg": "borg backups"})

    def test_order_follows_config(self):
        backends = [Fake("restic", "restic backups", True, [version(T1, "restic", (1, 1))]),
                    Fake("git", "git commits", True, [version(T2, "git", ("git", "x"))])]
        self.assertEqual([g.name for g in registry.lookup_groups(backends, self.target)], ["restic", "git"])

    def test_none_only_if_nothing_applies(self):
        self.assertIsNone(registry.lookup_groups([Fake("a", "A", False, [])], self.target))
        both = [Fake("a", "A", False, []), Fake("b", "B", True, [])]
        self.assertEqual(registry.lookup_groups(both, self.target), [])
        self.assertEqual(registry.lookup(both, self.target), [])

    def test_empty_groups_are_left_out(self):
        current = self.target.identity
        same = version(T1, "btrfs", current)  # identical to the current file
        backends = [Fake("btrfs", "btrfs snapshots", True, [same]),
                    Fake("restic", "restic backups", True, [version(T2, "restic", (9, 9))])]
        self.assertEqual([g.name for g in registry.lookup_groups(backends, self.target)], ["restic"])
