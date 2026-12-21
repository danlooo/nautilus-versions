"""Settings for tests on a real filesystem prepared by .github/scripts/setup-*.sh.

Unset (the default), the live tests are skipped. Set, they must run: a missing
dependency is an error, not a skip, so CI cannot pass without testing.
"""

import os

FS = os.environ.get("NV_LIVE_FS", "")          # "btrfs" or "zfs"
ROOT = os.environ.get("NV_LIVE_ROOT", "")      # btrfs: mount point; zfs: dataset mount point
ZFS_DATASET = os.environ.get("NV_ZFS_DATASET", "")
# "zeta=1766...,alpha=...,mid=...": creation times from zfs list, run as root
ZFS_CREATION = dict(
    (name, int(seconds))
    for name, _, seconds in (item.partition("=") for item in os.environ.get("NV_ZFS_CREATION", "").split(",") if item)
)


def data_dir() -> str:
    """The live folder holding notes.txt, stable.txt, new.txt and dir/."""
    return os.path.join(ROOT, "data") if FS == "btrfs" else ROOT


def snapshot_root() -> str:
    """The folder whose children are the snapshots of data_dir()."""
    return os.path.join(ROOT, ".snapshots") if FS == "btrfs" else os.path.join(ROOT, ".zfs", "snapshot")
