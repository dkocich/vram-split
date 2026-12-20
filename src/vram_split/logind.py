# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 vram-split contributors
"""Ask systemd-logind (over the system D-Bus) to reboot into firmware setup.

This is the only module that talks to the bus. It performs the same two calls as
``systemctl reboot --firmware-setup``: ``SetRebootToFirmwareSetup(true)`` (which sets
the standard ``OsIndications`` EFI flag) and ``Reboot``. It never writes vendor
firmware settings. If the reboot is refused after the flag was set, the flag is
cleared again so the next ordinary reboot does not land in firmware setup.

Every function takes an optional ``bus`` so tests can pass a fake; the real system
bus is obtained through :func:`system_bus`, which the test suite replaces with a
function that raises.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from gi.repository import Gio, GLib

BUS_NAME = "org.freedesktop.login1"
OBJECT_PATH = "/org/freedesktop/login1"
INTERFACE = "org.freedesktop.login1.Manager"
QUERY_TIMEOUT_MS = 5_000
CALL_TIMEOUT_MS = 2**31 - 1  # G_MAXINT: no client timeout, so a late polkit answer cannot race us

DoneCallback = Callable[[str | None], None]


FLAG_STILL_SET_NOTE = (
    "Warning: the firmware-setup flag could not be cleared, so the next normal reboot "
    "may open BIOS setup. To clear it, run: busctl call org.freedesktop.login1 "
    "/org/freedesktop/login1 org.freedesktop.login1.Manager SetRebootToFirmwareSetup b false"
)


def _clean_message(exc: Any) -> str:
    """Drop the ``GDBus.Error:<name>: `` prefix PyGObject leaves on remote errors."""
    message: str = exc.message or "unknown D-Bus error"
    if message.startswith("GDBus.Error:") and ": " in message:
        message = message.split(": ", 1)[1]
    return message


def system_bus() -> Any:
    """Return the system bus connection (replaced by a raising stub in tests)."""
    return Gio.bus_get_sync(Gio.BusType.SYSTEM, None)


def can_reboot_to_firmware(bus: Any = None) -> str | None:
    """Return logind's ``CanRebootToFirmwareSetup`` answer, or ``None`` if unreachable."""
    try:
        conn = bus if bus is not None else system_bus()
        reply = conn.call_sync(
            BUS_NAME,
            OBJECT_PATH,
            INTERFACE,
            "CanRebootToFirmwareSetup",
            None,
            GLib.VariantType("(s)"),
            Gio.DBusCallFlags.NONE,
            QUERY_TIMEOUT_MS,
            None,
        )
        return str(reply.unpack()[0])
    except GLib.Error:
        return None


def _call_async(conn: Any, method: str, flag: bool, on_result: DoneCallback) -> None:
    def finished(source: Any, result: Any) -> None:
        try:
            source.call_finish(result)
        except GLib.Error as exc:
            on_result(_clean_message(exc))
            return
        on_result(None)

    conn.call(
        BUS_NAME,
        OBJECT_PATH,
        INTERFACE,
        method,
        GLib.Variant("(b)", (flag,)),
        None,
        Gio.DBusCallFlags.ALLOW_INTERACTIVE_AUTHORIZATION,
        CALL_TIMEOUT_MS,
        None,
        finished,
    )


def reboot_to_firmware_async(on_done: DoneCallback, bus: Any = None) -> None:
    """Set the firmware-setup flag, then reboot. ``on_done(None)`` on success, else a message.

    On success the machine is about to restart, so ``on_done(None)`` may never be
    observed by the user. Runs on the GLib main loop; never blocks.
    """
    try:
        conn = bus if bus is not None else system_bus()
    except GLib.Error as exc:
        on_done(_clean_message(exc) or "cannot connect to the system bus")
        return

    def after_reboot(error: str | None) -> None:
        if error is None:
            on_done(None)
            return

        # Reboot refused or cancelled: clear the flag so the next boot is normal.
        def after_clear(clear_error: str | None) -> None:
            if clear_error is None:
                on_done(error)
            else:
                on_done(f"{error}\n\n{FLAG_STILL_SET_NOTE}")

        _call_async(conn, "SetRebootToFirmwareSetup", False, after_clear)

    def after_set(error: str | None) -> None:
        if error is not None:
            on_done(error)
            return
        _call_async(conn, "Reboot", True, after_reboot)

    _call_async(conn, "SetRebootToFirmwareSetup", True, after_set)


def reboot_async(on_done: DoneCallback, bus: Any = None) -> None:
    """Ordinary reboot (no firmware-setup flag). ``on_done(None)`` on success, else a message."""
    try:
        conn = bus if bus is not None else system_bus()
    except GLib.Error as exc:
        on_done(_clean_message(exc) or "cannot connect to the system bus")
        return
    _call_async(conn, "Reboot", True, on_done)
