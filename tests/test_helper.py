# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 vram-split contributors
"""Tests for helper/vram-split-helper against a fake firmware-attributes tree.

The helper is imported from its file (it has no .py extension) and only ever pointed at
``tmp_path``; its sysfs root is a constant in production, so no test can write real firmware.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import os
from pathlib import Path
from types import ModuleType

import pytest

ATTR = "Dedicated Graphics Memory"
HELPER = Path(__file__).resolve().parents[1] / "helper" / "vram-split-helper"


@pytest.fixture(scope="module")
def helper() -> ModuleType:
    loader = importlib.machinery.SourceFileLoader("vram_split_helper", str(HELPER))
    spec = importlib.util.spec_from_loader("vram_split_helper", loader)
    assert spec is not None
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def _current(root: Path) -> str:
    return (
        root / "hp-bioscfg" / "attributes" / "Dedicated Graphics Memory" / "current_value"
    ).read_text()


def test_sets_allowed_value(helper: ModuleType, make_firmware) -> None:
    root = make_firmware()
    code, message = helper.set_value(ATTR, "512 MB", root)
    assert code == helper.EXIT_OK
    assert "reboot" in message
    assert _current(root) == "512 MB"


@pytest.mark.parametrize("value", ["64 GB", "", "512MB", "16 gb"])
def test_rejects_value_not_in_possible_values(helper: ModuleType, make_firmware, value) -> None:
    root = make_firmware()
    code, _message = helper.set_value(ATTR, value, root)
    assert code == helper.EXIT_USAGE
    assert _current(root) == "16 GB\n"


@pytest.mark.parametrize(
    "value", ["../x", "16 GB\n512 MB", "16 GB;48 GB", "a" * 40, "$(id)", "16\x00GB"]
)
def test_rejects_unsafe_characters_before_touching_anything(
    helper: ModuleType, make_firmware, value
) -> None:
    root = make_firmware()
    code, _message = helper.set_value(ATTR, value, root)
    assert code == helper.EXIT_USAGE
    assert _current(root) == "16 GB\n"


def test_refuses_when_bios_admin_password_enabled(helper: ModuleType, make_firmware) -> None:
    root = make_firmware(admin_password=True)
    code, message = helper.set_value(ATTR, "512 MB", root)
    assert code == helper.EXIT_AUTH
    assert "Setup Password" in message
    assert _current(root) == "16 GB\n"


def test_refuses_when_enhanced_bios_authentication_enabled(
    helper: ModuleType, make_firmware
) -> None:
    root = make_firmware(enhanced_auth=True)
    code, _message = helper.set_value(ATTR, "512 MB", root)
    assert code == helper.EXIT_AUTH
    assert _current(root) == "16 GB\n"


def test_power_on_password_does_not_block(helper: ModuleType, make_firmware) -> None:
    root = make_firmware()
    entry = root / "hp-bioscfg" / "authentication" / "Power-On Password"
    (entry / "is_enabled").write_text("1\n")
    code, _message = helper.set_value(ATTR, "4 GB", root)
    assert code == helper.EXIT_OK


def test_no_graphics_attribute(helper: ModuleType, make_firmware) -> None:
    root = make_firmware(display_name="Something Else")
    code, _message = helper.set_value(ATTR, "512 MB", root)
    assert code == helper.EXIT_NOT_FOUND


def test_missing_root(helper: ModuleType, tmp_path: Path) -> None:
    code, _message = helper.set_value(ATTR, "512 MB", tmp_path / "nothing")
    assert code == helper.EXIT_NOT_FOUND


def test_non_enumeration_attribute_is_refused(helper: ModuleType, make_firmware) -> None:
    root = make_firmware(kind="integer")
    code, _message = helper.set_value(ATTR, "512 MB", root)
    assert code == helper.EXIT_NOT_FOUND
    assert _current(root) == "16 GB\n"


def test_firmware_rejection_is_reported(
    helper: ModuleType, make_firmware, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = make_firmware()

    def refuse(*args, **kwargs):
        raise OSError(22, "Invalid argument")

    monkeypatch.setattr(helper, "open", refuse, raising=False)  # shadows the builtin
    code, message = helper.set_value(ATTR, "512 MB", root)
    assert code == helper.EXIT_WRITE
    assert "firmware rejected" in message


def test_main_requires_exact_usage(helper: ModuleType, capsys: pytest.CaptureFixture[str]) -> None:
    assert helper.main(["h"]) == helper.EXIT_USAGE
    assert helper.main(["h", "get", "x", "y"]) == helper.EXIT_USAGE
    assert helper.main(["h", "set"]) == helper.EXIT_USAGE
    assert helper.main(["h", "set", "512 MB"]) == helper.EXIT_USAGE  # old two-argument form
    assert helper.main(["h", "set", "a", "b", "c"]) == helper.EXIT_USAGE
    assert "usage" in capsys.readouterr().err


def test_main_refuses_to_run_unprivileged(
    helper: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(os, "geteuid", lambda: 1000)
    # Even a valid request must not reach the real /sys tree when not root.
    monkeypatch.setattr(helper, "set_value", lambda *a, **k: pytest.fail("must not write"))
    assert helper.main(["h", "set", ATTR, "512 MB"]) == helper.EXIT_NOT_ROOT


def test_main_uses_constant_root_and_reports(
    helper: ModuleType, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: list[tuple[str, str, Path]] = []

    def fake_set(attribute: str, value: str, root: Path = helper.ROOT) -> tuple[int, str]:
        seen.append((attribute, value, root))
        return 0, "done"

    monkeypatch.setattr(os, "geteuid", lambda: 0)
    monkeypatch.setattr(helper, "set_value", fake_set)
    assert helper.main(["h", "set", ATTR, "512 MB"]) == 0
    assert seen == [(ATTR, "512 MB", Path("/sys/class/firmware-attributes"))]
    assert capsys.readouterr().out.strip() == "done"


def _add(root: Path, dirname: str, display: str, current: str | None, possible: str) -> None:
    attr = root / "hp-bioscfg" / "attributes" / dirname
    attr.mkdir(parents=True)
    (attr / "display_name").write_text(display + "\n")
    (attr / "type").write_text("enumeration\n")
    (attr / "possible_values").write_text(possible + "\n")
    if current is not None:
        (attr / "current_value").write_text(current + "\n")


def test_two_matching_attributes_are_refused_not_guessed(helper: ModuleType, make_firmware) -> None:
    root = make_firmware()
    _add(root, "Shared Graphics Memory", "Shared Graphics Memory", "4 GB", "4 GB;8 GB")
    code, message = helper.set_value(ATTR, "4 GB", root)
    assert code == helper.EXIT_NOT_FOUND
    assert "more than one" in message
    assert _current(root) == "16 GB\n"


def test_attribute_without_current_value_cannot_capture_the_write(
    helper: ModuleType, make_firmware
) -> None:
    root = make_firmware()
    _add(root, "Am Graphics Memory Mode", "Graphics Memory Mode", None, "4 GB;512 MB")
    code, _message = helper.set_value(ATTR, "512 MB", root)
    assert code == helper.EXIT_OK
    assert _current(root) == "512 MB"
    assert not (
        root / "hp-bioscfg" / "attributes" / "Am Graphics Memory Mode" / "current_value"
    ).exists()


def test_non_size_attribute_with_matching_name_is_never_written(
    helper: ModuleType, make_firmware
) -> None:
    root = make_firmware(display_name="Video Memory Policy", possible="Auto;Fixed", current="Auto")
    code, _message = helper.set_value(ATTR, "Fixed", root)
    assert code == helper.EXIT_NOT_FOUND


def test_trailing_newline_in_value_is_rejected(helper: ModuleType, make_firmware) -> None:
    root = make_firmware()
    code, _message = helper.set_value(ATTR, "16 GB\n", root)
    assert code == helper.EXIT_USAGE


@pytest.mark.parametrize(
    "layout",
    [
        {},
        {"display_name": "Video Memory Policy", "possible": "Auto;Fixed", "current": "Auto"},
        {"kind": "integer"},
        {"display_name": "Other Setting"},
        {"possible": "512 MB;auto"},
    ],
)
def test_gui_and_helper_choose_the_same_attribute(
    helper: ModuleType, make_firmware, layout: dict[str, str]
) -> None:
    from vram_split import core

    root = make_firmware(**layout)
    extra = root / "hp-bioscfg" / "attributes" / "Graphics Memory Mode"
    extra.mkdir()
    (extra / "display_name").write_text("Graphics Memory Mode\n")
    (extra / "type").write_text("enumeration\n")
    (extra / "possible_values").write_text("4 GB;8 GB\n")
    helper_names = sorted(path.name for path in helper.candidates(root))
    gui_names = sorted(item.directory for item in core._graphics_memory_candidates(root))
    assert helper_names == gui_names


def test_wrong_attribute_name_is_refused_even_with_valid_value(
    helper: ModuleType, make_firmware
) -> None:
    root = make_firmware()
    for name in ("Something Else", "", "dedicated graphics memory", "../x", ATTR + " "):
        code, _message = helper.set_value(name, "512 MB", root)
        assert code == helper.EXIT_NOT_FOUND, name
    assert _current(root) == "16 GB\n"


def test_decoy_with_control_characters_cannot_redirect_the_write(
    helper: ModuleType, make_firmware
) -> None:
    """The reviewer's trees: the GUI and a naive helper disagreed; now the name must match."""
    from vram_split import core

    root = make_firmware()
    decoy = root / "hp-bioscfg" / "attributes" / "Frame Buffer"
    decoy.mkdir()
    (decoy / "display_name").write_text("Frame Buffer\n")
    (decoy / "type").write_text("enumeration\n")
    (decoy / "possible_values").write_text("512 MB;4 GB\n")
    (decoy / "current_value").write_text("\x01\n")  # empty after normalisation: not a candidate
    gui = core.find_graphics_memory_attribute(root)
    assert gui is not None
    code, _message = helper.set_value(gui.directory, "512 MB", root)
    assert code == helper.EXIT_OK
    assert _current(root) == "512 MB"
    assert (decoy / "current_value").read_text() == "\x01\n"


def test_control_characters_and_kelvin_sign_do_not_diverge(
    helper: ModuleType, make_firmware
) -> None:
    from vram_split import core

    root = make_firmware(possible="512 MB;16 GB;4 \u212aB")  # Kelvin sign is not ASCII 'K'
    assert helper.candidates(root) == []
    assert core.find_graphics_memory_attribute(root) is None
    assert core.parse_size_bytes("4 \u212aB") is None
