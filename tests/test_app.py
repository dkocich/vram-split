# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 vram-split contributors
"""UI smoke tests. Skipped when PyGObject/GTK4/libadwaita or a display is unavailable."""

from __future__ import annotations

from typing import Any

import pytest

gi = pytest.importorskip("gi")
try:
    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    gi.require_version("Gdk", "4.0")
    from gi.repository import Adw, Gdk, Gtk
except (ValueError, ImportError):  # pragma: no cover
    pytest.skip("GTK4 / libadwaita not installed", allow_module_level=True)

if not Gtk.init_check() or Gdk.Display.get_default() is None:  # pragma: no cover
    pytest.skip("no display available", allow_module_level=True)

from vram_split import app, core, logind, privileged  # noqa: E402

GIB = 1024**3


def _gpu() -> core.GpuMemory:
    return core.GpuMemory("card1", "0000:c3:00.0", 16 * GIB, GIB, 48 * GIB, 2 * GIB)


def _patch(monkeypatch: pytest.MonkeyPatch, *, gpus=True, can="yes", bios=None) -> None:
    Adw.init()
    monkeypatch.setattr(core, "find_gpus", lambda *a, **k: [_gpu()] if gpus else [])
    monkeypatch.setattr(
        core,
        "read_system_memory",
        lambda *a, **k: core.SystemMemory(45 * GIB, 30 * GIB) if gpus else None,
    )
    monkeypatch.setattr(core, "find_graphics_memory_attribute", lambda *a, **k: bios)
    monkeypatch.setattr(logind, "can_reboot_to_firmware", lambda *a, **k: can)


@pytest.fixture
def window(monkeypatch: pytest.MonkeyPatch) -> Any:
    _patch(monkeypatch)
    return app.Window(app.Application())


def test_window_builds_and_refreshes(window: Any) -> None:
    assert window.refresh() is True
    assert "card1" in window._sections
    assert window._button.get_sensitive()


def test_meter_text_after_refresh(window: Any) -> None:
    section = window._sections["card1"]
    assert section._vram._text.get_text() == "1.0 GiB used of 16.0 GiB"
    assert section._gtt._text.get_text() == "2.0 GiB used of 48.0 GiB"
    assert window._ram._text.get_text() == "15.0 GiB used of 45.0 GiB"


