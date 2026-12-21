# Contributing

- [docs/design.md](docs/design.md) explains the design and the reasons behind it.
- [AGENTS.md](AGENTS.md) has the code layout and the rules every change follows, whether a person or a coding agent makes it. The main rules: no root, fast right-clicks, never break the context menu.

## Setup

There are no pip dependencies. The Nautilus bindings need the system Python:

```sh
sudo apt install python3-nautilus     # Debian/Ubuntu
sudo dnf install nautilus-python      # Fedora
```

## Commands

```sh
make test                              # all tests with /usr/bin/python3 (TESTFLAGS=-v lists skips)
make install && nautilus -q            # try it; nautilus -q closes all Nautilus windows
make uninstall
NAUTILUS_VERSIONS_DEBUG=1 nautilus     # log every lookup with its duration
```

Tests use stdlib `unittest`. Any Python 3.11+ works; without `python3-nautilus`, the loader tests skip.

## CI

[.github/workflows/ci.yml](.github/workflows/ci.yml) runs two kinds of job:
- the tests on Python 3.11–3.13;
- "Real btrfs", "Real zfs", "Real restic", "Real borg" and "Real git", on the GitHub runner VM. There, [.github/scripts/](.github/scripts/) creates the filesystem, writes files and takes snapshots between changes, as root (restic and borg: back up between changes and run `restic mount` or `borg mount`; git: commits between changes and builds a 10,000-commit history; both as the runner user). Then every test runs as the normal user, including [tests/test_live_fs.py](tests/test_live_fs.py).

The setup scripts need root and change the machine, so don't run them locally: push and watch the jobs instead. If you change the scenario, update the script and the live tests together.

## Translations

- **Fix a translation:** edit `nautilus_versions_lib/po/<lang>.po`. The current ones are machine translations, so native speakers' corrections are welcome.
- **Add a language:** copy `nautilus_versions_lib/po/nautilus-versions.pot` to `<lang>.po` (e.g. `pt_BR.po`), set `Language:` and fill in every `msgstr`.
- **Add a user-visible string:** wrap it in `i18n._("…")` as a whole phrase, add it to the `.pot`, and translate it in every `.po`. `tests/test_i18n.py` fails until all of that is done.
- **Date wording** comes from Nautilus's own translations, so don't translate it here.

## Adding a snapshot source

See "Adding a backend" in [AGENTS.md](AGENTS.md#adding-a-backend) and "Extension points" in the [design doc](docs/design.md#extension-points). In short: write a class with `probe(target)` and `versions(target)` in `nautilus_versions_lib/backends/`, register it in `registry.FACTORIES`, and test it with faked filesystem calls on a real temporary folder.

## Before a pull request

- `make test` passes.
- The README, the design doc and `config.example.toml` still match the behaviour.
