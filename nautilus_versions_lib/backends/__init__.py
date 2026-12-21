"""Backends find earlier versions of a target.

To add a source (zfs, sftp, git, ...): write a module here with a class that
fulfils ``Backend`` and register a factory in ``registry.FACTORIES``.
"""

from __future__ import annotations

from typing import Protocol

from ..model import Target, Version


class Backend(Protocol):
    name: str
    group: str
    """Menu group: "git", "snapshots" or "backups" (see ``registry.GROUP_TITLES``)."""

    def probe(self, target: Target) -> bool:
        """Cheap check (one syscall or so) whether this backend applies.

        Must never block: it runs for every right-click."""

    def versions(self, target: Target) -> list[Version]:
        """All versions found, in any order, possibly with duplicates.

        Deduplication and sorting happen in ``registry.lookup``."""
