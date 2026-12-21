"""Menu labels for version times, in local time."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, tzinfo


@dataclass(frozen=True)
class DateFormats:
    """strftime patterns, as Nautilus uses them for its Modified column.

    Inside Nautilus they come translated from Nautilus's own catalog (see
    ``i18n.nautilus_date_formats``); these defaults are the English originals."""

    today: str = "Today %-H:%M"
    yesterday: str = "Yesterday %-H:%M"
    date: str = "%-e %b %Y"
    time: str = "%-H:%M"


def format_label(
    when: datetime,
    now: datetime | None = None,
    tz: tzinfo | None = None,
    formats: DateFormats = DateFormats(),
) -> str:
    """"Today 9:52", "Yesterday 18:00", "18 Dec 2026 18:00".

    Older dates get a time too, unlike Nautilus's column, because a day can
    hold several snapshots. Times are shown in the local time zone with the
    daylight saving rule of their own date. ``tz`` (default: the system's
    local zone) and ``now`` exist for tests."""
    when = when.astimezone(tz)
    now = (now or datetime.now(tz)).astimezone(tz)
    day = when.date()
    if day == now.date():
        return when.strftime(formats.today)
    if day == now.date() - timedelta(days=1):
        return when.strftime(formats.yesterday)
    return f"{when.strftime(formats.date)} {when.strftime(formats.time)}"
