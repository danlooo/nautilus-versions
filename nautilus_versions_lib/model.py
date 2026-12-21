"""Data types shared by all backends."""

from __future__ import annotations

import os
import stat as stat_mod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable, Optional


@dataclass(frozen=True)
class Target:
    """The file or folder the user right-clicked."""

    path: str
    stat: os.stat_result

    @classmethod
    def from_path(cls, path: str) -> "Target":
        # Resolve symlinks in the parent folders, so the path matches mount points;
        # keep the last component, so a symlink is looked up as itself.
        head, tail = os.path.split(os.path.abspath(path))
        path = os.path.join(os.path.realpath(head), tail) if tail else head
        return cls(path=path, stat=os.lstat(path))

    @property
    def is_dir(self) -> bool:
        return stat_mod.S_ISDIR(self.stat.st_mode)

    @property
    def identity(self) -> Optional[tuple]:
        return identity_of(self.stat)


@dataclass(frozen=True)
class Version:
    """One earlier version of a target."""

    time: datetime
    """When the version was captured (timezone aware)."""

    uri: str
    """Where the version can be opened: file:// for snapshots, later sftp:// etc."""

    source: str
    """Name of the backend that found it, e.g. "btrfs"."""

    identity: Optional[tuple]
    """Key for detecting identical versions. None means "never collapse"."""

    is_dir: bool = False
    """Folders are opened themselves; files are shown selected in their folder."""

    materialize: Optional[Callable[[], str]] = field(default=None, compare=False)
    """For sources whose versions are not readable paths (git, later):
    produce a readable local path on demand. None means ``uri`` is readable as is."""


def identity_of(st: os.stat_result) -> Optional[tuple]:
    """Cheap content key: snapshots keep size and mtime, so no file needs reading.

    Directories get None: their mtime does not change when a file inside changes.
    """
    if stat_mod.S_ISDIR(st.st_mode):
        return None
    return (st.st_size, st.st_mtime_ns)
