import unittest
from datetime import datetime, timedelta, timezone

from nautilus_versions_lib.labels import format_label

TZ = timezone(timedelta(hours=1))
NOW = datetime(2026, 12, 21, 12, 0, tzinfo=TZ)


class LabelTest(unittest.TestCase):
    def test_today(self):
        self.assertEqual(format_label(datetime(2026, 12, 21, 9, 52, tzinfo=TZ), NOW), "Today 09:52")

    def test_yesterday(self):
        self.assertEqual(format_label(datetime(2026, 12, 20, 18, 0, tzinfo=TZ), NOW), "Yesterday 18:00")

    def test_this_year(self):
        self.assertEqual(format_label(datetime(2026, 12, 14, 18, 0, tzinfo=TZ), NOW), "Mon 14 Dec 18:00")
        self.assertEqual(format_label(datetime(2026, 1, 5, 7, 3, tzinfo=TZ), NOW), "Mon 5 Jan 07:03")

    def test_other_year(self):
        self.assertEqual(format_label(datetime(2023, 7, 20, 14, 0, tzinfo=TZ), NOW), "20 Jul 2023 14:00")

    def test_converts_to_local_time(self):
        utc = datetime(2026, 12, 21, 8, 52, tzinfo=timezone.utc)
        self.assertEqual(format_label(utc, NOW), "Today 09:52")

    def test_day_boundary_in_local_time(self):
        utc = datetime(2026, 12, 20, 23, 30, tzinfo=timezone.utc)  # 00:30 on the 21st at UTC+1
        self.assertEqual(format_label(utc, NOW), "Today 00:30")
