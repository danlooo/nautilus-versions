"""Commits of a file in a git working tree.

Versions are the commits that changed the file, at their commit time (the
newest ``max_commits``, renames not followed). Folders are not supported.
Commits are not readable paths: ``Version.materialize`` writes the file's
content at that commit to ``$XDG_RUNTIME_DIR/nautilus-versions/git/`` when a
version is opened or compared, never on right-click.

Safety: right-clicking a file runs git in its repository without asking, and
a repository (e.g. from a downloaded archive) can configure commands for git
to run (fsmonitor, filters, textconv, external diff). So only commands that
run none of them are used: ``log --raw``, ``ls-files`` and ``cat-file blob``,
with fsmonitor and signature checks switched off. Not ``git diff`` or
``git status``: comparing the working file runs the repository's clean filter.
Content is read without filters, so Git LFS files show their pointer.
``GIT_OPTIONAL_LOCKS=0`` keeps git from writing to the repository.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

from .. import log
from ..cache import TTLCache
from ..model import Target, Version
from .snapshot_dirs import ancestors

GIT = (
    "git", "--no-pager",
    "-c", "core.fsmonitor=false",
    "-c", "log.showSignature=false",
)
ENV = {"GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"}
NO_BLOB = "0" * 40


def git_env() -> dict[str, str]:
    return {**os.environ, **ENV}


@dataclass(frozen=True)
class Commit:
    sha: str
    time: datetime
    blob: str
    """The file's content at this commit (git blob id)."""


def parse_log(output: str) -> list[Commit]:
    """``git log --format=%x01%H %ct --raw --no-abbrev`` for one path, newest first.

    Commits that deleted the file, and merges (no raw line), are left out."""
    commits = []
    for record in output.split("\x01"):
        lines = record.strip("\n").split("\n")
        if not lines or not lines[0].strip():
            continue
        sha, _, seconds = lines[0].partition(" ")
        for line in lines[1:]:
            if not line.startswith(":"):
                continue
            fields = line.split("\t", 1)[0].split()  # :mode mode old new status
            if len(fields) >= 5 and fields[3] != NO_BLOB and not fields[4].startswith("D"):
                when = datetime.fromtimestamp(int(seconds), timezone.utc)
                commits.append(Commit(sha=sha, time=when, blob=fields[3]))
            break
    return commits


@dataclass(frozen=True)
class IndexEntry:
    blob: str
    mtime_ns: int
    size: int


def parse_index_entry(output: str) -> Optional[IndexEntry]:
    """``git ls-files --debug -s -- <path>``: the staged blob and the stat data
    git recorded for the file. None if missing or not understood (the format of
    --debug is not guaranteed; the caller then assumes the file changed)."""
    lines = output.splitlines()
    if not lines:
        return None
    fields = lines[0].split("\t", 1)[0].split()
    values = {}
    for line in lines[1:]:
        for part in line.strip().split("\t"):
            key, _, value = part.partition(": ")
            values[key] = value
    try:
        seconds, _, nanoseconds = values["mtime"].partition(":")
        return IndexEntry(
            blob=fields[1],
            mtime_ns=int(seconds) * 10**9 + int(nanoseconds or 0),
            size=int(values["size"]),
        )
    except (KeyError, IndexError, ValueError):
        return None


def unchanged_since_commit(entry: Optional[IndexEntry], blob: str, st: os.stat_result) -> bool:
    """Whether the working file still has ``blob`` as its content, judged like
    git does without reading it: staged content is ``blob`` and size and mtime
    match what git recorded. A git built without nanoseconds records 0 there."""
    if entry is None or entry.blob != blob or entry.size != st.st_size:
        return False
    if entry.mtime_ns % 10**9 == 0:
        return entry.mtime_ns // 10**9 == st.st_mtime_ns // 10**9
    return entry.mtime_ns == st.st_mtime_ns


def find_repository(folder: str, exists: Callable[[str], bool] = os.path.lexists) -> Optional[str]:
    """The working tree containing ``folder``: the nearest folder with a ``.git``."""
    for path in ancestors(folder):
        if os.path.basename(path) == ".git":
            return None  # inside git's own folder
        if exists(os.path.join(path, ".git")):
            return path
    return None


ORIGIN_FILE = "repository"  # in each repository's folder of written versions: the repository's path


