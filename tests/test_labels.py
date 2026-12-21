import unittest
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from nautilus_versions_lib.labels import format_label

TZ = timezone(timedelta(hours=1))
NOW = datetime(2026, 12, 21, 12, 0, tzinfo=TZ)
BERLIN = ZoneInfo("Europe/Berlin")


def label(when, now=NOW, tz=TZ):
    return format_label(when, now, tz)


class LabelTest(unittest.TestCase):
    def test_today(self):
        self.assertEqual(label(datetime(2026, 12, 21, 9, 52, tzinfo=TZ)), "Today 09:52")

    def test_yesterday(self):
        self.assertEqual(label(datetime(2026, 12, 20, 18, 0, tzinfo=TZ)), "Yesterday 18:00")

    def test_this_year(self):
        self.assertEqual(label(datetime(2026, 12, 14, 18, 0, tzinfo=TZ)), "Mon 14 Dec 18:00")
        self.assertEqual(label(datetime(2026, 1, 5, 7, 3, tzinfo=TZ)), "Mon 5 Jan 07:03")

    def test_other_year(self):
        self.assertEqual(label(datetime(2023, 7, 20, 14, 0, tzinfo=TZ)), "20 Jul 2023 14:00")

    def test_converts_utc_to_local_time(self):
        self.assertEqual(label(datetime(2026, 12, 21, 8, 52, tzinfo=timezone.utc)), "Today 09:52")

    def test_day_boundary_in_local_time(self):
        utc = datetime(2026, 12, 20, 23, 30, tzinfo=timezone.utc)  # 00:30 on the 21st at UTC+1
        self.assertEqual(label(utc), "Today 00:30")


class DaylightSavingTest(unittest.TestCase):
    """Each time uses the offset of its own date, not today's."""

    now = datetime(2026, 12, 21, 12, 0, tzinfo=BERLIN)  # winter, CET (+1)

    def test_summer_time_in_winter(self):
        summer = datetime(2026, 7, 20, 12, 0, tzinfo=timezone.utc)  # CEST (+2)
        self.assertEqual(format_label(summer, self.now, BERLIN), "Mon 20 Jul 14:00")

    def test_winter_time_in_winter(self):
        winter = datetime(2026, 1, 20, 12, 0, tzinfo=timezone.utc)  # CET (+1)
        self.assertEqual(format_label(winter, self.now, BERLIN), "Tue 20 Jan 13:00")

    def test_winter_time_in_summer(self):
        summer_now = datetime(2026, 7, 21, 12, 0, tzinfo=BERLIN)
        winter = datetime(2026, 1, 20, 12, 0, tzinfo=timezone.utc)
        self.assertEqual(format_label(winter, summer_now, BERLIN), "Tue 20 Jan 13:00")

    def test_default_is_system_local_time(self):
        summer = datetime(2026, 7, 20, 12, 0, tzinfo=timezone.utc)
        self.assertTrue(format_label(summer).endswith(f"{summer.astimezone():%H:%M}"))
