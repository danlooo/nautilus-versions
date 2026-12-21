# nautilus-versions: design

Status: btrfs and zfs implemented. Background: [nautilus-btrbk#2](https://github.com/danlooo/nautilus-btrbk/issues/2).

## Goal

Right-click a file or folder in Nautilus (43+) and open an earlier version of it from filesystem snapshots, whichever tool made the snapshots, without root.

**Non-goals:**
- Creating, deleting or rolling back snapshots.
- Diffing.
- Reading backup repositories (borg, restic) directly.
- Mounting anything.
- Reaching unmounted snapshots or other disks.
- SMB.
- Adapters for individual snapshot tools (btrbk, snapper, …): a source is supported only if its versions are readable paths.

## User experience

```
Versions  ▸  Today 09:52
             Yesterday 18:00
             Mon 18 Dec 18:00
             20 Jul 2023 14:00
             All versions…          (only if more than max_menu_items, default 15)
```

| Situation | Menu |
|---|---|
| One file, earlier versions exist | `Versions ▸` submenu, newest first |
| One file, no version differs from the current one | `Versions: not available` (disabled) |
| Several files selected | `Versions: not available` (disabled) |
| Right-click on empty space in a folder | Versions of that folder |
| Filesystem without a supported backend, or a non-`file://` URI | Nothing |

- **Clicking a version** opens it in a new Nautilus window. A folder version opens the folder itself. A file version opens its parent folder with the file selected.
- **"All versions…"** creates `$XDG_RUNTIME_DIR/nautilus-versions/<name>-<hash>/` with one symlink per version, named `YYYY-MM-DD HH.MM <name>`, and opens it.
  - The folder is recreated on each use.
  - Folders older than a day are deleted when the extension loads.
  - `$XDG_RUNTIME_DIR` itself is emptied at logout.
- **Labels** use the time the snapshot was created, never the folder name. They are shown in local time with the daylight-saving rule of each date, so they match Nautilus's Modified column.

## Architecture

```
nautilus_versions.py            Nautilus MenuProvider (thin, catches all errors)
nautilus_versions_lib/
  model.py                      Target, Version
  registry.py                   enabled backends; lookup() = first applicable backend + dedupe
  dedupe.py  labels.py          distinct versions; menu labels
  menu.py    actions.py         Nautilus items; click actions (FileManager1 D-Bus)
  config.py  cache.py           ~/.config/nautilus-versions/config.toml; TTL cache
  backends/
    __init__.py                 Backend protocol: probe(target), versions(target)
    snapshot_dirs.py            shared by sources whose snapshots are folders
    fs.py                       statfs type, /proc/self/mountinfo
    btrfs.py  zfs.py
```

Only `menu.py`, `actions.py` and the loader use `gi`. Everything else is plain Python and is tested without Nautilus.

**Model:**
- `Version(time, uri, source, identity, is_dir, materialize)`. `uri` may be any URI that gvfs can open. `materialize` is an optional hook that produces a readable local copy, for sources whose versions are not plain paths.
- `identity` is the dedupe key: `(size, mtime_ns)` for files, `None` for folders, which never collapse.

**Lookup:**
1. `registry.lookup` asks the backends in config order. The first one whose `probe()` succeeds answers.
2. `probe()` must be one cheap syscall.
3. `None` means no backend applies, so the menu is hidden. `[]` means a backend applies but found no other version, so the menu says "not available".

**Dedupe:** sort the versions by time. Drop those identical to the current file. Of each run of identical neighbours keep the **oldest**, because its time is closest to when that content was written. No file content is read.

## Backends

### btrfs

1. **Subvolume root `S`:** walk up from the target while `st_dev` stays the same. Each subvolume has its own `st_dev`. `S` must have inode 256.
2. **Candidates:** `.snapshots/*` and `.snapshots/*/snapshot` (snapper) below `S` and below every folder above it, plus user `[[location]]` globs from the config.
3. **Verification:** a candidate counts only if it is a subvolume root whose `parent_uuid` equals `S.uuid`. The time is its `otime`. Both come from `BTRFS_IOC_GET_SUBVOL_INFO`, which works unprivileged on Linux 4.18+.
4. **Cache:** the snapshot list of each subvolume uuid is cached for 30 s. A warm right-click costs one ioctl plus one `lstat` per snapshot, about 0.1 ms on the reference machine.

### zfs

1. **Probe:** `statfs` returns the ZFS magic number.
2. **Dataset:** the mount is looked up in mountinfo by device number. This works because each zfs dataset has its own device. On btrfs it does not, which is why btrfs walks up instead.
3. **Snapshots:** listed from `<mountpoint>/.zfs/snapshot/*`, which works even when `snapdir=hidden`. They belong to the dataset by construction, so they need no verification.
4. **Time:** from `zfs list -H -p -o name,creation -t snapshot -d 1 <dataset>`, which needs no root and times out after 2 s. Creation times never change, so each snapshot is asked about once, and the command runs again only when new names appear. If the `zfs` command is missing, the snapshot folder's mtime is used instead, which is approximate.
5. **Skipped:** bind mounts, and paths already inside a snapshot (dataset name containing `@`).
6. **Cost:** zfs automounts each snapshot on first access, so the first right-click on a dataset with many snapshots is slower.

## Decisions

| Decision | Why |
|---|---|
| Open versions in a new window | Since Nautilus 43, extensions don't learn which window a right-click came from, and `FileManager1` has no "open here" or "open in tab". Same-window tools such as timeslider needed APIs that are now gone. snapshot-explorer and kio-snapshot also open new windows. A second window also leaves the original open for comparison and drag-back. |
| Time from the filesystem, not folder names | Works whichever tool made the snapshot. Avoids ambiguous local-time names such as btrbk's `long` format during DST changes. |
| Verify btrfs snapshots by `parent_uuid` | Generic layouts can be guessed safely, and foreign subvolumes are never shown. |
| Dedupe by size and mtime | No file content is read, so the menu stays fast. Edge case: content changed with the mtime restored to its old value counts as identical. |
| Flat menu, no per-version actions | Keeps the menu fast and simple. Actions such as restore belong to the snapshot window instead (see below). |
| Menu entry stays visible but disabled | The user learns that the feature exists here but has nothing to show, rather than wondering why the entry disappeared. |

## Extension points

| Feature | Where it goes |
|---|---|
| sftp | A backend whose `probe` accepts `sftp://` targets and whose `versions` return `sftp://` URIs found over ssh. `Target` would need a URI variant, because it is path-only today. |
| git (files only) | A backend that uses `materialize` to `git show` into `$XDG_RUNTIME_DIR/nautilus-versions/`. |
| restic / borg | Only through an already mounted repository (`restic mount`): a btrfs-like `[[location]]` with time from folder names or mtime. |
| Restore | A "Restore…" menu entry on files inside a snapshot, copying the file next to the original, as in kio-snapshot and snapshot-explorer. Needs a "which original belongs to this snapshot path" helper per backend. |
| Compare | An action that starts `meld <version> <current>`. |

## Testing

- `make test` runs `unittest` with `/usr/bin/python3`.
- Backends are tested on real folder trees with faked filesystem calls: `subvol_info`, `stat`, `fs_type`, `find_mount` and `creation_times` are constructor parameters.
- A live test runs the real btrfs ioctl when `/` has readable snapshots.
- zfs has only been tested with fakes so far, because no zfs pool was available.

## Open questions

- Should "Versions: not available" with several files selected also appear on unsupported filesystems? Today it appears only when the first file is on btrfs or zfs.
- Translations: labels and menu text are English only.
- Should a btrfs file that is itself inside a snapshot list its sibling snapshots, via its own `parent_uuid`?
