# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 vram-split contributors
from __future__ import annotations

from pathlib import Path

import pytest

from vram_split import core

GIB = 1024**3


def test_find_gpus_reads_all_fields(make_card):
    root = make_card()
    (gpu,) = core.find_gpus(root)
    assert gpu.card == "card1"
    assert gpu.pci_slot == "0000:c3:00.0"
    assert gpu.vram_total == 16 * GIB
    assert gpu.vram_used == GIB
    assert gpu.gtt_total == 48 * GIB
    assert gpu.gtt_used == 2 * GIB


def test_find_gpus_missing_root(tmp_path):
    assert core.find_gpus(tmp_path / "nope") == []


def test_find_gpus_skips_non_amd_vendor(make_card):
    root = make_card(vendor="0x10de")
    assert core.find_gpus(root) == []


def test_find_gpus_accepts_missing_vendor_file(make_card):
    root = make_card(vendor=None)
    assert len(core.find_gpus(root)) == 1


def test_find_gpus_rejects_garbage_vendor(make_card):
    root = make_card(vendor="zzz")
    assert core.find_gpus(root) == []


def test_find_gpus_skips_cards_without_vram_info(make_card):
    root = make_card(vram_total=None)
    assert core.find_gpus(root) == []


def test_find_gpus_skips_connector_nodes(make_card):
    root = make_card("card1")
    (root / "card1-DP-1").mkdir()
    assert [g.card for g in core.find_gpus(root)] == ["card1"]


def test_find_gpus_multiple_sorted(make_card):
    make_card("card2")
    root = make_card("card0", vram_total=8 * GIB)
    assert [g.card for g in core.find_gpus(root)] == ["card0", "card2"]


def test_find_gpus_tolerates_malformed_values(make_card):
    root = make_card(vram_used="not-a-number", gtt_total="")
    (gpu,) = core.find_gpus(root)
    assert gpu.vram_used is None
    assert gpu.gtt_total is None


def test_find_gpus_no_uevent(make_card):
    root = make_card(slot=None)
    assert core.find_gpus(root)[0].pci_slot is None


def test_parse_meminfo_basic():
    text = "MemTotal:       65536 kB\nMemAvailable:   1024 kB\nHugePages_Total:       0\n"
    info = core.parse_meminfo(text)
    assert info["MemTotal"] == 65536 * 1024
    assert info["MemAvailable"] == 1024 * 1024
    assert info["HugePages_Total"] == 0


def test_parse_meminfo_skips_junk():
    info = core.parse_meminfo("garbage\nKey:\nBad: abc kB\nGood: 2 kB\n")
    assert info == {"Good": 2048}


def test_read_system_memory(tmp_path):
    f = tmp_path / "meminfo"
    f.write_text("MemTotal: 1000 kB\nMemAvailable: 400 kB\n")
    mem = core.read_system_memory(f)
    assert mem is not None
    assert mem.total == 1000 * 1024
    assert mem.used == 600 * 1024


def test_read_system_memory_falls_back_to_memfree(tmp_path):
    f = tmp_path / "meminfo"
    f.write_text("MemTotal: 1000 kB\nMemFree: 100 kB\n")
    mem = core.read_system_memory(f)
    assert mem is not None
    assert mem.available == 100 * 1024


def test_read_system_memory_clamps_available(tmp_path):
    f = tmp_path / "meminfo"
    f.write_text("MemTotal: 100 kB\nMemAvailable: 900 kB\n")
    mem = core.read_system_memory(f)
    assert mem is not None
    assert mem.used == 0


def test_read_system_memory_missing_or_incomplete(tmp_path):
    assert core.read_system_memory(tmp_path / "absent") is None
    f = tmp_path / "meminfo"
    f.write_text("Buffers: 1 kB\n")
    assert core.read_system_memory(f) is None


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, "?"),
        (0, "0 MiB"),
        (512 * 1024**2, "512 MiB"),
        (GIB - 1, "1024 MiB"),
        (GIB, "1.0 GiB"),
        (int(1.6 * GIB), "1.6 GiB"),
    ],
)
def test_format_size(value, expected):
    assert core.format_size(value) == expected


@pytest.mark.parametrize(
    ("used", "total", "expected"),
    [(None, 10, 0.0), (5, None, 0.0), (5, 0, 0.0), (5, 10, 0.5), (20, 10, 1.0), (-1, 10, 0.0)],
)
def test_fraction(used, total, expected):
    assert core.fraction(used, total) == expected


@pytest.mark.parametrize(
    ("can", "state"),
    [
        ("yes", "ready"),
        ("challenge", "ready"),
        ("no", "unsupported"),
        ("na", "unsupported"),
        (None, "unknown"),
        ("surprise", "unknown"),
    ],
)
def test_firmware_reboot_state(can, state):
    assert core.firmware_reboot_state(can) == state


