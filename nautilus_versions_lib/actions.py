"""What happens when a menu entry is clicked.

``gi`` is imported lazily so the folder helpers can be tested without it.
"""

from __future__ import annotations

import hashlib
import os
import shlex
import shutil
import time
from pathlib import Path
from typing import Iterable, Optional
from urllib.parse import unquote, urlparse

from . import log
from . import restore as restore_
from .i18n import _
from .model import Version

RUNTIME_SUBDIR = "nautilus-versions"
MAX_FOLDER_AGE = 24 * 3600  # seconds
PATH_PLACEHOLDER = "{path}"


# --- helpers without gi -------------------------------------------------------


def local_path(version: Version) -> Optional[str]:
    """A readable local path for a version, or None if it has none."""
    if version.materialize is not None:
        return version.materialize()
    uri = urlparse(version.uri)
    if uri.scheme == "file":
        return unquote(uri.path)
    return None


def open_command(open_with: str, path: str) -> Optional[list[str]]:
    """The command line for ``open_with`` (config) and a version's path; None: Nautilus.

    ``open_with`` is "nautilus", "xdg-open" or any command, split like a shell
    would (but run without one). Every ``{path}`` in it becomes the version's
    absolute path, as one argument whatever characters it contains; without a
    ``{path}`` the path is added at the end."""
    if open_with.strip() in ("", "nautilus"):
        return None
    argv = shlex.split(open_with)  # checked when the config is read
    if not any(PATH_PLACEHOLDER in arg for arg in argv):
        argv.append(PATH_PLACEHOLDER)
    return [arg.replace(PATH_PLACEHOLDER, path) for arg in argv]


def runtime_root() -> str:
    """Per-user folder for listing folders (and later git temp copies).

    $XDG_RUNTIME_DIR is a tmpfs that is emptied at logout and reboot."""
    base = os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/{RUNTIME_SUBDIR}-{os.getuid()}"
    return os.path.join(base, RUNTIME_SUBDIR)


def versions_folder(target_path: str, versions: Iterable[Version], root: Optional[str] = None) -> str:
    """(Re)create a folder with one symlink per version, named by date."""
    root = root or runtime_root()
    name = os.path.basename(target_path.rstrip("/")) or "root"
    digest = hashlib.sha1(target_path.encode()).hexdigest()[:8]
    folder = os.path.join(root, f"{name}-{digest}")

    shutil.rmtree(folder, ignore_errors=True)  # only symlinks inside; rmtree does not follow them
    os.makedirs(folder, mode=0o700)

    for version in versions:
        try:
            path = local_path(version)
        except Exception as e:  # e.g. git failed to write the file
            log.warning("skipping %s version from %s: %s", version.source, version.time, e)
            continue
        if path is None:
            continue
        stem = f"{version.time.astimezone():%Y-%m-%d %H.%M} {name}"
        link, n = os.path.join(folder, stem), 1
        while os.path.lexists(link):
            n += 1
            link = os.path.join(folder, f"{stem} ({n})")
        os.symlink(path, link)
    return folder


def cleanup_old_folders(root: Optional[str] = None, max_age: float = MAX_FOLDER_AGE, now: Optional[float] = None) -> None:
    """Remove listing folders older than ``max_age`` seconds."""
    root = root or runtime_root()
    now = time.time() if now is None else now
    try:
        entries = list(os.scandir(root))
    except FileNotFoundError:
        return
    for entry in entries:
        try:
            if entry.is_dir(follow_symlinks=False) and now - entry.stat(follow_symlinks=False).st_mtime > max_age:
                shutil.rmtree(entry.path)
        except OSError as e:
            log.debug("cleanup of %s failed: %s", entry.path, e)


# --- actions that talk to Nautilus ---------------------------------------------


def _file_manager(method: str, uris: list[str]) -> None:
    """Call org.freedesktop.FileManager1 (served by Nautilus itself).

    Must be asynchronous: a synchronous call from Nautilus's main loop to its
    own D-Bus service would block until timeout."""
    from gi.repository import Gio, GLib

    def done(connection, result, _data):
        try:
            connection.call_finish(result)
        except GLib.Error as e:
            log.warning("FileManager1.%s failed: %s", method, e.message)

    Gio.bus_get_sync(Gio.BusType.SESSION, None).call(
        "org.freedesktop.FileManager1",
        "/org/freedesktop/FileManager1",
        "org.freedesktop.FileManager1",
        method,
        GLib.Variant("(ass)", (uris, "")),
        None,
        Gio.DBusCallFlags.NONE,
        -1,
        None,
        done,
        None,
    )


