#!/usr/bin/env bash
# Create real git repositories for tests/test_live_fs.py. Run as the user that
# will run the tests:
#
#   bash .github/scripts/setup-git.sh >> "$GITHUB_ENV"
#
# 1. The shared scenario, with commits between changes (commit times are
#    a few hours ago, so the menu shows "Today"/"Yesterday" labels).
# 2. A long history (10,000 commits, written with git fast-import): one file
#    changed in every commit (tests the commit cap), one only in the first
#    (git must walk the whole history; tests the time limit).
#
# stdout: KEY=VALUE lines for the tests; everything else goes to stderr.
set -euo pipefail
exec 3>&1 1>&2

BASE=$HOME/nv-git
DATA=$BASE/data
LONG=$BASE/long
rm -rf "$BASE"
mkdir -p "$DATA" "$LONG"
git --version

write() { printf '%s\n' "$2" > "$1"; }
commit() {  # commit <name> <unix time>; the name is the message
    git -C "$DATA" add -A
    GIT_AUTHOR_DATE="@$2 +0000" GIT_COMMITTER_DATE="@$2 +0000" \
        git -C "$DATA" -c user.name=ci -c user.email=ci@example.org commit -q -m "$1"
}

NOW=$(date +%s)
C1=$((NOW - 3 * 3600)) C2=$((NOW - 2 * 3600)) C3=$((NOW - 3600))
git -C "$DATA" init -q -b main
mkdir "$DATA/dir"
write "$DATA/notes.txt" v1
write "$DATA/stable.txt" "never changes"
write "$DATA/dir/a.txt" a
commit c1 "$C1"
write "$DATA/other.txt" "notes.txt unchanged"
commit c2 "$C2"
write "$DATA/notes.txt" v2
commit c3 "$C3"
write "$DATA/notes.txt" v3
write "$DATA/new.txt" "never committed"
git -C "$DATA" log --format='%h %ct %s' --stat

COMMITS=10000
git -C "$LONG" init -q -b main
python3 - "$COMMITS" <<'EOF' | git -C "$LONG" fast-import --quiet
import sys
n = int(sys.argv[1])
start = 1_700_000_000
out = sys.stdout.buffer
def data(text):
    raw = text.encode()
    out.write(b"data %d\n" % len(raw) + raw + b"\n")
for i in range(1, n + 1):
    out.write(b"commit refs/heads/main\nmark :%d\n" % i)
    out.write(b"committer ci <ci@example.org> %d +0000\n" % (start + i * 60))
    data(f"commit {i}")
    if i > 1:
        out.write(b"from :%d\n" % (i - 1))
    out.write(b"M 100644 inline hot.txt\n")
    data(f"hot {i}\n")
    if i == 1:
        out.write(b"M 100644 inline rare.txt\n")
        data("rare, committed once\n")
EOF
git -C "$LONG" reset -q --hard
write "$LONG/rare.txt" "edited since"  # so its one commit differs from the file
git -C "$LONG" rev-list --count HEAD

echo "NV_LIVE_FS=git" >&3
echo "NV_LIVE_ROOT=$DATA" >&3
echo "NV_GIT_TIMES=c1=$C1,c2=$C2,c3=$C3" >&3
echo "NV_GIT_LONG=$LONG" >&3
echo "NV_GIT_LONG_COMMITS=$COMMITS" >&3
