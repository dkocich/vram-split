# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 vram-split contributors
"""GTK4 / libadwaita front end. Data access lives in :mod:`vram_split.core` and
:mod:`vram_split.logind`; this module only builds widgets."""

from __future__ import annotations

import sys
from collections.abc import Callable
from gettext import gettext as _

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk  # noqa: E402

from vram_split import APP_ID, __version__, core, logind, privileged  # noqa: E402

REFRESH_SECONDS = 2
MIN_ADW = (1, 5)  # Adw.AlertDialog


class MeterRow(Gtk.Box):
    """A heading, a level bar and a "x used of y" line."""

    def __init__(self, title: str) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        heading = Gtk.Label(label=title, xalign=0, wrap=True)
        heading.add_css_class("heading")
        self._bar = Gtk.LevelBar(min_value=0, max_value=1, hexpand=True)
        # A usage meter is not a battery: drop the default low/high/full offsets so the
        # bar keeps one neutral colour instead of turning orange at 6% used.
        for offset in (
            Gtk.LEVEL_BAR_OFFSET_LOW,
            Gtk.LEVEL_BAR_OFFSET_HIGH,
            Gtk.LEVEL_BAR_OFFSET_FULL,
        ):
            self._bar.remove_offset_value(offset)
        self._bar.update_property([Gtk.AccessibleProperty.LABEL], [title])
        self._text = Gtk.Label(xalign=0, wrap=True)
        self._text.add_css_class("dim-label")
        for child in (heading, self._bar, self._text):
            self.append(child)

    def update(self, used: int | None, total: int | None) -> None:
        if not total:
            self._bar.set_value(0)
            self._text.set_text(_("unavailable"))
            return
        self._bar.set_value(core.fraction(used, total))
        self._text.set_text(
            _("{used} used of {total}").format(
                used=core.format_size(used), total=core.format_size(total)
            )
        )


class GpuSection(Gtk.Box):
    def __init__(self, gpu: core.GpuMemory, show_title: bool) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        if show_title:
            title = f"{gpu.card} ({gpu.pci_slot})" if gpu.pci_slot else gpu.card
            label = Gtk.Label(label=title, xalign=0, wrap=True)
            label.add_css_class("title-4")
            self.append(label)
        self._vram = MeterRow(_("Dedicated VRAM (firmware carve-out)"))
        self._gtt = MeterRow(_("Shared GPU memory (GTT, dynamic)"))
        self.append(self._vram)
        self.append(self._gtt)

    def update(self, gpu: core.GpuMemory) -> None:
        self._vram.update(gpu.vram_used, gpu.vram_total)
        self._gtt.update(gpu.gtt_used, gpu.gtt_total)


