# Changelog

Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/). Versioning: [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.1.0] - 2026-12-20

First release.

### Added
- Window showing dedicated VRAM, shared GPU memory (GTT) and system RAM, refreshed every 2 seconds.
- Change the BIOS dedicated graphics-memory size from the app where the kernel exposes it through `/sys/class/firmware-attributes` (confirmed on an HP ZBook Ultra G1a with `hp-bioscfg`): size picker, switch back to the previous size, pending-reboot notice and a reboot button. A polkit-gated root helper does the write; it accepts only values from the firmware's own list and refuses when a BIOS password is set.
- Reboot through systemd-logind, optionally into firmware setup.
- Per-user install, root-helper install, `.deb` build, desktop entry, icon and AppStream metadata.
- Ubuntu 24.04 LTS and newer (developed and tested on 26.04). GPL-3.0-or-later.
