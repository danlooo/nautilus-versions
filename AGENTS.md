# AGENTS.md

Nautilus extension (Python, nautilus-python 4.0/4.1, Nautilus 43+) that lists earlier versions of a file from git history, btrfs and zfs snapshots and mounted restic and borg repositories.

- [README.md](README.md) is the user documentation; [CONTRIBUTING.md](CONTRIBUTING.md) is for contributors.
- [docs/design.md](docs/design.md) explains the design and the reasons behind it. Read it before changing behaviour.

## Commands

```sh
make test        # /usr/bin/python3 -m unittest discover -s tests -t .   (TESTFLAGS=-v to list skips)
make install     # copy to ~/.local/share/nautilus-python/extensions/
make uninstall
NAUTILUS_VERSIONS_DEBUG=1 nautilus   # log every lookup with its duration
```

- **Python for Nautilus code:** use the system `/usr/bin/python3`. Only it has `gi` and the Nautilus 4.0 or 4.1 typelib, and a Python from conda/mamba on `PATH` does not.
- **Python for tests:** they don't need `gi`, so any Python 3.11+ works. They use stdlib `unittest`, because pytest is not installed. Keep them runnable without pytest.
- **Restarting Nautilus:** `nautilus -q` closes all of the user's Nautilus windows. Ask before running it.
- **Live filesystem tests** (`tests/test_live_fs.py`, live part of `tests/test_loader.py`) skip unless `.github/scripts/setup-*.sh` prepared a filesystem and set `NV_LIVE_*`.
  - The scripts install packages and create a pool or mount on the machine (`setup-restic.sh` and `setup-borg.sh` as the user, with sudo for apt). They are meant for the CI VM: don't run them on a developer's machine.
  - Exception: `setup-git.sh` needs no root and only writes `$HOME/nv-git`; run it locally with `HOME` pointing to a scratch folder, then source its output and run the tests.
  - Test scenario changes there by pushing and watching the `Real btrfs` / `Real zfs` / `Real restic` / `Real borg` / `Real git` jobs.
  - If you change the scenario, change the script and `tests/test_live_fs.py` together.

## Layout

| Path | Role |
|---|---|
| `nautilus_versions.py` | Loader. A thin `MenuProvider` that never raises |
| `nautilus_versions_lib/model.py` | `Target`, `Version` |
| `nautilus_versions_lib/registry.py` | `FACTORIES`; `lookup_groups()` = versions of every backend whose `probe` succeeds, one menu group per backend, deduped per group |
| `nautilus_versions_lib/i18n.py`, `labels.py`, `po/` | Our translations (`.po` read at runtime), Nautilus's date patterns, label formatting |
| `nautilus_versions_lib/menu.py`, `actions.py` | Nautilus menu items; click actions through `org.freedesktop.FileManager1`, launching tools |
| `nautilus_versions_lib/measure.py` | Size and file count of a selection for the Compare and Restore warnings, walked with a limit and a 1 s budget (no `gi`) |
| `nautilus_versions_lib/restore.py` | Restore: naming, `cp -a` to a temporary name, rename without replacing (no `gi`); `actions.restore` runs it in the background |
| `nautilus_versions_lib/compare.py`, `picker.py` | Diff tools and the rows of the Compare and Restore windows (no `gi`); the GTK 4 windows |
| `nautilus_versions_lib/backends/` | `git.py`, `btrfs.py`, `zfs.py`, `restic.py`, `borg.py` (a `restic mount` / `borg mount`, sharing `mounted.py`); `snapshot_dirs.py` (shared folder-snapshot helpers); `fs.py` (statfs, mountinfo) |
| `tests/` | `unittest` modules; `registry` and `model` are covered through the backend tests; `menu.py` is covered by `test_loader.py`; `test_picker.py` needs a display and skips in CI |

## Rules

- **No `gi` outside `menu.py`, `actions.py`, `picker.py` and the loader.** `actions.py` imports `gi` inside its functions only. GTK widgets live only in `picker.py`, and the loader hides "Compare…" and "Restore…" if it can't be imported. Everything else must import and test without `gi`.
- **Right-clicks must stay fast.** Nautilus calls the provider synchronously, also when windows open.
  - `probe()` is one cheap syscall.
  - Scans go through `cache.TTLCache`.
  - The menu path has no network calls and does not read file contents.
  - A subprocess is allowed only if it is cached and has a timeout (see `zfs.creation_times`).
  - Check timings with `NAUTILUS_VERSIONS_DEBUG=1`. A warm lookup takes well under 1 ms on btrfs.
