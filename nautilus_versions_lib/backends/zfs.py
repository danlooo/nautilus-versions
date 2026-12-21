"""zfs snapshots in the hidden ``.zfs/snapshot`` folder of each dataset.

Snapshots there belong to the dataset by construction, so unlike btrfs they
need no verification.

Creation time, without root: OpenZFS gives each entry of ``.zfs/snapshot``
the snapshot's creation time as its mtime (``zfsctl_inode_alloc``, checked in
2.2.2). That entry is only visible while the snapshot is not mounted: once
mounted (on first access, for some minutes), the path shows the snapshot's
root folder instead, on a device of its own. stat() never mounts. So:

1. Not mounted: stat() the entry. Exact, and the normal case, because times
   are remembered for the whole process and a snapshot's time never changes.
2. Mounted by someone else before we saw it: ``zfs list -p``, which needs
   root or a readable /dev/zfs (Ubuntu's is root-only).
3. Otherwise: the mtime of the mounted root folder, an approximation.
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


# (dataset, snapshot name, inode number of its .zfs entry) -> creation time.
# Process-wide, because our own lookups mount the snapshots, which hides the
# times from later backend instances. The inode number changes when a
# snapshot is destroyed and re-created under the same name.
CreationCache = dict[tuple[str, str, int], datetime]
SNAPSHOT_MARKER = "/.zfs/snapshot/"
_CREATION: CreationCache = {}


class ZfsBackend:
    name = "zfs"
    title = "zfs snapshots"  # menu heading, never translated

    def __init__(
        self,
        cache_seconds: float = 30.0,
        fs_type: Callable[[str], int] = fs.fs_type,
        find_mount: Callable[[str], Optional[fs.Mount]] = fs.find_mount,
        creation_times: Callable[[str], dict[str, datetime]] = creation_times,
        stat: Callable[[str], os.stat_result] = os.stat,
        creation_cache: Optional[CreationCache] = None,
    ):
        self._fs_type = fs_type
        self._find_mount = find_mount
        self._creation_times = creation_times
        self._stat = stat
        self._creation = _CREATION if creation_cache is None else creation_cache
        self._names: TTLCache[list[tuple[str, int]]] = TTLCache(cache_seconds)
        self._asked: set[tuple[str, str, int]] = set()  # zfs list already tried
        self._lock = threading.Lock()

    def probe(self, target: Target) -> bool:
        try:
            return self._fs_type(directory_of(target)) == fs.ZFS_SUPER_MAGIC
        except OSError:
            return False

    def snapshots_of(self, mount: fs.Mount) -> list[Snapshot]:
        snapdir = os.path.join(mount.mountpoint, ".zfs", "snapshot")
        entries = self._names.get_or_compute(snapdir, lambda: self._list(snapdir))
        if not entries:
            return []
        try:
            snapdir_dev = self._stat(snapdir).st_dev
        except OSError:
            return []

        snapshots, unknown = [], []
        for name, inode in entries:
            path = os.path.join(snapdir, name)
            key = (mount.source, name, inode)
            time = self._creation.get(key)
            if time is None:
                try:
                    st = self._stat(path)
                except OSError:  # destroyed meanwhile
                    continue
                if st.st_dev != snapdir_dev:  # mounted: this is the snapshot's root folder
                    unknown.append((path, key, st.st_mtime))
                    continue
                time = self._creation[key] = datetime.fromtimestamp(st.st_mtime, tz=timezone.utc)
            snapshots.append(Snapshot(path=path, time=time))

        if unknown:
            self._ask_zfs(mount.source, [key for _, key, _ in unknown])
            for path, key, root_mtime in unknown:
                time = self._creation.get(key) or datetime.fromtimestamp(root_mtime, tz=timezone.utc)
                snapshots.append(Snapshot(path=path, time=time))
        return snapshots

    def _ask_zfs(self, dataset: str, keys: list[tuple[str, str, int]]) -> None:
        """Fill the cache from zfs list, at most once per snapshot."""
        with self._lock:
            new = [key for key in keys if key not in self._asked]
            if not new:
                return
            self._asked.update(new)
        known = self._creation_times(dataset)
        for key in new:
            time = known.get(f"{dataset}@{key[1]}")
            if time is not None:
                self._creation[key] = time

    @staticmethod
    def _list(snapdir: str) -> list[tuple[str, int]]:
        """(name, inode number) per snapshot. Listing does not mount anything."""
        try:
            with os.scandir(snapdir) as it:
                return sorted((entry.name, entry.inode()) for entry in it)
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

    def original_of(self, directory: str) -> Optional[str]:
        """The live folder that ``directory``, inside ``<dataset>/.zfs/snapshot/<name>``, was taken of."""
        head, marker, tail = (directory.rstrip("/") + "/").partition(SNAPSHOT_MARKER)
        name, _, rest = tail.partition("/")
        if not marker or not name or not head:
            return None
        try:
            if self._fs_type(directory) != fs.ZFS_SUPER_MAGIC:
                return None
        except OSError:
            return None
        return os.path.join(head, rest.rstrip("/")) if rest.strip("/") else head
