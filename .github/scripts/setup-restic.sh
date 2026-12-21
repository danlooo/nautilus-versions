#!/usr/bin/env bash
# Create a real restic repository with backups taken between changes, and
# mount it with `restic mount`, for tests/test_live_fs.py. Run as the user that
# will run the tests (a FUSE mount is only visible to the user who mounted it):
#
#   bash .github/scripts/setup-restic.sh >> "$GITHUB_ENV"
#
# Uses sudo only to install packages. The mount keeps running in the
# background until the job ends.
#
# stdout: KEY=VALUE lines for the tests; everything else goes to stderr.
set -euo pipefail
exec 3>&1 1>&2

BASE=$HOME/nv-restic
DATA=$BASE/data
MNT=$BASE/mnt
export RESTIC_REPOSITORY=$BASE/repo
export RESTIC_PASSWORD=nv-test-password

sudo apt-get update -qq
sudo apt-get install -y -qq restic fuse3
restic version

mkdir -p "$DATA/dir" "$MNT"
restic init

write() { printf '%s\n' "$2" > "$1"; }
backup() { restic backup --quiet --tag "$1" "$DATA"; }

# Tags name the snapshots for the tests; the times come from the mount.
write "$DATA/notes.txt" v1
write "$DATA/stable.txt" "never changes"
write "$DATA/dir/a.txt" a
backup s1
backup s2   # nothing changed since s1
write "$DATA/notes.txt" v2
backup s3
write "$DATA/notes.txt" v3
write "$DATA/new.txt" "in no backup"

setsid nohup restic mount "$MNT" > "$BASE/mount.log" 2>&1 < /dev/null &
HOSTS=$MNT/hosts/$(hostname)
for _ in $(seq 60); do
    [ -d "$HOSTS" ] && break
    sleep 0.5
done
[ -d "$HOSTS" ] || { cat "$BASE/mount.log"; exit 1; }

# Diagnostics: how the mount appears in mountinfo (the backend looks for a
# FUSE mount with source "restic"), and the snapshot folders' mtimes.
grep restic /proc/self/mountinfo
restic snapshots
python3 -c 'import os, sys
for p in sys.argv[1:]:
    print(p, "mtime_ns=%d" % os.lstat(p).st_mtime_ns)' "$HOSTS"/*

# Snapshot times in microseconds since the epoch, by tag, from restic itself.
TIMES=$(restic snapshots --json | python3 -c 'import json, sys
from datetime import datetime, timezone
epoch = datetime(1970, 1, 1, tzinfo=timezone.utc)
times = {}
for s in json.load(sys.stdin):
    when = datetime.fromisoformat(s["time"])  # digits beyond microseconds are dropped
    times[s["tags"][0]] = (when - epoch) // datetime.resolution
print(",".join(f"{tag}={us}" for tag, us in sorted(times.items())))')

echo "NV_LIVE_FS=restic" >&3
echo "NV_LIVE_ROOT=$DATA" >&3
echo "NV_RESTIC_MOUNT=$MNT" >&3
echo "NV_RESTIC_TIMES=$TIMES" >&3
