# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 vram-split contributors
.PHONY: test test-ui lint type check install uninstall
# Core tests under uv (no PyGObject: GTK and logind tests are skipped, and reported with -rs).
test:
	uv run --with pytest --with pytest-cov pytest --cov=vram_split --cov-report=term-missing
# Full suite with GTK and logind tests; needs python3-gi and a display (CI uses xvfb-run).
test-ui:
	/usr/bin/python3 -m pytest
lint:
	uvx ruff check . helper/vram-split-helper && uvx ruff format --check . helper/vram-split-helper
type:
	uv run --with mypy --with pytest mypy
check: lint type test test-ui
install:
	./scripts/install.sh
uninstall:
	./scripts/uninstall.sh
