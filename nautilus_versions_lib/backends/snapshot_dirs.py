"""Snapshots that are readable folders: shared by the btrfs and zfs backends.

``candidates`` turns a location plus a folder pattern into possible snapshot
folders (only guesses; each backend verifies them). ``versions_in`` looks up a
target inside a list of snapshots.
"""

from __future__ import annotations

import glob
import os
import stat
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable, Iterator, Optional

from .. import log
from ..config import Location
from ..model import Target, Version, identity_of

# Relative to the subvolume (or any of its ancestors). btrbk-like and snapper.
BTRFS_LAYOUTS: tuple[str, ...] = (".snapshots/*", ".snapshots/*/snapshot")


@dataclass(frozen=True)
class Snapshot:
    """The root folder of one snapshot of a filesystem, and when it was taken."""

    path: str
    time: datetime


def directory_of(target: Target) -> str:
    """The target if it is a folder, else the folder containing it."""
    return target.path if target.is_dir else os.path.dirname(target.path)


def versions_in(
    snapshots: Iterable[Snapshot],
    relative: str,
    source: str,
    deadline: Optional[float] = None,
    clock: Callable[[], float] = time.monotonic,
) -> list[Version]:
    """The target, at ``relative`` below the filesystem root, in each snapshot that has it.

    With a ``deadline`` (a ``clock()`` value), stop there and keep what was found:
    pass the snapshots newest first, so the newest ones are kept."""
    result = []
    for snapshot in snapshots:
        if deadline is not None and clock() > deadline:
            log.warning("%s: time is up after %d versions of %s; showing those", source, len(result), relative)
            break
        path = os.path.normpath(os.path.join(snapshot.path, relative))
        try:
            st = os.lstat(path)
        except OSError:
            continue
        result.append(
            Version(
                time=snapshot.time,
                uri=Path(path).as_uri(),
                source=source,
                identity=identity_of(st),
                is_dir=stat.S_ISDIR(st.st_mode),
            )
        )
    return result


def ancestors(path: str) -> Iterator[str]:
    """``path`` itself, then each parent up to ``/``."""
    path = os.path.abspath(path)
    while True:
        yield path
        parent = os.path.dirname(path)
        if parent == path:
            return
        path = parent


def candidates(
    roots: Iterable[str],
    layouts: Iterable[str],
    locations: Iterable[Location] = (),
) -> list[str]:
    """Paths matching ``layouts`` under each root, then the user locations.

    Unreadable folders are skipped silently (glob returns nothing for them).
    Duplicates (also via symlinks) are removed, first one wins."""
    layouts = tuple(layouts)
    patterns = [os.path.join(glob.escape(r), l) for r in roots for l in layouts]
    patterns += [os.path.join(glob.escape(loc.path), loc.pattern) for loc in locations]

    seen: set[str] = set()
    result: list[str] = []
    for pattern in patterns:
        for match in sorted(glob.glob(pattern)):
            real = os.path.realpath(match)
            if real in seen:
                continue
            seen.add(real)
            result.append(match)
    return result