class Window(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application) -> None:
        super().__init__(application=app, title=_("GPU Memory Split"))
        self.set_default_size(460, -1)

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        outer.append(Adw.HeaderBar())
        body = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL,
            spacing=14,
            margin_top=6,
            margin_bottom=18,
            margin_start=18,
            margin_end=18,
        )
        # Scrolls instead of growing off-screen with large text or long translations.
        scroller = Gtk.ScrolledWindow(
            hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True, vexpand=True
        )
        scroller.set_child(body)
        outer.append(scroller)

        gpus = core.find_gpus()
        self._sections: dict[str, GpuSection] = {}
        if gpus:
            for gpu in gpus:
                section = GpuSection(gpu, show_title=len(gpus) > 1)
                self._sections[gpu.card] = section
                body.append(section)
        else:
            empty = Gtk.Label(
                label=_("No AMD GPU with memory info found in /sys/class/drm."),
                wrap=True,
                xalign=0,
            )
            empty.add_css_class("dim-label")
            body.append(empty)

        self._ram = MeterRow(_("System RAM visible to the OS"))
        body.append(self._ram)

        self._in_flight = False
        self._reboot_ready = False
        self._held_app: Adw.Application | None = None
        self._bios_label: Gtk.Label | None = None
        self._bios = core.find_graphics_memory_attribute()
        self._vram_total: int | None = None
        self._write_controls: list[Gtk.Widget] = []
        self._choice: Gtk.DropDown | None = None
        self._back_button: Gtk.Button | None = None
        self._pending_label = Gtk.Label(wrap=True, xalign=0)
        self._reboot_now_button = Gtk.Button(label=_("Reboot now to apply…"))
        self._reboot_now_button.set_halign(Gtk.Align.CENTER)
        self._reboot_now_button.connect("clicked", self._on_reboot_now_clicked)
        if self._bios is not None:
            self._bios_label = Gtk.Label(wrap=True, xalign=0, selectable=True)
            body.append(self._bios_label)
            self._build_write_controls(body, self._bios)
        body.append(self._pending_label)
        body.append(self._reboot_now_button)
        self._pending_label.set_visible(False)
        self._reboot_now_button.set_visible(False)
        self._update_bios_widgets()

        note = Gtk.Label(
            label=_(
                "The carve-out is set by firmware and only changes after a reboot. "
                "Games may size their texture budget from it, so keep it large for "
                "gaming. Shared GPU memory (GTT) is not extra RAM: it is a cap on how much "
                "system RAM the GPU may map, and Linux limits it by default to about half "
                "of the RAM the OS sees. A small carve-out helps large models only if you "
                "also raise that cap (kernel parameter ttm.pages_limit; see the README)."
            ),
            wrap=True,
            xalign=0,
        )
        note.add_css_class("dim-label")
        body.append(note)

        self._button = Gtk.Button(label=_("Reboot into BIOS setup…"))
        self._button.add_css_class("destructive-action")
        self._button.add_css_class("pill")
        self._button.set_halign(Gtk.Align.CENTER)
        self._button.connect("clicked", self._on_reboot_clicked)
        body.append(self._button)
        # Shown instead of a tooltip so keyboard and screen-reader users see why the
        # button is disabled.
        self._reason = Gtk.Label(wrap=True, xalign=0.5)
        self._reason.add_css_class("dim-label")
        body.append(self._reason)
        self._apply_reboot_availability(core.firmware_reboot_state(logind.can_reboot_to_firmware()))

        self.set_content(outer)
        self.refresh()
        self._timer = GLib.timeout_add_seconds(REFRESH_SECONDS, self.refresh)
        self.connect("close-request", self._on_close)

    def _apply_reboot_availability(self, state: core.FirmwareRebootState) -> None:
        reasons = {
            "ready": "",
            "unsupported": _("This firmware or system cannot reboot into firmware setup."),
            "unknown": _("Could not ask systemd-logind whether a firmware-setup reboot works."),
        }
        self._reboot_ready = state == "ready"
        self._button.set_sensitive(self._reboot_ready)
        self._reason.set_text(reasons[state])
        self._reason.set_visible(state != "ready")

    def _on_close(self, _window: Gtk.Window) -> bool:
        GLib.source_remove(self._timer)
        return False

    def refresh(self) -> bool:
        gpus = core.find_gpus()
        for gpu in gpus:
            section = self._sections.get(gpu.card)
            if section is not None:
                section.update(gpu)
        # With several AMD GPUs we cannot tell which one the BIOS setting belongs to.
        self._vram_total = gpus[0].vram_total if len(gpus) == 1 else None
        mem = core.read_system_memory()
        if mem is None:
            self._ram.update(None, None)
        else:
            self._ram.update(mem.used, mem.total)
        self._update_pending()
        return True

    def _build_write_controls(self, body: Gtk.Box, bios: core.FirmwareAttribute) -> None:
        """Size picker, Apply and Switch-back buttons; or a hint if the helper is missing."""
        if not bios.possible_values:
            return
        if not privileged.helper_available():
            hint = Gtk.Label(
                label=_(
                    "Changing the size from this window needs the root helper, which is "
                    "not installed (see INSTALL.md). You can still change it in BIOS setup."
                ),
                wrap=True,
                xalign=0,
            )
            hint.add_css_class("dim-label")
            body.append(hint)
            return
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._choice = Gtk.DropDown(model=Gtk.StringList.new(list(bios.possible_values)))
        self._choice.set_hexpand(True)
        self._choice.update_property(
            [Gtk.AccessibleProperty.LABEL], [_("New dedicated graphics memory size")]
        )
        apply_button = Gtk.Button(label=_("Apply…"))
        apply_button.add_css_class("suggested-action")
        apply_button.connect("clicked", self._on_apply_clicked)
        row.append(self._choice)
        row.append(apply_button)
        body.append(row)
        self._back_button = Gtk.Button()
        self._back_button.set_halign(Gtk.Align.CENTER)
        self._back_button.connect("clicked", self._on_back_clicked)
        body.append(self._back_button)
        self._write_controls = [self._choice, apply_button, self._back_button]

    def _update_bios_widgets(self) -> None:
        """Re-sync the BIOS label, size picker and Switch-back button with ``self._bios``."""
        bios = self._bios
        if bios is None or self._bios_label is None:
            return
        text = _("BIOS setting “{name}”: {value}").format(name=bios.name, value=bios.current_value)
        if bios.possible_values:
            text += "\n" + _("Options: {values}").format(values=", ".join(bios.possible_values))
        self._bios_label.set_text(text)
        if self._choice is not None and bios.current_value in bios.possible_values:
            self._choice.set_selected(bios.possible_values.index(bios.current_value))
        if self._back_button is not None:
            previous = core.load_previous_value()
            show = (
                previous is not None
                and previous != bios.current_value
                and previous in bios.possible_values
            )
            self._back_button.set_visible(show)
            if show:
                self._back_button.set_label(_("Switch back to {value}…").format(value=previous))

    def _update_pending(self) -> None:
        pending = core.change_pending(self._bios, self._vram_total, core.read_pending_reboot())
        self._pending_label.set_visible(pending)
        self._reboot_now_button.set_visible(pending)
        if pending and self._bios is not None:
            self._pending_label.set_text(
                _(
                    "A change is saved in the BIOS ({value}) and applies after the next "
                    "reboot. Until then the running system keeps its current size."
                ).format(value=self._bios.current_value)
            )

    def _confirm(
        self,
        heading: str,
        body: str,
        action_label: str,
        on_confirm: Callable[[], None],
        destructive: bool = False,
    ) -> Adw.AlertDialog:
        dialog = Adw.AlertDialog(heading=heading, body=body)
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("confirm", action_label)
        if destructive:
            dialog.set_response_appearance("confirm", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")

        def on_response(_dialog: Adw.AlertDialog, response: str) -> None:
            if response == "confirm":
                on_confirm()

        dialog.connect("response", on_response)
        return dialog

    def _on_apply_clicked(self, _button: Gtk.Button) -> None:
        if self._choice is None or self._bios is None:
            return
        value = self._bios.possible_values[self._choice.get_selected()]
        self._ask_set_value(value)

    def _on_back_clicked(self, _button: Gtk.Button) -> None:
        previous = core.load_previous_value()
        if previous is not None:
            self._ask_set_value(previous)

    def _ask_set_value(self, value: str) -> None:
        bios = self._bios
        if bios is None or value == bios.current_value:
            return
        body = _(
            "This saves the BIOS setting “{name}” ({old} → {new}). It takes effect "
            "after the next reboot; nothing changes while the system keeps running. "
            "You will be asked for your password."
        ).format(name=bios.name, old=bios.current_value, new=value)
        low = False
        mem = core.read_system_memory()
        estimate = (
            core.ram_left_after(mem.total, self._vram_total, value)
            if mem is not None and self._vram_total is not None
            else None
        )
        if mem is not None and estimate is not None:
            left, installed = estimate
            low = left < core.LOW_RAM_BYTES or left * 4 < installed
            body += "\n\n" + _(
                "After the reboot Linux will see about {left} of RAM (now {now})."
            ).format(left=core.format_size(left), now=core.format_size(mem.total))
            if low:
                body += " " + _(
                    "That is very little: the desktop may become slow or fail to start. "
                    "If it does, open BIOS setup and set the size back."
                )
        self._confirm(
            _("Change dedicated graphics memory to {value}?").format(value=value),
            body,
            _("Apply"),
            lambda: self._start_set_value(value),
            destructive=low,
        ).present(self)

    def _begin_request(self) -> bool:
        """Claim the single in-flight slot and keep the application alive. False if busy."""
        if self._in_flight:
            return False
        self._in_flight = True
        self._button.set_sensitive(False)
        for widget in self._write_controls:
            widget.set_sensitive(False)
        self._reboot_now_button.set_sensitive(False)
        self._held_app = self.get_application()
        if self._held_app is not None:
            self._held_app.hold()
        return True

    def _end_request(self) -> None:
        self._release_app()
        self._button.set_sensitive(self._reboot_ready)
        for widget in self._write_controls:
            widget.set_sensitive(True)
        self._reboot_now_button.set_sensitive(True)

    def _start_set_value(self, value: str) -> None:
        bios = self._bios
        if bios is None or not self._begin_request():
            return
        previous = bios.current_value

        def done(error: str | None) -> None:
            self._end_request()
            if error == privileged.CANCELLED:
                return  # the user dismissed the password prompt; nothing changed
            if error is not None:
                self._show_error(_("Could not change the setting"), error)
                return
            core.save_previous_value(previous)
            self._bios = core.find_graphics_memory_attribute()
            self._update_bios_widgets()
            self._update_pending()

        try:
            privileged.set_graphics_memory_async(bios.directory, value, done)
        except BaseException:
            self._end_request()
            raise

    def _on_reboot_now_clicked(self, _button: Gtk.Button) -> None:
        self._confirm(
            _("Reboot now?"),
            _("The computer restarts immediately. Save your work first."),
            _("Reboot now"),
            self._start_plain_reboot,
            destructive=True,
        ).present(self)

    def _start_plain_reboot(self) -> None:
        if not self._begin_request():
            return

        def done(error: str | None) -> None:
            if error is None:
                self._release_app()  # the system is going down; controls stay disabled
                return
            self._end_request()
            self._show_error(_("Reboot failed"), error)

        try:
            logind.reboot_async(done)
        except BaseException:
            self._end_request()
            raise

    def _show_error(self, heading: str, body: str) -> None:
        if not self.is_visible():
            print(f"vram-split: {heading}: {body}", file=sys.stderr)
            return
        dialog = Adw.AlertDialog(heading=heading, body=body)
        dialog.add_response("ok", _("OK"))
        dialog.present(self)

    def _build_confirm_dialog(self) -> Adw.AlertDialog:
        dialog = Adw.AlertDialog(
            heading=_("Reboot into BIOS setup?"),
            body=_(
                "The computer restarts immediately. Save your work and close "
                "running games first. In BIOS, change the dedicated video memory "
                "(UMA frame buffer) size, then save and exit."
            ),
        )
        dialog.add_response("cancel", _("Cancel"))
        dialog.add_response("reboot", _("Reboot now"))
        dialog.set_response_appearance("reboot", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        dialog.connect("response", self._on_dialog_response)
        return dialog

    def _on_reboot_clicked(self, _button: Gtk.Button) -> None:
        self._build_confirm_dialog().present(self)

    def _on_dialog_response(self, _dialog: Adw.AlertDialog | None, response: str) -> None:
        if response != "reboot":
            return
        # Holds the application until logind answers, even if the window is closed while
        # a polkit prompt is open; otherwise a refused reboot could leave the
        # firmware-setup flag set with nobody left to clear it.
        if not self._begin_request():
            return  # a request is already in flight
        try:
            logind.reboot_to_firmware_async(self._on_reboot_done)
        except BaseException:
            self._end_request()
            raise

    def _release_app(self) -> None:
        # Release the exact object we held: after the window is destroyed,
        # get_application() returns None and a plain lookup would leak the hold.
        self._in_flight = False
        held, self._held_app = self._held_app, None
        if held is not None:
            held.release()

    def _on_reboot_done(self, error: str | None) -> None:
        if error is None:
            self._release_app()  # the system is going down; controls stay disabled
            return
        self._end_request()
        self._show_error(_("Reboot failed"), error)


class Application(Adw.Application):
    def __init__(self) -> None:
        super().__init__(application_id=APP_ID)

    def do_activate(self) -> None:
        window = self.props.active_window or Window(self)
        window.present()


def main(argv: list[str] | None = None) -> int:
    args = sys.argv if argv is None else argv
    GLib.set_prgname("vram-split")  # launchers use `python -c`, which would name it "-c"
    if "--version" in args[1:]:
        print(f"vram-split {__version__}")
        return 0
    if (Adw.get_major_version(), Adw.get_minor_version()) < MIN_ADW:
        print(
            f"vram-split needs libadwaita {MIN_ADW[0]}.{MIN_ADW[1]} or newer "
            f"(found {Adw.get_major_version()}.{Adw.get_minor_version()}).",
            file=sys.stderr,
        )
        return 1
    return int(Application().run(args))
