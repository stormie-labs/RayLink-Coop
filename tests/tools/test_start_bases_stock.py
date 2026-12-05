"""[coop_start_bases] of the common set names only start locations a plain Anomaly install has; a build adds its own with DLTX
from its set's folder.

The engine reads each row's point from its section in base_start_locations (plugins\\new_game_start_locations.ltx); a row
with no section is logged as skipped on every session start of the Co-op host, the world server and each map server. In
a plain install that file is the stock one, which sits next to the stock scripts (STOCK_SCRIPTS of
tools/check_gates.py script_inputs, the one place naming that input). A build's own rows live in its set
(tools/sets.txt), in a mod_system_coop_checkpoints_*.ltx that sorts after the common file, so DLTX applies it on top.
"""
from __future__ import annotations

import re
from pathlib import Path

import check_gates as gates
from native_slice import ROOT

COMMON = ROOT / "gamedata" / "configs" / "mod_system_coop_checkpoints.ltx"
POINT_KEYS = ("lvid", "gvid", "x", "y", "z")


def sections(text: str) -> dict[str, dict[str, str]]:
    """section -> {key: value} of an ltx text; "![s]" (a DLTX change) is reported under "!s"."""
    out: dict[str, dict[str, str]] = {}
    current = None
    for raw in text.splitlines():
        line = raw.split(";", 1)[0].strip()
        head = re.match(r"^(!?)\[([^\]]+)\]", line)
        if head:
            current = out.setdefault(head.group(1) + head.group(2), {})
        elif current is not None and line:
            key, _, value = line.partition("=")
            current[key.strip()] = value.strip()
    return out


def stock_start_locations() -> dict[str, dict[str, str]]:
    variable, scripts = gates.script_inputs(ROOT)[0]
    assert variable == "STOCK_SCRIPTS"
    path = scripts.parent / "configs" / "plugins" / "new_game_start_locations.ltx"
    assert path.is_file(), f"no stock start locations at {path} (the configs next to {variable} = {scripts})"
    return sections(path.read_text(encoding="cp1251"))


def build_files() -> list[tuple[str, Path]]:
    return [(name, ROOT / folder / "configs" / f"mod_system_coop_checkpoints_{name}.ltx")
            for name, kind, folder in set_rows() if kind == "build"]


def set_rows() -> list[tuple[str, str, str]]:
    rows = []
    for raw in (ROOT / "tools" / "sets.txt").read_text(encoding="utf-8").splitlines():
        parts = raw.split("#", 1)[0].split()
        if len(parts) >= 3:
            rows.append((parts[0], parts[1], parts[2]))
    return rows


def test_every_common_start_base_is_a_stock_start_location():
    rows = sections(COMMON.read_text(encoding="cp1251"))["coop_start_bases"]
    stock = stock_start_locations()
    missing = sorted(name for name in rows if not all(k in stock.get(name, {}) for k in POINT_KEYS))
    assert rows and not missing, f"[coop_start_bases] rows with no stock start location (lvid, gvid, x, y, z): {missing}"


def test_a_build_adds_only_its_own_start_locations_on_top_of_the_common_rows():
    stock = stock_start_locations()
    common = sections(COMMON.read_text(encoding="cp1251"))["coop_start_bases"]
    seen = False
    for name, path in build_files():
        if not path.is_file():
            continue
        seen = True
        assert path.name.lower() > COMMON.name.lower(), f"{path} must sort after {COMMON.name}, or DLTX has no section to change"
        parsed = sections(path.read_text(encoding="cp1251"))
        assert set(parsed) == {"!coop_start_bases"}, f"{path}: only ![coop_start_bases] ({sorted(parsed)})"
        added = parsed["!coop_start_bases"]
        assert added, f"{path}: no rows"
        assert not set(added) & set(stock), f"{path}: rows a plain install has belong to the common file: {sorted(set(added) & set(stock))}"
        assert not set(added) & set(common), f"{path}: rows already in the common file: {sorted(set(added) & set(common))}"
    assert seen, "no build declares its own start bases (gamma's tc_central_tower)"


def test_gamma_keeps_its_army_base_at_the_truck_cemetery_tower():
    path = dict(build_files())["gamma"]
    rows = sections(path.read_text(encoding="cp1251"))["!coop_start_bases"]
    assert rows.get("tc_central_tower") == "army"
