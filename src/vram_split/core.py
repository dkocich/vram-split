# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 vram-split contributors
"""Pure logic: read GPU / RAM memory figures from sysfs and procfs.

Nothing here imports GTK, and every path is injectable so tests can point at a
fake filesystem tree. It never writes to the system; the only write is the small "previous
value" note in the user's own XDG state directory.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

GIB = 1024**3
AMD_PCI_VENDOR = 0x1002

DRM_ROOT = Path("/sys/class/drm")
MEMINFO_PATH = Path("/proc/meminfo")
FIRMWARE_ATTRIBUTES_ROOT = Path("/sys/class/firmware-attributes")


@dataclass(frozen=True)
class GpuMemory:
    """Memory figures for one AMD GPU, in bytes. ``None`` means unreadable."""

    card: str
    pci_slot: str | None
    vram_total: int
    vram_used: int | None
    gtt_total: int | None
    gtt_used: int | None


@dataclass(frozen=True)
class SystemMemory:
    """System RAM as the OS sees it, in bytes."""

    total: int
    available: int

    @property
    def used(self) -> int:
        return max(self.total - self.available, 0)


def read_int(path: Path) -> int | None:
    """Read a single decimal integer from ``path``; ``None`` if absent or malformed."""
    try:
        return int(path.read_text().strip())
    except (OSError, ValueError):
        return None


def _read_pci_slot(device_dir: Path) -> str | None:
    try:
        for line in (device_dir / "uevent").read_bytes().decode("utf-8", "replace").splitlines():
            if line.startswith("PCI_SLOT_NAME="):
                return line.split("=", 1)[1].strip() or None
    except (OSError, ValueError):
        pass
    return None


def _is_amd(device_dir: Path) -> bool:
    """True unless the PCI vendor file exists and names a non-AMD vendor."""
    try:
        return int((device_dir / "vendor").read_text().strip(), 16) == AMD_PCI_VENDOR
    except FileNotFoundError:
        return True  # mem_info_vram_total only exists on amdgpu anyway
    except (OSError, ValueError):
        return False


def find_gpus(drm_root: Path = DRM_ROOT) -> list[GpuMemory]:
    """Return every AMD GPU that exposes ``mem_info_vram_total``, sorted by card name."""
    gpus: list[GpuMemory] = []
    try:
        cards = sorted(drm_root.glob("card[0-9]*"))
    except OSError:
        return gpus
    for card in cards:
        if "-" in card.name:  # skip connector nodes such as card1-DP-1
            continue
        dev = card / "device"
        vram_total = read_int(dev / "mem_info_vram_total")
        if vram_total is None or not _is_amd(dev):
            continue
        gpus.append(
            GpuMemory(
                card=card.name,
                pci_slot=_read_pci_slot(dev),
                vram_total=vram_total,
                vram_used=read_int(dev / "mem_info_vram_used"),
                gtt_total=read_int(dev / "mem_info_gtt_total"),
                gtt_used=read_int(dev / "mem_info_gtt_used"),
            )
        )
    return gpus


def parse_meminfo(text: str) -> dict[str, int]:
    """Parse ``/proc/meminfo`` text into bytes. Malformed lines are skipped."""
    out: dict[str, int] = {}
    for line in text.splitlines():
        key, sep, rest = line.partition(":")
        if not sep:
            continue
        parts = rest.split()
        if not parts:
            continue
        try:
            value = int(parts[0])
        except ValueError:
            continue
        multiplier = 1024 if len(parts) > 1 and parts[1].lower() == "kb" else 1
        out[key.strip()] = value * multiplier
    return out


def read_system_memory(path: Path = MEMINFO_PATH) -> SystemMemory | None:
    """Read RAM totals; ``None`` if the file is unreadable or lacks the keys."""
    try:
        info = parse_meminfo(path.read_bytes().decode("utf-8", errors="replace"))
    except (OSError, ValueError):
        return None
    if "MemTotal" not in info:
        return None
    total = info["MemTotal"]
    available = info.get("MemAvailable", info.get("MemFree", 0))
    return SystemMemory(total=total, available=min(available, total))


MIB = 1024**2


def format_size(value: int | None) -> str:
    """Format bytes for display: ``?`` if unknown, MiB below 1 GiB, else GiB."""
    if value is None:
        return "?"
    if value < GIB:
        return f"{value / MIB:.0f} MiB"
    return f"{value / GIB:.1f} GiB"


def fraction(used: int | None, total: int | None) -> float:
    """Used/total clamped to [0, 1]; 0.0 when either is unknown or total is 0."""
    if used is None or not total:
        return 0.0
    return min(max(used / total, 0.0), 1.0)


FirmwareRebootState = Literal["ready", "unsupported", "unknown"]


def firmware_reboot_state(can: str | None) -> FirmwareRebootState:
    """Map logind's ``CanRebootToFirmwareSetup`` answer to a UI state.

    ``yes`` and ``challenge`` (needs authentication) are usable. ``no`` and ``na``
    mean the firmware or logind cannot do it. ``None`` or anything else means logind
    could not be asked.
    """
    if can in ("yes", "challenge"):
        return "ready"
    if can in ("no", "na"):
        return "unsupported"
    return "unknown"


@dataclass(frozen=True)
class FirmwareAttribute:
    """A BIOS setting from /sys/class/firmware-attributes (written only by the root helper)."""

    name: str
    current_value: str
    possible_values: tuple[str, ...]
    # Directory name under .../attributes/. The root helper is told this name and refuses to
    # write unless it is the one attribute it selects itself, so the two sides cannot disagree.
    directory: str = field(default="", compare=False)


_GRAPHICS_MEMORY_HINTS = ("graphics memory", "frame buffer", "video memory")


_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u061c\u200b-\u200f\u2028-\u202e\u2066-\u2069\ufeff]")


def _read_text(path: Path) -> str | None:
    try:
        text = path.read_bytes().decode("utf-8", errors="replace")
    except OSError:
        return None
    return _CONTROL.sub("", text).strip() or None


_SIZE_RE = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*([KMGT])i?B?\s*$", re.IGNORECASE | re.ASCII)
_SIZE_UNITS = {"K": 1024, "M": 1024**2, "G": 1024**3, "T": 1024**4}


def parse_size_bytes(text: str) -> int | None:
    """Parse BIOS-style sizes such as ``512 MB`` or ``16 GB`` (binary units) into bytes."""
    match = _SIZE_RE.match(text)
    if match is None:
        return None
    return int(float(match.group(1)) * _SIZE_UNITS[match.group(2).upper()])


def _graphics_memory_candidates(root: Path) -> list[FirmwareAttribute]:
    """Every attribute that looks like a graphics-memory *size* setting.

    The root helper applies the same rule (``helper/vram-split-helper``, ``candidates``);
    ``tests/test_helper.py`` keeps the two in agreement. An attribute qualifies only if its
    name contains a graphics-memory hint, it is an ``enumeration`` with a ``current_value``,
    and every possible value parses as a size.
    """
    try:
        attr_dirs = sorted(root.glob("*/attributes/*"))
    except OSError:
        return []
    found: list[FirmwareAttribute] = []
    for attr in attr_dirs:
        fallback = _CONTROL.sub("", attr.name.encode("utf-8", "replace").decode("utf-8", "replace"))
        name = _read_text(attr / "display_name") or fallback
        if not any(hint in name.lower() for hint in _GRAPHICS_MEMORY_HINTS):
            continue
        if _read_text(attr / "type") != "enumeration":
            continue
        current = _read_text(attr / "current_value")
        if not current:
            continue
        possible = _read_text(attr / "possible_values") or ""
        values = tuple(v for v in (p.strip() for p in possible.split(";")) if v)
        if not values or any(parse_size_bytes(v) is None for v in values):
            continue
        found.append(
            FirmwareAttribute(
                name=name, current_value=current, possible_values=values, directory=attr.name
            )
        )
    return found


def find_graphics_memory_attribute(
    root: Path = FIRMWARE_ATTRIBUTES_ROOT,
) -> FirmwareAttribute | None:
    """Find the BIOS carve-out setting if the kernel exposes it (for example hp-bioscfg).

    Returns ``None`` when the interface or setting does not exist, and also when more than
    one attribute qualifies: guessing between them could change the wrong setting.
    """
    found = _graphics_memory_candidates(root)
    return found[0] if len(found) == 1 else None


def read_pending_reboot(root: Path = FIRMWARE_ATTRIBUTES_ROOT) -> bool:
    """True if any firmware-attributes provider reports a BIOS change awaiting reboot."""
    try:
        files = sorted(root.glob("*/attributes/pending_reboot"))
    except OSError:
        return False
    return any(_read_text(f) == "1" for f in files)


_PENDING_TOLERANCE = 128 * 1024**2  # firmware reserves/reports a little less than the label


LOW_RAM_BYTES = 8 * GIB


def ram_left_after(mem_total: int, vram_total: int, new_size: str) -> tuple[int, int] | None:
    """``(RAM Linux will see after the change, estimated installed RAM)``, or None.

    Installed RAM is estimated as what the OS sees now plus the running carve-out.
    """
    new = parse_size_bytes(new_size)
    if new is None:
        return None
    installed = mem_total + vram_total
    return max(installed - new, 0), installed


def change_pending(
    attribute: FirmwareAttribute | None,
    vram_total: int | None,
    pending_flag: bool,
) -> bool:
    """True when a BIOS change is saved but the running system has not applied it yet.

    The running size is the best evidence: when it matches the BIOS value nothing is
    pending, whatever the kernel flag says (it stays set until the next reboot). The flag
    is only used when the sizes cannot be compared.
    """
    wanted = parse_size_bytes(attribute.current_value) if attribute is not None else None
    if wanted is not None and vram_total is not None:
        return abs(wanted - vram_total) > min(_PENDING_TOLERANCE, wanted // 8)
    return pending_flag


STATE_FILE_NAME = "previous-graphics-memory"


def default_state_dir() -> Path:
    """``$XDG_STATE_HOME/vram-split`` (``~/.local/state/vram-split`` by default)."""
    base = os.environ.get("XDG_STATE_HOME")
    root = Path(base) if base and os.path.isabs(base) else Path.home() / ".local" / "state"
    return root / "vram-split"


def load_previous_value(state_dir: Path | None = None) -> str | None:
    """The BIOS value that was active before the last change made with this app."""
    return _read_text((state_dir or default_state_dir()) / STATE_FILE_NAME)


def save_previous_value(value: str, state_dir: Path | None = None) -> None:
    """Remember ``value`` so the user can switch back. Best effort; never raises."""
    directory = state_dir or default_state_dir()
    try:
        directory.mkdir(parents=True, exist_ok=True)
        (directory / STATE_FILE_NAME).write_text(value + "\n", encoding="utf-8")
    except OSError:
        pass
