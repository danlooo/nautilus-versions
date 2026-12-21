# nautilus-versions

Open earlier versions of a file or folder from the Nautilus context menu, based on filesystem snapshots, whichever tool made them (btrbk, snapper, your own scripts). Successor of [nautilus-btrbk](https://github.com/danlooo/nautilus-btrbk), see [issue #2](https://github.com/danlooo/nautilus-btrbk/issues/2).

```
Versions  ▸  Today 9:52
             Yesterday 18:00
             18 Dec 2026 18:00
             20 Jul 2023 14:00
             All versions…        (only if more than 15)
```

Clicking a version opens its snapshot folder in Nautilus with the file selected. "All versions…" opens a folder with one link per version. Right-clicking empty space in a folder shows versions of that folder.

Only versions that differ (by size and modification time) from the current file and from each other are listed. Each one is labelled with the oldest snapshot that holds it, which is closest to when that content was written. Folders list every snapshot that contains them.

Dates use Nautilus's own format and translations, so they read like its Modified column, and the 12-/24-hour clock follows GNOME's setting. The menu entries are translated into 21 languages in [nautilus_versions_lib/po/](nautilus_versions_lib/po/). These are machine translations; corrections are welcome as pull requests.

## Requirements

- Nautilus 43 or newer, with `python3-nautilus` (`sudo apt install python3-nautilus`)
- btrfs (Linux 4.18 or newer) or zfs. No root needed.

## Install

```
make install
nautilus -q
```

This copies `nautilus_versions.py` and `nautilus_versions_lib/` to `~/.local/share/nautilus-python/extensions/`. `make uninstall` removes them.

## How snapshots are found

### btrfs

For a file in btrfs subvolume `S`, the extension looks in `.snapshots/*` and `.snapshots/*/snapshot` (snapper) of `S` and of each folder above it, then in the locations from the config file. A folder counts as a snapshot only if btrfs reports that it is a subvolume whose `parent_uuid` is the uuid of `S`. Its creation time is used as the label, so folder names don't matter.

Snapshots must be mounted and readable by you. snapper's `.snapshots` is readable by root only by default. Allow your user with snapper's `ALLOW_USERS` / `SYNC_ACL`, or with `setfacl`.

### zfs

For a file in a zfs dataset, the extension looks in the hidden `.zfs/snapshot/*` folder at the dataset's mount point. This also works when `snapdir=hidden`. The label is the snapshot's creation time, read without root: OpenZFS stamps each entry in `.zfs/snapshot` with it, as long as that snapshot is not mounted. Times are remembered while Nautilus runs. A snapshot that someone else mounted before the extension first saw it is the exception. For it, the extension asks `zfs list`, which on Ubuntu works only as root, and otherwise falls back to an approximate time. Opening a version makes zfs mount that snapshot for a few minutes, so the first right-click on a dataset with many snapshots can take a moment. Config locations apply to btrfs only.

## Configuration

Optional: copy [config.example.toml](config.example.toml) to `~/.config/nautilus-versions/config.toml`. It can add snapshot locations and set the number of menu entries. Restart Nautilus after changes.

The "All versions…" folders live in `$XDG_RUNTIME_DIR/nautilus-versions/`. They contain only symlinks. They are replaced on each use, removed after a day, and gone after logout.

## Development

See [docs/design.md](docs/design.md) for the design and the reasons behind it.

```
make test                               # unittest with /usr/bin/python3, no Nautilus needed
NAUTILUS_VERSIONS_DEBUG=1 nautilus      # log lookups and timings
```

CI runs the tests on Python 3.11–3.13 and, inside the GitHub runner VM, on real btrfs and zfs filesystems with snapshots taken between file changes. The tests run as a normal user, without root.

Code layout:

- `nautilus_versions.py`: the Nautilus loader.
- `nautilus_versions_lib/`: everything else.
  - `backends/`: one module per kind of source (`btrfs.py`, `zfs.py`). `snapshot_dirs.py` is shared by sources whose snapshots are folders, and `fs.py` has filesystem helpers.
  - `registry.py`: says which backends are used.
  - `menu.py`: builds the menu.
  - `actions.py`: what a click does.

A new source (sftp, git, …) is a class with `probe(target)` and `versions(target)` in `backends/`, plus one entry in `registry.FACTORIES`. Sources whose versions are not plain paths can set `Version.materialize` to produce a readable copy on demand.