def test_reboot_click_builds_dialog_without_rebooting(
    window: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[int] = []
    monkeypatch.setattr(logind, "reboot_to_firmware_async", lambda *a, **k: calls.append(1))
    window._on_reboot_clicked(window._button)
    assert calls == []


def test_reboot_confirmed_calls_logind_once(window: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[Any] = []
    monkeypatch.setattr(logind, "reboot_to_firmware_async", lambda cb, **k: calls.append(cb))
    window._on_dialog_response(None, "cancel")
    assert calls == []
    window._on_dialog_response(None, "reboot")
    assert len(calls) == 1
    assert not window._button.get_sensitive()  # no double submit while in flight


def test_reboot_failure_reenables_button(window: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(logind, "reboot_to_firmware_async", lambda cb, **k: cb("denied"))
    window._on_dialog_response(None, "reboot")
    assert window._button.get_sensitive()


def test_reboot_success_leaves_button_disabled(
    window: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(logind, "reboot_to_firmware_async", lambda cb, **k: cb(None))
    window._on_dialog_response(None, "reboot")
    assert not window._button.get_sensitive()


@pytest.mark.parametrize("can", ["no", "na", None])
def test_button_disabled_when_unsupported(monkeypatch: pytest.MonkeyPatch, can: str | None) -> None:
    _patch(monkeypatch, can=can)
    win = app.Window(app.Application())
    assert not win._button.get_sensitive()
    assert win._reason.get_text()
    assert win._reason.get_visible()


def test_no_gpu(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch(monkeypatch, gpus=False)
    win = app.Window(app.Application())
    assert win._sections == {}
    assert win.refresh() is True


def test_bios_attribute_shown(monkeypatch: pytest.MonkeyPatch) -> None:
    attr = core.FirmwareAttribute("Dedicated Graphics Memory", "16 GB", ("512 MB", "16 GB"))
    _patch(monkeypatch, bios=attr)
    win = app.Window(app.Application())
    assert win._bios_label is not None
    text = win._bios_label.get_text()
    assert "Dedicated Graphics Memory" in text
    assert "16 GB" in text
    assert "512 MB" in text


def test_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    assert app.main(["vram-split", "--version"]) == 0
    assert capsys.readouterr().out.startswith("vram-split ")


def test_confirm_dialog_defaults_to_cancel(window: Any) -> None:
    dialog = window._build_confirm_dialog()
    assert dialog.get_default_response() == "cancel"
    assert dialog.get_close_response() == "cancel"


def test_reason_hidden_when_ready(window: Any) -> None:
    assert not window._reason.get_visible()


def test_reboot_failure_with_closed_window_does_not_raise(
    window: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(logind, "reboot_to_firmware_async", lambda cb, **k: cb("denied"))
    window.set_visible(False)
    window._on_dialog_response(None, "reboot")  # prints to stderr, no dialog on a hidden window


def test_hold_is_released_even_if_window_destroyed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Closing the window mid-request must not leave the application held forever."""
    _patch(monkeypatch)
    application = app.Application()
    events: list[str] = []
    _spy(application, monkeypatch, events)
    win = app.Window(application)
    pending: list[Any] = []
    monkeypatch.setattr(logind, "reboot_to_firmware_async", lambda cb, **k: pending.append(cb))
    win._on_dialog_response(None, "reboot")
    win.destroy()  # the window detaches from the application here
    assert win.get_application() is None
    pending[0]("denied")  # logind answers after the window is gone
    assert events == ["hold", "release"]


def test_hold_released_if_request_raises_synchronously(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _patch(monkeypatch)
    application = app.Application()
    events: list[str] = []
    _spy(application, monkeypatch, events)
    win = app.Window(application)

    def boom(cb: Any, **k: Any) -> None:
        raise RuntimeError("bus exploded")

    monkeypatch.setattr(logind, "reboot_to_firmware_async", boom)
    with pytest.raises(RuntimeError):
        win._on_dialog_response(None, "reboot")
    assert events == ["hold", "release"]


def test_reboot_failure_shows_dialog_when_window_visible(
    window: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    shown: list[str] = []
    monkeypatch.setattr(
        Adw.AlertDialog, "present", lambda self, parent: shown.append(self.get_heading())
    )
    monkeypatch.setattr(logind, "reboot_to_firmware_async", lambda cb, **k: cb("denied"))
    window.present()
    window._on_dialog_response(None, "reboot")
    assert shown == ["Reboot failed"]
    assert window._button.get_sensitive()


def _spy(application: Any, monkeypatch: pytest.MonkeyPatch, events: list[str]) -> None:
    real_hold, real_release = application.hold, application.release

    def hold() -> None:
        events.append("hold")
        real_hold()

    def release() -> None:
        events.append("release")
        real_release()

    monkeypatch.setattr(application, "hold", hold)
    monkeypatch.setattr(application, "release", release)


def test_second_reboot_response_ignored_while_in_flight(
    window: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[Any] = []
    monkeypatch.setattr(logind, "reboot_to_firmware_async", lambda cb, **k: calls.append(cb))
    window._on_dialog_response(None, "reboot")
    window._on_dialog_response(None, "reboot")
    assert len(calls) == 1
    calls[0]("denied")  # finishes; a retry is allowed again
    window._on_dialog_response(None, "reboot")
    assert len(calls) == 2


# --- BIOS write flow ----------------------------------------------------------------


def _bios(value: str = "16 GB") -> core.FirmwareAttribute:
    return core.FirmwareAttribute(
        "Dedicated Graphics Memory",
        value,
        ("512 MB", "4 GB", "8 GB", "16 GB", "32 GB", "48 GB"),
        directory="Dedicated Graphics Memory",
    )


@pytest.fixture
def writable(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> Any:
    """A window with a BIOS attribute and a (fake) installed helper. Nothing is spawned."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    state = {"bios": _bios("16 GB"), "pending": False}
    _patch(monkeypatch, bios=state["bios"])
    monkeypatch.setattr(core, "find_graphics_memory_attribute", lambda *a, **k: state["bios"])
    monkeypatch.setattr(core, "read_pending_reboot", lambda *a, **k: state["pending"])
    monkeypatch.setattr(privileged, "helper_available", lambda *a, **k: True)
    win = app.Window(app.Application())
    win.state = state
    return win


def _capture_helper(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    calls: list[Any] = []
    monkeypatch.setattr(
        privileged,
        "set_graphics_memory_async",
        lambda attribute, value, cb, **k: calls.append((value, cb)),
    )
    return calls


def test_write_controls_present_when_helper_installed(writable: Any) -> None:
    assert writable._choice is not None
    assert writable._choice.get_selected() == 3  # 16 GB is selected
    assert not writable._back_button.get_visible()


def test_no_write_controls_without_helper(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch(monkeypatch, bios=_bios())
    monkeypatch.setattr(privileged, "helper_available", lambda *a, **k: False)
    win = app.Window(app.Application())
    assert win._choice is None
    assert win._write_controls == []


def test_apply_asks_for_confirmation_and_does_not_call_helper(
    writable: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _capture_helper(monkeypatch)
    writable._choice.set_selected(0)
    writable._on_apply_clicked(None)
    assert calls == []


def test_confirmed_apply_calls_helper_once_with_selected_value(
    writable: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _capture_helper(monkeypatch)
    writable._start_set_value("512 MB")
    writable._start_set_value("4 GB")  # ignored: a request is in flight
    assert [c[0] for c in calls] == ["512 MB"]
    assert not writable._choice.get_sensitive()
    assert not writable._button.get_sensitive()


def test_success_updates_label_remembers_previous_and_offers_reboot(
    writable: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _capture_helper(monkeypatch)
    writable._start_set_value("512 MB")
    writable.state["bios"] = _bios("512 MB")
    writable.state["pending"] = True
    calls[0][1](None)
    assert "512 MB" in writable._bios_label.get_text().split("\n")[0]
    assert writable._choice.get_selected() == 0
    assert core.load_previous_value() == "16 GB"
    assert writable._back_button.get_visible()
    assert "16 GB" in writable._back_button.get_label()
    assert writable._reboot_now_button.get_visible()
    assert writable._pending_label.get_visible()
    assert writable._choice.get_sensitive()
    assert writable._button.get_sensitive()


def test_failure_keeps_state_and_reenables_controls(
    writable: Any, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = _capture_helper(monkeypatch)
    writable._start_set_value("512 MB")
    calls[0][1]("Authorization was cancelled or denied.")
    assert core.load_previous_value() is None
    assert writable._choice.get_sensitive()
    assert writable._button.get_sensitive()
    assert "cancelled or denied" in capsys.readouterr().err  # hidden window: stderr, no dialog


def test_synchronous_helper_exception_releases_everything(
    writable: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*a: Any, **k: Any) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr(privileged, "set_graphics_memory_async", boom)
    with pytest.raises(RuntimeError):
        writable._start_set_value("512 MB")
    assert not writable._in_flight
    assert writable._choice.get_sensitive()


def test_same_value_is_not_written(writable: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _capture_helper(monkeypatch)
    writable._ask_set_value("16 GB")
    assert calls == []


def test_back_button_requests_previous_value(
    writable: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    core.save_previous_value("16 GB")
    writable.state["bios"] = _bios("512 MB")
    writable._bios = writable.state["bios"]
    writable._update_bios_widgets()
    asked: list[str] = []
    monkeypatch.setattr(writable, "_ask_set_value", asked.append)
    writable._on_back_clicked(None)
    assert asked == ["16 GB"]


def test_back_button_hidden_for_unknown_previous_value(writable: Any) -> None:
    core.save_previous_value("7 GB")  # not an option on this firmware
    writable._update_bios_widgets()
    assert not writable._back_button.get_visible()


def test_pending_shown_when_bios_differs_from_running(writable: Any) -> None:
    writable.state["bios"] = _bios("512 MB")
    writable._bios = writable.state["bios"]
    writable.refresh()
    assert writable._reboot_now_button.get_visible()
    writable.state["bios"] = _bios("16 GB")
    writable._bios = writable.state["bios"]
    writable.refresh()
    assert not writable._reboot_now_button.get_visible()


def test_reboot_now_uses_plain_reboot_not_firmware_setup(
    writable: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    plain: list[Any] = []
    firmware: list[Any] = []
    monkeypatch.setattr(logind, "reboot_async", lambda cb, **k: plain.append(cb))
    monkeypatch.setattr(logind, "reboot_to_firmware_async", lambda *a, **k: firmware.append(1))
    writable._on_reboot_now_clicked(None)  # only builds the confirmation dialog
    assert plain == []
    writable._start_plain_reboot()
    assert len(plain) == 1
    assert firmware == []
    plain[0]("denied")
    assert writable._button.get_sensitive()
    assert not writable._in_flight


def test_requests_never_overlap(writable: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _capture_helper(monkeypatch)
    firmware: list[Any] = []
    monkeypatch.setattr(logind, "reboot_to_firmware_async", lambda *a, **k: firmware.append(1))
    writable._start_set_value("512 MB")
    writable._on_dialog_response(None, "reboot")
    writable._start_plain_reboot()
    assert len(calls) == 1
    assert firmware == []


def test_unsupported_firmware_reboot_stays_disabled_after_write(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    _patch(monkeypatch, bios=_bios(), can="no")
    monkeypatch.setattr(privileged, "helper_available", lambda *a, **k: True)
    calls = _capture_helper(monkeypatch)
    win = app.Window(app.Application())
    win._start_set_value("512 MB")
    calls[0][1](None)
    assert not win._button.get_sensitive()


def test_successful_plain_reboot_keeps_controls_disabled(
    writable: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    plain: list[Any] = []
    monkeypatch.setattr(logind, "reboot_async", lambda cb, **k: plain.append(cb))
    writable._start_plain_reboot()
    plain[0](None)
    assert not writable._in_flight  # application hold released
    assert not writable._button.get_sensitive()
    assert not writable._choice.get_sensitive()


def test_no_pending_notice_with_several_gpus(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    other = core.GpuMemory("card2", "0000:03:00.0", 8 * GIB, GIB, 8 * GIB, GIB)
    _patch(monkeypatch, bios=_bios("512 MB"))
    monkeypatch.setattr(core, "find_gpus", lambda *a, **k: [_gpu(), other])
    win = app.Window(app.Application())
    assert not win._reboot_now_button.get_visible()


def _capture_dialogs(win: Any, monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, bool]]:
    shown: list[tuple[str, bool]] = []

    def fake_confirm(heading: str, body: str, label: str, action: Any, destructive: bool = False):
        shown.append((body, destructive))
        return type("D", (), {"present": lambda self, parent: None})()

    monkeypatch.setattr(win, "_confirm", fake_confirm)
    return shown


def test_apply_dialog_states_ram_left(writable: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    shown = _capture_dialogs(writable, monkeypatch)
    writable._ask_set_value("512 MB")
    ((body, destructive),) = shown
    assert "Linux will see about" in body and "very little" not in body
    assert destructive is False


def test_apply_dialog_warns_when_little_ram_is_left(
    writable: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    shown = _capture_dialogs(writable, monkeypatch)
    # Fixture: 45 GiB visible + 16 GiB carve-out = 61 GiB installed; 48 GB leaves 13 GiB (< 25%).
    writable._ask_set_value("48 GB")
    ((body, destructive),) = shown
    assert "very little" in body
    assert destructive is True


def test_dismissed_password_prompt_shows_no_error(
    writable: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = _capture_helper(monkeypatch)
    errors: list[tuple[str, str]] = []
    monkeypatch.setattr(
        writable, "_show_error", lambda heading, body: errors.append((heading, body))
    )
    writable._start_set_value("512 MB")
    calls[0][1](privileged.CANCELLED)
    assert errors == []
    assert not writable._in_flight
    assert core.load_previous_value() is None


def test_body_scrolls(window: Any) -> None:
    child = window.get_content().get_last_child()
    assert isinstance(child, Gtk.ScrolledWindow)
