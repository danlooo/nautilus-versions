# AGENTS.md

Nautilus extension (Python, nautilus-python 4.0, Nautilus 43+) that lists earlier versions of a file from btrfs and zfs snapshots.

- [README.md](README.md) is the user documentation.
- [docs/design.md](docs/design.md) explains the design and the reasons behind it. Read it before changing behaviour.

## Commands

```sh
make test        # /usr/bin/python3 -m unittest discover -s tests -t .
make install     # copy to ~/.local/share/nautilus-python/extensions/
make uninstall
NAUTILUS_VERSIONS_DEBUG=1 nautilus   # log every lookup with its duration
```

- **Python for Nautilus code:** use the system `/usr/bin/python3`. Only it has `gi` and the Nautilus 4.0 typelib, and a Python from conda/mamba on `PATH` does not.
- **Python for tests:** they don't need `gi`, so any Python 3.11+ works. They use stdlib `unittest`, because pytest is not installed. Keep them runnable without pytest.
- **Restarting Nautilus:** `nautilus -q` closes all of the user's Nautilus windows. Ask before running it.

## Layout

| Path | Role |
|---|---|
| `nautilus_versions.py` | Loader. A thin `MenuProvider` that never raises |
| `nautilus_versions_lib/model.py` | `Target`, `Version` |
| `nautilus_versions_lib/registry.py` | `FACTORIES`; `lookup()` = first backend whose `probe` succeeds, then dedupe |
| `nautilus_versions_lib/menu.py`, `actions.py` | Nautilus menu items; click actions through `org.freedesktop.FileManager1` |
| `nautilus_versions_lib/backends/` | `btrfs.py`, `zfs.py`; `snapshot_dirs.py` (shared folder-snapshot helpers); `fs.py` (statfs, mountinfo) |
| `tests/` | `unittest` modules; `registry` and `model` are covered through the backend tests; `menu.py` has no unit tests (needs `gi`) |

## Rules

- **No `gi` outside `menu.py`, `actions.py` and the loader.** `actions.py` imports `gi` inside its functions only. Everything else must import and test without `gi`.
- **Right-clicks must stay fast.** Nautilus calls the provider synchronously, also when windows open.
  - `probe()` is one cheap syscall.
  - Scans go through `cache.TTLCache`.
  - The menu path has no network calls and does not read file contents.
  - A subprocess is allowed only if it is cached and has a timeout (see `zfs.creation_times`).
  - Check timings with `NAUTILUS_VERSIONS_DEBUG=1`. A warm lookup takes well under 1 ms on btrfs.
- **The provider never breaks the menu.** The loader catches every exception and returns `[]`. Keep it that way.
- **No root.** Use only unprivileged syscalls such as `BTRFS_IOC_GET_SUBVOL_INFO`, `statfs` and `/proc/self/mountinfo`, or read-only commands such as `zfs list`. Never write to snapshots or to the user's files.
- **Calls to Nautilus's own D-Bus service must be asynchronous.** A synchronous call from inside Nautilus blocks until it times out.
- **Times:**
  - Backends return timezone-aware `datetime`s (UTC is fine).
  - Take times from the filesystem, not from snapshot folder names.
  - Convert to local time only in `labels.py`, with `astimezone()` per value so each date gets its own daylight-saving offset.
- **User-visible text:** translation is planned (see the design doc's Planned section). Keep menu texts and label patterns in `menu.py` and `labels.py`, as whole format strings with named fields (`"Today {time}"`), not concatenated pieces, so they can be wrapped for gettext later.
- **Scope** (see the non-goals in the design doc):
  - No adapters for individual snapshot tools (no parsing of btrbk or snapper configs).
  - No snapshot management, no mounting, no reading backup repositories directly.

## Adding a backend

1. Add `backends/<name>.py` with a class that has `name`, `probe(target) -> bool` and `versions(target) -> list[Version]`.
   - If its snapshots are folders, reuse `snapshot_dirs.Snapshot`, `directory_of` and `versions_in`.
   - If its versions are not readable paths, set `Version.materialize`.
2. Register it in `registry.FACTORIES`. Add it to `config.DEFAULT_BACKENDS` only if it is safe and cheap on every machine.
3. Take filesystem access as constructor parameters, as `BtrfsBackend(info=, stat=)` and `ZfsBackend(fs_type=, find_mount=, creation_times=)` do.
4. Test it on a real temporary folder tree with those parameters faked; see `tests/test_btrfs.py` and `tests/test_zfs.py`. Add a live test only if it skips itself when the filesystem is missing.
5. Update `README.md` ("How snapshots are found"), `docs/design.md` and `config.example.toml` if config changes.

## Before finishing a change

- `make test` passes.
- If Nautilus-facing code changed: smoke-test it with `/usr/bin/python3` by instantiating `NautilusVersionsExtension` and calling `get_file_items` with stub file objects (`get_uri_scheme`, `get_location`, `get_uri`). Or, with the user's OK, run `make install` and restart Nautilus.
- The README, the design doc and the config example still match the behaviour.
