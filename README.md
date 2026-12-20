# vram-split

Show and change the dedicated graphics memory ("VRAM", UMA frame buffer) of **AMD Ryzen AI Max (Strix Halo)** laptops and mini PCs, for example the Ryzen AI Max+ 395 with Radeon 8060S, from the Ubuntu desktop. Pick a size, for example 16 GB or 512 MB, reboot once, and skip the BIOS menus. On Windows, AMD's driver has a similar option ("Variable Graphics Memory").

> **Tested on one machine only:** HP ZBook Ultra G1a 14 inch (Ryzen AI Max+ 395), Ubuntu 26.04 LTS, kernel 7.0, `hp-bioscfg` driver. Changing the size, rebooting and reading it back works there. Everything else is untested; see [docs/hardware.md](docs/hardware.md) and please send a report.

![Main window with memory bars and the BIOS size picker (example numbers)](docs/screenshot.png)

On an APU the CPU and GPU share one pool of RAM. The firmware reserves part of it at boot as dedicated VRAM, and the OS can never use that part.

| Memory | Set by | This app |
|---|---|---|
| Dedicated VRAM (carve-out) | Firmware, applied at boot | Shows it. Changes it where the firmware exposes the setting, otherwise reboots into BIOS setup. |
| Shared GPU memory (GTT) | Kernel `ttm.pages_limit`; by default about half of the RAM the OS sees | Shows it, never changes it. |
| System RAM | What is left | Shows it. |

**Which size?** Games may size their texture budget from the dedicated VRAM, so keep it large for gaming. For large models, a small carve-out leaves the OS more RAM, but GTT is only a cap on how much RAM the GPU may map: raise that cap too, with the `ttm.pages_limit` kernel parameter (4 KiB pages; check it with `cat /sys/module/ttm/parameters/pages_limit`).

## Install

Ubuntu 24.04 LTS or newer only (libadwaita 1.5, UEFI boot).

```bash
sudo apt install python3 python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 pkexec git
git clone https://github.com/dkocich/vram-split.git
cd vram-split
./scripts/install.sh                # the app, per user, no root
sudo ./scripts/install-helper.sh    # root helper and polkit policy, needed to change the size
```

[INSTALL.md](INSTALL.md) covers the `.deb`, uninstalling and troubleshooting.

## Use

Start "GPU Memory Split", or run `vram-split`. Pick a size, press **Apply…**, confirm and enter your password. The size is saved in the BIOS and applies after a reboot: press **Reboot now to apply…** or reboot later. **Switch back to …** restores the previous size. **Reboot into BIOS setup…** restarts straight into firmware setup. Save your work before rebooting.

## Safety

- The app reads `/sys/class/drm/card*/device/mem_info_*`, `/proc/meminfo` and, where the kernel offers one, the graphics-memory setting under `/sys/class/firmware-attributes/`.
- It writes only that one setting, through a small root helper that asks for an administrator password every time. The helper accepts only values from the firmware's own list, refuses when a BIOS password is set, never touches EFI variables and never reboots. Details are in [SECURITY.md](SECURITY.md).
- A large size leaves the OS less RAM. The confirmation shows how much Linux will see afterwards and warns when it is very little. If the computer does not start properly after a change, open BIOS setup (the key is shown at power-on) and set the size back. Loading the BIOS defaults also works, but resets all BIOS settings.
- Not for Intel iGPUs or Apple Silicon. Discrete AMD cards are listed too, but the carve-out does not apply to them.

## FAQ

**There is no size list.** The root helper is not installed, or the firmware does not expose the setting. You can still reboot into BIOS setup.

**Apply fails with "BIOS password".** A BIOS administrator password is set. Change the size in BIOS setup instead.

**System RAM is smaller than what I installed.** The carve-out is hidden from the OS: 64 GB with a 16 GB carve-out shows roughly 45 to 47 GB.

## Development

`make check` runs lint, type checks and tests; see [CONTRIBUTING.md](CONTRIBUTING.md). Ideas for later: translations, Flatpak, and other vendors' firmware drivers, which needs hardware reports. Out of scope: raw EFI variables, Windows or macOS, discrete GPU tuning.

## License

GPL-3.0-or-later, see [LICENSE](LICENSE). You may use, modify and share it, including commercially; if you distribute a modified version you must provide its source under the same licence.
