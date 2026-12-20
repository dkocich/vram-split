#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 vram-split contributors
# Install vram-split for the current user (no root). Uninstall with scripts/uninstall.sh.
# Environment: PREFIX (default ~/.local), PYTHON (default python3; must provide PyGObject).
set -euo pipefail

PREFIX="${PREFIX:-$HOME/.local}"
here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ID="$(sed -n 's/^APP_ID = "\(.*\)"/\1/p' "$here/src/vram_split/__init__.py")"
[[ "$ID" =~ ^[A-Za-z0-9._-]+$ ]] || { echo "invalid or missing APP_ID" >&2; exit 1; }

# Make PREFIX absolute (without resolving symlinks) and reject characters that
# would need quoting in the generated launcher / .desktop file.
case "$PREFIX" in /*) ;; *) PREFIX="$PWD/$PREFIX" ;; esac
safe='^[A-Za-z0-9._/+-]+$'
if ! [[ "$PREFIX" =~ $safe ]]; then
    echo "error: PREFIX '$PREFIX' contains characters other than A-Z a-z 0-9 . _ / + -" >&2
    exit 1
fi
share="$PREFIX/share/vram-split"

py="$(command -v "${PYTHON:-python3}" || true)"
case "$py" in /*|"") ;; *) py="$PWD/$py" ;; esac
if [ -n "$py" ] && ! [[ "$py" =~ $safe ]]; then
    echo "error: interpreter path '$py' contains unsupported characters" >&2
    exit 1
fi

# Only Ubuntu is supported; warn, do not block.
if ! grep -qs "^ID=ubuntu$" /etc/os-release; then
    echo "warning: only Ubuntu 24.04+ is supported; continuing anyway" >&2
fi

check='
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw
assert (Adw.get_major_version(), Adw.get_minor_version()) >= (1, 5), "libadwaita >= 1.5 required"
'
if [ -z "$py" ] || ! "$py" -I -c "$check" 2>/dev/null; then
    echo "error: need python3-gi, gir1.2-gtk-4.0 and gir1.2-adw-1 (libadwaita >= 1.5)" >&2
    echo "       (set PYTHON=/path/to/python3 to use a different interpreter)" >&2
    exit 1
fi

install -d "$share" "$PREFIX/bin" "$PREFIX/share/applications" "$PREFIX/share/icons/hicolor/scalable/apps"
rm -rf "$share/vram_split"
cp -r "$here/src/vram_split" "$share/vram_split"
find "$share/vram_split" -name __pycache__ -prune -exec rm -rf {} +

# Launcher: leave the cwd, ignore PYTHONPATH/user site and the cwd on sys.path (isolated mode),
# and add only the install directory.
cat > "$PREFIX/bin/vram-split" <<LAUNCHER
#!/bin/sh
cd / || exit 1
exec "$py" -I -c 'import sys; sys.path.insert(0, "$share"); from vram_split.app import main; sys.exit(main())' "\$@"
LAUNCHER
chmod 755 "$PREFIX/bin/vram-split"

sed "s|^Exec=.*|Exec=$PREFIX/bin/vram-split|" "$here/data/$ID.desktop" > "$PREFIX/share/applications/$ID.desktop"
install -m 644 "$here/data/$ID.svg" "$PREFIX/share/icons/hicolor/scalable/apps/$ID.svg"
install -D -m 644 "$here/data/$ID.metainfo.xml" "$PREFIX/share/metainfo/$ID.metainfo.xml"

command -v update-desktop-database >/dev/null && update-desktop-database "$PREFIX/share/applications" || true
# Refresh the shared icon cache only if one already exists (do not create one).
[ -f "$PREFIX/share/icons/hicolor/icon-theme.cache" ] && command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -q "$PREFIX/share/icons/hicolor" || true
echo "Installed to $PREFIX. Run: vram-split"
