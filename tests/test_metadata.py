# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 vram-split contributors
"""Guards against the app ID drifting between code, data files and scripts."""

from __future__ import annotations

import re
from pathlib import Path

from vram_split import APP_ID, __version__

ROOT = Path(__file__).resolve().parents[1]


def test_app_id_is_valid_dbus_name() -> None:
    assert re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*){2,}", APP_ID)


def test_data_files_named_after_app_id() -> None:
    assert (ROOT / "data" / f"{APP_ID}.desktop").is_file()
    assert (ROOT / "data" / f"{APP_ID}.svg").is_file()


def test_desktop_icon_matches_app_id() -> None:
    text = (ROOT / "data" / f"{APP_ID}.desktop").read_text()
    assert f"Icon={APP_ID}\n" in text


def test_version_is_semver() -> None:
    assert re.fullmatch(r"\d+\.\d+\.\d+", __version__)


def test_scripts_do_not_hardcode_app_id() -> None:
    for script in (ROOT / "scripts").glob("*.sh"):
        assert APP_ID not in script.read_text(), script.name


def test_metainfo_matches_app_id() -> None:
    text = (ROOT / "data" / f"{APP_ID}.metainfo.xml").read_text()
    assert f"<id>{APP_ID}</id>" in text
    assert f'<launchable type="desktop-id">{APP_ID}.desktop</launchable>' in text


def test_polkit_policy_matches_app_id_and_helper_path() -> None:
    import xml.etree.ElementTree as ET

    from vram_split import APP_ID, privileged

    policy = ROOT / "data" / f"{APP_ID}.policy"
    action = ET.parse(policy).getroot().find("action")  # noqa: S314 - our own file
    assert action is not None
    assert action.get("id") == f"{APP_ID}.set-graphics-memory"
    annotations = {a.get("key"): a.text for a in action.findall("annotate")}
    assert annotations["org.freedesktop.policykit.exec.path"] == str(privileged.HELPER_PATH)
    assert annotations["org.freedesktop.policykit.exec.allow_gui"] == "false"
    defaults_element = action.find("defaults")
    assert defaults_element is not None
    defaults = {child.tag: child.text for child in defaults_element}
    # Never allow without authentication, and never for remote or inactive sessions.
    assert defaults == {
        "allow_any": "no",
        "allow_inactive": "no",
        "allow_active": "auth_admin",
    }


def test_helper_script_is_isolated_and_executable() -> None:
    helper = ROOT / "helper" / "vram-split-helper"
    assert helper.read_text().splitlines()[0] == "#!/usr/bin/python3 -I"
    assert helper.stat().st_mode & 0o111


def test_helper_never_touches_efi_or_reboots() -> None:
    text = (ROOT / "helper" / "vram-split-helper").read_text()
    for forbidden in ("efivar", "/sys/firmware/efi", "subprocess", "os.system", "reboot("):
        assert forbidden not in text


def test_license_is_gpl_everywhere() -> None:
    assert 'license = "GPL-3.0-or-later"' in (ROOT / "pyproject.toml").read_text()
    metainfo = (ROOT / "data" / f"{APP_ID}.metainfo.xml").read_text()
    assert "<project_license>GPL-3.0-or-later</project_license>" in metainfo
    text = (ROOT / "LICENSE").read_text()
    assert "GNU GENERAL PUBLIC LICENSE" in text and "Version 3, 29 June 2007" in text
    copyright_file = (ROOT / "data" / "copyright").read_text()
    assert "License: GPL-3+" in copyright_file
    assert "/usr/share/common-licenses/GPL-3" in copyright_file


def test_every_source_file_has_an_spdx_header() -> None:
    files = [
        *sorted((ROOT / "src").rglob("*.py")),
        *sorted((ROOT / "tests").glob("*.py")),
        *sorted((ROOT / "scripts").glob("*")),
        ROOT / "helper" / "vram-split-helper",
        ROOT / "Makefile",
    ]
    missing = [
        str(f.relative_to(ROOT))
        for f in files
        if f.is_file() and "SPDX-License-Identifier: GPL-3.0-or-later" not in f.read_text()[:300]
    ]
    assert missing == []
