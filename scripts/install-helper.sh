#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 vram-split contributors
# Install (or remove) the root helper and polkit policy that let vram-split change the
# BIOS dedicated-graphics-memory size. Needs root; the .deb package does the same job.
#
#   sudo scripts/install-helper.sh            install
#   sudo scripts/install-helper.sh --remove   uninstall
#
# The helper is root-owned and not writable by anyone else, because pkexec runs it as root.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
ID="$(sed -n 's/^APP_ID = "\(.*\)"/\1/p' "$here/src/vram_split/__init__.py")"
[[ "$ID" =~ ^[A-Za-z0-9._-]+$ ]] || { echo "invalid or missing APP_ID" >&2; exit 1; }

LIBDIR=/usr/lib/vram-split
POLICY="/usr/share/polkit-1/actions/$ID.policy"

if [ "$(id -u)" -ne 0 ]; then
    echo "error: run as root (sudo $0 $*)" >&2
    exit 1
fi

if [ "${1:-}" = "--remove" ]; then
    rm -f "$LIBDIR/vram-split-helper" "$POLICY"
    rmdir "$LIBDIR" 2>/dev/null || true
    echo "Removed the root helper and polkit policy."
    exit 0
fi

[ $# -eq 0 ] || { echo "usage: $0 [--remove]" >&2; exit 2; }
[ ! -L "$here/helper/vram-split-helper" ] && [ ! -L "$here/data/$ID.policy" ] ||
    { echo "error: refusing symlinked inputs" >&2; exit 1; }
command -v pkexec >/dev/null || { echo "error: pkexec not found (apt install pkexec)" >&2; exit 1; }

install -d -m 755 -o root -g root "$LIBDIR"
install -m 755 -o root -g root "$here/helper/vram-split-helper" "$LIBDIR/vram-split-helper"
install -m 644 -o root -g root "$here/data/$ID.policy" "$POLICY"
echo "Installed $LIBDIR/vram-split-helper and $POLICY."
echo "Changing the size now asks for an administrator password (polkit)."
