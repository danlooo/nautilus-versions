"""Borg repositories mounted with ``borg mount <repository> <mountpoint>``.

::

    <mountpoint>/<archive name>/home/me/notes.txt

borg stores paths without the leading "/", and its FUSE filesystem gives each
archive folder the archive's time as mtime. A repository can hold archives of
several machines; ``borg_archives`` (a glob, like borg's ``--glob-archives``)
picks the ones to show, e.g. "laptop-*". Mounts of a single archive
(``borg mount repo::archive``) and ``-o versions`` views have another layout and
are not used. See ``mounted`` for the rest.
"""

from __future__ import annotations

import fnmatch
import time
from datetime import datetime, timedelta
from typing import Callable

from . import fs
from .mounted import EPOCH, MountedBackups, fuse_mounts


def borg_mounts(read: Callable[[], str] = fs._read_mountinfo) -> list[str]:
    """Mount points of ``borg mount`` (a FUSE mount whose source is "borgfs")."""
    return fuse_mounts("borgfs", read)


class BorgBackend(MountedBackups):
    name = "borg"
    title = "borg backups"  # menu heading, never translated

    def __init__(
        self,
        archives: str = "*",
        cache_seconds: float = 30.0,
        budget_seconds: float = 1.0,
        mounts: Callable[[], list[str]] = borg_mounts,
        clock: Callable[[], float] = time.monotonic,
    ):
        super().__init__(mounts, cache_seconds, budget_seconds, clock)
        self.archives = archives or "*"

    def snapshot_folder(self, mountpoint: str) -> str:
        return mountpoint

    def wanted(self, name: str) -> bool:
        return fnmatch.fnmatchcase(name, self.archives)

    def time_of(self, mtime_ns: int) -> datetime:
        # Archive times have microseconds; borg sets int(timestamp * 1e9), which
        # floating point can put a few hundred nanoseconds below them.
        return EPOCH + timedelta(microseconds=(mtime_ns + 500) // 1000)
