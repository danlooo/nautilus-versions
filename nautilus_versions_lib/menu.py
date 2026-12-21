"""Turn versions into Nautilus menu items."""

from __future__ import annotations

from datetime import datetime
from typing import Callable, Optional

from gi.repository import Nautilus

from . import actions
from .i18n import _
from .labels import DateFormats, format_label
from .model import Target
from .registry import Group

PREFIX = "NautilusVersions::"


def _item(name: str, label: str, sensitive: bool = True) -> Nautilus.MenuItem:
    return Nautilus.MenuItem(name=PREFIX + name, label=label, sensitive=sensitive)


def unavailable() -> Nautilus.MenuItem:
    """Shown instead of the submenu when several files are selected, or when
    there is no earlier version that differs from the current one."""
    return _item("Unavailable", _("Versions: not available"), sensitive=False)


def build(
    target: Target,
    groups: list[Group],
    max_items: int,
    formats: DateFormats = DateFormats(),
    now: Optional[datetime] = None,
    on_compare: Optional[Callable[[], None]] = None,
) -> Nautilus.MenuItem:
    """"Versions ▸" with the newest ``max_items`` versions of each group.

    The Nautilus 4 extension API has no separators: with more than one group,
    each starts with a disabled heading naming the backend ("git commits",
    "btrfs snapshots", "zfs snapshots", "restic backups")."""
    if not groups:
        return unavailable()

    top = _item("Versions", _("Versions"))
    submenu = Nautilus.Menu()
    top.set_submenu(submenu)

    now = now or datetime.now().astimezone()
    index = 0
    for number, group in enumerate(groups):
        if len(groups) > 1:
            submenu.append_item(_item(f"Group{number}", group.title, sensitive=False))
        for version in group.versions[:max_items]:
            item = _item(f"Version{index}", format_label(version.time, now, formats=formats))
            item.connect("activate", lambda _item, v=version: actions.reveal(v))
            submenu.append_item(item)
            index += 1

    if any(len(group.versions) > max_items for group in groups):
        everything = [v for group in groups for v in group.versions]
        item = _item("All", _("All versions…"))
        item.connect("activate", lambda _item: actions.show_all(target.path, everything))
        submenu.append_item(item)

    if on_compare is not None:
        item = _item("Compare", _("Compare…"))
        item.connect("activate", lambda _item: on_compare())
        submenu.append_item(item)

    return top
