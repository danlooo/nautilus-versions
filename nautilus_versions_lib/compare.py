"""Comparing two versions in an installed diff tool (no gi here)."""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Callable, Optional

from . import log
from .actions import local_path
from .i18n import _
from .labels import DateFormats, format_label
from .model import Version
from .registry import Group


@dataclass(frozen=True)
class DiffTool:
    name: str
    """Executable name, also the value for ``compare_tool`` in the config."""
    title: str
    args: tuple[str, ...]
    """Arguments before the two paths."""
    folders: bool
    """Whether it can compare folders."""
    executable: str = ""
    """Resolved path, set by ``find_tool``."""
    label_options: tuple[str, ...] = ()
    """Options naming the left and the right side; empty if the tool has none (VS Code)."""

    def command(self, older: str, newer: str, labels: Optional[tuple[str, str]] = None) -> list[str]:
        """Older on the left as the base, newer on the right, as in ``git diff``."""
        named = []
        if labels and self.label_options:
            for option, label in zip(self.label_options, labels):
                named += [option, label]
        return [self.executable or self.name, *self.args, *named, older, newer]


# In order of preference: dedicated diff tools first; they also compare folders.
TOOLS: tuple[DiffTool, ...] = (
    # Meld shows labels above each pane for files, and in the tab and window title for folders.
    DiffTool("meld", "Meld", (), folders=True, label_options=("--label", "--label")),
    DiffTool("code", "Visual Studio Code", ("--diff",), folders=False),
    DiffTool("codium", "VSCodium", ("--diff",), folders=False),
    DiffTool("kdiff3", "KDiff3", (), folders=True, label_options=("--L1", "--L2")),
)


# Names `git difftool` uses (diff.tool, diff.guitool), and executables in a
# custom difftool.<name>.cmd, mapped to our tool names.
GIT_NAMES = {
    "meld": "meld",
    "kdiff3": "kdiff3",
    "vscode": "code",
    "code": "code",
    "vscodium": "codium",
    "codium": "codium",
}


def parse_git_config(output: str) -> dict[str, str]:
    """``git config --list -z`` output as a dict; later entries win, as in git."""
    config = {}
    for entry in output.split("\0"):
        if entry:
            key, _sep, value = entry.partition("\n")
            config[key] = value
    return config


def git_tool(config: dict[str, str]) -> str:
    """Our name for the tool ``git difftool`` is set up to use, or "".

    diff.guitool comes before diff.tool, since this is a graphical context.
    A custom tool counts if its difftool.<name>.cmd starts one of ours, as in
    VS Code's documented ``cmd = code --wait --diff $LOCAL $REMOTE``."""
    for key in ("diff.guitool", "diff.tool"):
        name = config.get(key, "")
        if not name:
            continue
        if name in GIT_NAMES:
            return GIT_NAMES[name]
        try:
            words = shlex.split(config.get(f"difftool.{name}.cmd", ""))
        except ValueError:
            words = []
        if words and os.path.basename(words[0]) in GIT_NAMES:
            return GIT_NAMES[os.path.basename(words[0])]
    return ""


def git_preference(run: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> str:
    """The user's git difftool, if it is one we know; "" otherwise or without git.

    Called when the compare window opens, never on right-click."""
    try:
        result = run(
            ["git", "config", "--list", "-z"],
            capture_output=True, text=True, timeout=2, cwd="/",  # system and global config only
        )
    except (OSError, subprocess.SubprocessError) as e:
        log.debug("git config: %s", e)
        return ""
    if result.returncode != 0:
        return ""
    return git_tool(parse_git_config(result.stdout))


def missing_message(folders: bool) -> str:
    """What to tell the user when ``find_tool`` found nothing."""
    if folders:
        return _("No diff tool for folders found. Install Meld or KDiff3.")
    return _("No diff tool found. Install Meld or Visual Studio Code.")


def find_tool(
    folders: bool,
    preferred: str = "",
    which: Optional[Callable[[str], Optional[str]]] = None,
) -> Optional[DiffTool]:
    """The first installed tool that can compare files (or folders).

    ``preferred`` (a tool name from the config) is tried first."""
    which = which or shutil.which
    names = [tool.name for tool in TOOLS]
    if preferred and preferred not in names:
        log.warning("unknown compare_tool %r; known: %s", preferred, ", ".join(names))
    tools = sorted(TOOLS, key=lambda tool: tool.name != preferred)
    for tool in tools:
        if folders and not tool.folders:
            continue
        executable = which(tool.name)
        if executable:
            return replace(tool, executable=executable)
    return None


@dataclass(frozen=True)
class Choice:
    """One row in the compare window: the current file or a version."""

    label: str
    path: str
    """Readable path; "" for a version written out only when compared (git)."""
    time: datetime
    group: str = ""
    """Heading of the version's group; "" for the current file."""
    materialize: Optional[Callable[[], str]] = field(default=None, compare=False)

    def local_path(self) -> str:
        """The path to hand to the diff tool; may write the file (git)."""
        return self.materialize() if self.materialize is not None else self.path


def choices(
    target_path: str,
    groups: list[Group],
    formats: DateFormats = DateFormats(),
    now: Optional[datetime] = None,
    tz=None,
    current: bool = True,
    current_label: Optional[str] = None,
    current_time: Optional[datetime] = None,
) -> list[Choice]:
    """The current file first (unless ``current`` is False), then each group's
    versions as given (newest first).

    Nothing is written here: git versions get their file only when picked.
    ``tz`` is for tests; labels use local time by default, like the menu."""
    now = now or datetime.now().astimezone()
    # Inside a snapshot the target is itself a version: its snapshot's label and
    # time, so it sorts by when it was taken, not as the newest.
    label = current_label or _("Current version")
    result = [Choice(label, target_path, current_time or now)] if current else []
    for group in groups:
        for version in group.versions:
            label = format_label(version.time, now, tz, formats)
            if version.materialize is not None:
                result.append(Choice(label, "", version.time, group.title, version.materialize))
                continue
            path = local_path(version)
            if path is not None:
                result.append(Choice(label, path, version.time, group.title))
    return result


def ordered(a: Choice, b: Choice) -> tuple[Choice, Choice]:
    """Older first: diff tools show the left side as the old one."""
    return (a, b) if a.time <= b.time else (b, a)


def side_labels(older: Choice, newer: Choice) -> tuple[str, str]:
    """Pane names for the diff tool: "Older: 21 Dec 9:52 (btrfs snapshots)", "Newer: Current version"."""

    def name(choice: Choice) -> str:
        return f"{choice.label} ({choice.group})" if choice.group else choice.label

    return (_("Older: {version}").format(version=name(older)),
            _("Newer: {version}").format(version=name(newer)))
