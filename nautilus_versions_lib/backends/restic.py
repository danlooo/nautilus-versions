"""restic repositories mounted with ``restic mount``.

::

    <mountpoint>/hosts/<host>/<time>/home/me/notes.txt

Only this host's snapshots are shown (``hosts/<host>``): other machines'
backups have the same paths but other files. See ``mounted`` for the rest.
"""

from __future__ import annotations

import os
import socket
import time
from typing import Callable

from . import fs
from .mounted import MountedBackups, fuse_mounts


def restic_mounts(read: Callable[[], str] = fs._read_mountinfo) -> list[str]:
    """Mount points of ``restic mount`` (a FUSE mount whose source is "restic")."""
    return fuse_mounts("restic", read)


class ResticBackend(MountedBackups):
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
        super().__init__(mounts, cache_seconds, budget_seconds, clock)
        self.host = host or socket.gethostname()

    def snapshot_folder(self, mountpoint: str) -> str:
        return os.path.join(mountpoint, "hosts", self.host)