def _open_in_active_window(uri: str) -> bool:
    """Show ``uri`` in the Nautilus window the menu was opened from.

    The extension runs inside Nautilus, and the window whose context menu was
    just used is the active one. Nautilus (46) windows have a ``win.open-location``
    action taking a URI: a folder is opened, a file is shown selected in its
    folder. False if there is no such window or action (e.g. another version
    of Nautilus); the caller then opens a new window instead."""
    try:
        import gi

        gi.require_version("Gtk", "4.0")
        from gi.repository import Gio, GLib, Gtk  # noqa: F401  (Gtk: wrap the application's windows)

        app = Gio.Application.get_default()
        window = app.get_active_window() if app is not None and hasattr(app, "get_active_window") else None
        action = window.lookup_action("open-location") if window is not None else None
        if action is None:
            return False
        action.activate(GLib.Variant("s", uri))
        return True
    except Exception as e:  # never break a click
        log.warning("cannot open %s in the same window: %s", uri, e)
        return False


def _show(uri: str, is_dir: bool, new_window: bool) -> None:
    if not new_window and _open_in_active_window(uri):
        return
    _file_manager("ShowFolders" if is_dir else "ShowItems", [uri])


def reveal(version: Version, new_window: bool = True, open_with: str = "nautilus") -> None:
    """Open a clicked version as ``open_with`` (config) says.

    Nautilus (default) opens a folder version itself and shows a file version
    selected in its folder, in a new window (default) or in the window the menu
    came from. Otherwise the command from ``open_command`` gets the path."""
    try:
        path = local_path(version)
    except Exception as e:  # e.g. git failed to write the file
        log.warning("cannot open %s version from %s: %s", version.source, version.time, e)
        return
    argv = open_command(open_with, path) if path is not None else None
    if argv is not None:
        launch(argv)
        return
    _show(Path(path).as_uri() if path is not None else version.uri, version.is_dir, new_window)


def launch(argv: list[str]) -> bool:
    """Start a program without waiting; GLib reaps it when it exits.

    Returns False if it could not be started."""
    from gi.repository import Gio, GLib

    try:
        Gio.Subprocess.new(argv, Gio.SubprocessFlags.NONE)
        return True
    except GLib.Error as e:
        log.warning("cannot start %s: %s", argv[0], e.message)
        return False


def show_all(target_path: str, versions: list[Version], new_window: bool = True) -> None:
    """Open a folder with a symlink for each version."""
    folder = versions_folder(target_path, versions)
    _show(Path(folder).as_uri(), True, new_window)


def _notify_failure(name: str, error: str) -> None:
    """A desktop notification from Nautilus; only a log entry outside it."""
    log.warning("cannot restore %s: %s", name, error)
    try:
        from gi.repository import Gio

        app = Gio.Application.get_default()
        if app is None:
            return
        notification = Gio.Notification.new(_("Could not restore {name}").format(name=name))
        notification.set_body(error)
        app.send_notification(None, notification)
    except Exception as e:  # never break a click
        log.warning("cannot show a notification: %s", e)


def restore(items: list[restore_.Restorable], new_window: bool = True) -> None:
    """Copy versions back next to their originals, in the background.

    Each copy runs as its own ``cp``; Nautilus stays responsive. When all are
    done, the restored files are shown selected. Failures are notified."""
    from gi.repository import Gio, GLib

    restored: list[str] = []
    remaining = [len(items)]

    def one_done() -> None:
        remaining[0] -= 1
        if remaining[0] == 0 and restored:
            uris = [Path(p).as_uri() for p in restored]
            if len(uris) == 1 and not new_window and _open_in_active_window(uris[0]):
                return
            _file_manager("ShowItems", uris)

    def copied(process, result, p):
        name = os.path.basename(p.restorable.original)
        try:
            _, _, stderr = process.communicate_utf8_finish(result)
            if not process.get_successful():
                raise OSError(stderr.strip() or "cp failed")
            restored.append(restore_.finish(p))
        except (OSError, GLib.Error) as e:
            restore_.discard(p)
            _notify_failure(name, getattr(e, "message", None) or str(e))
        one_done()

    for item in items:
        try:
            p = restore_.plan(item)
            process = Gio.Subprocess.new(
                restore_.copy_command(item.source, p.temporary),
                Gio.SubprocessFlags.STDOUT_SILENCE | Gio.SubprocessFlags.STDERR_PIPE,
            )
            process.communicate_utf8_async(None, None, copied, p)
        except (OSError, GLib.Error) as e:
            _notify_failure(os.path.basename(item.original), getattr(e, "message", None) or str(e))
            one_done()