def _attr(
    root: Path, dirname: str, display=None, current=None, possible=None, kind="enumeration"
) -> None:
    d = root / "hp-bioscfg" / "attributes" / dirname
    d.mkdir(parents=True)
    for fname, value in (
        ("type", kind),
        ("display_name", display),
        ("current_value", current),
        ("possible_values", possible),
    ):
        if value is not None:
            (d / fname).write_text(value + "\n")


def test_graphics_memory_attribute_found(tmp_path):
    _attr(tmp_path, "AMD Core Performance Boost", "AMD Core Performance Boost", "Enable")
    _attr(
        tmp_path,
        "Dedicated Graphics Memory",
        "Dedicated Graphics Memory",
        "16 GB",
        "512 MB;4 GB;16 GB",
    )
    attr = core.find_graphics_memory_attribute(tmp_path)
    assert attr == core.FirmwareAttribute(
        "Dedicated Graphics Memory", "16 GB", ("512 MB", "4 GB", "16 GB")
    )


def test_graphics_memory_attribute_falls_back_to_dir_name(tmp_path):
    _attr(tmp_path, "UMA Frame Buffer Size", None, "2G", "2G;4G")
    attr = core.find_graphics_memory_attribute(tmp_path)
    assert attr is not None
    assert attr.name == "UMA Frame Buffer Size"
    assert attr.possible_values == ("2G", "4G")


def test_graphics_memory_attribute_absent(tmp_path):
    assert core.find_graphics_memory_attribute(tmp_path / "missing") is None
    _attr(tmp_path, "Other", "Other", "x")
    assert core.find_graphics_memory_attribute(tmp_path) is None


def test_graphics_memory_attribute_without_value(tmp_path):
    _attr(tmp_path, "Dedicated Graphics Memory", "Dedicated Graphics Memory", None)
    assert core.find_graphics_memory_attribute(tmp_path) is None


def test_core_never_writes(make_card):
    root = make_card()
    before = sorted(p.stat().st_mtime_ns for p in root.rglob("*") if p.is_file())
    core.find_gpus(root)
    after = sorted(p.stat().st_mtime_ns for p in root.rglob("*") if p.is_file())
    assert before == after


def test_core_has_no_process_or_gtk_imports():
    src = Path(core.__file__).read_text()
    for forbidden in ("subprocess", "import gi", "gi.repository"):
        assert forbidden not in src


def test_firmware_attribute_survives_bad_encoding_and_control_chars(tmp_path):
    d = tmp_path / "x" / "attributes" / "Dedicated Graphics Memory"
    d.mkdir(parents=True)
    (d / "display_name").write_bytes(b"Dedicated Graphics Memory\xff\x1b[31m\xe2\x80\xae")
    (d / "current_value").write_bytes(b"16\x00 GB\n")
    (d / "type").write_text("enumeration\n")
    (d / "possible_values").write_text("512 MB;16 GB\n")
    attr = core.find_graphics_memory_attribute(tmp_path)
    assert attr is not None
    assert "\x1b" not in attr.name
    assert "‮" not in attr.name
    assert attr.current_value == "16 GB"


def test_non_utf8_sysfs_text_does_not_crash(tmp_path, make_card):
    root = make_card()
    (root / "card1" / "device" / "uevent").write_bytes(b"PCI_SLOT_NAME=\xff\xfe\n")
    assert core.find_gpus(root)[0].card == "card1"
    meminfo = tmp_path / "meminfo"
    meminfo.write_bytes(b"MemTotal: 1 kB\n\xff\xfe\n")
    assert core.read_system_memory(meminfo) is not None


def test_firmware_attribute_dir_name_is_sanitised(tmp_path):
    d = tmp_path / "x" / "attributes" / "Graphics Memory​\x1b"
    d.mkdir(parents=True)
    (d / "current_value").write_text("8 GB")
    (d / "type").write_text("enumeration")
    (d / "possible_values").write_text("8 GB;16 GB")
    attr = core.find_graphics_memory_attribute(tmp_path)
    assert attr is not None
    assert attr.name == "Graphics Memory"


# --- BIOS write support helpers -------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("512 MB", 512 * 1024**2),
        ("16 GB", 16 * 1024**3),
        ("16GB", 16 * 1024**3),
        ("1.5 GiB", int(1.5 * 1024**3)),
        ("48 gb", 48 * 1024**3),
        ("auto", None),
        ("", None),
        ("-4 GB", None),
        ("16 XB", None),
    ],
)
def test_parse_size_bytes(text: str, expected: int | None) -> None:
    assert core.parse_size_bytes(text) == expected


def test_read_pending_reboot(make_firmware) -> None:
    assert core.read_pending_reboot(make_firmware(pending_reboot="0")) is False


def test_read_pending_reboot_set(make_firmware) -> None:
    assert core.read_pending_reboot(make_firmware(pending_reboot="1")) is True


def test_read_pending_reboot_missing(tmp_path: Path) -> None:
    assert core.read_pending_reboot(tmp_path / "nothing") is False


