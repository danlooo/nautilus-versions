"""Menu labels for version times, in local time."""

from __future__ import annotations

from datetime import datetime, timedelta, tzinfo


def format_label(when: datetime, now: datetime | None = None, tz: tzinfo | None = None) -> str:
    """"Today 09:52", "Yesterday 18:00", "Mon 18 Dec 18:00", "20 Jul 2023 14:00".

    Times are shown in the local time zone with the daylight saving rule of
    their own date, like Nautilus's Modified column. ``tz`` (default: the
    system's local zone) and ``now`` exist for tests."""
    when = when.astimezone(tz)
    now = (now or datetime.now(tz)).astimezone(tz)
    clock = f"{when:%H:%M}"
    day = when.date()
    if day == now.date():
        return f"Today {clock}"
    if day == now.date() - timedelta(days=1):
        return f"Yesterday {clock}"
    if day.year == now.year:
        return f"{when:%a} {when.day} {when:%b} {clock}"
    return f"{when.day} {when:%b %Y} {clock}"
