"""Backends find earlier versions of a target.

To add a source (zfs, sftp, git, ...): write a module here with a class that
fulfils ``Backend`` and register a factory in ``registry.FACTORIES``.
"""

from __future__ import annotations

from typing import Optional, Protocol

from ..model import Target, Version


class Backend(Protocol):
    name: str
    title: str
    """Heading of this backend's group in the menu, naming it explicitly, e.g.
    "btrfs snapshots". Not translated (see i18n.UNTRANSLATED_TERMS)."""

    def probe(self, target: Target) -> bool:
        """Cheap check (one syscall or so) whether this backend applies.

        Must never block: it runs for every right-click."""

    def versions(self, target: Target) -> list[Version]:
        """All versions found, in any order, possibly with duplicates.

        Deduplication and sorting happen in ``registry.lookup``."""

    def original_of(self, directory: str) -> "Optional[str]":
        """For Restore: the live folder that ``directory``, a folder inside one of
        this backend's snapshots or backups, was taken of; else None.

        Runs for every right-click, like ``probe``: keep it as cheap. Optional:
        a backend without it offers no Restore."""
