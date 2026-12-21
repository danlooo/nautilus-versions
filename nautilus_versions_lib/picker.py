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
from .compare import Choice, DiffTool, largest_file, missing_message, ordered  # noqa: E402
from .i18n import _  # noqa: E402
from .restore import Restorable  # noqa: E402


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

        close = Gtk.ShortcutController()
        close.add_shortcut(Gtk.Shortcut.new(
            Gtk.ShortcutTrigger.parse_string("Escape"),
            Gtk.CallbackAction.new(lambda *_args: self.close() or True),
        ))
        self.add_controller(close)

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
    ):
        self.tool = tool
        self.warn_bytes = warn_bytes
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
        """Warn once per selection about big files; True means wait for a second click."""
        if self.confirmed or not self.warn_bytes:
            return False
        size = largest_file(paths)
        if size < self.warn_bytes:
            return False
        self.warning.set_label(
            _("A selected version is {size}. Comparing it can make {tool} slow or unresponsive.")
            .format(size=GLib.format_size(size), tool=self.tool.title)
        )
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
        if actions.launch(self.tool.command(*paths)):
            self.close()  # done; the diff tool takes over
        else:  # stay open to show why
            self._show_error(_("Could not start {tool}.").format(tool=self.tool.title))


class RestorePicker(_Picker):
    """Pick one version; it is copied back next to the current one."""

    def __init__(self, target_path: str, choices: list[Choice], new_window: bool = True):
        self.target_path = target_path
        self.new_window = new_window
        super().__init__(
            _("Restore Version"), target_path,
            _("Pick the version to copy back. It is placed next to the current one, which stays as it is."),
            choices, _("Restore"), radio=True,
        )
        if self.checks:
            self.checks[0].set_active(True)  # the newest
        self._update()

    def _update(self, *_args) -> None:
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
        # A version written out on demand (git) is read-only only because we made it so.
        item = Restorable(source, self.target_path, make_writable=choice.materialize is not None)
        actions.restore([item], self.new_window)  # in the background; failures are notified
        self.close()


def open_restore(target_path: str, choices: list[Choice], new_window: bool = True) -> None:
    RestorePicker(target_path, choices, new_window).present()


def open_picker(
    target_path: str,
    choices: list[Choice],
    tool: Optional[DiffTool],
    folders: bool = False,
    warn_bytes: int = 0,
) -> None:
    ComparePicker(target_path, choices, tool, folders, warn_bytes).present()
