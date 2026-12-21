"""The "Compare…" and "Restore…" windows: pick versions of a file or folder.

Compare: two of the current file and its versions, opened in a diff tool.
Without a diff tool the window opens anyway and says what to install.
Restore: one version, copied back next to the current one.

Runs inside the Nautilus process, which already uses GTK 4. Importing this
module fails without the GTK 4 typelib; the loader then hides both entries.
"""

from __future__ import annotations

import os
from typing import Optional

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk, Pango  # noqa: E402

from . import actions, log  # noqa: E402
from . import measure  # noqa: E402
from .compare import Choice, DiffTool, missing_message, ordered, side_labels  # noqa: E402
from .i18n import _  # noqa: E402
from .restore import Restorable  # noqa: E402


def _size_text(size: measure.Size) -> str:
    return GLib.format_size(size.bytes) + ("" if size.complete else "+")


def compare_warning(size: measure.Size, max_bytes: int, tool: str) -> str:
    if max_bytes and size.bytes >= max_bytes:
        return (_("A selected version is {size}. Comparing it can make {tool} slow or unresponsive.")
                .format(size=_size_text(size), tool=tool))
    return (_("A selected version holds many files ({count}). Comparing it can make {tool} slow or unresponsive.")
            .format(count=measure.count_text(size.files, size.complete), tool=tool))


def restore_warning(size: measure.Size, max_bytes: int) -> str:
    if max_bytes and size.bytes >= max_bytes:
        return _("The selection is {size}. Copying it back can take a while.").format(size=_size_text(size))
    return (_("The selection holds many files ({count}). Copying it back can take a while.")
            .format(count=measure.count_text(size.files, size.complete)))


def _close_on_escape(window: Gtk.Window) -> None:
    close = Gtk.ShortcutController()
    close.add_shortcut(Gtk.Shortcut.new(
        Gtk.ShortcutTrigger.parse_string("Escape"),
        Gtk.CallbackAction.new(lambda *_args: window.close() or True),
    ))
    window.add_controller(close)


class _Picker(Gtk.Window):
    """A window listing versions under their group headings, with one button.

    ``radio``: exactly one row can be picked (Restore); else any (Compare)."""

    def __init__(self, title: str, target_path: str, intro: str, choices: list[Choice], button: str, radio: bool):
        super().__init__(title=title, default_width=380, default_height=440)
        self.choices = choices
        self.checks: list[Gtk.CheckButton] = []

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12,
                      margin_top=18, margin_bottom=18, margin_start=18, margin_end=18)
        self.set_child(box)

        name = Gtk.Label(label=os.path.basename(target_path.rstrip("/")) or "/", xalign=0)
        name.add_css_class("title-3")
        name.set_ellipsize(Pango.EllipsizeMode.END)
        name.set_tooltip_text(target_path)
        box.append(name)
        box.append(Gtk.Label(label=intro, xalign=0, wrap=True))

        rows = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        rows.add_css_class("boxed-list")
        group = ""
        for choice in choices:
            if choice.group and choice.group != group:  # a heading per group, as in the menu
                group = choice.group
                heading = Gtk.Label(label=group, xalign=0, margin_top=6)
                heading.add_css_class("heading")
                rows.append(heading)
                row = rows.get_last_child()
                row.set_activatable(False)
                row.set_selectable(False)
            check = Gtk.CheckButton(label=choice.label)
            if radio and self.checks:
                check.set_group(self.checks[0])
            if choice.path:
                check.set_tooltip_text(choice.path)
            check.connect("toggled", self._update)
            rows.append(check)
            self.checks.append(check)
        scroll = Gtk.ScrolledWindow(child=rows, vexpand=True)
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        box.append(scroll)

        self.error = Gtk.Label(xalign=0, wrap=True, visible=False)
        self.error.add_css_class("error")
        box.append(self.error)
        self.warning = Gtk.Label(xalign=0, wrap=True, visible=False)
        self.warning.add_css_class("warning")
        box.append(self.warning)

        self.button = Gtk.Button(label=button, halign=Gtk.Align.END)
        self.button.add_css_class("suggested-action")
        self.button.connect("clicked", self._clicked)
        box.append(self.button)
        _close_on_escape(self)

    def _selected(self) -> list[Choice]:
        return [c for c, check in zip(self.choices, self.checks) if check.get_active()]

    def _show_error(self, message: str) -> None:
        self.error.set_label(message)
        self.error.set_visible(True)

    def _update(self, *_args) -> None:
        raise NotImplementedError

    def _clicked(self, _button) -> None:
        raise NotImplementedError