def _bios_attr(value: str) -> core.FirmwareAttribute:
    return core.FirmwareAttribute("Dedicated Graphics Memory", value, ("512 MB", "16 GB"))


def test_change_pending_when_bios_differs_from_running() -> None:
    assert core.change_pending(_bios_attr("512 MB"), 16 * 1024**3, False) is True


def test_change_not_pending_when_equal() -> None:
    assert core.change_pending(_bios_attr("16 GB"), 16 * 1024**3, False) is False


def test_kernel_flag_is_ignored_when_running_size_matches() -> None:
    # The flag stays set until the next reboot, even after switching back to the running size.
    assert core.change_pending(_bios_attr("16 GB"), 16 * 1024**3, True) is False


def test_kernel_flag_used_when_sizes_cannot_be_compared() -> None:
    assert core.change_pending(_bios_attr("16 GB"), None, True) is True
    assert core.change_pending(None, 16 * 1024**3, True) is True
    assert core.change_pending(_bios_attr("auto"), 16 * 1024**3, True) is True


def test_small_reporting_difference_is_not_a_pending_change() -> None:
    assert core.change_pending(_bios_attr("16 GB"), 16 * 1024**3 - 64 * 1024**2, False) is False
    assert core.change_pending(_bios_attr("512 MB"), 16 * 1024**3, False) is True


def test_ambiguous_graphics_attributes_are_refused(tmp_path):
    _attr(tmp_path, "Dedicated Graphics Memory", "Dedicated Graphics Memory", "16 GB", "4 GB;16 GB")
    _attr(tmp_path, "Shared Graphics Memory", "Shared Graphics Memory", "4 GB", "4 GB;8 GB")
    assert core.find_graphics_memory_attribute(tmp_path) is None


def test_non_size_attribute_with_a_matching_name_is_ignored(tmp_path):
    _attr(tmp_path, "Video Memory Policy", "Video Memory Policy", "Auto", "Auto;Fixed")
    assert core.find_graphics_memory_attribute(tmp_path) is None


def test_attribute_without_current_value_is_not_a_candidate(tmp_path):
    _attr(tmp_path, "Graphics Memory Mode", "Graphics Memory Mode", None, "4 GB;8 GB")
    _attr(tmp_path, "Dedicated Graphics Memory", "Dedicated Graphics Memory", "16 GB", "4 GB;16 GB")
    attr = core.find_graphics_memory_attribute(tmp_path)
    assert attr is not None and attr.name == "Dedicated Graphics Memory"


def test_non_enumeration_attribute_is_not_a_candidate(tmp_path):
    _attr(
        tmp_path, "Dedicated Graphics Memory", "Dedicated Graphics Memory", "16", "4;16", "integer"
    )
    assert core.find_graphics_memory_attribute(tmp_path) is None


@pytest.mark.parametrize(
    ("attribute", "total"), [(None, 1), (_bios_attr("16 GB"), None), (_bios_attr("auto"), 1)]
)
def test_change_not_pending_when_unknown(attribute, total) -> None:
    assert core.change_pending(attribute, total, False) is False


def test_previous_value_round_trip(tmp_path: Path) -> None:
    assert core.load_previous_value(tmp_path) is None
    core.save_previous_value("16 GB", tmp_path / "nested")
    assert core.load_previous_value(tmp_path / "nested") == "16 GB"


def test_save_previous_value_never_raises(tmp_path: Path) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("x")
    core.save_previous_value("16 GB", blocker / "sub")  # parent is a file: OSError swallowed


def test_state_dir_honours_xdg(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    assert core.default_state_dir() == tmp_path / "vram-split"


def test_state_dir_ignores_relative_xdg(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", "relative/path")
    assert core.default_state_dir() == Path.home() / ".local" / "state" / "vram-split"


def test_candidate_carries_its_directory_name(tmp_path):
    _attr(
        tmp_path,
        "Dedicated Graphics Memory",
        "Display Name Differs Graphics Memory",
        "16 GB",
        "4 GB;16 GB",
    )
    attr = core.find_graphics_memory_attribute(tmp_path)
    assert attr is not None
    assert attr.directory == "Dedicated Graphics Memory"
    assert attr.name == "Display Name Differs Graphics Memory"


def test_tolerance_shrinks_for_small_sizes() -> None:
    assert core.change_pending(_bios_attr("128 MB"), 256 * 1024**2, False) is True
    assert core.change_pending(_bios_attr("128 MB"), 128 * 1024**2 - 8 * 1024**2, False) is False


def test_ram_left_after_estimates_installed_ram() -> None:
    gib = core.GIB
    assert core.ram_left_after(48 * gib, 16 * gib, "512 MB") == (64 * gib - 512 * 1024**2, 64 * gib)
    assert core.ram_left_after(48 * gib, 16 * gib, "48 GB") == (16 * gib, 64 * gib)
    assert core.ram_left_after(1 * gib, 1 * gib, "48 GB") == (0, 2 * gib)
    assert core.ram_left_after(48 * gib, 16 * gib, "bogus") is None