class GitBackend:
    name = "git"
    title = "git commits"  # menu heading, never translated
    read_only_copies = True  # its versions are copies we made read-only: a restored copy may be written

    def __init__(
        self,
        cache_seconds: float = 30.0,
        budget_seconds: float = 1.0,
        max_commits: int = 100,
        run: Callable[..., subprocess.CompletedProcess] = subprocess.run,
        exists: Callable[[str], bool] = os.path.lexists,
        files_root: Optional[str] = None,
    ):
        self.budget_seconds = budget_seconds
        self.max_commits = max_commits
        self._run = run
        self._exists = exists
        self._files_root = files_root
        self._repos: TTLCache[Optional[str]] = TTLCache(cache_seconds)
        self._logs: TTLCache[list[Version]] = TTLCache(cache_seconds)

    def repository(self, target: Target) -> Optional[str]:
        folder = os.path.dirname(target.path)
        return self._repos.get_or_compute(folder, lambda: find_repository(folder, self._exists))

    def probe(self, target: Target) -> bool:
        # A folder walk with a cached answer; git itself only runs in versions().
        return not target.is_dir and self.repository(target) is not None

    def versions(self, target: Target) -> list[Version]:
        top = self.repository(target)
        if top is None or target.is_dir:
            return []
        relative = os.path.relpath(target.path, top)
        # The index changes on commit, checkout, pull; the file's identity on edits.
        key = (top, relative, _mtime_ns(os.path.join(top, ".git", "index")), target.identity)
        return self._logs.get_or_compute(key, lambda: self._scan(top, relative, target.stat))

    def _git(self, top: str, args: list[str], deadline: float) -> Optional[subprocess.CompletedProcess]:
        timeout = deadline - time.monotonic()
        if timeout <= 0:
            return None
        try:
            return self._run(
                [*GIT, *args], cwd=top, env=git_env(), stdin=subprocess.DEVNULL,
                capture_output=True, text=True, timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            log.warning("git: no answer within %.1f s in %s; showing no commits", self.budget_seconds, top)
        except OSError as e:  # git not installed
            log.debug("git: %s", e)
        return None

    def _scan(self, top: str, relative: str, st: os.stat_result) -> list[Version]:
        deadline = time.monotonic() + self.budget_seconds
        result = self._git(top, [
            "log", f"-n{self.max_commits}", "--format=%x01%H %ct", "--raw", "--no-abbrev",
            "--no-renames", "--no-color", "--", relative,
        ], deadline)
        if result is None or result.returncode != 0:
            if result is not None:
                log.debug("git log in %s: %s", top, result.stderr.strip())
            return []
        commits = parse_log(result.stdout)
        if commits:
            # Unchanged since the last commit that touched it: drop that content,
            # as for snapshots identical to the current file. If unsure, keep it.
            index = self._git(top, ["ls-files", "--debug", "-s", "--", relative], deadline)
            entry = parse_index_entry(index.stdout) if index is not None and index.returncode == 0 else None
            current = commits[0].blob
            if unchanged_since_commit(entry, current, st):
                commits = [c for c in commits if c.blob != current]
        return [self._version(top, relative, c) for c in commits]

    def _version(self, top: str, relative: str, commit: Commit) -> Version:
        path = self._file_path(top, relative, commit)
        return Version(
            time=commit.time,
            uri=Path(path).as_uri(),
            source=self.name,
            identity=("git", commit.blob),
            materialize=lambda: self._materialize(top, commit, path),
        )

    def _files(self) -> str:
        """Where versions are written: ``<runtime dir>/git``."""
        if self._files_root is None:
            from ..actions import runtime_root  # no gi at import

            return os.path.join(runtime_root(), "git")
        return os.path.join(self._files_root, "git")

    def _repo_folder(self, top: str) -> str:
        repo = hashlib.sha1(top.encode()).hexdigest()[:8]
        return os.path.join(self._files(), f"{os.path.basename(top)}-{repo}")

    def _file_path(self, top: str, relative: str, commit: Commit) -> str:
        """``<repo folder>/<commit>/<path in the repository>``: the path tells restore where the file belongs."""
        return os.path.join(self._repo_folder(top), commit.sha[:12], relative)

    def original_of(self, directory: str) -> Optional[str]:
        """The repository folder that ``directory``, among the written versions, belongs to."""
        files = self._files()
        if not directory.startswith(files.rstrip("/") + "/"):
            return None
        repo, _, rest = os.path.relpath(directory, files).partition("/")
        commit, _, relative = rest.partition("/")
        if not commit:
            return None
        try:
            with open(os.path.join(files, repo, ORIGIN_FILE), encoding="utf-8") as f:
                top = f.read().strip()
        except OSError:
            return None
        return os.path.join(top, relative) if relative else top

    def _materialize(self, top: str, commit: Commit, path: str) -> str:
        """Write the file as of ``commit`` (read-only, with the commit time as mtime)."""
        if os.path.exists(path):
            return path
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        origin = os.path.join(self._repo_folder(top), ORIGIN_FILE)
        if not os.path.exists(origin):
            with open(origin, "w", encoding="utf-8") as f:
                f.write(top + "\n")
        partial = f"{path}.{os.getpid()}.partial"
        try:
            with open(partial, "wb") as out:
                done = self._run([*GIT, "cat-file", "blob", commit.blob], cwd=top, env=git_env(),
                                 stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.PIPE, timeout=60)
            if done.returncode != 0:
                raise OSError(f"git cat-file {commit.blob}: {done.stderr.decode(errors='replace').strip()}")
            os.chmod(partial, 0o444)
            seconds = commit.time.timestamp()
            os.utime(partial, (seconds, seconds))
            os.replace(partial, path)
        finally:
            if os.path.exists(partial):
                os.unlink(partial)
        return path


def _mtime_ns(path: str) -> int:
    try:
        return os.stat(path).st_mtime_ns
    except OSError:
        return 0
