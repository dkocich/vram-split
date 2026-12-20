# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 vram-split contributors
from __future__ import annotations

import os

# Belt and braces: even if every monkeypatch below were bypassed, the system bus
# address points nowhere, so no test can reach the real logind. Set before any
# Gio/GLib use (this module is imported first by pytest).
os.environ["DBUS_SYSTEM_BUS_ADDRESS"] = "unix:path=/nonexistent/vram-split-test-bus"

from pathlib import Path

import pytest


@pytest.fixture
def make_card(tmp_path: Path):
    """Build a fake /sys/class/drm tree. Returns a callable that adds one card."""
    root = tmp_path / "drm"
    root.mkdir()

    def _make(
        name: str = "card1",
        *,
        vram_total: int | str | None = 16 * 1024**3,
        vram_used: int | str | None = 1024**3,
        gtt_total: int | str | None = 48 * 1024**3,
        gtt_used: int | str | None = 2 * 1024**3,
        vendor: str | None = "0x1002",
        slot: str | None = "0000:c3:00.0",
    ) -> Path:
        dev = root / name / "device"
        dev.mkdir(parents=True)
        files = {
            "mem_info_vram_total": vram_total,
            "mem_info_vram_used": vram_used,
            "mem_info_gtt_total": gtt_total,
            "mem_info_gtt_used": gtt_used,
            "vendor": vendor,
        }
        for fname, value in files.items():
            if value is not None:
                (dev / fname).write_text(f"{value}\n")
        if slot is not None:
            (dev / "uevent").write_text(f"DRIVER=amdgpu\nPCI_SLOT_NAME={slot}\n")
        return root

    return _make


BLOCKED_COMMANDS = frozenset(
    [
        "systemctl",
        "loginctl",
        "busctl",
        "gdbus",
        "dbus-send",
        "reboot",
        "shutdown",
        "poweroff",
        "halt",
        "env",
        "sh",
        "bash",
        "dash",
        "sudo",
        "pkexec",
    ]
)


@pytest.fixture(autouse=True)
def _forbid_real_reboot(monkeypatch: pytest.MonkeyPatch) -> None:
    """Safety net: no test may ever reach a real reboot.

    The app no longer spawns processes for this, but both paths are blocked anyway:
    ``systemctl`` through ``subprocess`` (``run`` and ``Popen``) and the logind system
    bus (``vram_split.logind.system_bus``). ``logind`` is only patched when PyGObject
    is installed; it is looked up as a module attribute at call time, so the patch
    always takes effect.
    """
    import subprocess

    real_popen = subprocess.Popen

    def guarded_popen(args, *a, **k):
        argv = args if isinstance(args, (list, tuple)) else str(args).split()
        if argv and os.path.basename(str(argv[0])) in BLOCKED_COMMANDS:
            raise AssertionError(f"test tried to run {list(argv)!r}")
        return real_popen(args, *a, **k)

    monkeypatch.setattr(subprocess, "Popen", guarded_popen)

    def blocked_system(command):
        raise AssertionError(f"test tried os.system({command!r})")

    monkeypatch.setattr(os, "system", blocked_system)

    # The BIOS-write path runs a root helper through pkexec; no test may start it.
    from vram_split import privileged

    def blocked_spawn(argv, on_exit):
        raise AssertionError(f"test tried to spawn {list(argv)!r}")

    monkeypatch.setattr(privileged, "_spawn", blocked_spawn)

    try:
        from vram_split import logind
    except ImportError:  # no PyGObject: nothing can reach the bus
        return

    def blocked_bus():
        raise AssertionError("test tried to open the system bus")

    monkeypatch.setattr(logind, "system_bus", blocked_bus)


@pytest.fixture
def make_firmware(tmp_path: Path):
    """Build a fake /sys/class/firmware-attributes tree with one graphics-memory attribute."""
    root = tmp_path / "fw"

    def _make(
        *,
        current: str = "16 GB",
        possible: str = "512 MB;4 GB;8 GB;16 GB;32 GB;48 GB",
        kind: str = "enumeration",
        display_name: str = "Dedicated Graphics Memory",
        admin_password: bool = False,
        enhanced_auth: bool = False,
        pending_reboot: str | None = "0",
    ) -> Path:
        attr = root / "hp-bioscfg" / "attributes" / display_name
        attr.mkdir(parents=True)
        (attr / "display_name").write_text(display_name + "\n")
        (attr / "type").write_text(kind + "\n")
        (attr / "possible_values").write_text(possible + "\n")
        (attr / "current_value").write_text(current + "\n")
        if pending_reboot is not None:
            (root / "hp-bioscfg" / "attributes" / "pending_reboot").write_text(
                pending_reboot + "\n"
            )
        auth = root / "hp-bioscfg" / "authentication"
        for name, role, enabled in (
            ("Setup Password", "bios-admin", admin_password),
            ("Power-On Password", "power-on", False),
            ("SPM", "enhanced-bios-auth", enhanced_auth),
        ):
            entry = auth / name
            entry.mkdir(parents=True)
            (entry / "role").write_text(role + "\n")
            (entry / "is_enabled").write_text(("1" if enabled else "0") + "\n")
        return root

    return _make
