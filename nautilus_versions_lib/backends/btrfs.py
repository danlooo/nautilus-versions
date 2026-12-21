"""btrfs snapshots, verified by parent_uuid, without root.

``BTRFS_IOC_GET_SUBVOL_INFO`` (Linux 4.18+) works for unprivileged users and
returns uuid, parent_uuid and creation time (otime) of the subvolume that
contains an open directory.
"""

from __future__ import annotations

import fcntl
import os
import struct
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Iterable, Optional
from uuid import UUID

from .. import log
from ..cache import TTLCache
from ..config import Location
from ..model import Target, Version
from . import fs
from .snapshot_dirs import BTRFS_LAYOUTS, Snapshot, ancestors, candidates, directory_of, versions_in

SUBVOL_ROOT_INODE = 256  # BTRFS_FIRST_FREE_OBJECTID

# struct btrfs_ioctl_get_subvol_info_args (include/uapi/linux/btrfs.h)
_INFO_SIZE = 504
_IOC_GET_SUBVOL_INFO = (2 << 30) | (_INFO_SIZE << 16) | (0x94 << 8) | 60
_OFF_TREEID = 0
_OFF_FLAGS = 288
_OFF_UUID = 296
_OFF_PARENT_UUID = 312
_OFF_OTIME = 392  # struct btrfs_ioctl_timespec { u64 sec; u32 nsec; } (16 bytes)

_NIL_UUID = UUID(int=0)
ROOT_SUBVOL_RDONLY = 1 << 0  # BTRFS_ROOT_SUBVOL_RDONLY in GET_SUBVOL_INFO's flags (not BTRFS_SUBVOL_RDONLY)


