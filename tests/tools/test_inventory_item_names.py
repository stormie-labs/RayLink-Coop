"""Run the production inventory snapshot over real Lua tables and native inventory/ALife stand-ins."""
from pathlib import Path
import subprocess

from native_slice import ROOT, build, definition
import check_gates


def test_inventory_item_names_reads_current_inventory_and_names(tmp_path):
    helper = ROOT / "engine/src/xrGame/coop/coop_inventory_query.h"
    method = definition(helper, "inline int lua_item_names(") + "\n" + definition(helper, "inline int lua_current_name(")
    fixture = Path(__file__).parent / "fixtures/inventory_item_names.cpp"
    source = fixture.read_text(encoding="utf-8").replace("// INVENTORY_QUERY", method)
    code = tmp_path / "inventory_item_names.cpp"
    code.write_text(source, encoding="utf-8")
    lib = check_gates.lua51_lib(ROOT)
    assert lib.is_file(), f"missing {lib}: provide the engine's LuaJIT via LUA51_LIB"
    runner = build(tmp_path, "cl /nologo /EHsc /std:c++17 /W4 /O2 /utf-8 /MD", [code],
                   tmp_path / "inventory_item_names.exe",
                   includes=[ROOT / "engine/src/3rd party/luajit-2/src", ROOT / "engine/src/xrGame/coop"], libs=[lib])
    result = subprocess.run([str(runner)], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stdout + result.stderr


def test_inventory_item_names_is_raw_and_needs_no_stock_hook():
    cpp = ROOT / "engine/src/xrGame/coop/coop_script.cpp"
    registration = definition(cpp, "void register_raw(")
    assert '{"inventory_item_names", &inventory_query::lua_item_names}' in registration
    for name in ("script_game_object.h", "script_game_object_inventory_owner.cpp", "script_game_object_script3.cpp"):
        assert "InventoryItemNames" not in (ROOT / "engine/src/xrGame" / name).read_text(encoding="utf-8-sig")
