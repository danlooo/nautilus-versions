#!/usr/bin/env bash
# Create a real btrfs filesystem with files and read-only snapshots taken
# between changes, for tests/test_live_fs.py. Run as root with the user that
# will run the tests:
#
#   sudo bash .github/scripts/setup-btrfs.sh "$(id -un)" >> "$GITHUB_ENV"
#
# stdout: KEY=VALUE lines for the tests; everything else goes to stderr.
set -euo pipefail
exec 3>&1 1>&2

OWNER=${1:?usage: setup-btrfs.sh <user>}
MNT=/mnt/nv-btrfs
IMG=/tmp/nv-btrfs.img

if ! command -v mkfs.btrfs >/dev/null; then
    apt-get update -qq
    apt-get install -y -qq btrfs-progs
fi
modprobe btrfs

truncate -s 512M "$IMG"
mkfs.btrfs -q -f "$IMG"
mkdir -p "$MNT"
mount -o loop "$IMG" "$MNT"

write() { runuser -u "$OWNER" -- sh -c 'printf "%s\n" "$2" > "$1"' sh "$1" "$2"; }
subvolume() { btrfs subvolume create "$1" >/dev/null; chown "$OWNER": "$1"; }
snapshot() {  # read-only, like btrbk and snapper; pause so creation times differ
    btrfs subvolume snapshot -r "$1" "$2" >/dev/null
    sleep 1.1
}

mkdir -p "$MNT/.snapshots"

# data: btrbk-style snapshots in a .snapshots folder next to the subvolume.
subvolume "$MNT/data"
write "$MNT/data/notes.txt" v1
write "$MNT/data/stable.txt" "never changes"
runuser -u "$OWNER" -- mkdir "$MNT/data/dir"
write "$MNT/data/dir/a.txt" a
snapshot "$MNT/data" "$MNT/.snapshots/data.1"
snapshot "$MNT/data" "$MNT/.snapshots/data.2"   # nothing changed since data.1
write "$MNT/data/notes.txt" v2
snapshot "$MNT/data" "$MNT/.snapshots/data.3"
write "$MNT/data/notes.txt" v3
write "$MNT/data/new.txt" "in no snapshot"

# other: an unrelated subvolume whose snapshot lies in the same folder and
# also has notes.txt. Verification by parent_uuid must reject it.
subvolume "$MNT/other"
write "$MNT/other/notes.txt" foreign
snapshot "$MNT/other" "$MNT/.snapshots/other.1"

# home: snapper-style layout, home/.snapshots/<n>/snapshot.
subvolume "$MNT/home"
mkdir -p "$MNT/home/.snapshots/1"
write "$MNT/home/notes.txt" h1
snapshot "$MNT/home" "$MNT/home/.snapshots/1/snapshot"
write "$MNT/home/notes.txt" h2

btrfs subvolume list -o "$MNT"
echo "NV_LIVE_FS=btrfs" >&3
echo "NV_LIVE_ROOT=$MNT" >&3