@dataclass(frozen=True)
class SubvolInfo:
    treeid: int
    uuid: UUID
    parent_uuid: Optional[UUID]
    otime: datetime
    flags: int = 0

    @property
    def read_only(self) -> bool:
        return bool(self.flags & ROOT_SUBVOL_RDONLY)

    @property
    def is_snapshot(self) -> bool:
        """A read-only snapshot, as btrbk and snapper make. A writable one (e.g.
        ``/`` after a snapper rollback, or Timeshift's) counts as a live subvolume."""
        return self.read_only and self.parent_uuid is not None

    @classmethod
    def unpack(cls, buf: bytes) -> "SubvolInfo":
        (treeid,) = struct.unpack_from("=Q", buf, _OFF_TREEID)
        (flags,) = struct.unpack_from("=Q", buf, _OFF_FLAGS)
        sec, nsec = struct.unpack_from("=QI", buf, _OFF_OTIME)
        parent = UUID(bytes=bytes(buf[_OFF_PARENT_UUID : _OFF_PARENT_UUID + 16]))
        return cls(
            treeid=treeid,
            uuid=UUID(bytes=bytes(buf[_OFF_UUID : _OFF_UUID + 16])),
            parent_uuid=None if parent == _NIL_UUID else parent,
            otime=datetime.fromtimestamp(sec + nsec / 1e9, tz=timezone.utc),
            flags=flags,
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


def btrfs_mountpoints(read: Callable[[], str] = fs._read_mountinfo) -> list[str]:
    return [m.mountpoint for m in fs.parse_mountinfo(read()) if m.fstype == "btrfs"]


class BtrfsBackend:
    name = "btrfs"
    title = "btrfs snapshots"  # menu heading, never translated

    def __init__(
        self,
        locations: Iterable[Location] = (),
        layouts: Iterable[str] = BTRFS_LAYOUTS,
        cache_seconds: float = 30.0,
        info: Callable[[str], SubvolInfo] = subvol_info,
        stat: Callable[[str], os.stat_result] = os.stat,
        mountpoints: Callable[[], list[str]] = btrfs_mountpoints,
        listdir: Callable[[str], list[str]] = os.listdir,
    ):
        self.locations = tuple(locations)
        self.layouts = tuple(layouts)
        self._info = info
        self._stat = stat
        self._mountpoints = mountpoints
        self._listdir = listdir
        self._snapshots: TTLCache[list[Snapshot]] = TTLCache(cache_seconds)
        self._originals: TTLCache[Optional[str]] = TTLCache(cache_seconds)

    def probe(self, target: Target) -> bool:
        try:
            self._info(directory_of(target))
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

    def snapshots_of(self, root: str, uuid: UUID, *more_roots: str) -> list[Snapshot]:
        """Snapshots of the subvolume with ``uuid``, found from ``root`` (and ``more_roots``), cached per uuid."""
        return self._snapshots.get_or_compute(uuid, lambda: self._scan((root, *more_roots), uuid))

    def _scan(self, roots: tuple[str, ...], uuid: UUID) -> list[Snapshot]:
        found = []
        root = roots[0]
        folders = [folder for r in roots for folder in ancestors(r)]
        for path in candidates(folders, self.layouts, self.locations):
            try:
                if self._stat(path).st_ino != SUBVOL_ROOT_INODE:
                    continue
                info = self._info(path)
            except OSError:
                continue
            if info.parent_uuid == uuid:
                found.append(Snapshot(path=path, time=info.otime))
        log.debug("btrfs: %d snapshots of %s (%s)", len(found), root, uuid)
        return found

    def versions(self, target: Target) -> list[Version]:
        root = self.subvolume_root(directory_of(target))
        if self._stat(root).st_ino != SUBVOL_ROOT_INODE:
            log.debug("btrfs: %s is not a subvolume root, giving up", root)
            return []
        info = self._info(root)
        relative = os.path.relpath(target.path, root)
        if info.is_snapshot:
            return versions_in(self.siblings(root, info), relative, self.name)
        return versions_in(self.snapshots_of(root, info.uuid), relative, self.name)

    def siblings(self, root: str, info: SubvolInfo) -> list[Snapshot]:
        """The other snapshots of the subvolume that the snapshot at ``root`` was taken of.

        They share its parent_uuid. Looked for from the original subvolume, if
        found (so the list is the one a right-click there gets, from the same
        cache), and from the snapshot itself, so they are found also when the
        original is gone or not mounted."""
        original = self._originals.get_or_compute(info.parent_uuid, lambda: self._find(info.parent_uuid, root))
        roots = (original, root) if original else (root,)
        here = os.path.realpath(root)
        return [s for s in self.snapshots_of(roots[0], info.parent_uuid, *roots[1:])
                if os.path.realpath(s.path) != here]

    def snapshot_time(self, directory: str) -> Optional[datetime]:
        """When the read-only snapshot holding ``directory`` was taken; None outside one."""
        info = self._info(directory)
        return info.otime if info.is_snapshot else None

    # --- restore: from a snapshot back to the live subvolume

    def original_of(self, directory: str) -> Optional[str]:
        """The live folder that ``directory``, inside a read-only snapshot, was taken of.

        One ioctl when ``directory`` is not in a snapshot. Else the snapshot's
        original subvolume is the one whose uuid is the snapshot's parent_uuid;
        it is looked for, cached per parent_uuid, among the mounted btrfs
        subvolumes, the folders above the snapshot and the folders next to those
        (``/data`` for ``/.snapshots/data.1``)."""
        info = self._info(directory)
        if not info.is_snapshot:
            return None
        root = self.subvolume_root(directory)
        original = self._originals.get_or_compute(info.parent_uuid, lambda: self._find(info.parent_uuid, root))
        if original is None:
            return None
        relative = os.path.relpath(directory, root)
        return original if relative == "." else os.path.join(original, relative)

    def _find(self, uuid: UUID, snapshot_root: str) -> Optional[str]:
        above = [p for p in ancestors(snapshot_root) if p != snapshot_root]
        for path in self._original_candidates(above):
            try:
                if self._stat(path).st_ino == SUBVOL_ROOT_INODE and self._info(path).uuid == uuid:
                    return path
            except OSError:
                continue
        log.debug("btrfs: original subvolume %s of %s not found", uuid, snapshot_root)
        return None

    def _original_candidates(self, above: list[str]) -> Iterable[str]:
        try:
            yield from self._mountpoints()
        except OSError:
            pass
        yield from above
        for folder in above:
            try:
                names = sorted(self._listdir(folder))
            except OSError:
                continue
            for name in names:
                yield os.path.join(folder, name)
