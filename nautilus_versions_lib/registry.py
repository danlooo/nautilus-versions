"""Which backends are enabled, and the lookup that asks them."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

from .backends import Backend
from .backends.btrfs import BtrfsBackend
from .backends.git import GitBackend
from .backends.restic import ResticBackend
from .backends.zfs import ZfsBackend
from .config import Config
from .dedupe import distinct
from .model import Target, Version
from . import log

# Add sftp, git, ... here: name -> factory(config).
FACTORIES: dict[str, Callable[[Config], Backend]] = {
    "git": lambda c: GitBackend(cache_seconds=c.cache_seconds, max_commits=c.git_max_commits),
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


def group_title(group: str) -> str:
    """Heading of a menu group, shown when versions come from several groups.

    Deliberately not translated: "Git commits", "Snapshots" and "Backups" read
    the same in every language (see i18n.UNTRANSLATED_TERMS)."""
    if group == "git":
        return "Git commits"
    if group == "snapshots":
        return "Snapshots"
    return "Backups"


@dataclass(frozen=True)
class Group:
    name: str
    """A backend's ``group``: "git", "snapshots" or "backups"."""
    versions: list[Version]
    """Distinct, newest first, never empty."""

    @property
    def title(self) -> str:
        return group_title(self.name)


def lookup_groups(backends: list[Backend], target: Target) -> Optional[list[Group]]:
    """Distinct versions per group, groups in the order of the backends.

    None if no backend applies (hide the menu); [] if some apply but found
    nothing ("Versions: not available"). Every backend that applies answers;
    duplicates are dropped within a group, not across groups, so a backup
    identical to a snapshot still shows under "Backups"."""
    found: Optional[dict[str, list[Version]]] = None
    for backend in backends:
        if backend.probe(target):
            found = {} if found is None else found
            found.setdefault(backend.group, []).extend(backend.versions(target))
    if found is None:
        return None
    groups = [Group(name, distinct(versions, target.identity)) for name, versions in found.items()]
    return [g for g in groups if g.versions]


def lookup(backends: list[Backend], target: Target) -> Optional[list[Version]]:
    """All versions of ``lookup_groups``, group after group."""
    groups = lookup_groups(backends, target)
    return None if groups is None else [v for g in groups for v in g.versions]
