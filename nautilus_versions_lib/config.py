"""User configuration from ~/.config/nautilus-versions/config.toml."""

from __future__ import annotations

import os
import shlex
import tomllib
from dataclasses import dataclass, field

from . import log

DEFAULT_BACKENDS = ("git", "btrfs", "zfs", "restic", "borg")


@dataclass(frozen=True)
class Location:
    """A folder with snapshots, and a glob for the snapshot folders inside it."""

    path: str
    pattern: str = "*"


@dataclass(frozen=True)
class Config:
    max_menu_items: int = 15
    open_in_new_window: bool = True
    """Open versions in a new window; False: in the window the menu came from."""
    open_with: str = "nautilus"
    """What a click on a version opens it with: "nautilus", "xdg-open" or a command
    in which ``{path}`` stands for the version's absolute path."""
    locations: tuple[Location, ...] = ()
    backends: tuple[str, ...] = DEFAULT_BACKENDS
    cache_seconds: float = 30.0
    compare_tool: str = ""
    compare_warn_mb: float = 10.0
    """Ask before comparing a version at least this big (megabytes); 0 never asks."""
    compare_warn_files: int = 2000
    """Ask before comparing a folder version with at least this many files; 0 never asks."""
    restore_warn_mb: float = 1000.0
    """Ask before restoring at least this many megabytes; 0 never asks."""
    restore_warn_files: int = 10000
    """Ask before restoring at least this many files; 0 never asks."""
    restic_host: str = ""
    """Host name of the restic snapshots to show; default: this machine's."""
    git_max_commits: int = 100
    """Newest commits of a file to list."""
    borg_archives: str = "*"
    """Glob of the borg archive names to show, e.g. "laptop-*"."""


def default_path() -> str:
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, "nautilus-versions", "config.toml")


def load(path: str | None = None) -> Config:
    path = path or default_path()
    try:
        with open(path, "rb") as f:
            data = tomllib.load(f)
    except FileNotFoundError:
        return Config()
    except (OSError, tomllib.TOMLDecodeError) as e:
        log.warning("ignoring config %s: %s", path, e)
        return Config()
    return parse(data)


def _command(value: object, default: str) -> str:
    """A command line for ``shlex.split``; the default if it is empty or cannot be split."""
    text = str(value).strip()
    try:
        if shlex.split(text):
            return text
    except ValueError as e:  # e.g. an unclosed quote
        log.warning("ignoring open_with %r: %s", text, e)
    return default


def parse(data: dict) -> Config:
    defaults = Config()
    locations = []
    for entry in data.get("location", []):
        if not isinstance(entry, dict) or "path" not in entry:
            log.warning("ignoring [[location]] without path: %r", entry)
            continue
        locations.append(
            Location(
                path=os.path.expanduser(str(entry["path"])),
                pattern=str(entry.get("pattern", "*")),
            )
        )
    return Config(
        max_menu_items=max(1, int(data.get("max_menu_items", defaults.max_menu_items))),
        open_in_new_window=bool(data.get("open_in_new_window", defaults.open_in_new_window)),
        open_with=_command(data.get("open_with", defaults.open_with), defaults.open_with),
        locations=tuple(locations),
        backends=tuple(data.get("backends", defaults.backends)),
        cache_seconds=float(data.get("cache_seconds", defaults.cache_seconds)),
        compare_tool=str(data.get("compare_tool", defaults.compare_tool)),
        compare_warn_mb=max(0.0, float(data.get("compare_warn_mb", defaults.compare_warn_mb))),
        compare_warn_files=max(0, int(data.get("compare_warn_files", defaults.compare_warn_files))),
        restore_warn_mb=max(0.0, float(data.get("restore_warn_mb", defaults.restore_warn_mb))),
        restore_warn_files=max(0, int(data.get("restore_warn_files", defaults.restore_warn_files))),
        restic_host=str(data.get("restic_host", defaults.restic_host)),
        git_max_commits=max(1, int(data.get("git_max_commits", defaults.git_max_commits))),
        borg_archives=str(data.get("borg_archives", defaults.borg_archives)),
    )