- **Menu item names differ between the selection menu and the folder background menu** (`menu.SELECTION`, `menu.BACKGROUND`). Nautilus builds both menus together and turns each item into an action in one action group, named after the item: with equal names the background's actions replace the selection's, and a click on a selected item acts on the folder (`update_context_menus` and `add_extension_action` in Nautilus's `nautilus-files-view.c`).
- **The provider never breaks the menu.** The loader catches every exception and returns `[]`. Keep it that way.
- **No root.** Use only unprivileged syscalls such as `BTRFS_IOC_GET_SUBVOL_INFO`, `statfs` and `/proc/self/mountinfo`, or read-only commands. Don't rely on `zfs list`: it needs root on Ubuntu (`/dev/zfs` is root-only), so it is only a fallback. Never write to snapshots or change the user's files: Restore only adds new ones (`restore.py`), never replacing anything.
- **Calls to Nautilus's own D-Bus service must be asynchronous.** A synchronous call from inside Nautilus blocks until it times out.
- **Times:**
  - Backends return timezone-aware `datetime`s (UTC is fine).
  - Take times from the filesystem, not from snapshot folder names.
  - Convert to local time only in `labels.py`, with `astimezone()` per value so each date gets its own daylight-saving offset.
- **User-visible text:** wrap every user-visible string in `i18n._("…")` as a whole phrase, not as pieces glued together.
  - Add each new string to `nautilus_versions_lib/po/nautilus-versions.pot` and translate it in every `nautilus_versions_lib/po/*.po`. `tests/test_i18n.py` fails otherwise.
  - Never translate the terms "Snapshot", "git commit" and "backup" (`i18n.UNTRANSLATED_TERMS`): keep the English word, also inside a translated sentence. `tests/test_i18n.py` checks it. Texts that consist only of these terms, such as the group headings, are not wrapped in `_()` and have no entry in the `.po` files.
  - Date labels come from Nautilus's catalog (`i18n.nautilus_date_formats`). Don't add date wording of our own.
  - The test scans for `_("...")` with a plain string literal; keep it that way.
- **Scope** (see the non-goals in the design doc):
  - No adapters for individual snapshot tools (no parsing of btrbk or snapper configs).
  - No snapshot management, no mounting, no reading backup repositories directly.

## Adding a backend

1. Add `backends/<name>.py` with a class that has `name`, `title` (its menu heading, naming the backend, e.g. "btrfs snapshots"; not translated), `probe(target) -> bool` and `versions(target) -> list[Version]`.
   - If its snapshots are folders, reuse `snapshot_dirs.Snapshot`, `directory_of` and `versions_in`.
   - If its versions are not readable paths, set `Version.materialize`.
   - For Restore, add `original_of(folder) -> str | None`: the live folder a folder inside one of its snapshots was taken of. It runs on every right-click, so keep it as cheap as `probe`.
2. Register it in `registry.FACTORIES`. Add it to `config.DEFAULT_BACKENDS` only if it is safe and cheap on every machine.
3. Take filesystem access as constructor parameters, as `BtrfsBackend(info=, stat=)` and `ZfsBackend(fs_type=, find_mount=, creation_times=)` do.
4. Test it on a real temporary folder tree with those parameters faked; see `tests/test_btrfs.py`, `tests/test_zfs.py`, `tests/test_restic.py`, `tests/test_borg.py` (sharing `tests/mounted_cases.py`) and `tests/test_git.py`.
5. Always add a real CI job for it (see "Testing" in the design doc): `.github/scripts/setup-<name>.sh` that prepares the real filesystem, repository or mount with the shared scenario, a `Live<Name>Test(Scenario)` in `tests/test_live_fs.py` that skips without `NV_LIVE_FS=<name>`, and `<name>` in the `filesystem` matrix of `.github/workflows/ci.yml`.
6. Update `docs/design.md` ("How snapshots are found" and the backend's own section), the "Supported snapshots" paragraph in `README.md`, and `config.example.toml` if config changes.

## Before finishing a change

- `make test` passes.
- If Nautilus-facing code changed: smoke-test it with `/usr/bin/python3` by instantiating `NautilusVersionsExtension` and calling `get_file_items` with stub file objects (`get_uri_scheme`, `get_location`, `get_uri`). Or, with the user's OK, run `make install` and restart Nautilus.
- The README, the design doc and the config example still match the behaviour.
