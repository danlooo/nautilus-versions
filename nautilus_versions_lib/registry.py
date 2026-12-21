"""Which backends are enabled, and the lookup that asks them."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Callable, Iterable, Optional

from .backends import Backend
from .backends.borg import BorgBackend
from .backends.btrfs import BtrfsBackend
from .backends.git import GitBackend
from .backends.restic import ResticBackend
from .backends.zfs import ZfsBackend
from .config import Config
from .dedupe import distinct
from .model import Target, Version
from .restore import Restorable
from . import log

# name -> factory(config)
FACTORIES: dict[str, Callable[[Config], Backend]] = {
    "git": lambda c: GitBackend(cache_seconds=c.cache_seconds, max_commits=c.git_max_commits),
    "btrfs": lambda c: BtrfsBackend(locations=c.locations, cache_seconds=c.cache_seconds),
    "zfs": lambda c: ZfsBackend(cache_seconds=c.cache_seconds),
    "restic": lambda c: ResticBackend(host=c.restic_host, cache_seconds=c.cache_seconds),
    "borg": lambda c: BorgBackend(archives=c.borg_archives, cache_seconds=c.cache_seconds),
}


def build(config: Config) -> list[Backend]:
    backends = []
    for name in config.backends:
        factory = FACTORIES.get(name)
        if factory is None:
            log.warning("unknown backend %r", name)
            continue
        backends.append(factory(config))
    return backends


def applies(backends: list[Backend], target: Target) -> bool:
    """Whether any backend could have versions of ``target`` (cheap)."""
    return any(backend.probe(target) for backend in backends)


@dataclass(frozen=True)
class Group:
    """The versions one backend found."""

    name: str
    """The backend's name, e.g. "btrfs"."""
    title: str
    """The backend's heading, e.g. "btrfs snapshots"; shown with several groups."""
    versions: list[Version]
    """Distinct, newest first, never empty."""


def lookup_groups(backends: list[Backend], target: Target) -> Optional[list[Group]]:
    """Distinct versions per backend, in the order of the backends.

    None if no backend applies (hide the menu); [] if some apply but found
    nothing ("Versions: not available"). Every backend that applies answers;
    duplicates are dropped within a group, not across groups, so a restic
    backup identical to a btrfs snapshot still shows under "restic backups"."""
    groups: Optional[list[Group]] = None
    for backend in backends:
        if backend.probe(target):
            groups = [] if groups is None else groups
            groups.append(Group(backend.name, backend.title, distinct(backend.versions(target), target.identity)))
    return None if groups is None else [g for g in groups if g.versions]


def lookup(backends: list[Backend], target: Target) -> Optional[list[Version]]:
    """All versions of ``lookup_groups``, group after group."""
    groups = lookup_groups(backends, target)
    return None if groups is None else [v for g in groups for v in g.versions]


def snapshot_time(backends: list[Backend], directory: str):
    """When the snapshot holding ``directory`` was taken, if a backend knows (btrfs); else None."""
    for backend in backends:
        when = getattr(backend, "snapshot_time", None)
        if when is None:
            continue
        try:
            found = when(directory)
        except OSError:
            continue
        if found is not None:
            return found
    return None


def restorables(backends: list[Backend], paths: Iterable[str], runtime_root: Optional[str] = None) -> Optional[list[Restorable]]:
    """Where each path, inside a snapshot or backup, came from; None unless every one has an origin.

    Asks each backend's ``original_of`` once per folder. Links in our own
    "All versions…" folders are followed to the version they point to; links
    inside snapshots are restored as links."""
    if runtime_root is None:
        from .actions import runtime_root as runtime  # no gi at import

        runtime_root = runtime()
    originals: dict[str, Optional[tuple[str, bool]]] = {}
    result = []
    for path in paths:
        if path.startswith(runtime_root.rstrip("/") + "/"):
            path = os.path.realpath(path)
        folder, name = os.path.split(path.rstrip("/"))
        if folder not in originals:
            originals[folder] = _original_folder(backends, folder)
        found = originals[folder]
        if found is None or not name:
            return None
        original, writable = found
        result.append(Restorable(path, os.path.join(original, name), writable))
    return result


def _original_folder(backends: list[Backend], folder: str) -> Optional[tuple[str, bool]]:
    for backend in backends:
        original_of = getattr(backend, "original_of", None)
        if original_of is None:
            continue
        try:
            original = original_of(folder)
        except OSError as e:
            log.debug("%s: no original for %s: %s", backend.name, folder, e)
            continue
        if original is not None:
            return original, getattr(backend, "read_only_copies", False)
    return None
