"""Nautilus extension: open earlier versions of a file or folder from snapshots.

nautilus-python imports this file from its extensions folder and puts that
folder on sys.path, so the package next to it can be imported.
"""

import time

import gi

gi.require_version("Nautilus", "4.0")
from gi.repository import GObject, Nautilus  # noqa: E402

from nautilus_versions_lib import actions, config, log, menu, registry  # noqa: E402
from nautilus_versions_lib.model import Target  # noqa: E402


class NautilusVersionsExtension(GObject.GObject, Nautilus.MenuProvider):
    def __init__(self):
        super().__init__()
        self.config = config.load()
        self.backends = registry.build(self.config)
        actions.cleanup_old_folders()

    def get_file_items(self, files):
        if len(files) != 1:
            return []
        return self._items(files[0])

    def get_background_items(self, folder):
        return self._items(folder)

    def _items(self, file_info):
        try:
            if file_info.get_uri_scheme() != "file":
                return []
            path = file_info.get_location().get_path()
            if not path:
                return []
            start = time.perf_counter()
            try:
                target = Target.from_path(path)
            except OSError:  # vanished or unreadable
                return []
            versions = registry.lookup(self.backends, target)
            log.debug(
                "%s: %s versions in %.1f ms",
                path,
                "no backend" if versions is None else len(versions),
                (time.perf_counter() - start) * 1e3,
            )
            if versions is None:
                return []
            return [menu.build(target, versions, self.config.max_menu_items)]
        except Exception:  # never break Nautilus's context menu
            log.exception("failed to list versions")
            return []
