"""Menu labels for version times, in local time."""

from __future__ import annotations

from datetime import datetime, timedelta


def format_label(when: datetime, now: datetime | None = None) -> str:
    """"Today 09:52", "Yesterday 18:00", "Mon 18 Dec 18:00", "20 Jul 2023 14:00"."""
    if now is None:
        now = datetime.now().astimezone()
    when = when.astimezone(now.tzinfo)
    clock = f"{when:%H:%M}"
    day = when.date()
    if day == now.date():
        return f"Today {clock}"
    if day == now.date() - timedelta(days=1):
        return f"Yesterday {clock}"
    if day.year == now.year:
        return f"{when:%a} {when.day} {when:%b} {clock}"
    return f"{when.day} {when:%b %Y} {clock}"
