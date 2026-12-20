# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 vram-split contributors
"""Tests for the pkexec runner. Nothing here starts a process: ``spawn`` is always a fake."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from vram_split import privileged

TRUE = Path("/usr/bin/true")


def test_helper_unavailable_when_missing(tmp_path: Path) -> None:
    assert not privileged.helper_available(tmp_path / "nope")


def test_helper_rejected_when_not_root_owned(tmp_path: Path) -> None:
    helper = tmp_path / "vram-split-helper"
    helper.write_text("#!/bin/sh\n")
    helper.chmod(0o755)
    if os.geteuid() == 0:
        pytest.skip("running as root: every file is root-owned")
    assert not privileged.helper_available(helper)  # owned by the test user, not root


@pytest.mark.skipif(not TRUE.exists(), reason="needs /usr/bin/true")
def test_root_owned_executable_in_root_owned_dir_is_accepted() -> None:
    assert privileged.helper_available(TRUE)


def test_helper_rejected_when_group_or_world_writable(tmp_path: Path) -> None:
    if os.geteuid() != 0:
        pytest.skip("needs root to create root-owned files")
    helper = tmp_path / "h"
    helper.write_text("#!/bin/sh\n")
    helper.chmod(0o775)
    assert not privileged.helper_available(helper)


def test_runs_exactly_pkexec_helper_set_value(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(privileged, "PKEXEC", str(TRUE))
    seen: list[list[str]] = []
    results: list[str | None] = []

    def spawn(argv: list[str], on_exit) -> None:
        seen.append(argv)
        on_exit(0, "set Dedicated Graphics Memory to 512 MB")

    privileged.set_graphics_memory_async(
        "Dedicated Graphics Memory", "512 MB", results.append, helper=TRUE, spawn=spawn
    )
    assert seen == [[str(TRUE), str(TRUE), "set", "Dedicated Graphics Memory", "512 MB"]]
    assert results == [None]


def test_missing_helper_never_spawns() -> None:
    results: list[str | None] = []

    def spawn(argv, on_exit) -> None:  # pragma: no cover - must not run
        raise AssertionError("spawned")

    privileged.set_graphics_memory_async(
        "X", "512 MB", results.append, helper=Path("/nonexistent/helper"), spawn=spawn
    )
    (message,) = results
    assert message is not None and "helper is not installed" in message


def test_missing_pkexec_never_spawns(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(privileged, "PKEXEC", "/nonexistent/pkexec")
    results: list[str | None] = []
    privileged.set_graphics_memory_async(
        "X", "512 MB", results.append, helper=TRUE, spawn=lambda *a: pytest.fail("spawned")
    )
    (message,) = results
    assert message is not None and "pkexec" in message


@pytest.mark.parametrize(
    ("status", "output", "expected"),
    [
        (126, "", "cancelled"),
        (127, "Error executing command as another user", "Authorization failed"),
        (3, "BIOS authentication (Setup Password) is enabled", "BIOS password"),
        (2, "'64 GB' is not one of the allowed values", "rejected the value"),
        (4, "the firmware rejected the write: Invalid argument", "firmware rejected"),
        (5, "", "does not expose"),
        (99, "", "exit status 99"),
        (-1, "boom", "exit status -1"),
    ],
)
def test_failure_messages(status: int, output: str, expected: str) -> None:
    message = privileged.describe_failure(status, output)
    assert expected in message
    if output and status != 126:
        assert output in message


def test_failed_status_reaches_callback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(privileged, "PKEXEC", str(TRUE))
    results: list[str | None] = []
    privileged.set_graphics_memory_async(
        "X", "512 MB", results.append, helper=TRUE, spawn=lambda argv, cb: cb(126, "")
    )
    assert results == [privileged.CANCELLED]


def test_pkexec_error_status_reports_its_text(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(privileged, "PKEXEC", str(TRUE))
    results: list[str | None] = []
    privileged.set_graphics_memory_async(
        "X", "512 MB", results.append, helper=TRUE, spawn=lambda argv, cb: cb(127, "no agent")
    )
    (message,) = results
    assert message is not None and "no agent" in message and "failed" in message


def test_spawn_is_blocked_in_tests() -> None:
    with pytest.raises(AssertionError, match="tried to spawn"):
        privileged._spawn(["/usr/bin/true"], lambda *a: None)
