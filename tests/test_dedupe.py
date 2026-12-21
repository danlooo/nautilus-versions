import unittest
from datetime import datetime, timedelta, timezone

from nautilus_versions_lib.dedupe import distinct
from nautilus_versions_lib.model import Version

T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)


def v(day, identity):
    return Version(time=T0 + timedelta(days=day), uri=f"file:///s{day}/f", source="test", identity=identity)


class DedupeTest(unittest.TestCase):
    def test_sorted_newest_first(self):
        result = distinct([v(1, "a"), v(3, "c"), v(2, "b")], current="x")
        self.assertEqual([x.identity for x in result], ["c", "b", "a"])

    def test_keeps_oldest_of_each_run(self):
        result = distinct([v(1, "a"), v(2, "a"), v(3, "b"), v(4, "b"), v(5, "a"), v(6, "a")], current="x")
        self.assertEqual([(x.time.day, x.identity) for x in result], [(6, "a"), (4, "b"), (2, "a")])

    def test_run_identical_to_current_is_dropped_entirely(self):
        result = distinct([v(1, "a"), v(2, "cur"), v(3, "cur"), v(4, "a")], current="cur")
        self.assertEqual([(x.time.day, x.identity) for x in result], [(5, "a"), (2, "a")])

    def test_drops_versions_identical_to_current(self):
        result = distinct([v(1, "a"), v(2, "cur"), v(3, "cur")], current="cur")
        self.assertEqual([x.identity for x in result], ["a"])

    def test_none_identity_never_collapses(self):
        result = distinct([v(1, None), v(2, None), v(3, None)], current=None)
        self.assertEqual(len(result), 3)

    def test_empty(self):
        self.assertEqual(distinct([], current=None), [])
