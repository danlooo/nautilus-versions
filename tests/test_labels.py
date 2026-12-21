import unittest
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from nautilus_versions_lib.labels import DateFormats, format_label

TZ = timezone(timedelta(hours=1))
NOW = datetime(2026, 12, 21, 12, 0, tzinfo=TZ)
BERLIN = ZoneInfo("Europe/Berlin")


def label(when, now=NOW, tz=TZ, formats=DateFormats()):
    return format_label(when, now, tz, formats)


class LabelTest(unittest.TestCase):
    def test_today(self):
        self.assertEqual(label(datetime(2026, 12, 21, 9, 52, tzinfo=TZ)), "Today 9:52")

    def test_yesterday(self):
        self.assertEqual(label(datetime(2026, 12, 20, 18, 0, tzinfo=TZ)), "Yesterday 18:00")

    def test_older_dates_have_year_and_time(self):
        self.assertEqual(label(datetime(2026, 12, 14, 18, 0, tzinfo=TZ)), "14 Dec 2026 18:00")
        self.assertEqual(label(datetime(2026, 1, 5, 7, 3, tzinfo=TZ)), "5 Jan 2026 7:03")
        self.assertEqual(label(datetime(2023, 7, 20, 14, 0, tzinfo=TZ)), "20 Jul 2023 14:00")

    def test_converts_utc_to_local_time(self):
        self.assertEqual(label(datetime(2026, 12, 21, 8, 52, tzinfo=timezone.utc)), "Today 9:52")

    def test_day_boundary_in_local_time(self):
        utc = datetime(2026, 12, 20, 23, 30, tzinfo=timezone.utc)  # 00:30 on the 21st at UTC+1
        self.assertEqual(label(utc), "Today 0:30")

    def test_translated_formats(self):
        german = DateFormats("Heute %-H:%M", "Gestern %-H:%M", "%-e. %b %Y", "%-H:%M")
        self.assertEqual(label(datetime(2026, 12, 21, 9, 52, tzinfo=TZ), formats=german), "Heute 9:52")
        self.assertEqual(label(datetime(2026, 12, 20, 9, 52, tzinfo=TZ), formats=german), "Gestern 9:52")
        # month names come from the C library's locale; "C" in tests
        self.assertEqual(label(datetime(2026, 12, 14, 18, 0, tzinfo=TZ), formats=german), "14. Dec 2026 18:00")

    def test_12h_clock(self):
        twelve = DateFormats("Today %-I:%M %p", "Yesterday %-I:%M %p", "%-e %b %Y", "%-I:%M %p")
        self.assertEqual(label(datetime(2026, 12, 21, 21, 5, tzinfo=TZ), formats=twelve), "Today 9:05 PM")
        self.assertEqual(label(datetime(2026, 12, 14, 9, 5, tzinfo=TZ), formats=twelve), "14 Dec 2026 9:05 AM")


class DaylightSavingTest(unittest.TestCase):
    """Each time uses the offset of its own date, not today's."""

    now = datetime(2026, 12, 21, 12, 0, tzinfo=BERLIN)  # winter, CET (+1)

    def test_summer_time_in_winter(self):
        summer = datetime(2026, 7, 20, 12, 0, tzinfo=timezone.utc)  # CEST (+2)
        self.assertEqual(format_label(summer, self.now, BERLIN), "20 Jul 2026 14:00")

    def test_winter_time_in_winter(self):
        winter = datetime(2026, 1, 20, 12, 0, tzinfo=timezone.utc)  # CET (+1)
        self.assertEqual(format_label(winter, self.now, BERLIN), "20 Jan 2026 13:00")

    def test_winter_time_in_summer(self):
        summer_now = datetime(2026, 7, 21, 12, 0, tzinfo=BERLIN)
        winter = datetime(2026, 1, 20, 12, 0, tzinfo=timezone.utc)
        self.assertEqual(format_label(winter, summer_now, BERLIN), "20 Jan 2026 13:00")

    def test_default_is_system_local_time(self):
        summer = datetime(2026, 7, 20, 12, 0, tzinfo=timezone.utc)
        self.assertTrue(format_label(summer).endswith(summer.astimezone().strftime("%-H:%M")))
