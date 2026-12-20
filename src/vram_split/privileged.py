# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 vram-split contributors
"""Run the root helper that changes the BIOS graphics-memory size, through polkit.

The helper (``helper/vram-split-helper``) is installed root-owned by the .deb or by
``scripts/install-helper.sh``; this module only ever runs that exact path through
``/usr/bin/pkexec`` and refuses to if the file is not root-owned and write-protected.
Gio is imported lazily inside :func:`_spawn`, so everything else here is testable
without PyGObject.
"""

from __future__ import annotations

import os
import stat
from collections.abc import Callable
from pathlib import Path
from typing import Any

HELPER_PATH = Path("/usr/lib/vram-split/vram-split-helper")
PKEXEC = "/usr/bin/pkexec"
CANCELLED = "cancelled"  # passed to on_done when the user dismissed the password prompt

DoneCallback = Callable[[str | None], None]
Spawner = Callable[[list[str], Callable[[int, str], None]], None]

# pkexec's own exit codes: 126 = not authorized / dialog dismissed, 127 = authorization failed.
_HELPER_FAILURES = {
    2: "The helper rejected the value.",
    3: "A BIOS password is enabled; change the setting in BIOS setup instead.",
    4: "The firmware rejected the change.",
    5: "This firmware does not expose a graphics-memory setting.",
    6: "The helper was not started as root.",
}


def helper_available(path: Path = HELPER_PATH) -> bool:
    """True only if the helper exists and neither it nor its directory can be altered
    by a non-root user (it is about to be run as root)."""
    try:
        for target in (path, path.parent):
            info = target.stat()
            if info.st_uid != 0 or info.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
                return False
        return stat.S_ISREG(path.stat().st_mode) and os.access(path, os.X_OK)
    except OSError:
        return False


def describe_failure(status: int, output: str) -> str:
    """Turn the exit status and text of ``pkexec helper`` into one user-facing message."""
    detail = output.strip()
    if status == 126:
        return "Authorization was cancelled."
    if status == 127:
        message = "Authorization failed, or polkit could not start the helper."
        return f"{message}\n{detail}" if detail else message
    message = _HELPER_FAILURES.get(status, f"The helper failed (exit status {status}).")
    return f"{message}\n{detail}" if detail else message


def _spawn(argv: list[str], on_exit: Callable[[int, str], None]) -> None:
    """Start ``argv`` without blocking the GLib main loop (replaced by a raising stub in tests)."""
    from gi.repository import Gio, GLib

    try:
        process = Gio.Subprocess.new(
            argv, Gio.SubprocessFlags.STDERR_MERGE | Gio.SubprocessFlags.STDOUT_PIPE
        )
    except GLib.Error as exc:  # for example pkexec vanished after the availability check
        on_exit(-1, exc.message)
        return

    def finished(proc: Any, result: Any) -> None:
        try:
            _ok, stdout, _stderr = proc.communicate_utf8_finish(result)
        except Exception as exc:  # GLib.Error and friends; reported to the user
            on_exit(-1, str(exc))
            return
        on_exit(proc.get_exit_status() if proc.get_if_exited() else -1, stdout or "")

    process.communicate_utf8_async(None, None, finished)


def set_graphics_memory_async(
    attribute: str,
    value: str,
    on_done: DoneCallback,
    helper: Path = HELPER_PATH,
    spawn: Spawner | None = None,
) -> None:
    """Ask the helper to set ``attribute`` (its directory name) to ``value``.

    ``on_done(None)`` on success, ``on_done(CANCELLED)`` if the user dismissed the password
    prompt, else a message. The helper refuses unless ``attribute`` is
    the one setting it selects itself.
    """
    if not helper_available(helper):
        on_done("The root helper is not installed (see INSTALL.md).")
        return
    if not os.access(PKEXEC, os.X_OK):
        on_done("polkit's pkexec is not installed.")
        return

    def finished(status: int, output: str) -> None:
        if status == 0:
            on_done(None)
        elif status == 126:  # the user dismissed the prompt: not an error worth a dialog
            on_done(CANCELLED)
        else:
            on_done(describe_failure(status, output))

    (spawn or _spawn)([PKEXEC, str(helper), "set", attribute, value], finished)
