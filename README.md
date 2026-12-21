# nautilus-versions

This extension for Nautilus (GNOME Files) adds a context menu entry called Versions to files and directories.
One can see, compare, and restore files.
Supported backends: git, btrfs, zfs, restic and borg.

<img height="300" alt="image" src="https://github.com/user-attachments/assets/cea1ba1f-9b33-4e40-b00e-10ca7061e6e1" />


## Get Started

nautilus-versions requires:

- Nautilus 43 or newer, with the Nautilus Python bindings: `python3-nautilus` on Debian/Ubuntu (`sudo apt install python3-nautilus`) or `nautilus-python` on Fedora (`sudo dnf install nautilus-python`)
- a git repository, btrfs (Linux 4.18 or newer), zfs, or a restic or borg repository mounted with `restic mount` or `borg mount`. No root needed.

Install:

```
git clone https://github.com/danlooo/nautilus-versions.git
cd nautilus-versions
make install
nautilus -q
```
Now open Nautilus, right-click a file or the empty space inside a directory, and select `Versions`.
To get an earlier version back, select `Versions ▸ Restore…` and pick it, or right-click it inside a snapshot (e.g. a deleted file) and select `Versions ▸ Restore`. Inside a btrfs snapshot, `Versions` also lists the other snapshots. It is copied next to the current file, named with its date, or under its old name if that is free. Nothing is replaced.

With a mounted restic or borg repository, a right-click can take up to a second while the tool loads its data. After that second, the menu shows the newest backups found so far.

## Configuration

Optional: copy [config.example.toml](config.example.toml) to `~/.config/nautilus-versions/config.toml`. It can add snapshot locations, set the number of menu entries, the diff tool for comparing, when to ask before comparing or restoring many or big files, what a click on a version opens it with (Nautilus by default, `xdg-open` or any command), and whether Nautilus opens it in a new window (the default) or the current one. Restart Nautilus after changes with `nautilus -q`

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md).
