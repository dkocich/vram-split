# Installing

Needs **Ubuntu 24.04 LTS or newer** (libadwaita 1.5, UEFI boot); tested on 26.04 only. Other distributions are untested: Debian 13 and Fedora 40 or newer ship a new enough libadwaita and might work, Debian 12 and Ubuntu 22.04 do not. The installer warns on non-Ubuntu systems but continues.

```bash
sudo apt install python3 python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 pkexec git
git clone https://github.com/dkocich/vram-split.git
cd vram-split
./scripts/install.sh                # the app, per user in ~/.local, no root
sudo ./scripts/install-helper.sh    # root helper and polkit policy, needed to change the size
```

Without the helper the app is a viewer with the reboot-into-BIOS button. `PREFIX` (default `~/.local`) and `PYTHON` (an interpreter with PyGObject) override the install location and interpreter. Make sure `~/.local/bin` is on your `PATH`. To run from a checkout without installing: `PYTHONPATH=src python3 -m vram_split`.

## Debian package

Includes the helper and the polkit policy.

```bash
./scripts/build-deb.sh              # dist/vram-split_<version>_all.deb, built from the committed HEAD
sudo apt install ./dist/vram-split_*_all.deb
```

## Uninstall

```bash
./scripts/uninstall.sh                      # the app
sudo ./scripts/install-helper.sh --remove   # helper and policy
sudo apt remove vram-split                  # if you installed the .deb
```

A BIOS size you changed stays as it is.

## Packagers

The wheel holds only the Python package (not for PyPI). Also install `data/<APP_ID>.{desktop,svg,metainfo.xml,policy}` into the usual share directories (`APP_ID` is in `src/vram_split/__init__.py`), and `helper/vram-split-helper` to `/usr/lib/vram-split/` as a root-owned file with mode 0755. That path is fixed in the policy and in `privileged.py`.

## Troubleshooting

- No size list: the root helper is missing, or the firmware exposes no graphics-memory setting under `/sys/class/firmware-attributes/`.
- Reboot button greyed out: the line under it says why.
- Icon missing in the menu: log out and back in.
