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
from .restore import Restorable

PREFIX = "NautilusVersions::"


def _item(name: str, label: str, sensitive: bool = True, tip: str = "") -> Nautilus.MenuItem:
    return Nautilus.MenuItem(name=PREFIX + name, label=label, sensitive=sensitive, tip=tip)


def unavailable() -> Nautilus.MenuItem:
    """Shown instead of the submenu when several files are selected, or when
    there is no earlier version that differs from the current one."""
    return _item("Unavailable", _("Versions: not available"), sensitive=False)


def restore(items: list[Restorable], new_window: bool = True) -> Nautilus.MenuItem:
    """"Versions ▸ Restore" for files and folders inside a snapshot or backup: copies them back.

    Under "Versions", like "Restore…" for live files, so it reads as restoring a version."""
    top = _item("Versions", _("Versions"))
    submenu = Nautilus.Menu()
    top.set_submenu(submenu)
    item = _item("Restore", _("Restore"), tip=_("Copy back to where it came from, without replacing anything"))
    item.connect("activate", lambda _item: actions.restore(items, new_window))
    submenu.append_item(item)
    return top


def build(
    target: Target,
    groups: list[Group],
    max_items: int,
    formats: DateFormats = DateFormats(),
    now: Optional[datetime] = None,
    on_compare: Optional[Callable[[], None]] = None,
    on_restore: Optional[Callable[[], None]] = None,
    new_window: bool = True,
    open_with: str = "nautilus",
) -> Nautilus.MenuItem:
    """"Versions ▸" with the newest ``max_items`` versions of each group.

    The Nautilus 4 extension API has no separators: each group starts with a
    disabled heading naming the backend, also when there is only one ("git commits",
    "btrfs snapshots", "zfs snapshots", "restic backups")."""
    if not groups:
        return unavailable()

    top = _item("Versions", _("Versions"))
    submenu = Nautilus.Menu()
    top.set_submenu(submenu)

    # Actions first: the extension API has no separators, so the first group's
    # heading is what sets them apart from the versions.
    if on_compare is not None:
        item = _item("Compare", _("Compare…"))
        item.connect("activate", lambda _item: on_compare())
        submenu.append_item(item)

    if on_restore is not None:
        item = _item("RestoreVersion", _("Restore…"))
        item.connect("activate", lambda _item: on_restore())
        submenu.append_item(item)

    if any(len(group.versions) > max_items for group in groups):
        everything = [v for group in groups for v in group.versions]
        item = _item("All", _("All versions…"))
        item.connect("activate", lambda _item: actions.show_all(target.path, everything, new_window))
        submenu.append_item(item)

    now = now or datetime.now().astimezone()
    index = 0
    for number, group in enumerate(groups):
        # Always, also for a single group: the heading says where versions come from.
        submenu.append_item(_item(f"Group{number}", group.title, sensitive=False))
        for version in group.versions[:max_items]:
            item = _item(f"Version{index}", format_label(version.time, now, formats=formats))
            item.connect("activate", lambda _item, v=version: actions.reveal(v, new_window, open_with))
            submenu.append_item(item)
            index += 1


    return top