class ComparePicker(_Picker):
    def __init__(
        self,
        target_path: str,
        choices: list[Choice],
        tool: Optional[DiffTool],
        folders: bool = False,
        warn_bytes: int = 0,
        warn_files: int = 0,
    ):
        self.tool = tool
        self.warn_bytes = warn_bytes
        self.warn_files = warn_files
        self.confirmed = False  # the user saw the size warning for this selection
        super().__init__(_("Compare Versions"), target_path, _("Pick two versions to compare."),
                         choices, _("Compare"), radio=False)
        if tool is None:
            self._show_error(missing_message(folders))
        else:
            self.button.set_tooltip_text(tool.title)

        # Current file and newest version, the most common comparison.
        for check in self.checks[:2]:
            check.set_active(True)
        self._update()

    def _update(self, *_args) -> None:
        # A new selection needs its own confirmation.
        self.confirmed = False
        self.warning.set_visible(False)
        self.button.set_label(_("Compare"))
        self.button.set_sensitive(self.tool is not None and len(self._selected()) == 2)

    def _too_big(self, paths: list[str]) -> bool:
        """Warn once per selection about big files or many files; True means wait for a second click."""
        if self.confirmed:
            return False
        size = measure.largest(paths, self.warn_bytes, self.warn_files)
        if size is None:
            return False
        self.warning.set_label(compare_warning(size, self.warn_bytes, self.tool.title))
        self.warning.set_visible(True)
        self.button.set_label(_("Compare Anyway"))
        self.confirmed = True
        return True

    def _clicked(self, _button) -> None:
        selected = self._selected()
        if self.tool is None or len(selected) != 2:
            return
        older, newer = ordered(*selected)
        try:
            paths = [older.local_path(), newer.local_path()]
        except Exception as e:  # e.g. git failed to write the file
            log.warning("cannot read a version to compare: %s", e)
            self._show_error(_("Could not read the selected version."))
            return
        if self._too_big(paths):
            return
        if actions.launch(self.tool.command(*paths, labels=side_labels(older, newer))):
            self.close()  # done; the diff tool takes over
        else:  # stay open to show why
            self._show_error(_("Could not start {tool}.").format(tool=self.tool.title))


class RestorePicker(_Picker):
    """Pick one version; it is copied back next to the current one."""

    def __init__(self, target_path: str, choices: list[Choice], new_window: bool = True,
                 warn_bytes: int = 0, warn_files: int = 0):
        self.target_path = target_path
        self.new_window = new_window
        self.warn_bytes = warn_bytes
        self.warn_files = warn_files
        self.confirmed = False  # the user saw the size warning for this selection
        super().__init__(
            _("Restore Version"), target_path,
            _("Pick the version to copy back. It is placed next to the current one, which stays as it is."),
            choices, _("Restore"), radio=True,
        )
        if self.checks:
            self.checks[0].set_active(True)  # the newest
        self._update()

    def _update(self, *_args) -> None:
        self.confirmed = False
        self.warning.set_visible(False)
        self.button.set_label(_("Restore"))
        self.button.set_sensitive(len(self._selected()) == 1)

    def _clicked(self, _button) -> None:
        selected = self._selected()
        if len(selected) != 1:
            return
        choice = selected[0]
        try:
            source = choice.local_path()
        except Exception as e:  # e.g. git failed to write the file
            log.warning("cannot read a version to restore: %s", e)
            self._show_error(_("Could not read the selected version."))
            return
        if not self.confirmed:
            size = measure.total([source], self.warn_bytes, self.warn_files)
            if size is not None:  # warn once; the second click restores
                self.warning.set_label(restore_warning(size, self.warn_bytes))
                self.warning.set_visible(True)
                self.button.set_label(_("Restore Anyway"))
                self.confirmed = True
                return
        # A version written out on demand (git) is read-only only because we made it so.
        item = Restorable(source, self.target_path, make_writable=choice.materialize is not None)
        actions.restore([item], self.new_window)  # in the background; failures are notified
        self.close()


def open_restore(target_path: str, choices: list[Choice], new_window: bool = True,
                 warn_bytes: int = 0, warn_files: int = 0) -> None:
    RestorePicker(target_path, choices, new_window, warn_bytes, warn_files).present()


class ConfirmRestore(Gtk.Window):
    """"Versions ▸ Restore" inside a snapshot, for a big selection: restore only after "Restore Anyway"."""

    def __init__(self, items: list[Restorable], message: str, new_window: bool = True):
        super().__init__(title=_("Restore"), default_width=380, resizable=False)
        self.items = items
        self.new_window = new_window
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18,
                      margin_top=18, margin_bottom=18, margin_start=18, margin_end=18)
        self.set_child(box)
        self.message = Gtk.Label(label=message, xalign=0, wrap=True, max_width_chars=50)
        box.append(self.message)
        buttons = Gtk.Box(spacing=6, halign=Gtk.Align.END)
        self.cancel = Gtk.Button(label=_("Cancel"))
        self.cancel.connect("clicked", lambda _b: self.close())
        self.button = Gtk.Button(label=_("Restore Anyway"))
        self.button.add_css_class("suggested-action")
        self.button.connect("clicked", self._clicked)
        buttons.append(self.cancel)
        buttons.append(self.button)
        box.append(buttons)
        _close_on_escape(self)

    def _clicked(self, _button) -> None:
        actions.restore(self.items, self.new_window)
        self.close()


def confirm_restore(items: list[Restorable], size: measure.Size, warn_bytes: int, new_window: bool = True) -> None:
    ConfirmRestore(items, restore_warning(size, warn_bytes), new_window).present()


def open_picker(
    target_path: str,
    choices: list[Choice],
    tool: Optional[DiffTool],
    folders: bool = False,
    warn_bytes: int = 0,
    warn_files: int = 0,
) -> None:
    ComparePicker(target_path, choices, tool, folders, warn_bytes, warn_files).present()
