"""DbgHelp is single-threaded: every walker of the process takes one lock, the stock stack walk of the log
(xrCore/xrDebugNew.cpp LogStackTraceImpl), the crash's stack report and the hang watchdog's report and minidump
(xrEngine/coop/coop_stack_report.cpp). The lock lives once in xrCore and is exported, so the engine's modules share it; a
crash never waits for it without a bound."""
import re

from native_slice import ROOT, definition

ENGINE = ROOT / "engine/src"
HEADER = ENGINE / "xrCore/dbghelp_walk_lock.h"
REPORT = ENGINE / "xrEngine/coop/coop_stack_report.cpp"


def text(path):
    return path.read_text(encoding="utf-8-sig", errors="replace")


def test_one_exported_lock_in_xrcore():
    header = text(HEADER)
    assert re.search(r"XRCORE_API\s+std::recursive_timed_mutex&\s+dbghelp_walk_lock\(\)\s*;", header)
    sources = [p for p in (ENGINE / "xrCore").glob("*.cpp") if "dbghelp_walk_lock()" in text(p)
               and re.search(r"std::recursive_timed_mutex&\s+dbghelp_walk_lock\(\)\s*\{", text(p))]
    assert len(sources) == 1, "one definition, in an xrCore source"
    assert sources[0].name in text(ENGINE / "xrCore/xrCore.vcxproj")


def test_the_stock_walk_takes_the_shared_lock():
    walk = definition(ENGINE / "xrCore/xrDebugNew.cpp", "static void LogStackTraceImpl(")
    assert "dbghelp_walk_lock()" in walk
    assert "new std::recursive_timed_mutex" not in walk
    assert "try_lock_for(" in walk


def test_the_reports_take_it_with_a_bound():
    for signature in ("bool write(const char* path", "bool write_minidump(const char* path"):
        body = definition(REPORT, signature)
        assert "dbghelp_walk_lock()" in body, signature
        assert "try_lock_for(" in body and ".lock()" not in body, signature + ": a crash never waits without a bound"
