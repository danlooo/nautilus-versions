"""Restore: copy a version back next to its original, never replacing anything.

The copy is named like the original if that name is free (the original was
deleted or renamed), else ``notes (2026-12-18 18.00).txt``: the version's
modification time, as Nautilus shows it. It is written under a hidden temporary
name and renamed when complete, without replacing a file that appeared
meanwhile, so a half-written copy is never seen under the final name.

No gi here: ``actions.restore`` runs ``copy_command`` asynchronously in Nautilus,
``restore_now`` runs it synchronously for tests.
"""

from __future__ import annotations

import ctypes
import errno
import os
import shutil
import stat
import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable

DOUBLE_EXTENSIONS = (".tar.gz", ".tar.bz2", ".tar.xz", ".tar.zst")
_RENAME_NOREPLACE = 1  # linux/fs.h


@dataclass(frozen=True)
class Restorable:
    source: str
    """The version: a path inside a snapshot or backup (or a git copy)."""
    original: str
    """Where it came from: the live path. May exist (then the copy goes next to it) or not."""
    make_writable: bool = False
    """The version is read-only only because we wrote it so (git): let the user write the copy."""


@dataclass(frozen=True)
class Plan:
    restorable: Restorable
    temporary: str
    when: datetime


def split_name(name: str, is_dir: bool) -> tuple[str, str]:
    """("notes", ".txt"); folders and dotfiles have no extension."""
    if is_dir:
        return name, ""
    for ext in DOUBLE_EXTENSIONS:
        if name.endswith(ext) and len(name) > len(ext):
            return name[: -len(ext)], ext
    stem, ext = os.path.splitext(name)
    return stem, ext


def candidate_names(name: str, when: datetime, is_dir: bool):
    """The original name, then dated names: notes (2026-12-18 18.00).txt, … (2).txt, …"""
    yield name
    stem, ext = split_name(name, is_dir)
    dated = f"{stem} ({when.astimezone():%Y-%m-%d %H.%M})"
    yield dated + ext
    n = 2
    while True:
        yield f"{dated} ({n}){ext}"
        n += 1


def plan(restorable: Restorable) -> Plan:
    """Check the version and pick a temporary name next to the original.

    Creates the original's folder if it no longer exists. Raises OSError."""
    st = os.lstat(restorable.source)
    folder, name = os.path.split(restorable.original)
    os.makedirs(folder, exist_ok=True)
    n = 0
    while True:
        temporary = os.path.join(folder, f".{name}.restoring-{os.getpid()}-{n}")
        if not os.path.lexists(temporary):
            break
        n += 1
    return Plan(restorable, temporary, datetime.fromtimestamp(st.st_mtime, tz=timezone.utc))


def copy_command(source: str, destination: str) -> list[str]:
    """Copy with times, modes and links kept; instant on btrfs and other filesystems with reflinks."""
    return ["cp", "-a", "--reflink=auto", "--no-target-directory", "--", source, destination]


def _libc_renameat2():
    try:
        return ctypes.CDLL(None, use_errno=True).renameat2
    except (OSError, AttributeError):
        return None


_renameat2 = _libc_renameat2()


def rename_no_replace(source: str, destination: str) -> None:
    """Rename, failing with FileExistsError if ``destination`` exists."""
    if _renameat2 is not None:
        AT_FDCWD = -100
        if _renameat2(AT_FDCWD, os.fsencode(source), AT_FDCWD, os.fsencode(destination), _RENAME_NOREPLACE) == 0:
            return
        code = ctypes.get_errno()
        if code == errno.EEXIST:
            raise FileExistsError(code, os.strerror(code), destination)
        if code not in (errno.EINVAL, errno.ENOSYS):  # else: the filesystem can't; fall back
            raise OSError(code, os.strerror(code), destination)
    if os.path.lexists(destination):
        raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), destination)
    os.rename(source, destination)


def finish(p: Plan) -> str:
    """Give the complete copy its name. Returns the restored path."""
    is_dir = stat.S_ISDIR(os.lstat(p.temporary).st_mode)
    if p.restorable.make_writable and not is_dir:
        os.chmod(p.temporary, os.lstat(p.temporary).st_mode | stat.S_IWUSR)
    folder, name = os.path.split(p.restorable.original)
    for candidate in candidate_names(name, p.when, is_dir):
        destination = os.path.join(folder, candidate)
        try:
            rename_no_replace(p.temporary, destination)
            return destination
        except FileExistsError:
            continue
    raise AssertionError("unreachable")


def discard(p: Plan) -> None:
    """Remove what a failed copy left behind."""
    if os.path.isdir(p.temporary) and not os.path.islink(p.temporary):
        shutil.rmtree(p.temporary, ignore_errors=True)
    elif os.path.lexists(p.temporary):
        os.unlink(p.temporary)


def restore_now(restorable: Restorable, run: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> str:
    """Restore and wait. Returns the restored path; raises OSError."""
    p = plan(restorable)
    done = run(copy_command(restorable.source, p.temporary), stdin=subprocess.DEVNULL,
               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    if done.returncode != 0:
        discard(p)
        raise OSError(done.stderr.strip() or f"cp failed ({done.returncode})")
    return finish(p)
