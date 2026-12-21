"""btrfs snapshots, verified by parent_uuid, without root.

``BTRFS_IOC_GET_SUBVOL_INFO`` (Linux 4.18+) works for unprivileged users and
returns uuid, parent_uuid and creation time (otime) of the subvolume that
contains an open directory.
"""

from __future__ import annotations

import fcntl
import os
import stat
import struct
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable, Optional
from uuid import UUID

from .. import log
from ..cache import TTLCache
from ..config import Location
from ..model import Target, Version, identity_of
from .snapshot_dirs import BTRFS_LAYOUTS, ancestors, candidates

SUBVOL_ROOT_INODE = 256  # BTRFS_FIRST_FREE_OBJECTID

# struct btrfs_ioctl_get_subvol_info_args (include/uapi/linux/btrfs.h)
_INFO_SIZE = 504
_IOC_GET_SUBVOL_INFO = (2 << 30) | (_INFO_SIZE << 16) | (0x94 << 8) | 60
_OFF_TREEID = 0
_OFF_UUID = 296
_OFF_PARENT_UUID = 312
_OFF_OTIME = 392  # struct btrfs_ioctl_timespec { u64 sec; u32 nsec; } (16 bytes)

_NIL_UUID = UUID(int=0)


@dataclass(frozen=True)
class SubvolInfo:
    treeid: int
    uuid: UUID
    parent_uuid: Optional[UUID]
    otime: datetime

    @classmethod
    def unpack(cls, buf: bytes) -> "SubvolInfo":
        (treeid,) = struct.unpack_from("=Q", buf, _OFF_TREEID)
        sec, nsec = struct.unpack_from("=QI", buf, _OFF_OTIME)
        parent = UUID(bytes=bytes(buf[_OFF_PARENT_UUID : _OFF_PARENT_UUID + 16]))
        return cls(
            treeid=treeid,
            uuid=UUID(bytes=bytes(buf[_OFF_UUID : _OFF_UUID + 16])),
            parent_uuid=None if parent == _NIL_UUID else parent,
            otime=datetime.fromtimestamp(sec + nsec / 1e9, tz=timezone.utc),
        )


def subvol_info(directory: str) -> SubvolInfo:
    """Info about the subvolume containing ``directory``.

    Raises OSError (ENOTTY) if it is not on btrfs."""
    fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        buf = bytearray(_INFO_SIZE)
        fcntl.ioctl(fd, _IOC_GET_SUBVOL_INFO, buf)
    finally:
        os.close(fd)
    return SubvolInfo.unpack(buf)


@dataclass(frozen=True)
class Snapshot:
    path: str
    otime: datetime


class BtrfsBackend:
    name = "btrfs"

    def __init__(
        self,
        locations: Iterable[Location] = (),
        layouts: Iterable[str] = BTRFS_LAYOUTS,
        cache_seconds: float = 30.0,
        info: Callable[[str], SubvolInfo] = subvol_info,
        stat: Callable[[str], os.stat_result] = os.stat,
    ):
        self.locations = tuple(locations)
        self.layouts = tuple(layouts)
        self._info = info
        self._stat = stat
        self._snapshots: TTLCache[list[Snapshot]] = TTLCache(cache_seconds)

    @staticmethod
    def _directory(target: Target) -> str:
        return target.path if target.is_dir else os.path.dirname(target.path)

    def probe(self, target: Target) -> bool:
        try:
            self._info(self._directory(target))
        except OSError:
            return False
        return True

    def subvolume_root(self, directory: str) -> str:
        """Topmost folder above ``directory`` on the same device.

        Every btrfs subvolume has its own st_dev, so this is the subvolume root
        unless a mount (e.g. a bind mount) is in between."""
        dev = self._stat(directory).st_dev
        current = os.path.abspath(directory)
        while True:
            parent = os.path.dirname(current)
            if parent == current:
                return current
            try:
                if self._stat(parent).st_dev != dev:
                    return current
            except OSError:
                return current
            current = parent

    def snapshots_of(self, root: str, uuid: UUID) -> list[Snapshot]:
        """Snapshots of the subvolume at ``root``, cached per uuid."""
        return self._snapshots.get_or_compute(uuid, lambda: self._scan(root, uuid))

    def _scan(self, root: str, uuid: UUID) -> list[Snapshot]:
        found = []
        for path in candidates(ancestors(root), self.layouts, self.locations):
            try:
                if self._stat(path).st_ino != SUBVOL_ROOT_INODE:
                    continue
                info = self._info(path)
            except OSError:
                continue
            if info.parent_uuid == uuid:
                found.append(Snapshot(path=path, otime=info.otime))
        log.debug("btrfs: %d snapshots of %s (%s)", len(found), root, uuid)
        return found

    def versions(self, target: Target) -> list[Version]:
        root = self.subvolume_root(self._directory(target))
        if self._stat(root).st_ino != SUBVOL_ROOT_INODE:
            log.debug("btrfs: %s is not a subvolume root, giving up", root)
            return []
        snapshots = self.snapshots_of(root, self._info(root).uuid)
        relative = os.path.relpath(target.path, root)

        result = []
        for snapshot in snapshots:
            path = os.path.normpath(os.path.join(snapshot.path, relative))
            try:
                st = os.lstat(path)
            except OSError:
                continue
            result.append(
                Version(
                    time=snapshot.otime,
                    uri=Path(path).as_uri(),
                    source=self.name,
                    identity=identity_of(st),
                    is_dir=stat.S_ISDIR(st.st_mode),
                )
            )
        return result
