#!/usr/bin/env bash
# Create a real zfs pool with files and snapshots taken between changes, for
# tests/test_live_fs.py. Run as root with the user that will run the tests:
#
#   sudo bash .github/scripts/setup-zfs.sh "$(id -un)" >> "$GITHUB_ENV"
#
# stdout: KEY=VALUE lines for the tests; everything else goes to stderr.
set -euo pipefail
exec 3>&1 1>&2

OWNER=${1:?usage: setup-zfs.sh <user>}
POOL=nvpool
IMG=/tmp/nv-zfs.img

apt-get update -qq
apt-get install -y -qq zfsutils-linux
modprobe zfs || {
    apt-get install -y -qq "linux-modules-extra-$(uname -r)"
    modprobe zfs
}

truncate -s 512M "$IMG"
zpool create -f -m "/$POOL" "$POOL" "$IMG"
zfs create "$POOL/data"
DATA="/$POOL/data"
chown "$OWNER": "$DATA"

write() { runuser -u "$OWNER" -- sh -c 'printf "%s\n" "$2" > "$1"' sh "$1" "$2"; }
snapshot() {  # zfs creation times have 1 s resolution
    zfs snapshot "$POOL/data@$1"
    sleep 1.1
}

# Snapshot names sort differently from their creation order on purpose:
# the order must come from the creation times (zfs list), not the names.
write "$DATA/notes.txt" v1
write "$DATA/stable.txt" "never changes"
runuser -u "$OWNER" -- mkdir "$DATA/dir"
write "$DATA/dir/a.txt" a
snapshot zeta
snapshot alpha   # nothing changed since zeta
write "$DATA/notes.txt" v2
snapshot mid
write "$DATA/notes.txt" v3
write "$DATA/new.txt" "in no snapshot"

# Diagnostics: /dev/zfs permissions decide whether zfs list works without root;
# unmounted .zfs entries carry the creation time as mtime (stat never mounts).
ls -l /dev/zfs
zfs list -t snapshot -o name,creation
# Python's os.stat, as in the extension: fstatat() never mounts, whereas
# coreutils stat uses statx(), which may.
python3 -c 'import os, sys
for p in sys.argv[1:]:
    st = os.stat(p)
    print(p, "dev=%d" % st.st_dev, "mtime=%d" % st.st_mtime)' "$DATA/.zfs/snapshot" "$DATA/.zfs/snapshot/"*

# The true creation times (root may use zfs list), for the non-root tests.
CREATION=$(zfs list -H -p -o name,creation -t snapshot -d 1 "$POOL/data" |
    awk -F'\t' '{ sub(/.*@/, "", $1); printf "%s%s=%s", sep, $1, $2; sep = "," }')

echo "NV_LIVE_FS=zfs" >&3
echo "NV_LIVE_ROOT=$DATA" >&3
echo "NV_ZFS_DATASET=$POOL/data" >&3
echo "NV_ZFS_CREATION=$CREATION" >&3
