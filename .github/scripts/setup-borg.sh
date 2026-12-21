#!/usr/bin/env bash
# Create a real borg repository with archives taken between changes, and mount
# it with `borg mount`, for tests/test_live_fs.py. Run as the user that will run
# the tests (a FUSE mount is only visible to the user who mounted it):
#
#   bash .github/scripts/setup-borg.sh >> "$GITHUB_ENV"
#
# Uses sudo only to install packages. `borg mount` runs in the background until
# the job ends.
#
# stdout: KEY=VALUE lines for the tests; everything else goes to stderr.
set -euo pipefail
exec 3>&1 1>&2

BASE=$HOME/nv-borg
DATA=$BASE/data
MNT=$BASE/mnt
export BORG_REPO=$BASE/repo
export BORG_UNKNOWN_UNENCRYPTED_REPO_ACCESS_IS_OK=yes

sudo apt-get update -qq
# borg mount needs a FUSE binding: pyfuse3 (borg >= 1.2) or llfuse.
sudo apt-get install -y -qq borgbackup fuse3
sudo apt-get install -y -qq python3-pyfuse3 || sudo apt-get install -y -qq python3-llfuse
borg --version

mkdir -p "$DATA/dir" "$MNT"
borg init --encryption none

write() { printf '%s\n' "$2" > "$1"; }
archive() { borg create "::$1" "$DATA"; }

# The archive names are the folder names in the mount; the times come from it too.
write "$DATA/notes.txt" v1
write "$DATA/stable.txt" "never changes"
write "$DATA/dir/a.txt" a
archive a1
archive a2   # nothing changed since a1
write "$DATA/notes.txt" v2
archive a3
write "$DATA/notes.txt" v3
write "$DATA/new.txt" "in no archive"

borg mount "$BORG_REPO" "$MNT"  # returns once mounted, keeps running in the background
[ -d "$MNT/a3" ] || { ls -la "$MNT"; exit 1; }

# Diagnostics: how the mount appears in mountinfo (the backend looks for a
# FUSE mount with source "borgfs"), and the archive folders' mtimes.
grep "$MNT" /proc/self/mountinfo
borg list
python3 -c 'import os, sys
for p in sys.argv[1:]:
    print(p, "mtime_ns=%d" % os.lstat(p).st_mtime_ns)' "$MNT"/*

# Archive times in microseconds since the epoch, by name, from borg itself.
# borg 1.x writes them in local time without an offset: astimezone() adds it.
TIMES=$(borg list --json | python3 -c 'import json, sys
from datetime import datetime, timezone
epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
times = {}
for a in json.load(sys.stdin)["archives"]:
    when = datetime.fromisoformat(a.get("start") or a["time"]).astimezone()
    times[a["name"]] = (when - epoch) // datetime.resolution
print(",".join(f"{name}={us}" for name, us in sorted(times.items())))')

echo "NV_LIVE_FS=borg" >&3
echo "NV_LIVE_ROOT=$DATA" >&3
echo "NV_BORG_MOUNT=$MNT" >&3
echo "NV_BORG_TIMES=$TIMES" >&3
