#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 vram-split contributors
# Remove everything scripts/install.sh created.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ID="$(sed -n 's/^APP_ID = "\(.*\)"/\1/p' "$here/src/vram_split/__init__.py")"
[[ "$ID" =~ ^[A-Za-z0-9._-]+$ ]] || { echo "invalid or missing APP_ID" >&2; exit 1; }

PREFIX="${PREFIX:-$HOME/.local}"
case "$PREFIX" in /*) ;; *) PREFIX="$PWD/$PREFIX" ;; esac

rm -rf "$PREFIX/share/vram-split"
rm -f "$PREFIX/bin/vram-split" \
      "$PREFIX/share/applications/$ID.desktop" \
      "$PREFIX/share/icons/hicolor/scalable/apps/$ID.svg" \
      "$PREFIX/share/metainfo/$ID.metainfo.xml"
command -v update-desktop-database >/dev/null && update-desktop-database "$PREFIX/share/applications" || true
# Refresh the shared icon cache only if one already exists (do not create one).
[ -f "$PREFIX/share/icons/hicolor/icon-theme.cache" ] && command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -q "$PREFIX/share/icons/hicolor" || true
echo "Removed vram-split from $PREFIX."
if [ -e /usr/lib/vram-split/vram-split-helper ]; then
  echo "The root helper and polkit policy are still installed: sudo $here/scripts/install-helper.sh --remove"
fi
echo "A BIOS graphics-memory size you changed stays as it is; restore it in BIOS setup if you want the old size."
