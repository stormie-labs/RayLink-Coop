"""Run the binder's native filter, the routed call and luabind entries under MSVC SEH in a child process."""
import subprocess
from pathlib import Path

import pytest

from native_slice import ROOT, build, definition

GAME = ROOT / "engine/src/xrGame"


@pytest.fixture(scope="module")
def binder(module_work):
    source = (Path(__file__).parent / "fixtures/binder_native_fault.cpp").read_text(encoding="utf-8")
    pcall = GAME.parent / "3rd party/luabind/luabind/src/pcall.cpp"
    vm = GAME / "coop/coop_vm_entry.cpp"
    source = source.replace("// VM_ENTRY", "\n".join(definition(vm, signature) for signature in (
        "const char* role_of(", "void conflict_line(", "void report_first(", "Token enter(Kind kind)",
        "void leave(Token token)")))
    for marker, file, signature in (
        ("// LUABIND", pcall, "namespace luabind"),
        ("// CALL", GAME / "coop/coop_binder_fault.h", "namespace binder_fault"),
        ("// FILTER", GAME / "coop/coop_binder_fault.cpp", "namespace binder_fault"),
    ):
        source = source.replace(marker, definition(file, signature))
    path = module_work / "binder.cpp"
    path.write_text(source, encoding="utf-8")
    return build(module_work, "cl /nologo /std:c++17 /O2 /utf-8 /EHs-c-", [path], module_work / "binder.exe",
                 [GAME.parent])


@pytest.mark.parametrize("case", ["host_call", "map_process", "reported"])
def test_first_conflict_hands_off_only_a_successfully_reported_entry(binder, case):
    run = subprocess.run([binder, case], capture_output=True, timeout=10)
    assert run.returncode == 0, (run.returncode, run.stdout, run.stderr)


@pytest.mark.parametrize("stage", ["normal", "message", "flush", "format", "report", "overflow"])
def test_stop_cannot_escape_to_the_outer_handler(binder, stage):
    run = subprocess.run([binder, stage], capture_output=True, timeout=10)
    assert run.returncode == 0xE0000123, (run.returncode, run.stdout, run.stderr)
    assert run.stdout.strip() == stage.encode()


@pytest.mark.parametrize("case", ["recover", "resume", "nested", "recover_log", "drop"])
def test_unwind_keeps_only_the_outer_entry_until_it_leaves(binder, case):
    run = subprocess.run([binder, case], capture_output=True, timeout=10)
    assert run.returncode == 0, (run.returncode, run.stdout, run.stderr)


def test_the_stock_binder_keeps_no_filter_of_its_own():
    stock = (GAME / "script_binder.cpp").read_text(encoding="utf-8-sig")
    for name in ("dropped_call", "__try", "__except", "luaJIT_recover", "luaJIT_vmstate", "worker_failure", "native_fault"):
        assert name not in stock, name
    assert '#include "coop/coop_binder_fault.h"' in stock
    assert stock.count("call_routed(") == 8
