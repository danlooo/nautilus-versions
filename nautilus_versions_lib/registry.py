"""Which backends are enabled, and the lookup that asks them."""

from __future__ import annotations

from typing import Callable, Optional

from .backends import Backend
from .backends.btrfs import BtrfsBackend
from .backends.restic import ResticBackend
from .backends.zfs import ZfsBackend
from .config import Config
from .dedupe import distinct
from .model import Target, Version
from . import log

# Add sftp, git, ... here: name -> factory(config).
FACTORIES: dict[str, Callable[[Config], Backend]] = {
    "btrfs": lambda c: BtrfsBackend(locations=c.locations, cache_seconds=c.cache_seconds),
    "zfs": lambda c: ZfsBackend(cache_seconds=c.cache_seconds),
    "restic": lambda c: ResticBackend(host=c.restic_host, cache_seconds=c.cache_seconds),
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


def lookup(backends: list[Backend], target: Target) -> Optional[list[Version]]:
    """Distinct versions, newest first.

    None if no backend applies (hide the menu); [] if one applies but found
    nothing ("Versions: not available"). Every backend that applies answers,
    e.g. btrfs snapshots and a restic backup of the same file; identical copies
    from different sources collapse like any others."""
    found: Optional[list[Version]] = None
    for backend in backends:
        if backend.probe(target):
            found = (found or []) + backend.versions(target)
    return None if found is None else distinct(found, target.identity)
