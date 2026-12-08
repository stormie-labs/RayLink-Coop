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


def test_russian_voice_labels_use_legacy_bytes():
    raw = (TEXT / "rus" / "st_coop_hud.xml").read_bytes()
    labels = [
        string for string in ET.fromstring(raw).iter("string")
        if "voice" in string.get("id", "")
    ]
    assert labels
    for string in labels:
        label = string.findtext("text", "")
        if not label.isascii():
            # The game expands numeric XML references to UTF-8, but its font reads CP1251.
            key = string.attrib["id"].encode("ascii")
            body = raw.split(b'id="' + key + b'">', 1)[1].split(b"</string>", 1)[0]
            references = re.findall(rb"&#(x[0-9a-fA-F]+|[0-9]+);", body)
            assert all(int(ref[1:], 16) < 128 if ref.startswith(b"x") else int(ref) < 128
                       for ref in references), string.get("id")
