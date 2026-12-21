"""How big a selection is, for the "are you sure?" warnings of Compare and Restore.

A folder is walked only until a limit is reached or time is up: that is
enough to warn, and a huge tree or a slow backup mount (restic, borg) can't
hang the click. Runs on click, never on right-click. No gi here.
"""

from __future__ import annotations

import os
import stat
import time
from dataclasses import dataclass
from typing import Callable, Iterable, Optional

BUDGET_SECONDS = 1.0


@dataclass(frozen=True)
class Size:
    bytes: int
    files: int
    complete: bool = True
    """False if the walk stopped early (a limit reached, or time up): the numbers are at least this."""

    def over(self, max_bytes: int, max_files: int) -> bool:
        """At a limit (0: no limit), or too slow to measure, which a copy or diff would be too."""
        if max_bytes and self.bytes >= max_bytes:
            return True
        if max_files and self.files >= max_files:
            return True
        return not self.complete


def measure(
    paths: Iterable[str],
    max_bytes: int = 0,
    max_files: int = 0,
    deadline: Optional[float] = None,
    clock: Callable[[], float] = time.monotonic,
) -> Size:
    """Total size and number of files (anything but folders) of ``paths``, links not followed.

    Stops as soon as ``max_bytes`` or ``max_files`` (0: none) is reached, or at ``deadline``."""
    total = files = 0
    pending = []
    for path in paths:
        try:
            st = os.lstat(path)
        except OSError:
            continue
        if stat.S_ISDIR(st.st_mode):
            pending.append(path)
        else:
            total, files = total + st.st_size, files + 1
    while True:
        if (max_bytes and total >= max_bytes) or (max_files and files >= max_files):
            return Size(total, files, complete=not pending)
        if not pending:
            return Size(total, files)
        if deadline is not None and clock() > deadline:
            return Size(total, files, complete=False)
        folder = pending.pop()
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            pending.append(entry.path)
                        else:
                            total += entry.stat(follow_symlinks=False).st_size
                            files += 1
                    except OSError:
                        continue
        except OSError:
            continue


def largest(
    paths: Iterable[str],
    max_bytes: int,
    max_files: int,
    budget: float = BUDGET_SECONDS,
    clock: Callable[[], float] = time.monotonic,
) -> Optional[Size]:
    """The first of ``paths`` (each measured on its own) at a limit, or None. For Compare."""
    if not max_bytes and not max_files:
        return None
    deadline = clock() + budget
    for path in paths:
        size = measure([path], max_bytes, max_files, deadline, clock)
        if size.over(max_bytes, max_files):
            return size
    return None


def total(
    paths: Iterable[str],
    max_bytes: int,
    max_files: int,
    budget: float = BUDGET_SECONDS,
    clock: Callable[[], float] = time.monotonic,
) -> Optional[Size]:
    """All of ``paths`` together if at a limit, or None. For Restore."""
    if not max_bytes and not max_files:
        return None
    size = measure(paths, max_bytes, max_files, clock() + budget, clock)
    return size if size.over(max_bytes, max_files) else None


def count_text(n: int, complete: bool) -> str:
    """1,234 or 1,234+ (at least)."""
    return f"{n:,}" + ("" if complete else "+")
