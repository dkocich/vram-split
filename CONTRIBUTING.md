# Contributing

Small, focused changes are easiest to review. `make check` runs `ruff`, `mypy --strict` and the tests (core through `uv`, GTK tests with the system Python and a display).

- Pure logic goes in `core.py` (no GTK, no processes, paths injectable), D-Bus in `logind.py`, widgets in `app.py`.
- New behaviour needs a test, using the fake sysfs tree in `tests/conftest.py`. Tests never write the real `/sys`, never reboot (an autouse fixture blocks the bus, `pkexec` and `systemctl`).
- Design rules that are costly to reverse:
  - Never write EFI variables. The only firmware write is the one graphics-memory setting, done by the root helper, which validates the value against the firmware's own list itself (see [SECURITY.md](SECURITY.md)).
  - Reboots go through systemd-logind over D-Bus (`logind.py`), never `systemctl`, so the GTK main loop never blocks on a polkit prompt.
  - Ubuntu 24.04 or newer (libadwaita 1.5) is the only supported platform.
  - `APP_ID` in `src/vram_split/__init__.py` must stay stable: renaming it breaks existing installs.
- Wrap user-visible strings in `_()`. Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/). Add an entry under `[Unreleased]` in `CHANGELOG.md`.
- Contributions are licensed GPL-3.0-or-later, with no copyright assignment. New source files start with `# SPDX-License-Identifier: GPL-3.0-or-later` and `# Copyright (C) <year> vram-split contributors`; `tests/test_metadata.py` checks this.
- Bugs: use the issue template. Hardware reports: open a "Hardware report" issue or add a row to [docs/hardware.md](docs/hardware.md). Security: see [SECURITY.md](SECURITY.md).
