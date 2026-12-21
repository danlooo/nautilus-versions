"""Settings for tests on a real filesystem prepared by .github/scripts/setup-*.sh.

Unset (the default), the live tests are skipped. Set, they must run: a missing
dependency is an error, not a skip, so CI cannot pass without testing.
"""

import os
import socket
from datetime import datetime, timedelta, timezone

FS = os.environ.get("NV_LIVE_FS", "")          # "btrfs", "zfs", "restic", "borg" or "git"
ROOT = os.environ.get("NV_LIVE_ROOT", "")      # btrfs: mount point; zfs: dataset mount point; restic, borg, git: data folder
ZFS_DATASET = os.environ.get("NV_ZFS_DATASET", "")
# "zeta=1766...,alpha=...,mid=...": creation times from zfs list, run as root
ZFS_CREATION = dict(
    (name, int(seconds))
    for name, _, seconds in (item.partition("=") for item in os.environ.get("NV_ZFS_CREATION", "").split(",") if item)
)

RESTIC_MOUNT = os.environ.get("NV_RESTIC_MOUNT", "")
# "s1=<microseconds since the epoch>,...": snapshot times by tag, from restic snapshots --json
RESTIC_TIMES = dict(
    (tag, datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(microseconds=int(us)))
    for tag, _, us in (item.partition("=") for item in os.environ.get("NV_RESTIC_TIMES", "").split(",") if item)
)

BORG_MOUNT = os.environ.get("NV_BORG_MOUNT", "")
# "a1=<microseconds since the epoch>,...": archive times by name, from borg debug dump-manifest
BORG_TIMES = dict(
    (name, datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(microseconds=int(us)))
    for name, _, us in (item.partition("=") for item in os.environ.get("NV_BORG_TIMES", "").split(",") if item)
)

# "c1=<unix time>,c2=...,c3=...": commit times by commit message
GIT_TIMES = dict(
    (name, int(seconds))
    for name, _, seconds in (item.partition("=") for item in os.environ.get("NV_GIT_TIMES", "").split(",") if item)
)
GIT_LONG = os.environ.get("NV_GIT_LONG", "")  # repository with a long history
GIT_LONG_COMMITS = int(os.environ.get("NV_GIT_LONG_COMMITS", "0"))


def data_dir() -> str:
    """The live folder holding notes.txt, stable.txt, new.txt and dir/."""
    return os.path.join(ROOT, "data") if FS == "btrfs" else ROOT


def snapshot_root() -> str:
    """The folder whose children are the snapshots of data_dir()."""
    if FS == "btrfs":
        return os.path.join(ROOT, ".snapshots")
    if FS == "restic":
        return os.path.join(RESTIC_MOUNT, "hosts", socket.gethostname())
    if FS == "borg":
        return BORG_MOUNT
    return os.path.join(ROOT, ".zfs", "snapshot")
