"""Run the production inventory snapshot over real Lua tables and native inventory/ALife stand-ins."""
from pathlib import Path
import subprocess

from native_slice import ROOT, build, definition
import check_gates


def test_inventory_item_names_reads_current_inventory_and_names(work):
    coop = ROOT / "engine/src/xrGame/coop"
    method = definition(coop, "inline int lua_item_names(") + "\n" + definition(coop, "inline int lua_current_name(")
    method += "\n" + definition(coop, "u32 object_generation(") + "\n"
    method += definition(coop, "void invalidate_object_generation(u16 id)\n{") + "\n"
    method += definition(coop, "int l_object_generation(")
    fixture = Path(__file__).parent / "fixtures/inventory_item_names.cpp"
    source = fixture.read_text(encoding="utf-8").replace("// INVENTORY_QUERY", method)
    code = work / "inventory_item_names.cpp"
    code.write_text(source, encoding="utf-8")
    lib = check_gates.lua51_lib(ROOT)
    assert lib.is_file(), f"missing {lib}: provide the engine's LuaJIT via LUA51_LIB"
    runner = build(work, "cl /nologo /EHsc /std:c++17 /W4 /O2 /utf-8 /MD", [code],
                   work / "inventory_item_names.exe",
                   includes=[ROOT / "engine/src/3rd party/luajit-2/src", ROOT / "engine/src/xrGame/coop",
                             ROOT / "tests", ROOT / "engine/src/xrCoop"], libs=[lib])
    result = subprocess.run([str(runner)], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stdout + result.stderr


def test_inventory_item_names_is_raw_and_needs_no_stock_hook():
    cpp = ROOT / "engine/src/xrGame/coop/coop_script.cpp"
    registration = definition(cpp, "void register_raw(")
    tables = definition(cpp.parent, "void register_module_tables(lua_State* L)\n{")
    assert "remote::register_lua(L)" in tables
    registration_unit = next(path for path in cpp.parent.rglob("*.cpp")
                             if "int l_object_generation(" in path.read_text(encoding="utf-8-sig"))
    assert '{"object_generation", &l_object_generation}' in definition(registration_unit, "void register_lua(")
    destroy = definition(cpp.parent, "void on_object_destroy(CGameObject* obj)\n{")
    assert "invalidate_object_generation(obj->ID())" in destroy
    spawn = definition(cpp.parent, "void on_net_spawn(CObject* o)")
    assert "object_generation(obj->ID(), true)" in spawn
    assert '{"inventory_item_names", &inventory_query::lua_item_names}' in registration
    for name in ("script_game_object.h", "script_game_object_inventory_owner.cpp", "script_game_object_script3.cpp"):
        assert "InventoryItemNames" not in (ROOT / "engine/src/xrGame" / name).read_text(encoding="utf-8-sig")
