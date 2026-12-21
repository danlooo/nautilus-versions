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

# Archive times in microseconds since the epoch, by name, as the repository
# stores them (UTC, with microseconds). Not from `borg list`: borg 1.2 converts
# times to local time with time.localtime(), dropping the microseconds, also
# with --json. The mount uses the stored times.
borg debug dump-manifest "$BORG_REPO" "$BASE/manifest.json"
TIMES=$(python3 -c 'import json, sys
from datetime import datetime, timezone
epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
times = {}
for name, archive in json.load(open(sys.argv[1]))["archives"].items():
    when = datetime.fromisoformat(archive["time"]).replace(tzinfo=timezone.utc)
    times[name] = (when - epoch) // datetime.resolution
print(",".join(f"{name}={us}" for name, us in sorted(times.items())))' "$BASE/manifest.json")
echo "archive times (µs): $TIMES"

echo "NV_LIVE_FS=borg" >&3
echo "NV_LIVE_ROOT=$DATA" >&3
echo "NV_BORG_MOUNT=$MNT" >&3
echo "NV_BORG_TIMES=$TIMES" >&3
