"""Find candidate snapshot folders: a location plus a folder pattern.

Shared by the btrfs backend and (later) zfs, whose snapshots are readable
folders too. Candidates are only guesses; each backend verifies them.
"""

from __future__ import annotations

import glob
import os
from typing import Iterable, Iterator

from ..config import Location

# Relative to the subvolume (or any of its ancestors). btrbk-like and snapper.
BTRFS_LAYOUTS: tuple[str, ...] = (".snapshots/*", ".snapshots/*/snapshot")
# Later, for zfs: (".zfs/snapshot/*",)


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
