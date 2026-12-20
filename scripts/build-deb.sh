#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 vram-split contributors
# Build dist/vram-split_<version>_all.deb (system-wide install under /usr).
# Inside a git checkout the package is built from HEAD (`git archive`), never from the
# working tree, so uncommitted or untracked files cannot leak into it.
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
stage="$(mktemp -d)"
trap 'rm -rf "$stage"' EXIT

if [ "$(git -C "$here" rev-parse --show-toplevel 2>/dev/null)" = "$(cd "$here" && pwd -P)" ]; then
    if [ -n "$(git -C "$here" status --porcelain -- src data helper LICENSE CHANGELOG.md)" ]; then
        echo "warning: uncommitted changes are NOT included (building from HEAD)" >&2
    fi
    src="$stage/src-tree"
    mkdir -p "$src"
    git -C "$here" archive HEAD src data helper LICENSE CHANGELOG.md | tar -x -C "$src"
else
    # Release tarball without .git: use the tree as is (symlinks are rejected below).
    src="$here"
fi

# install and gzip follow symlinks, so reject them in every input before packaging.
if [ -n "$(find "$src/src" "$src/data" "$src/helper" "$src/LICENSE" "$src/CHANGELOG.md" -type l)" ]; then
    echo "error: refusing to package symlinked inputs:" >&2
    find "$src/src" "$src/data" "$src/helper" "$src/LICENSE" "$src/CHANGELOG.md" -type l >&2
    exit 1
fi

ID="$(sed -n 's/^APP_ID = "\(.*\)"/\1/p' "$src/src/vram_split/__init__.py")"
[[ "$ID" =~ ^[A-Za-z0-9._-]+$ ]] || { echo "invalid or missing APP_ID" >&2; exit 1; }
version="$(sed -n 's/^__version__ = "\(.*\)"/\1/p' "$src/src/vram_split/__init__.py")"
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "invalid or missing version" >&2; exit 1; }

root="$stage/vram-split_${version}_all"
install -d "$root/DEBIAN" "$root/usr/lib/vram-split" "$root/usr/bin" \
    "$root/usr/share/applications" "$root/usr/share/icons/hicolor/scalable/apps" \
    "$root/usr/share/metainfo" "$root/usr/share/doc/vram-split" \
    "$root/usr/share/polkit-1/actions"
cp -r "$src/src/vram_split" "$root/usr/lib/vram-split/vram_split"
find "$root/usr/lib/vram-split" -name __pycache__ -prune -exec rm -rf {} +

cat > "$root/usr/bin/vram-split" <<'LAUNCHER'
#!/bin/sh
cd / || exit 1
exec /usr/bin/python3 -I -c 'import sys; sys.path.insert(0, "/usr/lib/vram-split"); from vram_split.app import main; sys.exit(main())' "$@"
LAUNCHER
chmod 755 "$root/usr/bin/vram-split"

install -m 644 "$src/data/$ID.desktop" "$root/usr/share/applications/$ID.desktop"
install -m 644 "$src/data/$ID.svg" "$root/usr/share/icons/hicolor/scalable/apps/$ID.svg"
install -m 644 "$src/data/$ID.metainfo.xml" "$root/usr/share/metainfo/$ID.metainfo.xml"
install -m 644 "$src/data/$ID.policy" "$root/usr/share/polkit-1/actions/$ID.policy"
# Root-owned, not writable by anyone else: pkexec runs this exact path as root.
install -m 755 "$src/helper/vram-split-helper" "$root/usr/lib/vram-split/vram-split-helper"
install -m 644 "$src/data/copyright" "$root/usr/share/doc/vram-split/copyright"
gzip -9n -c "$src/CHANGELOG.md" > "$root/usr/share/doc/vram-split/changelog.gz"
chmod 644 "$root/usr/share/doc/vram-split/changelog.gz"
chmod 755 "$root" "$root/DEBIAN"
chmod -R u=rwX,go=rX "$root/usr"

if [ -n "$(find "$root" -type l)" ]; then
    echo "error: refusing to package symlinks:" >&2
    find "$root" -type l >&2
    exit 1
fi

cat > "$root/DEBIAN/control" <<CONTROL
Package: vram-split
Version: $version
Section: utils
Priority: optional
Architecture: all
Depends: python3 (>= 3.10), python3-gi, gir1.2-gtk-4.0, gir1.2-adw-1 (>= 1.5), pkexec
Maintainer: dkocich <info@dkit.cz>
Homepage: https://github.com/dkocich/vram-split
Description: Show and change the AMD iGPU memory split
 Shows dedicated VRAM, shared GPU memory (GTT) and system RAM. On firmware that
 exposes the kernel's firmware-attributes interface it can also change the BIOS
 dedicated graphics memory size (after polkit authentication, applied on the
 next reboot), and it can reboot into firmware setup.
CONTROL

install -d "$here/dist"
dpkg-deb --root-owner-group --build "$root" "$here/dist/vram-split_${version}_all.deb" >/dev/null
echo "Built dist/vram-split_${version}_all.deb"
