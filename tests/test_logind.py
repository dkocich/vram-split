# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 vram-split contributors
"""logind D-Bus client tests using a fake bus. Skipped without PyGObject."""

from __future__ import annotations

from typing import Any

import pytest

pytest.importorskip("gi")
from gi.repository import Gio, GLib

from vram_split import logind


class FakeBus:
    """Records calls; ``fail`` maps a (method, flag) pair or method name to an error text."""

    def __init__(self, fail: dict[str, str] | None = None, can: str | None = "yes") -> None:
        self.calls: list[tuple[str, bool]] = []
        self.fail = fail or {}
        self.can = can

    def call_sync(self, *args: Any) -> Any:
        if self.can is None:
            raise GLib.Error("no bus")
        return GLib.Variant("(s)", (self.can,))

    def call(self, bus_name, path, iface, method, params, reply_type, flags, timeout, cancel, cb):
        (flag,) = params.unpack()
        self.calls.append((method, flag))
        assert flags & Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION
        cb(self, (method, flag))

    def call_finish(self, result: Any) -> None:
        method, flag = result
        key = f"{method}:{flag}"
        if key in self.fail:
            raise GLib.Error(self.fail[key])


def run(bus: FakeBus) -> list[str | None]:
    done: list[str | None] = []
    logind.reboot_to_firmware_async(done.append, bus=bus)
    return done


def test_success_sets_flag_then_reboots() -> None:
    bus = FakeBus()
    assert run(bus) == [None]
    assert bus.calls == [("SetRebootToFirmwareSetup", True), ("Reboot", True)]


def test_set_flag_failure_stops_before_reboot() -> None:
    bus = FakeBus(fail={"SetRebootToFirmwareSetup:True": "denied"})
    (result,) = run(bus)
    assert result is not None and "denied" in result
    assert bus.calls == [("SetRebootToFirmwareSetup", True)]


def test_reboot_failure_clears_flag_and_reports_error() -> None:
    bus = FakeBus(fail={"Reboot:True": "inhibited"})
    (result,) = run(bus)
    assert result is not None and "inhibited" in result
    assert bus.calls == [
        ("SetRebootToFirmwareSetup", True),
        ("Reboot", True),
        ("SetRebootToFirmwareSetup", False),
    ]


def test_can_reboot_answers() -> None:
    assert logind.can_reboot_to_firmware(FakeBus(can="yes")) == "yes"
    assert logind.can_reboot_to_firmware(FakeBus(can="challenge")) == "challenge"
    assert logind.can_reboot_to_firmware(FakeBus(can=None)) is None


def test_real_bus_is_blocked_in_tests() -> None:
    """Without an injected bus the autouse guard must stop us before touching D-Bus."""
    with pytest.raises(AssertionError, match="system bus"):
        logind.reboot_to_firmware_async(lambda _e: None)
    with pytest.raises(AssertionError, match="system bus"):
        logind.can_reboot_to_firmware()


def test_failed_clear_is_reported_to_the_user() -> None:
    bus = FakeBus(fail={"Reboot:True": "inhibited", "SetRebootToFirmwareSetup:False": "denied"})
    (result,) = run(bus)
    assert result is not None
    assert "inhibited" in result
    assert "could not be cleared" in result
    assert "busctl call" in result


def test_dbus_error_prefix_is_stripped() -> None:
    msg = (
        "GDBus.Error:org.freedesktop.DBus.Error.AccessDenied: Interactive authentication required."
    )
    bus = FakeBus(fail={"SetRebootToFirmwareSetup:True": msg})
    (result,) = run(bus)
    assert result == "Interactive authentication required."


def test_no_client_timeout() -> None:
    assert logind.CALL_TIMEOUT_MS == 2**31 - 1


def test_plain_reboot_sets_no_firmware_flag() -> None:
    bus = FakeBus()
    done: list[str | None] = []
    logind.reboot_async(done.append, bus=bus)
    assert done == [None]
    assert bus.calls == [("Reboot", True)]


def test_plain_reboot_failure_is_reported() -> None:
    bus = FakeBus(fail={"Reboot:True": "Access denied"})
    done: list[str | None] = []
    logind.reboot_async(done.append, bus=bus)
    (result,) = done
    assert result is not None and "Access denied" in result
