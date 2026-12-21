"""restic repositories mounted with ``restic mount``.

restic's FUSE filesystem shows every snapshot as a folder holding the backed-up
files at their full original path, and gives that folder the snapshot time as
mtime::

    <mountpoint>/hosts/<host>/<time>/home/me/notes.txt

Only the mount is used: nothing here runs restic or reads the repository, so it
works with any repository location and needs no password. Files keep their
size and mtime in restic, so versions deduplicate against btrfs or zfs ones.

Lookups inside the mount make restic load directory data from its repository
(usually from its local cache), so a scan stops after ``budget_seconds`` and
keeps the newest snapshots it reached.
"""

from __future__ import annotations

import os
import socket
import stat
import time
from datetime import datetime, timedelta, timezone
from typing import Callable

from .. import log
from ..cache import TTLCache
from ..model import Target, Version
from . import fs
from .snapshot_dirs import Snapshot, versions_in

EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def restic_mounts(read: Callable[[], str] = fs._read_mountinfo) -> list[str]:
    """Mount points of ``restic mount`` (a FUSE mount whose source is "restic")."""
    return [
        m.mountpoint
        for m in fs.parse_mountinfo(read())
        if m.source == "restic" and m.fstype.split(".")[0] == "fuse"
    ]


def _inside(path: str, folder: str) -> bool:
    return path == folder or path.startswith(folder.rstrip("/") + "/")


class ResticBackend:
    name = "restic"
    title = "restic backups"  # menu heading, never translated

    def __init__(
        self,
        host: str = "",
        cache_seconds: float = 30.0,
        budget_seconds: float = 1.0,
        mounts: Callable[[], list[str]] = restic_mounts,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.host = host or socket.gethostname()
        self.budget_seconds = budget_seconds
        self._find_mounts = mounts
        self._clock = clock
        self._mounts: TTLCache[list[str]] = TTLCache(cache_seconds)
        self._scans: TTLCache[tuple[list[Snapshot], frozenset[str]]] = TTLCache(cache_seconds)

    def mounts(self) -> list[str]:
        return self._mounts.get_or_compute("mounts", self._find_mounts)

    def snapshots_of(self, mountpoint: str) -> tuple[list[Snapshot], frozenset[str]]:
        """This host's snapshots, newest first, and the top-level folders of the newest."""
        return self._scans.get_or_compute(mountpoint, lambda: self._scan(mountpoint))

    def _scan(self, mountpoint: str) -> tuple[list[Snapshot], frozenset[str]]:
        folder = os.path.join(mountpoint, "hosts", self.host)
        snapshots = []
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    if entry.is_symlink():  # "latest"
                        continue
                    st = entry.stat(follow_symlinks=False)
                    if stat.S_ISDIR(st.st_mode):
                        when = EPOCH + timedelta(microseconds=st.st_mtime_ns // 1000)
                        snapshots.append(Snapshot(path=entry.path, time=when))
        except OSError as e:  # not ours, unmounted (ENOTCONN), or no backups of this host
            log.debug("restic: cannot list %s: %s", folder, e)
            return [], frozenset()
        snapshots.sort(key=lambda s: s.time, reverse=True)
        roots: frozenset[str] = frozenset()
        if snapshots:
            try:
                roots = frozenset(os.listdir(snapshots[0].path))
            except OSError as e:
                log.debug("restic: cannot list %s: %s", snapshots[0].path, e)
        return snapshots, roots

    def _relevant(self, target: Target) -> list[list[Snapshot]]:
        """Snapshot lists of the mounts whose newest snapshot covers the target's top folder."""
        mounts = self.mounts()
        if any(_inside(target.path, mp) for mp in mounts):
            return []  # a file inside a restic mount: its versions are siblings, not ours
        top = target.path.lstrip("/").split("/", 1)[0]
        if not top:
            return []
        result = []
        for mountpoint in mounts:
            snapshots, roots = self.snapshots_of(mountpoint)
            if top in roots:
                result.append(snapshots)
        return result

    def probe(self, target: Target) -> bool:
        # Without a restic mount this is a cached mountinfo read and nothing else.
        return bool(self._relevant(target))

    def versions(self, target: Target) -> list[Version]:
        deadline = self._clock() + self.budget_seconds
        relative = target.path.lstrip("/")
        result: list[Version] = []
        for snapshots in self._relevant(target):
            result += versions_in(snapshots, relative, self.name, deadline=deadline, clock=self._clock)
        return result
