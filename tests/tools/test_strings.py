"""Every st_coop_* string the engine shows (hud_message / CStringTable().translate) exists in eng and rus."""
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from conftest import ROOT

ENGINE_SRC = ROOT / "engine" / "src"
TEXT = ROOT / "gamedata" / "configs" / "text"


def engine_ids() -> set[str]:
    ids = set()
    for path in ENGINE_SRC.rglob("*.cpp"):
        ids |= set(re.findall(r'"(st_coop_[A-Za-z0-9_]+)"', path.read_text(encoding="utf-8", errors="replace")))
    return ids


def table_ids(lang: str) -> set[str]:
    ids = set()
    for path in (TEXT / lang).glob("*.xml"):
        ids |= {s.get("id") for s in ET.fromstring(path.read_bytes()).iter("string")}
    return ids


@pytest.mark.skipif(not ENGINE_SRC.is_dir(), reason="engine sources are not checked out")
@pytest.mark.parametrize("lang", ["eng", "rus"])
def test_engine_strings_translated(lang):
    used = engine_ids()
    assert used, "no st_coop_* ids found in the engine sources"
    assert sorted(used - table_ids(lang)) == []


@pytest.mark.parametrize("lang", ["eng", "rus"])
def test_text_files_keep_their_format(lang):
    for path in (TEXT / lang).glob("*.xml"):
        raw = path.read_bytes()
        assert raw.startswith(b'<?xml version="1.0" encoding="windows-1251"?>'), path.name
        assert raw.count(b"\r\n") in (0, raw.count(b"\n")), f"{path.name}: expected uniform line ends"
        raw.decode("cp1251")


SCRIPTS = ROOT / "gamedata" / "scripts"
MENU_OPTION_PREFIX = "ui_mm_coop_coop_player_"


def hud_ids() -> set[str]:
    """st_coop_hud_* ids the HUD v2 scripts show (docs/HUD_V2.md), plus the key list entry kb_coop_ping."""
    ids = set()
    for path in SCRIPTS.glob("*.script"):
        text = path.read_text(encoding="cp1251", errors="replace")
        ids |= set(re.findall(r'"(st_coop_hud_[A-Za-z0-9_]+)"', text))
        ids |= set(re.findall(r'"(kb_coop_ping)"', text))
        ids |= set(re.findall(r'id="(kb_coop_ping)"', text))
    # an id completed at run time (st_coop_hud_dir_ .. n / ne / ...): the compass letters
    if "st_coop_hud_dir_" in ids:
        ids |= {"st_coop_hud_dir_" + d for d in ("n", "ne", "e", "se", "s", "sw", "w", "nw")}
    return {i for i in ids if not i.endswith("_")}


@pytest.mark.parametrize("lang", ["eng", "rus"])
def test_hud_strings_translated(lang):
    used = hud_ids()
    assert "st_coop_hud_heading" in used and "kb_coop_ping" in used, "HUD v2 scripts not found or renamed"
    assert sorted(used - table_ids(lang)) == []


@pytest.mark.parametrize("lang", ["eng", "rus"])
def test_hud_option_strings_translated(lang):
    """The player options of HUD v2 on the Co-op page have a title and a description."""
    need = set()
    for opt in ("compass_hud", "compass_fov"):
        need |= {MENU_OPTION_PREFIX + opt, MENU_OPTION_PREFIX + opt + "_desc"}
    assert sorted(need - table_ids(lang)) == []


@pytest.mark.parametrize("path", [
    TEXT / "rus" / "st_coop_hud.xml",
    TEXT / "rus" / "st_coop_radio.xml",
    pytest.param(ENGINE_SRC.parent / "gamedata/configs/text/rus/ui_mm_modded_exes.xml",
                 marks=pytest.mark.skipif(not ENGINE_SRC.is_dir(), reason="engine sources are not checked out")),
])
def test_russian_ui_labels_use_legacy_bytes(path):
    raw = path.read_bytes()
    decoded = raw.decode("cp1251")
    assert re.search(r"[А-Яа-я]", decoded), path.name
    with pytest.raises(UnicodeDecodeError):
        raw.decode("utf-8")

    # TinyXML keeps only the low byte of numeric references in legacy mode.
    for reference in re.findall(rb"&#(x[0-9a-fA-F]+|[0-9]+);", raw):
        value = int(reference[1:], 16) if reference.startswith(b"x") else int(reference)
        assert value < 128, (path.name, reference)


def test_radio_panel_buttons_are_initializable():
    panel = ET.parse(TEXT.parent / "ui" / "ui_coop_voice_radio.xml").getroot().find("radio")
    for name in ("close", "minus", "plus", "power", "calibrate"):
        text = panel.find(f"{name}/text")
        assert text is not None and text.attrib.get("font") == "letterica16", name
        if text.text.startswith("st_"):
            for locale in ("eng", "rus"):
                assert text.text in table_ids(locale), (name, locale)


def test_walkie_uses_the_rf_receivers_icon_and_screen_transform():
    config = (TEXT.parent / "mod_system_coop_voice_radio.ltx").read_text(encoding="ascii")
    section = re.search(r"(?m)^\[coop_voice_walkie\]:detector_radio\s*$\n([^[]*)", config)
    assert section is not None
    keys = dict(re.findall(r"(?m)^([a-z_]+)\s*=\s*(.*?)\s*$", section[1]))
    assert keys["custom_ui_func"] == "coop_voice_radio.get_device_ui"
    assert keys["coop_voice_radio"] == "2"
    assert {"hud", "visual", "icons_texture", "inv_grid_x", "inv_grid_y",
            "inv_grid_width", "inv_grid_height", "custom_ui_bone",
            "custom_ui_pos", "custom_ui_rot"}.isdisjoint(keys)
