"""Keep only distinct versions."""

from __future__ import annotations

from typing import Iterable, Optional

from .model import Version


def distinct(versions: Iterable[Version], current: Optional[tuple]) -> list[Version]:
    """Newest first. Drop versions identical to the current file, and of each run
    of identical neighbours keep only the oldest: its time is closest to when
    that content was written. ``identity is None`` never collapses.
    """
    kept: list[Version] = []
    previous: Optional[tuple] = None
    for version in sorted(versions, key=lambda v: v.time):  # oldest first
        ident = version.identity
        duplicate = ident is not None and ident in (current, previous)
        previous = ident
        if not duplicate:
            kept.append(version)
    kept.reverse()
    return kept
