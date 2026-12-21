# nautilus-versions

Open earlier versions of a file or folder from the Nautilus context menu, based on filesystem snapshots, whichever tool made them (btrbk, snapper, your own scripts). Successor of [nautilus-btrbk](https://github.com/danlooo/nautilus-btrbk), see [issue #2](https://github.com/danlooo/nautilus-btrbk/issues/2).

```
Versions  ▸  Today 9:52
             Yesterday 18:00
             18 Dec 2026 18:00
             20 Jul 2023 14:00
             All versions…        (only if more than 15)
```

Clicking a version opens its snapshot folder in Nautilus with the file selected. "All versions…" opens a folder with one link per version. "Compare…" lets you pick two versions, or the current one and a version, and opens them in Meld, VS Code, VSCodium or KDiff3: the one named by `compare_tool` in the config, else the one `git difftool` is set up for, else the first one installed, in that order. Comparing folders needs Meld or KDiff3. Before comparing a file of 10 MB or more, it asks for confirmation (`compare_warn_mb`). Right-clicking empty space in a folder shows versions of that folder.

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

## Supported snapshots

btrfs and zfs snapshots, whichever tool made them: btrbk, snapper, sanoid, zfs-auto-snapshot, your own scripts. btrfs snapshots are found in `.snapshots/` next to or above the subvolume, or in locations from the config file. zfs snapshots are found in `.zfs/snapshot`. Snapshots must be mounted and readable by you. snapper's are root-only by default: set `ALLOW_USERS` and `SYNC_ACL` in its config. Details are in [docs/design.md](docs/design.md#how-snapshots-are-found).

## Configuration

Optional: copy [config.example.toml](config.example.toml) to `~/.config/nautilus-versions/config.toml`. It can add snapshot locations and set the number of menu entries. Restart Nautilus after changes.

The "All versions…" folders live in `$XDG_RUNTIME_DIR/nautilus-versions/`. They contain only symlinks. They are replaced on each use, removed after a day, and gone after logout.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).
