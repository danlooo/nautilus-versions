"""zfs snapshots in the hidden ``.zfs/snapshot`` folder of each dataset.

Snapshots there belong to the dataset by construction, so unlike btrfs they
need no verification. Their creation time comes from ``zfs list -p``, which
works without root. Creation times never change, so each snapshot is asked
about only once; the command runs again only when new snapshots appear.
"""

from __future__ import annotations

import os
import subprocess
import threading
from datetime import datetime, timezone
from typing import Callable, Optional

from .. import log
from ..cache import TTLCache
from ..model import Target, Version
from . import fs
from .snapshot_dirs import Snapshot, directory_of, versions_in

ZFS_LIST_TIMEOUT = 2.0  # seconds


def creation_times(dataset: str) -> dict[str, datetime]:
    """Snapshot name ("tank/home@daily-1") -> creation time, via the zfs command."""
    try:
        out = subprocess.run(
            ["zfs", "list", "-H", "-p", "-o", "name,creation", "-t", "snapshot", "-d", "1", dataset],
            capture_output=True,
            text=True,
            timeout=ZFS_LIST_TIMEOUT,
            check=True,
        ).stdout
    except (OSError, subprocess.SubprocessError) as e:
        log.debug("zfs: cannot list snapshots of %s: %s", dataset, e)
        return {}
    times = {}
    for line in out.splitlines():
        name, _, seconds = line.partition("\t")
        if seconds.strip().isdigit():
            times[name] = datetime.fromtimestamp(int(seconds), tz=timezone.utc)
    return times


class ZfsBackend:
    name = "zfs"

    def __init__(
        self,
        cache_seconds: float = 30.0,
        fs_type: Callable[[str], int] = fs.fs_type,
        find_mount: Callable[[str], Optional[fs.Mount]] = fs.find_mount,
        creation_times: Callable[[str], dict[str, datetime]] = creation_times,
    ):
        self._fs_type = fs_type
        self._find_mount = find_mount
        self._creation_times = creation_times
        self._names: TTLCache[list[str]] = TTLCache(cache_seconds)
        # "dataset@snapshot" -> creation time; None if zfs could not tell.
        self._times: dict[str, Optional[datetime]] = {}
        self._lock = threading.Lock()

    def probe(self, target: Target) -> bool:
        try:
            return self._fs_type(directory_of(target)) == fs.ZFS_SUPER_MAGIC
        except OSError:
            return False

    def snapshots_of(self, mount: fs.Mount) -> list[Snapshot]:
        snapdir = os.path.join(mount.mountpoint, ".zfs", "snapshot")
        names = self._names.get_or_compute(snapdir, lambda: self._list(snapdir))

        keys = [f"{mount.source}@{name}" for name in names]
        with self._lock:
            if any(key not in self._times for key in keys):
                known = self._creation_times(mount.source)
                for key in keys:
                    self._times.setdefault(key, known.get(key))
            times = [self._times[key] for key in keys]

        snapshots = []
        for name, time in zip(names, times):
            path = os.path.join(snapdir, name)
            if time is None:  # no zfs command: approximate by the folder's mtime
                try:
                    time = datetime.fromtimestamp(os.stat(path).st_mtime, tz=timezone.utc)
                except OSError:
                    continue
            snapshots.append(Snapshot(path=path, time=time))
        return snapshots

    @staticmethod
    def _list(snapdir: str) -> list[str]:
        try:
            return sorted(os.listdir(snapdir))
        except OSError as e:
            log.debug("zfs: cannot list %s: %s", snapdir, e)
            return []

    def versions(self, target: Target) -> list[Version]:
        mount = self._find_mount(directory_of(target))
        if mount is None or mount.root != "/" or "@" in mount.source:
            # unknown, a bind mount, or already inside a snapshot
            return []
        relative = os.path.relpath(target.path, mount.mountpoint)
        return versions_in(self.snapshots_of(mount), relative, self.name)
