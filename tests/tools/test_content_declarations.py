"""Run the game's content declaration reader and mismatch log block against an in-memory config directory."""
from pathlib import Path
import subprocess

import pytest

from native_slice import ROOT, build, definition


@pytest.fixture(scope="module")
def content_reader(module_work):
    engine = ROOT / "engine/src"
    manager = engine / "xrGame/coop/coop_manager.cpp"
    reader = definition(manager, "std::vector<std::string> read_content_declarations(")
    mismatch = definition(manager, "if (r.reason == RejectReason::ContentMismatch)")
    (module_work / "content_manager.inc").write_text(
        reader + "\nvoid log_reject(const RejectMsg& r, const ManifestDiff& diff) {\n" + mismatch + "\n}\n",
        encoding="utf-8")
    coop = engine / "xrCoop"
    sources = [Path(__file__).parent / "fixtures/content_declarations.cpp",
               coop / "coop_content_rules.cpp", coop / "coop_protocol.cpp", coop / "coop_wire.cpp"]
    return build(module_work, "cl /nologo /EHsc /std:c++17 /O2 /utf-8 /W3", sources,
                 module_work / "content_reader.exe", includes=[module_work, coop])


@pytest.mark.parametrize("section", ["local", "check"])
def test_content_reader_skips_whole_declaration(content_reader, section):
    run = subprocess.run([content_reader, section], capture_output=True, text=True, check=True)
    assert run.stdout.splitlines() == [
        "! [coop] content declaration coop_content_b.ltx: skipped, the declarations exceed 896 patterns",
        "accepted: coop_content_a.ltx coop_content_c.ltx", "rules: 896 1",
    ]


@pytest.mark.parametrize("section", ["local", "check"])
def test_content_reject_reports_only_local_patterns(content_reader, section):
    run = subprocess.run([content_reader, "log", section], capture_output=True, text=True, check=True)
    expected = ["[coop] mod list differs: 0 missing here, 0 extra here, 0 different"]
    if section == "local":
        expected.insert(0, "[coop] compared without 1 local patterns of the declarations")
    assert run.stdout.splitlines() == expected
