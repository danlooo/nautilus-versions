# nautilus-versions: design

Status: git, btrfs, zfs, restic and borg (mounted), versions inside btrfs snapshots, compare, restore and translations implemented. Background: [nautilus-btrbk#2](https://github.com/danlooo/nautilus-btrbk/issues/2).

## Goal

Right-click a file or folder in Nautilus (43+) and open an earlier version of it from git history, filesystem snapshots or a mounted restic or borg repository, whichever tool made the snapshots, without root.

**Non-goals:**
- Creating, deleting or rolling back snapshots. Restore copies single items back; it never replaces them.
- Diffing.
- Reading backup repositories (borg, restic) directly. A repository the user mounted (`restic mount`, `borg mount`) is just folders.
- Mounting anything.
- Reaching unmounted snapshots or other disks.
- SMB.
- Adapters for individual snapshot tools (btrbk, snapper, …): a source is supported only if its versions are readable paths.

## User experience

```
Versions  ▸  Compare…
             Restore…
             All versions…          (only if a group has more than max_menu_items, default 8)
             git commits            (heading, disabled; always shown, also for a single group)
             Today 9:52
             18 Dec 2026 11:00
             btrfs snapshots
             Yesterday 18:00
             20 Jul 2023 14:00
             restic backups
             15 Dec 2026 02:00
```

Inside a snapshot or backup (a version opened from this menu, or one found by browsing); the other snapshots only on btrfs (see "Versions inside a btrfs snapshot"):

```
Versions  ▸  Compare…               (the right-clicked copy is listed by its snapshot's time)
             Restore
             btrfs snapshots
             Today 16:07            (the other snapshots, not this one and not the live file)
             Yesterday 18:00
```

- **Groups:** one per backend, with a heading that names it: "git commits", "btrfs snapshots", "zfs snapshots", "restic backups", "borg backups", in the order of `backends` in the config. Each shows up to `max_menu_items` versions (default 8); a disabled "and {count} more" follows when there are more. The Nautilus 4 extension API has no separators, so a group starts with a disabled heading, always, also when only one backend has versions. The Compare window uses the same groups and headings.

| Situation | Menu |
|---|---|
| One file, earlier versions exist | `Versions ▸` submenu, newest first |
| One file, no version differs from the current one | `Versions: not available` (disabled) |
| Several files selected | `Versions: not available` (disabled) |
| Right-click on empty space in a folder | Versions of that folder |
| Network or cloud storage: an rclone, sshfs, NFS, SMB or davfs mount (`fs.REMOTE_FSTYPES`), or a remote gvfs location such as `davs://` (Nextcloud through GNOME Online Accounts), `sftp://`, `smb://` (`fs.REMOTE_URI_SCHEMES`) | `Versions: not available` (disabled) |
| Other filesystems without a supported backend (ext4, `/proc`, …), other URIs (`trash://`, `recent://`, …) | Nothing |

- **Clicking a version** opens it in a new Nautilus window. A folder version opens the folder itself. A file version opens its parent folder with the file selected.
  - `open_with` can replace Nautilus for version clicks: `xdg-open`, or any command with `{path}` for the version's absolute path (appended if missing). The command is split with `shlex` and run without a shell, so a file name can't inject anything; the path is always one argument. "All versions…" and Compare are unaffected.
  - With `open_in_new_window = false` it opens in the window the menu came from instead, also for "All versions…". The extension runs inside Nautilus, so that window is the application's active window; Nautilus 46 windows have a `win.open-location` action that takes a URI (a file is shown selected in its folder). Without such a window or action it falls back to a new window.
- **"Compare…"** opens a small window listing "Current version" and every version, each with a checkbox. The current version and the newest version start ticked, and "Compare" works once exactly two are ticked. It opens them in a diff tool, older on the left.
  - **Order:** the older version is the left side, the base; the newer one is the right side, the target. That is what `git diff`, VS Code and Meld's own documentation expect, so a deleted line or file shows as removed, not added. A version is sorted by its time: "Current version" counts as now, and a copy right-clicked inside a snapshot counts as that snapshot's time (`registry.snapshot_time`), so it is older than the live file and newer than earlier snapshots.
  - **Labels:** Meld (`--label`) and KDiff3 (`--L1`/`--L2`) get one name per side, "Older: 21 Dec 9:52 (btrfs snapshots)" and "Newer: Current version", so the old side is obvious at a glance. Meld 3.22 shows them in the pane headers for files, but for folders only in the tab and window title. VS Code has no option for it; it marks removals red and additions green.
  - **Meld's folder colours** are relative to each side, not to the order: an item only on one side is green on that side and shown struck through on the other. A file deleted since the old version is therefore green on the left (the old side), which reads as "only here", not as "added".
  - Which tool: the config's `compare_tool`; if unset, the one `git difftool` is set up for (`diff.guitool`, then `diff.tool`, also a custom `difftool.<name>.cmd` that starts one of ours, read with `git config --list -z` with a 2 s timeout); if that isn't installed either, the first one installed of Meld, VS Code (`code --diff`), VSCodium, KDiff3. The button's tooltip names it.
  - No environment variable is used: there is no standard one for diff tools (`DIFFPROG` usually names a terminal tool such as `vim -d`), and git's setting is the one people actually configure.
  - Folders need Meld or KDiff3, because VS Code can't compare folders.
  - The tool is looked up (git config, `PATH`) when the window opens, not on right-click: the menu stays cheap, and a tool installed meanwhile is found.
  - Without a suitable tool, the window says what to install and "Compare" stays disabled. If the tool fails to start, the window says so too.
  - Big or many files: if a picked version is at least `compare_warn_mb` (default 10 MB) or, for folders, holds at least `compare_warn_files` files (default 2,000; 0 turns either off), the first click shows a warning with the size or the number of files and the button turns into "Compare Anyway"; the second click starts the tool. Changing the selection asks again. Diff tools get slow or hang on big files and big trees; VS Code stops computing diffs above 50 MB by default (`diffEditor.maxFileSize`). The warning sits in the window rather than in a dialog because `Gtk.AlertDialog` needs GTK 4.10, newer than Nautilus 43's.
  - Measuring (`measure.py`, on click only): folders are walked without following links until a limit is reached or 1 s is up, so a huge tree or a slow backup mount can't hang the click; numbers from a walk cut short are shown with "+" ("2,000+"). A walk that runs out of time counts as big: the diff or copy would be slow too.
  - Without the GTK 4 typelib the entry is hidden.
  - The window closes once the diff tool has started. It stays open to show a size warning or an error. Escape closes it.
- **"All versions…"** creates `$XDG_RUNTIME_DIR/nautilus-versions/<name>-<hash>/` with one symlink per version, named `YYYY-MM-DD HH.MM <name>`, and opens it.
  - The folder is recreated on each use.
  - Folders older than a day are deleted when the extension loads.
  - `$XDG_RUNTIME_DIR` itself is emptied at logout.
- **Restore** is always an entry of the Versions submenu, so it reads as restoring a version (the maintainer's decision). Nothing is ever replaced; see Restore below.
  - **"Restore…"** on a live file or folder opens a window like Compare's, listing the versions under their group headings with one to pick (the newest preselected). Its "Restore" button copies the picked one next to the current one and closes the window. Without the GTK 4 typelib the entry is hidden.
  - **"Restore"** on items *inside* a snapshot or backup copies them back at once: also several selected items, and items in the "All versions…" folder, whose links are followed. This also brings back deleted files, which have no live item to right-click. With several items, or no other version, the Versions submenu holds only this entry. "Restore…" is not offered there: it would restore into the read-only snapshot.
- **Labels** use the time the snapshot was created, never the folder name. They are shown in local time with the daylight-saving rule of each date, in Nautilus's own date format and language (see Translations), so they match the Modified column. Older dates also show the time, which the Modified column leaves out, because a day can hold several snapshots.

## Architecture

```
nautilus_versions.py            Nautilus MenuProvider (thin, catches all errors)
nautilus_versions_lib/
  model.py                      Target, Version
  registry.py                   enabled backends; lookup() = every applicable backend, merged + dedupe
  dedupe.py  labels.py          distinct versions; menu labels
  menu.py    actions.py         Nautilus items; click actions (FileManager1 D-Bus, launching tools)
  compare.py picker.py          diff tools and window rows; the GTK 4 compare window
  config.py  cache.py           ~/.config/nautilus-versions/config.toml; TTL cache
  backends/
    __init__.py                 Backend protocol: probe(target), versions(target)
    snapshot_dirs.py            shared by sources whose snapshots are folders
    mounted.py                  shared by FUSE-mounted backups (restic, borg)
    fs.py                       statfs type, /proc/self/mountinfo
    btrfs.py  zfs.py  restic.py  borg.py
```

Only `menu.py`, `actions.py`, `picker.py` (GTK 4) and the loader use `gi`. Everything else is plain Python and is tested without Nautilus.

**Model:**
- `Version(time, uri, source, identity, is_dir, materialize)`. `uri` may be any URI that gvfs can open. `materialize` is an optional hook that produces a readable local copy, for sources whose versions are not plain paths.
- `identity` is the dedupe key: `(size, mtime_ns)` for files, `None` for folders, which never collapse.

**Lookup:**
1. `registry.lookup_groups` asks the backends in config order. Every one whose `probe()` succeeds answers. Each backend's versions form one group, headed by the backend's `title`. btrfs and zfs exclude each other (a file is on one filesystem), but git history and a restic or borg backup can cover the same file as either.
2. `probe()` must be cheap: one syscall, or a cached answer.
3. `None` means no backend applies, so the menu is hidden. `[]` (every group empty, empty groups are left out) means a backend applies but found no other version, so the menu says "not available".

**Dedupe**, within each group: sort the versions by time. Drop those identical to the current file. Of each run of identical neighbours keep the **oldest**, because its time is closest to when that content was written. No file content is read. Not across groups: a backup identical to a snapshot still shows under "restic backups", where the user looks for it. git versions use the blob id as identity.

## How snapshots are found

Discovery doesn't depend on which tool made the snapshots: no tool's config is read, and times come from the filesystem, not from folder names. Only where snapshots are stored matters.

| Tool | Found |
|---|---|
| btrbk | If snapshots are in `.snapshots/` next to or above the subvolume. Otherwise, e.g. a separately mounted `/mnt/btr_pool/_btrbk_snap`, through a `[[location]]` |
| snapper | `.snapshots/<n>/snapshot` by default. The user needs read access to `.snapshots`, which is root-only by default: set snapper's `ALLOW_USERS` and `SYNC_ACL`, or use `setfacl` |
| Timeshift (btrfs) | Only while its top-level volume is mounted (Timeshift mounts it only while running), through `[[location]] pattern = "*/@"` |
| Own scripts | In `.snapshots/`, elsewhere through `[[location]]` |
| Any zfs tool (sanoid, zfs-auto-snapshot, zrepl, zsys, manual) | Always, through `.zfs/snapshot` |
| restic | While the repository is mounted with `restic mount`, by any user-run command or service |
| borg | While the repository is mounted with `borg mount` (all archives, not `repo::archive`) |
| Backups on other disks | No (non-goal) |

Snapshots must be mounted and readable by the user.

### btrfs

1. **Subvolume root `S`:** walk up from the target while `st_dev` stays the same. Each subvolume has its own `st_dev`. `S` must have inode 256.
2. **Candidates:** `.snapshots/*` and `.snapshots/*/snapshot` (snapper) below `S` and below every folder above it, plus user `[[location]]` globs from the config.
3. **Verification:** a candidate counts only if it is a subvolume root whose `parent_uuid` equals `S.uuid`. The time is its `otime`. Both come from `BTRFS_IOC_GET_SUBVOL_INFO`, which works unprivileged on Linux 4.18+.
4. **Cache:** the snapshot list of each subvolume uuid is cached for 30 s. A warm right-click costs one ioctl plus one `lstat` per snapshot, about 0.1 ms on the reference machine.

### zfs

1. **Probe:** `statfs` returns the ZFS magic number.
2. **Dataset:** the mount is looked up in mountinfo by device number. This works because each zfs dataset has its own device. On btrfs it does not, which is why btrfs walks up instead.
3. **Snapshots:** listed from `<mountpoint>/.zfs/snapshot/*`, which works even when `snapdir=hidden`. They belong to the dataset by construction, so they need no verification. Config `[[location]]`s apply to btrfs only.
4. **Time, without root:** OpenZFS gives each entry in `.zfs/snapshot` the snapshot's creation time as its mtime (`zfsctl_inode_alloc`, checked in 2.2.2).
   - The catch: once a snapshot is mounted, which happens on first access and lasts some minutes, the same path shows the snapshot's root folder instead. That folder has a device number of its own, and its mtime is only the last change of the dataset's root folder.
   - `stat()` (`fstatat`) never mounts. So the backend stats each entry before reading inside it. An entry on the dataset's device gives the exact time, with 1 s resolution.
   - Times are cached for the whole process, keyed by `(dataset, name, inode number of the entry)`. Our own lookups mount the snapshots, and a time never changes. A snapshot destroyed and re-created under the same name gets a new inode number.
   - For a snapshot someone else mounted before we saw it, the backend runs `zfs list -H -p -o name,creation -t snapshot -d 1 <dataset>` once, with a 2 s timeout. That works only as root or with a readable `/dev/zfs`; Ubuntu's is `crw------- root`. Otherwise the time is the mounted root folder's mtime, an approximation.
   - Not used: `zfs list` as the main source. CI showed it fails without root on Ubuntu 24.04.
5. **Skipped:** bind mounts, and paths already inside a snapshot (dataset name containing `@`).
6. **Cost:** zfs automounts each snapshot on first access, so the first right-click on a dataset with many snapshots is slower.

### git

Files only (folders have no versions of their own in git). Folders were left out rather than writing out whole trees.

1. **Probe:** walk up from the file's folder to the nearest `.git` (folder, or file for worktrees and submodules), cached per folder. No git process runs on probe, so it's cheap enough to be on by default.
2. **Versions:** one `git log -n<git_max_commits> --format=%x01%H %ct --raw --no-abbrev --no-renames -- <path>`: the commits that changed the file, at their commit time (not the author time: it keeps history order after rebases). Deletions and merges are left out; renames are not followed (cheaper, and works the same for every file). Only history reachable from HEAD, i.e. the checked-out branch, including merged branches: commits only on other branches are deliberately not shown, since with date-only labels they would look like the user's own (decided against an "Other branches" group for now). After `git switch`, the changed index invalidates the cache.
3. **Identity:** `("git", blob id)`, so commits that restored earlier content collapse like snapshots do, without reading any file.
4. **Unchanged working file:** `git ls-files --debug -s -- <path>` gives the staged blob and the size and mtime git recorded. If the staged blob is the newest commit's and size and mtime match the file, the file is unchanged and that content is dropped. Otherwise (edited, staged, merely touched, unknown output) it is kept, which at worst shows one version identical to the current file.
5. **Cost:** about 5–10 ms for the git calls on a typical repository (measured: 1,400 commits). A lookup stops after 1 s (huge histories, rarely changed files), logged as a warning, and the answer is cached for 30 s, keyed by the index's mtime and the file's size and mtime, so a commit or an edit shows at once.
6. **Files on demand:** commits are not readable paths. `Version.materialize` runs `git cat-file blob` into `$XDG_RUNTIME_DIR/nautilus-versions/git/<repo>-<hash>/<commit>/<path in the repository>` (read-only, mtime = commit time; the repository's path is written to `<repo>-<hash>/repository`, so Restore knows where the file belongs) only when a version is opened, compared or listed in "All versions…".
7. **Safety:** right-clicking runs git in a repository the user may have downloaded, and repository config can name commands for git to run.
   - Used: `log --raw`, `ls-files` and `cat-file blob`, with `core.fsmonitor=false`, `log.showSignature=false`, stdin closed, and `GIT_OPTIONAL_LOCKS=0` (git writes nothing to the repository).
   - Not used: `git diff` and `git status`. Comparing the working file runs the repository's clean filter; a test showed `git diff --no-ext-diff --no-textconv` still runs it.
   - Content is read without filters, so Git LFS files show their pointer, and nothing is downloaded.
   - `tests/test_git.py` sets up a repository whose fsmonitor, filters, textconv and external diff all run a script, proves that a plain `git status` runs it, and checks that the backend never does.

### restic

`restic mount <dir>` shows each snapshot as a folder holding the backed-up files at their full original path: `<dir>/hosts/<host>/<time>/home/me/notes.txt`. The backend only reads that mount. It never runs restic and needs no repository or password, so the repository can be anywhere restic supports.

1. **Mount:** a FUSE mount with source `restic` in `/proc/self/mountinfo`, cached for 30 s. Without one, `probe` costs nothing more.
2. **Snapshots:** the folders in `hosts/<host>/`, `<host>` being this machine's name (as restic records it) or the config's `restic_host`. Other machines' backups have the same paths but other files. `latest` is a symlink and skipped.
3. **Time:** the snapshot folder's mtime, which restic sets to the snapshot time. Folder names are not parsed (`--time-template` can change them).
4. **Probe:** a restic mount exists, the target is not inside it, and the target's top folder (`home` for `/home/me/notes.txt`) is in the newest snapshot. Otherwise `/tmp` would show "Versions: not available" whenever a backup is mounted. The snapshot list and that folder list are cached for 30 s.
5. **Cost and time limit:** looking up a path makes restic load directory data, usually from its local cache but possibly from the repository. A lookup checks snapshots newest first and stops after 1 s, keeping what it found (logged as a warning). Repeated lookups are fast, because restic caches what it loaded.

Steps 1, 3, 4 and 5 are shared with borg in `backends/mounted.py`.

### borg

`borg mount <repository> <dir>` shows each archive as a folder named after it, holding the backed-up files at their original path without the leading `/`: `<dir>/<archive>/home/me/notes.txt`. As with restic, only the mount is read.

1. **Mount:** a FUSE mount with source `borgfs` (fstype `fuse` or `fuse.borgfs`).
2. **Archives:** the folders directly in the mount whose name matches the config's `borg_archives` glob (default `*`). One repository can hold archives of several machines; borg records no host in the path, so the user names them, e.g. `laptop-*`. A single-archive mount (`repo::archive`) has another layout and is not supported.
3. **Time:** the archive folder's mtime, which borg's FUSE code sets to the archive's start time as `int(timestamp * 1e9)`. Floating point can put that a few hundred nanoseconds below the archive's microsecond, so borg rounds to the nearest microsecond (restic truncates, as its times have nanoseconds).
4. **Probe, cost and time limit:** as for restic. Opening an archive folder makes borg load that archive's item list once.

## Restore

"Versions ▸ Restore…" on a live item and picking a version, or "Versions ▸ Restore" on an item inside a snapshot or backup: the version is copied back next to its original.

- **Name:** the original name if it is free (the original was deleted or renamed), else `notes (2026-12-18 18.00).txt`, the version's modification time as Nautilus shows it, then `… (2).txt`. Double extensions such as `.tar.gz` stay together. Folders get the same suffix: `project (2026-12-18 18.00)/`. A missing original folder is created.
- **Never replaces:** the copy is written under a hidden temporary name (`.notes.txt.restoring-<pid>-<n>`) and renamed when complete with `renameat2(RENAME_NOREPLACE)`, so neither a half-written copy nor a file that appeared meanwhile is ever visible or overwritten. No merging into an existing folder.
- **Copy:** `cp -a --reflink=auto` in the background (`Gio.Subprocess`), one per item, so Nautilus stays responsive; instant on btrfs. Times, modes and links are kept, so a restored file matches its version and dedupe treats it as one. git copies, made read-only by us, become writable for the owner.
- **Big or many files:** a selection of at least `restore_warn_mb` (default 1,000 MB) or `restore_warn_files` files (default 10,000) needs confirming, measured as for Compare. In the "Restore…" window the first click shows the warning and the button turns into "Restore Anyway". "Versions ▸ Restore" inside a snapshot opens a small window with the warning, "Cancel" and "Restore Anyway". The limits are higher than Compare's: copying is cheaper than diffing, but it takes time and disk space.
- **Afterwards:** the restored items are shown selected (`open_in_new_window` applies). A failure is shown as a desktop notification from Nautilus and leaves nothing behind.
- **Which originals**, for items inside a snapshot (`original_of(folder)` per backend; "Restore" appears only if every selected item has one, and not for a snapshot's root folder). "Restore…" needs none: the original is the right-clicked item.

| Backend | Snapshot folder → live folder |
|---|---|
| btrfs | A read-only subvolume with a `parent_uuid` (writable snapshots, such as `/` after a snapper rollback or Timeshift's, count as live). The original is the subvolume whose uuid is that `parent_uuid`, looked for among mounted btrfs subvolumes (mountinfo), the folders above the snapshot and the folders next to those; cached per `parent_uuid`. One ioctl for folders not in a snapshot. |
| zfs | `<dataset>/.zfs/snapshot/<name>/x` → `<dataset>/x` (string check, then one `statfs`) |
| restic | `<mount>/hosts/<this host>/<snapshot>/home/x` → `/home/x`; other hosts' backups are not offered |
| borg | `<mount>/<archive>/home/x` → `/home/x`, for archives matching `borg_archives` |
| git | `<runtime>/git/<repo>-<hash>/<commit>/x` → `<repository>/x` |

- **Permissions:** without root, a file whose folder the user can't write (e.g. `/etc`) fails with a notification.

## Translations

Menu texts and labels follow the user's locale. Everything lives in this repo; there is no build step and no translation service.

- **Date labels use Nautilus's own translations.** Nautilus marks its date patterns for translation (`src/nautilus-date-utilities.c`), and the extension runs inside the Nautilus process. So the loader looks them up with `GLib.dgettext("nautilus", …)` and passes them to `labels.py` as `DateFormats`.
  - This gives the same wording as the Modified column in every language Nautilus ships. For example, German has `Today %-H:%M` → `Heute %-H:%M` and `%-e %b %Y` → `%-e. %b %Y` (checked in Nautilus 46's `de.po`).
  - If a msgid changes in a later Nautilus version, the lookup returns the English pattern, so labels fall back to English instead of breaking.
  - Patterns used: `Today %-H:%M`, `Yesterday %-H:%M` and `%-e %b %Y` followed by `%-H:%M`. The 12-hour variants are `Today %-I:%M %p`, `Yesterday %-I:%M %p` and `%-I:%M %p`.
  - Nautilus has no pattern with a weekday, so older dates read "18 Dec 2026 18:00" rather than the "Mon 18 Dec 18:00" from the issue.
  - Month names and AM/PM come from the C library via `strftime`, which follows the locale Nautilus sets at startup.
- **12-hour or 24-hour clock** follows GNOME's `org.gnome.desktop.interface clock-format`, as Nautilus does. The loader reads it with `Gio.Settings`, so `labels.py` stays free of `gi`.
- **Our own strings** are the menu entries ("Versions", "Versions: not available", "All versions…", "Compare…"), the group headings, and the Compare window's texts.
  - They are marked with `i18n._()`.
  - Translations are `.po` files in `nautilus_versions_lib/po/`, read at runtime by a small parser in `i18n.py`. So there are no compiled `.mo` files and no `msgfmt` step, and `make install` copies the `.po` files.
  - The language comes from `LANGUAGE`, `LC_ALL`, `LC_MESSAGES` or `LANG`, as in gettext. `de_AT` falls back to `de`, and anything else falls back to English.
  - 25 languages ship: ar, bn, cs, da, de, es, fi, fr, hi, hu, id, it, ja, ko, nl, pl, pt, pt_BR, ru, sv, tr, uk, ur, zh_CN and zh_TW. That includes the world's ten most spoken languages: English (source), Mandarin (zh_CN, zh_TW), Hindi, Spanish, Arabic, French, Bengali, Portuguese, Indonesian and Urdu. Claude translated them, as each file's header says. Corrections from native speakers come in as normal pull requests.
  - `nautilus-versions.pot` is the template for new languages.
  - A test fails if any string marked with `_()` is missing from the template or from any language.
  - The terms "Snapshot", "git commit" and "backup" are never translated (the maintainer's decision): the group headings read "git commits", "btrfs snapshots", "zfs snapshots", "restic backups" and "borg backups" in every language (they are not marked for translation and have no `.po` entries), and a test checks that any translation of a text containing them keeps the English word.
- **Not translated:** symlink names in the "All versions…" folder stay ISO-like (`YYYY-MM-DD HH.MM`), so they sort by time in any language. Log messages stay in English.

## Decisions

| Decision | Why |
|---|---|
| Open versions in a new window | Since Nautilus 43, extensions don't learn which window a right-click came from, and `FileManager1` has no "open here" or "open in tab". Same-window tools such as timeslider needed APIs that are now gone. snapshot-explorer and kio-snapshot also open new windows. A second window also leaves the original open for comparison and drag-back. Still the default. A same-window option was added later: not through the extension API, which still doesn't name the window, but through the active window's `win.open-location` action (found with `gdbus call … org.gtk.Actions.DescribeAll` on `/org/gnome/Nautilus/window/1`). That action is Nautilus-internal, not a stable API, hence the fallback. |
| Time from the filesystem, not folder names | Works whichever tool made the snapshot. Avoids ambiguous local-time names such as btrbk's `long` format during DST changes. |
| Verify btrfs snapshots by `parent_uuid` | Generic layouts can be guessed safely, and foreign subvolumes are never shown. |
| Dedupe by size and mtime | No file content is read, so the menu stays fast. Edge case: content changed with the mtime restored to its old value counts as identical. |
| Flat menu, no per-version actions | Keeps the menu fast and simple. Actions such as restore belong to the snapshot window instead. |
| Restore in both places, always under Versions | "Restore…" next to "Compare…" restores without leaving the folder. "Restore" inside a snapshot follows browsing (open a version, look at it, restore it), is the only way to bring back a deleted file, and works for several items, as in kio-snapshot. Under "Versions" in both places, so it is clear that a version is restored (the maintainer's decision). |
| Restore copies next to the original, never replaces | Restoring can't lose data, and the user compares or merges the two. Replacing (and merging folders) is the risky part and needs confirmation dialogs. Nautilus's own copy (`FileOperations2.CopyURIs`, with progress and undo) was considered: its D-Bus call returns before the copy is done, so the result can't be selected afterwards, and it can't copy under another name. |
| Item names carry their menu (`Selection::`, `Background::`) | Nautilus builds the menu of the selected items and the folder's background menu together, and makes each extension item an action named after the item, in one action group (`update_context_menus`, `add_extension_action` in `nautilus-files-view.c`, 46.4). With the same names, the background's actions replaced the selection's: "Restore…" on a selected folder restored the folder around it. |
| Actions first, no separator line | At the bottom, "All versions…" and "Compare…" would read like more versions of the last group. Nautilus draws its grey section lines only for its own entries: the extension API has no separator or section (a `Nautilus.MenuItem` has only name, label, tip, icon, sensitive, priority and menu, and Nautilus turns extension items into a flat menu). A disabled item drawn with box-drawing characters was tried and dropped (a full row high, not like Nautilus's lines). With the actions on top, the first group's heading separates them from the versions. |
| Groups with disabled headings, not one merged list | git commits, snapshots and backups answer different questions (what was committed, what was on disk, what was backed up). The API has no separators or sections; disabled items are the only way to label parts of a submenu. The heading is shown also for a single group (the maintainer's decision): the user always sees where the versions come from, e.g. git commits rather than snapshots, at the cost of one line. |
| Headings name the backend ("btrfs snapshots", "restic backups"), not a category ("Snapshots", "Backups") | The user sees exactly where a version comes from, which matters when the same file is in several sources, and when choosing which source to trust or restore from. One group per backend also keeps the code simple: a backend declares its `title`, and no category mapping is needed. btrfs and zfs never apply to the same file, so nothing is split that belonged together. |
| git in the menu, not in a separate "Git history…" window | Nautilus builds the submenu at right-click and offers no "submenu opened" hook, so it can't be filled lazily. Measured git cost (5–10 ms) is small enough to pay on right-click, with a 1 s limit and a cache. |
| "Not available" on network and cloud storage, nothing on other unsupported places | Remote storage is where users most expect versions (Nextcloud and the like keep their own), so a missing entry looks like a bug. Elsewhere, e.g. `/proc` or the trash, an entry would be noise. Detected by mountinfo type (the mount found by device number, about 0.2 ms) or by URI scheme, only when no backend applies; no network access. |
| Menu entry stays visible but disabled | The user learns that the feature exists here but has nothing to show, rather than wondering why the entry disappeared. |
| Compare through a small window inside Nautilus, handing off to an installed diff tool | Picking two versions needs a list, and the context menu can't hold checkboxes. Nautilus already runs GTK 4, so the window needs no extra process or interpreter. No diff is implemented here (a non-goal). Meld comes first because it also compares folders. |
| Translations live in the repo, machine-translated, no translation service | Three short strings don't justify a service. Dates come translated from Nautilus anyway. |
| With several files selected, show "Versions: not available" only if a backend applies to the first file | Matches the single-file case: where one file gets no entry (USB stick, Trash, sftp, search results), two files get none either. Elsewhere a disabled entry would only add clutter. Only the first file is checked, so a mixed selection whose first file is on an unsupported filesystem shows nothing. That case is rare. |

## Versions inside a btrfs snapshot

Right-clicking a file or folder inside snapshot `X` (or empty space in a folder there) lists the same item in the other snapshots of the same subvolume (`BtrfsBackend.siblings`).

- **Detecting a snapshot:** `X` counts as a snapshot if its subvolume is read-only and has a `parent_uuid`. Both are in `GET_SUBVOL_INFO`: read-only is bit 0 of its `flags` (`BTRFS_ROOT_SUBVOL_RDONLY`, checked on btrbk snapshots). It is not `BTRFS_SUBVOL_RDONLY` (bit 1), which belongs to other ioctls. The read-only check matters: after a snapper rollback the live `/` is itself a snapshot with a `parent_uuid`, but it is writable and must keep listing its own snapshots. btrbk and snapper make read-only snapshots. Timeshift's are writable and would be treated as live subvolumes.
- **Finding the siblings:** the existing scan with `X.parent_uuid` as the key, starting from the ancestors of the original subvolume (found as for Restore) and of `X`. For `/.snapshots/root.X` the ancestor `/` yields `/.snapshots/*`. `X` itself is removed from the result. The cache key is the uuid, so siblings share the cache entry with a lookup from the live subvolume.
- **Missing original:** this works even if the original subvolume is not mounted or no longer exists, because only the snapshots' `parent_uuid` is compared.
- **No "Current version" entry:** the menu lists only the other snapshots, not the live original (the maintainer's decision, to keep the menu to versions). Restore copies this one back next to the live file.
- **Dedupe:** against the right-clicked file, as usual: snapshots holding the same copy are dropped.
- **Compare:** the window lists the right-clicked copy first, labelled with its snapshot's time (`snapshot_time`) instead of "Current version", and preselects it with the newest other snapshot.
- **Cost:** one ioctl tells a snapshot from a live subvolume; the scan is cached as for live files (0.3 ms warm here).

## Extension points

| Feature | Where it goes |
|---|---|
| Versions inside zfs, restic, borg snapshots | As for btrfs: inside `.zfs/snapshot/<name>` the siblings are the other folders in `.zfs/snapshot/`; in a restic or borg mount the other snapshot folders. A backend gets `snapshot_time` and lists the siblings in `versions`. |
| sftp | A backend whose `probe` accepts `sftp://` targets and whose `versions` return `sftp://` URIs found over ssh. `Target` would need a URI variant, because it is path-only today. |

## Testing

**Rule: every backend always gets a real CI job** ("Real <backend>" in `.github/workflows/ci.yml`), added together with the backend. Unit tests with faked filesystem calls are not enough: they encode our assumptions about the filesystem or tool, and real ones have repeatedly differed (btrfs's read-only flag bit, `zfs list` needing root, `git diff` running filters). The job creates the real filesystem, repository or mount on the runner, sets up the shared scenario (`tests/test_live_fs.py`, `Scenario`) plus the backend's own traps, and runs every test as the normal user.

- `make test` runs `unittest` with `/usr/bin/python3`.
- Backends are tested on real folder trees with faked filesystem calls: `subvol_info`, `stat`, `fs_type`, `find_mount` and `creation_times` are constructor parameters. git is tested on real temporary repositories with fixed commit times; git is on every CI runner, so this needs no VM setup.
- `tests/test_loader.py` drives the real `NautilusVersionsExtension` with the Nautilus 4 bindings (typelib 4.0 or 4.1), when `python3-nautilus` is installed.
- A live test runs the real btrfs ioctl when `/` has readable snapshots.
- **CI on real filesystems** (`.github/workflows/ci.yml`). A GitHub Ubuntu runner is a VM with passwordless `sudo`, so no nested VM is needed. Per backend, `.github/scripts/setup-<backend>.sh` prepares it: `setup-{btrfs,zfs}.sh` run as root. `setup-restic.sh` and `setup-borg.sh` make the same scenario with backups instead of snapshots in a local repository and mount it with `restic mount` or `borg mount`, as the runner user, because a FUSE mount is only visible to the user who mounted it:
  1. Create the filesystem in an image file.
  2. Write files, and take snapshots between changes:
     - `notes.txt` v1 → snapshot → snapshot (unchanged) → v2 → snapshot → v3.
     - `stable.txt` never changes.
     - `dir/` is in every snapshot.
     - `new.txt` is created after the last snapshot.
  3. Add per-filesystem traps:
     - btrfs: an unrelated subvolume's snapshot in the same folder, and a snapper layout.
     - zfs: snapshot names that sort differently from their creation order.
     - restic: times compared with `restic snapshots --json`; the mount found through mountinfo.
     - borg: times compared with the stored archive times from `borg debug dump-manifest` (borg 1.2's `borg list`, even with `--json`, drops the microseconds); the mount found through mountinfo.
     - git (`setup-git.sh`, as the runner user): commits instead of snapshots, one commit that doesn't touch the file, an untracked file, no folder versions; plus a 10,000-commit history built with `git fast-import`, for the commit cap (a file changed in every commit gives 99 versions) and the time limit (a file changed only in the first commit makes git walk the whole history: 42 ms locally).

  Then all tests run as the normal `runner` user. `tests/test_live_fs.py` and the live part of `tests/test_loader.py` check:
  - the distinct versions, with their contents;
  - the `parent_uuid` rejection;
  - zfs creation times without root, compared with `zfs list` run as root by the setup script;
  - snapshot automount without root;
  - the menu.

  With `NV_LIVE_FS` set, a missing dependency is an error rather than a skip, so CI cannot pass without testing.
- **Not covered by CI:** a desktop session. That means no real right-click, no click-through over D-Bus, and no translated date labels, which need language packs and Nautilus's own process.

## Open questions

None at the moment.
