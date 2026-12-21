"""Nautilus extension: open earlier versions of a file or folder from snapshots.

nautilus-python imports this file from its extensions folder and puts that
folder on sys.path, so the package next to it can be imported.
"""

import time
from datetime import datetime

import gi

# Nautilus names its typelib after the extension API version: 4.0 on Ubuntu 24.04
# (Nautilus 46), 4.1 on Fedora 45 (Nautilus 51). The menu provider API is the same.
for _nautilus_version in ("4.0", "4.1"):
    try:
        gi.require_version("Nautilus", _nautilus_version)
        break
    except ValueError:
        continue
else:
    raise ImportError("neither the Nautilus 4.0 nor the 4.1 typelib is installed")

from gi.repository import Gio, GLib, GObject, Nautilus  # noqa: E402

from nautilus_versions_lib import actions, compare, config, i18n, log, measure, menu, registry  # noqa: E402
from nautilus_versions_lib.backends import fs  # noqa: E402
from nautilus_versions_lib.backends.snapshot_dirs import directory_of  # noqa: E402
from nautilus_versions_lib.labels import format_label  # noqa: E402
from nautilus_versions_lib.model import Target  # noqa: E402

try:  # the compare window needs the GTK 4 typelib (gir1.2-gtk-4.0)
    from nautilus_versions_lib import picker  # noqa: E402
except (ImportError, ValueError) as e:
    log.info("Compare… and Restore… disabled: %s", e)
    picker = None

INTERFACE_SCHEMA = "org.gnome.desktop.interface"


def _interface_settings():
    """GNOME's interface settings, or None outside GNOME."""
    source = Gio.SettingsSchemaSource.get_default()
    if source is None or source.lookup(INTERFACE_SCHEMA, True) is None:
        return None
    return Gio.Settings.new(INTERFACE_SCHEMA)


class NautilusVersionsExtension(GObject.GObject, Nautilus.MenuProvider):
    def __init__(self):
        super().__init__()
        self.config = config.load()
        self.backends = registry.build(self.config)
        self.interface = _interface_settings()
        actions.cleanup_old_folders()

    def _compare_action(self, target, groups, formats, current_label=None, current_time=None):
        """Opens the compare window, or None without GTK 4 or versions.

        The diff tool is looked up on click, not on right-click: the menu stays
        cheap, and a tool installed meanwhile is found. Without one the window
        says what to install."""
        if picker is None or not groups:
            return None

        def open_window():
            preferred = self.config.compare_tool or compare.git_preference()
            tool = compare.find_tool(target.is_dir, preferred)
            picker.open_picker(
                target.path,
                compare.choices(target.path, groups, formats, current_label=current_label, current_time=current_time),
                tool, target.is_dir,
                warn_bytes=int(self.config.compare_warn_mb * 1_000_000),
                warn_files=self.config.compare_warn_files,
            )

        return open_window

    def _restore_action(self, target, groups, formats):
        """Opens the window to pick a version to copy back, or None without GTK 4 or versions."""
        if picker is None or not groups:
            return None

        def open_window():
            picker.open_restore(
                target.path, compare.choices(target.path, groups, formats, current=False),
                self.config.open_in_new_window, *self._restore_limits(),
            )

        return open_window

    def _restore_limits(self):
        return int(self.config.restore_warn_mb * 1_000_000), self.config.restore_warn_files

    def _restore_now(self, items):
        """"Versions ▸ Restore" inside a snapshot: at once, unless the selection is big (then ask)."""
        warn_bytes, warn_files = self._restore_limits()
        size = measure.total([item.source for item in items], warn_bytes, warn_files) if picker else None
        if size is None:
            actions.restore(items, self.config.open_in_new_window)
        else:
            picker.confirm_restore(items, size, warn_bytes, self.config.open_in_new_window)

    def _date_formats(self):
        """Nautilus's translated date patterns, in GNOME's 12/24-hour clock format."""
        clock_12h = self.interface is not None and self.interface.get_string("clock-format") == "12h"
        return i18n.nautilus_date_formats(GLib.dgettext, clock_12h)

    def get_file_items(self, files):
        if not files:
            return []
        restore_now = self._restore(files)
        if len(files) > 1:  # inside a snapshot or backup: Versions ▸ Restore
            return [menu.restore(restore_now)] if restore_now else self._unavailable(files[0])
        return self._items(files[0], menu.SELECTION, restore_now)

    def _restore(self, files):
        """Restores the selected items at once, if every one is inside a snapshot or backup; else None."""
        try:
            paths = []
            for file_info in files:
                path = file_info.get_location().get_path() if file_info.get_uri_scheme() == "file" else None
                if not path:
                    return None
                paths.append(path)
            items = registry.restorables(self.backends, paths)
            return (lambda: self._restore_now(items)) if items else None
        except Exception:  # never break Nautilus's context menu
            log.exception("failed to check for restore")
            return None

    def get_background_items(self, folder):
        return self._items(folder, menu.BACKGROUND)

    @staticmethod
    def _target(file_info):
        """Target for a local file, or None."""
        if file_info.get_uri_scheme() != "file":
            return None
        path = file_info.get_location().get_path()
        if not path:
            return None
        try:
            return Target.from_path(path)
        except OSError:  # vanished or unreadable
            return None

    @staticmethod
    def _remote(file_info, target):
        """A network or cloud location: no versions, but say so instead of hiding."""
        if file_info.get_uri_scheme() in fs.REMOTE_URI_SCHEMES:
            return True
        return target is not None and fs.is_remote(target.path)

    def _unavailable(self, file_info):
        """Several files selected: a disabled entry where versions could exist."""
        try:
            target = self._target(file_info)
            if target is not None and registry.applies(self.backends, target) or self._remote(file_info, target):
                return [menu.unavailable()]
            return []
        except Exception:  # never break Nautilus's context menu
            log.exception("failed to probe %s", file_info.get_uri())
            return []

    def _items(self, file_info, scope, restore_now=None):
        """The Versions menu. ``restore_now``: the target is inside a snapshot and can be restored."""
        try:
            start = time.perf_counter()
            target = self._target(file_info)
            if target is None:
                return [menu.unavailable(scope)] if self._remote(file_info, None) else []
            groups = registry.lookup_groups(self.backends, target)
            log.debug(
                "%s: %s in %.1f ms",
                target.path,
                "no backend" if groups is None else
                ", ".join(f"{len(g.versions)} {g.name}" for g in groups) or "no versions",
                (time.perf_counter() - start) * 1e3,
            )
            if groups is None:
                if restore_now:
                    return [menu.restore(restore_now, scope)]
                return [menu.unavailable(scope)] if self._remote(file_info, target) else []
            formats = self._date_formats()
            # Inside a snapshot the target is a version itself: Compare lists it by
            # its snapshot's time, and "Restore…" (into the read-only snapshot) is not offered.
            taken = registry.snapshot_time(self.backends, directory_of(target)) if groups else None
            here = format_label(taken, datetime.now().astimezone(), formats=formats) if taken else None
            return [menu.build(
                target, groups, self.config.max_menu_items, formats,
                on_compare=self._compare_action(target, groups, formats, here, taken),
                on_restore=None if taken or restore_now else self._restore_action(target, groups, formats),
                on_restore_now=restore_now,
                new_window=self.config.open_in_new_window,
                open_with=self.config.open_with,
                scope=scope,
            )]
        except Exception:  # never break Nautilus's context menu
            log.exception("failed to list versions")
            return []
