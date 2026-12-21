"""The "Compare…" window: pick two of the current file and its versions.

Runs inside the Nautilus process, which already uses GTK 4. Importing this
module fails without the GTK 4 typelib; the loader then hides "Compare…".
Without a diff tool the window opens anyway and says what to install.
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


class ComparePicker(Gtk.Window):
    def __init__(
        self,
        target_path: str,
        choices: list[Choice],
        tool: Optional[DiffTool],
        folders: bool = False,
        warn_bytes: int = 0,
    ):
        super().__init__(title=_("Compare Versions"), default_width=380, default_height=440)
        self.tool = tool
        self.choices = choices
        self.checks: list[Gtk.CheckButton] = []
        self.warn_bytes = warn_bytes
        self.confirmed = False  # the user saw the size warning for this selection

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12,
                      margin_top=18, margin_bottom=18, margin_start=18, margin_end=18)
        self.set_child(box)

        name = Gtk.Label(label=os.path.basename(target_path.rstrip("/")) or "/", xalign=0)
        name.add_css_class("title-3")
        name.set_ellipsize(Pango.EllipsizeMode.END)
        name.set_tooltip_text(target_path)
        box.append(name)
        box.append(Gtk.Label(label=_("Pick two versions to compare."), xalign=0, wrap=True))

        rows = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        rows.add_css_class("boxed-list")
        headings = len({c.group for c in choices if c.group}) > 1
        group = ""
        for choice in choices:
            if headings and choice.group and choice.group != group:
                group = choice.group
                heading = Gtk.Label(label=group, xalign=0, margin_top=6)
                heading.add_css_class("heading")
                rows.append(heading)
                row = rows.get_last_child()
                row.set_activatable(False)
                row.set_selectable(False)
            check = Gtk.CheckButton(label=choice.label)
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

        self.button = Gtk.Button(label=_("Compare"), halign=Gtk.Align.END)
        self.button.add_css_class("suggested-action")
        self.button.connect("clicked", self._compare)
        box.append(self.button)
        if tool is None:
            self._show_error(missing_message(folders))
        else:
            self.button.set_tooltip_text(tool.title)

        # Current file and newest version, the most common comparison.
        for check in self.checks[:2]:
            check.set_active(True)
        self._update()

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

    def _compare(self, _button) -> None:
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


def open_picker(
    target_path: str,
    choices: list[Choice],
    tool: Optional[DiffTool],
    folders: bool = False,
    warn_bytes: int = 0,
) -> None:
    ComparePicker(target_path, choices, tool, folders, warn_bytes).present()
