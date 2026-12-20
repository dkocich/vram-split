# Tested hardware

vram-split targets **AMD Ryzen AI Max (Strix Halo)** laptops and mini PCs, for example the Ryzen AI Max+ 395 with Radeon 8060S. The memory bars work on any AMD GPU that exposes `mem_info_vram_total`. **Changing the size** also needs firmware that exposes the setting through Linux `firmware-attributes`, which depends on the vendor (HP's `hp-bioscfg` is the one confirmed), not on the APU.

"Works" means a person ran it on that machine and recorded the result. Everything not listed is untested.

| Machine | APU / GPU | BIOS | Kernel / OS | Bars | Change size | Reboot into BIOS | By |
|---|---|---|---|---|---|---|---|
| HP ZBook Ultra G1a 14 inch | Ryzen AI Max+ 395, Radeon 8060S (PCI `1002:1586`, gfx1151) | HP X89 01.06.02 | 7.0.0-48 / Ubuntu 26.04 | works | works (`hp-bioscfg`, "Dedicated Graphics Memory": 512 MB, 4, 8, 16, 32, 48 GB) | works | maintainer |

After Apply and one reboot the running carve-out matched the BIOS value exactly (8 GB in BIOS, 8192 MiB in `mem_info_vram_total`) and `pending_reboot` returned to 0.

## Add your machine

Open a "Hardware report" issue or a pull request adding a row above. Include:

1. Model and BIOS: `cat /sys/class/dmi/id/product_name /sys/class/dmi/id/bios_version`
2. CPU and GPU: `grep -m1 'model name' /proc/cpuinfo` and `lspci -nn | grep -i -E 'vga|display'`
3. Kernel and OS: `uname -r` and `lsb_release -ds`
4. Whether the size list appears. If not: `ls /sys/class/firmware-attributes/` and `ls /sys/class/firmware-attributes/*/attributes/ | grep -i -E 'graphics|frame|video'`
5. Whether Apply worked, and whether `cat /sys/class/drm/card*/device/mem_info_vram_total` matched after the reboot.
6. What your BIOS calls the setting, and anything surprising.

Only mark "works" for what you ran. Do not post serial numbers, UUIDs, MAC addresses or your username (the commands above do not print them). Failed reports are just as useful.
