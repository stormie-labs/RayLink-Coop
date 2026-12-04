"""Run the low-arena allocator on eight chunks and check the game's error reporting hooks."""
import subprocess
from pathlib import Path

from native_slice import ROOT, build, definition

SRC = ROOT / "engine/src"
ALLOC = SRC / "3rd party/luajit-2/src"
STORAGE = SRC / "xrServerEntities/script_storage.cpp"


def test_fragmented_reservation(module_work):
    exe = build(module_work, "cl /nologo /W3 /Od /utf-8 /DCHUNK_COUNT=8",
                [ALLOC / "xr_alloc.c", Path(__file__).parent / "fixtures/lua_arena.c"],
                module_work / "lua_arena.exe", includes=[ALLOC])
    subprocess.run([exe], check=True, timeout=30)


def test_game_attaches_log_before_creating_state():
    create = definition(STORAGE, "void CScriptStorage::reinit()")
    assert create.index("XR_SET_LOG(") < create.index("luaL_newstate()")


def test_memory_errors_report_both_heap_and_arena(module_work):
    report = definition(STORAGE, "void CScriptStorage::print_error(")
    fixture = (Path(__file__).parent / "fixtures/lua_arena_oom.cpp").read_text(encoding="utf-8")
    source = module_work / "lua_arena_oom.cpp"
    source.write_text(fixture.replace("// SLICE_REPORT", report), encoding="utf-8")
    exe = build(module_work, "cl /nologo /EHsc /std:c++17 /W3 /Od", [source],
                module_work / "lua_arena_oom.exe", includes=[ALLOC])
    subprocess.run([exe], check=True, timeout=30)
