"""Measuring selections for the size warnings, on real folder trees."""

import os
import tempfile
import unittest

from nautilus_versions_lib import measure
from nautilus_versions_lib.measure import Size


def put(path, size):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(b"x" * size)


class MeasureTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        put(os.path.join(self.root, "big.bin"), 5000)
        for n in range(10):
            put(os.path.join(self.root, "tree", f"d{n % 3}", f"{n}.txt"), 100)
        os.symlink(os.path.join(self.root, "tree"), os.path.join(self.root, "tree", "loop"))

    def path(self, name):
        return os.path.join(self.root, name)

    def test_whole_tree_links_not_followed(self):
        # 10 files and the link itself (its own size: the length of its target)
        size = measure.measure([self.path("tree")])
        self.assertEqual((size.files, size.complete), (11, True))
        self.assertEqual(size.bytes, 1000 + len(os.path.join(self.root, "tree")))

    def test_files_and_missing(self):
        self.assertEqual(measure.measure([self.path("big.bin"), self.path("gone")]), Size(5000, 1))

    def test_stops_at_a_limit(self):
        size = measure.measure([self.path("tree")], max_files=3)
        self.assertGreaterEqual(size.files, 3)
        self.assertFalse(size.complete and size.files < 11)

    def test_stops_when_time_is_up(self):
        ticks = iter([0, 0, 5, 5, 5])
        size = measure.measure([self.path("tree")], deadline=1, clock=lambda: next(ticks))
        self.assertFalse(size.complete)

    def test_largest_each_on_its_own(self):
        tree, big = self.path("tree"), self.path("big.bin")
        self.assertEqual(measure.largest([tree, big], 4000, 0), Size(5000, 1))
        self.assertIsNone(measure.largest([tree, big], 6000, 0))  # 6000 only in total
        self.assertEqual(measure.largest([big, tree], 0, 5).files >= 5, True)
        self.assertIsNone(measure.largest([tree, big], 0, 0))  # both off

    def test_total_together(self):
        tree, big = self.path("tree"), self.path("big.bin")
        self.assertIsNotNone(measure.total([tree, big], 6000, 0))
        self.assertIsNone(measure.total([big], 6000, 100))

    def test_too_slow_counts_as_big(self):
        ticks = iter(range(0, 100, 5))
        size = measure.total([self.path("tree")], 10**9, 10**6, budget=1, clock=lambda: next(ticks))
        self.assertIsNotNone(size)
        self.assertFalse(size.complete)

    def test_count_text(self):
        self.assertEqual(measure.count_text(12345, True), "12,345")
        self.assertEqual(measure.count_text(2000, False), "2,000+")


if __name__ == "__main__":
    unittest.main()
