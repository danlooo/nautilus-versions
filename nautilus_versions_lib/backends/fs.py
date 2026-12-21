"""Facts about filesystems and mounts that the standard library lacks."""

from __future__ import annotations

import ctypes
import os
import re
from dataclasses import dataclass
from typing import Callable, Optional

ZFS_SUPER_MAGIC = 0x2FC12FC1
BTRFS_SUPER_MAGIC = 0x9123683E

_libc = ctypes.CDLL(None, use_errno=True)


class _StatFs(ctypes.Structure):
    # Only f_type (first field) is read; the rest is room for the whole struct.
    _fields_ = [("f_type", ctypes.c_long), ("_rest", ctypes.c_byte * 248)]


def fs_type(path: str) -> int:
    """statfs(2) f_type: the filesystem's magic number, e.g. ZFS_SUPER_MAGIC."""
    buf = _StatFs()
    if _libc.statfs(os.fsencode(path), ctypes.byref(buf)) != 0:
        errno = ctypes.get_errno()
        raise OSError(errno, os.strerror(errno), path)
    return buf.f_type & 0xFFFFFFFF


@dataclass(frozen=True)
class Mount:
    dev: int
    root: str
    """Folder of the filesystem that is mounted: "/" unless it is a bind mount."""
    mountpoint: str
    fstype: str
    source: str
    """For zfs the dataset, e.g. "tank/home" (or "tank/home@snap" for a snapshot)."""


def _unescape(field: str) -> str:
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), field)


def parse_mountinfo(text: str) -> list[Mount]:
    """Parse /proc/self/mountinfo (see proc(5))."""
    mounts = []
    for line in text.splitlines():
        left, sep, right = line.partition(" - ")
        fields, tail = left.split(), right.split()
        if not sep or len(fields) < 5 or not tail:
            continue
        major, minor = fields[2].split(":")
        mounts.append(
            Mount(
                dev=os.makedev(int(major), int(minor)),
                root=_unescape(fields[3]),
                mountpoint=_unescape(fields[4]),
                fstype=tail[0],
                source=_unescape(tail[1]) if len(tail) > 1 else "",
            )
        )
    return mounts


def _read_mountinfo() -> str:
    with open("/proc/self/mountinfo", encoding="utf-8", errors="surrogateescape") as f:
        return f.read()


# Network and cloud storage. No backend reads versions there (the server may
# keep its own), but the menu says "Versions: not available" rather than
# vanishing, so the feature is not mistaken for broken. mountinfo types:
REMOTE_FSTYPES = frozenset({
    "nfs", "nfs4", "cifs", "smb3", "smbfs", "ceph", "glusterfs", "davfs", "afpfs",
    "fuse.rclone", "fuse.sshfs", "fuse.davfs2", "fuse.s3fs", "fuse.gcsfuse", "fuse.goofys",
    "fuse.google-drive-ocamlfuse", "fuse.onedriver", "fuse.gvfsd-fuse", "fuse.glusterfs",
})
# URI schemes of remote locations Nautilus opens through gvfs (e.g. Nextcloud
# via GNOME Online Accounts is davs://). Not trash://, recent:// and the like.
REMOTE_URI_SCHEMES = frozenset({
    "sftp", "ssh", "smb", "dav", "davs", "ftp", "ftps", "nfs", "afp", "webdav", "webdavs",
    "google-drive", "onedrive",
})


def is_remote(path: str, read: Callable[[], str] = _read_mountinfo) -> bool:
    """Whether ``path`` is on a network or cloud mount (see REMOTE_FSTYPES)."""
    try:
        mount = find_mount(path, read)
    except OSError:
        return False
    return mount is not None and mount.fstype in REMOTE_FSTYPES


def find_mount(path: str, read: Callable[[], str] = _read_mountinfo) -> Optional[Mount]:
    """The mount that ``path`` (a real path) is on, or None.

    Matches by device number, so it does not work on btrfs: stat() reports a
    separate device per subvolume, mountinfo the filesystem's. zfs datasets
    each have their own device in both."""
    dev = os.stat(path).st_dev
    best = None
    for mount in parse_mountinfo(read()):
        if mount.dev != dev:
            continue
        mp = mount.mountpoint
        if path == mp or path.startswith(mp.rstrip("/") + "/"):
            if best is None or len(mp) > len(best.mountpoint):
                best = mount
    return best
