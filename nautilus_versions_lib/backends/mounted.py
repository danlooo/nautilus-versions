"""Backups that a backup tool shows as a FUSE mount (``restic mount``, ``borg mount``).

Such a mount shows every snapshot (archive) as a folder that holds the backed-up
files at their full original path, and gives that folder the snapshot time as
mtime. Only the mount is used: nothing here runs the tool or reads the
repository, so any repository location works and no password is needed. Files
keep their size and mtime, so versions deduplicate as for filesystem snapshots.

Lookups inside the mount make the tool load data from its repository (cache),
so a scan stops after ``budget_seconds`` and keeps the newest snapshots reached.
Subclasses say where the snapshot folders are and which mounts are theirs.
"""

from __future__ import annotations

import os
import stat
import time
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from .. import log
from ..cache import TTLCache
from ..model import Target, Version
from . import fs
from .snapshot_dirs import Snapshot, versions_in

EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def fuse_mounts(source: str, read: Callable[[], str] = fs._read_mountinfo) -> list[str]:
    """Mount points of FUSE mounts whose source (fsname) is ``source``."""
    return [
        m.mountpoint
        for m in fs.parse_mountinfo(read())
        if m.source == source and m.fstype.split(".")[0] == "fuse"
    ]


def _inside(path: str, folder: str) -> bool:
    return path == folder or path.startswith(folder.rstrip("/") + "/")


class MountedBackups:
    name = ""
    title = ""

    def __init__(
        self,
        mounts: Callable[[], list[str]],
        cache_seconds: float = 30.0,
        budget_seconds: float = 1.0,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.budget_seconds = budget_seconds
        self._find_mounts = mounts
        self._clock = clock
        self._mounts: TTLCache[list[str]] = TTLCache(cache_seconds)
        self._scans: TTLCache[tuple[list[Snapshot], frozenset[str]]] = TTLCache(cache_seconds)

    # --- for subclasses

    def snapshot_folder(self, mountpoint: str) -> str:
        """The folder whose subfolders are the snapshots to show."""
        raise NotImplementedError

    def wanted(self, name: str) -> bool:
        """Whether to show the snapshot folder called ``name``."""
        return True

    def time_of(self, mtime_ns: int) -> datetime:
        """The snapshot time from its folder's mtime, to the microsecond."""
        return EPOCH + timedelta(microseconds=mtime_ns // 1000)

    # ---

    def mounts(self) -> list[str]:
        return self._mounts.get_or_compute("mounts", self._find_mounts)

    def snapshots_of(self, mountpoint: str) -> tuple[list[Snapshot], frozenset[str]]:
        """The snapshots, newest first, and the top-level folders of the newest."""
        return self._scans.get_or_compute(mountpoint, lambda: self._scan(mountpoint))

    def _scan(self, mountpoint: str) -> tuple[list[Snapshot], frozenset[str]]:
        folder = self.snapshot_folder(mountpoint)
        snapshots = []
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    if entry.is_symlink() or not self.wanted(entry.name):  # restic: "latest"
                        continue
                    st = entry.stat(follow_symlinks=False)
                    if stat.S_ISDIR(st.st_mode):
                        snapshots.append(Snapshot(path=entry.path, time=self.time_of(st.st_mtime_ns)))
        except OSError as e:  # not readable by us, unmounted (ENOTCONN), or nothing there
            log.debug("%s: cannot list %s: %s", self.name, folder, e)
            return [], frozenset()
        snapshots.sort(key=lambda s: s.time, reverse=True)
        roots: frozenset[str] = frozenset()
        if snapshots:
            try:
                roots = frozenset(os.listdir(snapshots[0].path))
            except OSError as e:
                log.debug("%s: cannot list %s: %s", self.name, snapshots[0].path, e)
        return snapshots, roots

    def _relevant(self, target: Target) -> list[list[Snapshot]]:
        """Snapshot lists of the mounts whose newest snapshot covers the target's top folder."""
        mounts = self.mounts()
        if any(_inside(target.path, mp) for mp in mounts):
            return []  # a file inside the mount: its versions are siblings, not ours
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
        # Without a mount this is a cached mountinfo read and nothing else.
        return bool(self._relevant(target))

    def versions(self, target: Target) -> list[Version]:
        deadline = self._clock() + self.budget_seconds
        relative = target.path.lstrip("/")
        result: list[Version] = []
        for snapshots in self._relevant(target):
            result += versions_in(snapshots, relative, self.name, deadline=deadline, clock=self._clock)
        return result

    def original_of(self, directory: str) -> Optional[str]:
        """The live folder that ``directory``, inside one of the snapshot folders, was backed up from.

        Backups hold the full original path, so ``<snapshot>/home/me`` is ``/home/me``."""
        for mountpoint in self.mounts():
            folder = self.snapshot_folder(mountpoint)
            if not _inside(directory, folder) or directory.rstrip("/") == folder.rstrip("/"):
                continue
            name, _, rest = os.path.relpath(directory, folder).partition("/")
            if self.wanted(name):
                return "/" + rest
        return None
