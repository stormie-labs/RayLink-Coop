"""The executable provenance and Lua runner inputs checked by the gate."""
import hashlib
import os
import shutil
import time
from pathlib import Path

import pytest

import check_gates as gates
from conftest import ROOT
from gate_support import (
    ci_exe, ci_sync, commit, fake_lua_record, fake_lua_runner, mark, run, sh,
    write, write_tests_mark,
)


HEADER = "src/xrCore/raylink_build.h"
PROJECT = "src/xrGame/xrGame.vcxproj"
FILTERS = PROJECT + ".filters"
PROPS = "src/Common.props"


def built_from_head(root: Path, engine: Path, exe: Path) -> Path:
    """engine HEAD moved on from the commit engine-ci was checked out at (a file added, one edited, one deleted, the
    build number header edited), then tools/ci_sync.py and a build: the good state."""
    ci = root / "engine-ci"
    ci_sync(engine, ci)
    write(engine, "src/xrGame/coop/coop_new.cpp", "int fresh() { return 1; }\n")
    write(engine, "src/xrGame/coop/coop_items.cpp", "int items() { return 7; }\n")
    write(engine, HEADER, "#pragma once\n// the build number\n#define RAYLINK_BUILD 0\n")
    (engine / "src/xrGame/coop/coop_far.cpp").unlink()
    commit(engine, "work")
    ci_sync(engine, ci, build=57)
    assert sh(ci, "rev-parse", "HEAD") == sh(engine, "rev-parse", "HEAD")
    assert not (ci / "src/xrGame/coop/coop_far.cpp").exists()  # the checkout removed what HEAD deleted
    assert b"#define RAYLINK_BUILD 57\n" in (ci / HEADER).read_bytes()
    ci_exe(ci, exe)
    return ci


def test_exe_source_is_engine_head_for_engine_cis_build_of_heads_sources(repos, capsys):
    root, engine, exe = repos
    ci = built_from_head(root, engine, exe)
    assert gates.exe_source(engine, exe, ci) == (sh(engine, "rev-parse", "HEAD"), [])
    assert gates.exe_source(engine, ci.joinpath(*gates.CI_EXE), ci)[1] == []
    code = gates.main(["--root", str(root), "--exe-source", "--exe", str(exe), "--ci", str(ci)])
    assert code == 0 and "exe_source=" + sh(engine, "rev-parse", "HEAD") in capsys.readouterr().out


@pytest.mark.parametrize(("case", "why"), [
    ("edited", "differs from engine HEAD in 1 file(s): src/xrGame/coop/coop_items.cpp"),
    ("lacks", "lacks 1 file(s) of engine HEAD: src/xrGame/coop/coop_new.cpp"),
    ("extra", "holds 1 build input(s) engine HEAD does not have: src/xrGame/coop/coop_far.cpp"),
    ("untracked_extra", "engine HEAD does not have: src/xrGame/coop/coop_stale.cpp"),
    ("extra_props", "engine HEAD does not have: src/xrGame/coop_local.props"),
    ("synced_after", "changed after the exe was built: src/xrGame/coop/coop_items.cpp"),
    ("dirty", "engine/src has 1 uncommitted file(s)"),
    ("other_exe", "is not engine-ci's build"),
    ("copy", "is not the engine worktree tools/ci_sync.py keeps"),
])
def test_exe_source_names_why_the_exe_is_not_heads_build(repos, case, why):
    root, engine, exe = repos
    ci = built_from_head(root, engine, exe)
    if case == "edited":
        write(ci, "src/xrGame/coop/coop_items.cpp", "int items() { return 8; }\n")
        ci_exe(ci, exe)
    elif case == "lacks":
        (ci / "src/xrGame/coop/coop_new.cpp").unlink()
        ci_exe(ci, exe)
    elif case == "extra":
        write(ci, "src/xrGame/coop/coop_far.cpp", "int far_only() { return 3; }\n")  # deleted in HEAD, back as a copy
        ci_exe(ci, exe)
    elif case == "untracked_extra":
        write(ci, "src/xrGame/coop/coop_stale.cpp", "int stale() { return 1; }\n")
        ci_exe(ci, exe)
    elif case == "extra_props":
        write(ci, "src/xrGame/coop_local.props", "<Project />\n")  # not a source, but MSBuild may import it
        ci_exe(ci, exe)
    elif case == "synced_after":
        target = ci / "src/xrGame/coop/coop_items.cpp"
        later = time.time() + 600
        os.utime(target, (later, later))
    elif case == "dirty":
        write(engine, "src/xrGame/coop/coop_wip.cpp", "int wip() { return 1; }\n")
    elif case == "copy":
        # the same bytes without the worktree: git would answer for the mod repository around it and see no extra
        copy = root / "engine-ci-copy"
        shutil.copytree(ci, copy, ignore=shutil.ignore_patterns(".git"))
        ci = copy
    else:
        exe.write_bytes(b"MZ another build")
    source, problems = gates.exe_source(engine, exe, ci)
    assert source == "" and any(why in p for p in problems), problems


def test_release_mode_refuses_an_exe_not_built_from_engine_head(repos, capsys):
    root, engine, exe = repos
    ci = built_from_head(root, engine, exe)
    for which in gates.MARKS:
        mark(root, engine, exe, which)
    write_tests_mark(root, engine)
    code, out = run(root, exe, capsys, "base..HEAD", "--release", "--ci", str(ci))
    assert code == 0 and "engine-ci's build of engine" in out, out
    write(ci, "src/xrGame/coop/coop_items.cpp", "int items() { return 9; }\n")  # an edit after the build
    code, out = run(root, exe, capsys, "base..HEAD", "--release", "--ci", str(ci))
    assert code == 1 and "the exe was not built from engine HEAD" in out and "coop_items.cpp" in out, out


VCXPROJ = ("<Project>\r\n  <ItemDefinitionGroup>\r\n    <PreprocessorDefinitions>XRGAME_EXPORTS;%(PreprocessorDefinitions)"
           "</PreprocessorDefinitions>\r\n  </ItemDefinitionGroup>\r\n  <ItemGroup>\r\n"
           "    <ClCompile Include=\"coop\\coop_items.cpp\" />\r\n    <ClCompile Include=\"coop\\coop_levels.cpp\" />\r\n"
           "    <ClCompile Include=\"Level.cpp\" />\r\n  </ItemGroup>\r\n  <ItemGroup>\r\n"
           "    <ClInclude Include=\"coop\\coop_items.h\" />\r\n  </ItemGroup>\r\n</Project>\r\n")
FILTERS_XML = ("<Project>\r\n  <ItemGroup>\r\n    <ClCompile Include=\"coop\\coop_items.cpp\">\r\n"
               "      <Filter>coop</Filter>\r\n    </ClCompile>\r\n  </ItemGroup>\r\n</Project>\r\n")
PROPS_XML = ("<Project>\r\n  <PropertyGroup>\r\n    <RayLinkProfile>off</RayLinkProfile>\r\n  </PropertyGroup>\r\n"
             "</Project>\r\n")


def built_with_project(root: Path, engine: Path, exe: Path) -> Path:
    write(engine, PROJECT, VCXPROJ)
    write(engine, FILTERS, FILTERS_XML)
    write(engine, PROPS, PROPS_XML)
    write(engine, "sdk/include/dx_extra.h", "#pragma once\n")
    commit(engine, "the project, its filters, the props and the SDK")
    return built_from_head(root, engine, exe)


def rebuild(ci: Path, exe: Path) -> None:
    ci_exe(ci, exe)


def age_the_build(ci: Path) -> None:
    """The build happened a while ago: every source is older than the exe, the exe older than now."""
    past = time.time() - 600
    for path in [p for tree in ("src", "sdk") for p in (ci / tree).rglob("*") if p.is_file()]:
        os.utime(path, (past, past))
    built = time.time() - 300
    os.utime(ci.joinpath(*gates.CI_EXE), (built, built))


def test_exe_source_stats_every_file_before_trusting_the_index(repos):
    # built from an uncommitted edit, then `git checkout` put the file back: it matches the index again
    root, engine, exe = repos
    ci = built_with_project(root, engine, exe)
    assert gates.exe_source(engine, exe, ci)[1] == []
    rel = "src/xrGame/coop/coop_levels.cpp"
    assert rel not in sh(ci, "status", "--porcelain")  # unchanged since engine-ci's checkout: the index shortcut
    write(ci, rel, "// an uncommitted edit of Ядро\n")
    rebuild(ci, exe)
    age_the_build(ci)
    sh(ci, "checkout", "--", rel)  # no rebuild; the exe keeps the edit; git's index holds the file's new time
    assert rel not in sh(ci, "status", "--porcelain")
    source, problems = gates.exe_source(engine, exe, ci)
    assert source == "" and any("changed after the exe was built" in p and rel in p for p in problems), problems


@pytest.mark.parametrize(("case", "rel"), [
    ("define", PROJECT),
    ("outside_coop", PROJECT),
    ("extra_coop", PROJECT),
    ("lacking_coop", PROJECT),
    ("reordered", PROJECT),  # tools/ci_sync.py checks the project out of HEAD: another order is another file
    ("filters", FILTERS),
    ("props", PROPS),
])
def test_exe_source_compares_the_project_its_filters_and_the_props_exactly(repos, case, rel):
    # engine-ci's project files are HEAD's blobs: a define, an item or a property only engine-ci has is a difference
    root, engine, exe = repos
    ci = built_with_project(root, engine, exe)
    before = (ci / rel).read_bytes().decode("utf-8")  # CRLF as MSBuild's file has it
    text = before
    if case == "define":
        text = text.replace("XRGAME_EXPORTS;", "XRGAME_EXPORTS;COOP_SKIP_CHECKS;")
    elif case == "outside_coop":
        text = text.replace("    <ClCompile Include=\"Level.cpp\" />", "    <ClCompile Include=\"Level.cpp\" />\r\n"
                                                                          "    <ClCompile Include=\"..\\..\\sdk\\patch.cpp\" />")
    elif case == "extra_coop":
        text = text.replace("<ClCompile Include=\"Level.cpp\" />", "<ClCompile Include=\"Level.cpp\" />\r\n"
                                                                    "    <ClCompile Include=\"coop\\coop_far_old.cpp\" />")
    elif case == "lacking_coop":
        text = text.replace("    <ClCompile Include=\"coop\\coop_levels.cpp\" />\r\n", "")
    elif case == "reordered":
        text = text.replace("    <ClCompile Include=\"coop\\coop_items.cpp\" />\r\n    <ClCompile Include=\"coop\\coop_levels.cpp\" />",
                            "    <ClCompile Include=\"coop\\coop_levels.cpp\" />\r\n    <ClCompile Include=\"coop\\coop_items.cpp\" />")
    elif case == "filters":
        text = text.replace("<Filter>coop</Filter>", "<Filter>coop\\old</Filter>")
    else:
        text = text.replace("<RayLinkProfile>off</RayLinkProfile>", "<RayLinkProfile>on</RayLinkProfile>")
    assert text != before
    (ci / rel).write_bytes(text.encode("utf-8"))
    rebuild(ci, exe)
    source, problems = gates.exe_source(engine, exe, ci)
    assert source == "" and any(f"differs from engine HEAD in 1 file(s): {rel} (" in p for p in problems), problems


@pytest.mark.parametrize(("change", "behind"), [
    ("props", ["differs from engine HEAD in 1 file(s): src/Common.props ("]),
    ("deleted", ["engine HEAD does not have: src/xrGame/coop/coop_levels.cpp",
                 f"differs from engine HEAD in 1 file(s): {PROJECT} ("]),
    ("renamed", ["lacks 1 file(s) of engine HEAD: src/xrGame/coop/coop_goods.cpp",
                 "engine HEAD does not have: src/xrGame/coop/coop_items.cpp",
                 f"differs from engine HEAD in 2 file(s): {PROJECT}, {FILTERS} ("]),
])
def test_a_head_change_of_the_build_layout_refuses_the_old_exe_until_it_is_rebuilt(repos, change, behind):
    # a commit changes the props, deletes a source or renames one: the exe built before it is not HEAD's build, neither
    # while engine-ci is behind nor once tools/ci_sync.py has checked HEAD out; the build of the synced tree is
    root, engine, exe = repos
    ci = built_with_project(root, engine, exe)
    age_the_build(ci)
    assert gates.exe_source(engine, exe, ci) == (sh(engine, "rev-parse", "HEAD"), [])
    if change == "props":
        write(engine, PROPS, PROPS_XML.replace(">off<", ">on<"))
    elif change == "deleted":
        (engine / "src/xrGame/coop/coop_levels.cpp").unlink()
        write(engine, PROJECT, VCXPROJ.replace("    <ClCompile Include=\"coop\\coop_levels.cpp\" />\r\n", ""))
    else:
        (engine / "src/xrGame/coop/coop_items.cpp").rename(engine / "src/xrGame/coop/coop_goods.cpp")
        write(engine, PROJECT, VCXPROJ.replace("coop_items.cpp", "coop_goods.cpp"))
        write(engine, FILTERS, FILTERS_XML.replace("coop_items.cpp", "coop_goods.cpp"))
    commit(engine, change)
    source, problems = gates.exe_source(engine, exe, ci)
    assert source == "" and all(any(w in p for p in problems) for w in behind), problems
    ci_sync(engine, ci, build=57)
    assert sh(ci, "rev-parse", "HEAD") == sh(engine, "rev-parse", "HEAD")
    assert (ci / "src/xrGame/coop/coop_levels.cpp").exists() == (change != "deleted")
    assert (ci / "src/xrGame/coop/coop_items.cpp").exists() == (change != "renamed")
    source, problems = gates.exe_source(engine, exe, ci)
    assert source == "" and len(problems) == 1 and "changed after the exe was built" in problems[0], problems
    rebuild(ci, exe)
    assert gates.exe_source(engine, exe, ci) == (sh(engine, "rev-parse", "HEAD"), [])


@pytest.mark.parametrize(("case", "why"), [
    ("edited", "differs from engine HEAD in 1 file(s): sdk/include/dx_extra.h"),
    ("extra", "engine HEAD does not have: sdk/lib/extra.lib"),
])
def test_exe_source_compares_the_sdk(repos, case, why):
    # sdk/ holds headers and libraries the build reads
    root, engine, exe = repos
    ci = built_with_project(root, engine, exe)
    if case == "edited":
        write(ci, "sdk/include/dx_extra.h", "#pragma once\n#define COOP_SKIP 1\n")
    else:
        (ci / "sdk/lib").mkdir(parents=True)
        (ci / "sdk/lib/extra.lib").write_bytes(b"!<arch>\n")
    rebuild(ci, exe)
    source, problems = gates.exe_source(engine, exe, ci)
    assert source == "" and any(why in p for p in problems), problems


def run_tests_mark(root: Path, capsys) -> tuple[int, str]:
    """--tests-mark begin, then write after green suites: the exit code of write and what it printed."""
    state = root / "temp" / "gates" / "tests.state"
    assert gates.main(["--root", str(root), "--tests-mark", "begin"]) == 0
    state.parent.mkdir(parents=True, exist_ok=True)
    state.write_text(capsys.readouterr().out, encoding="utf-8")
    fake_lua_record(state.parent, root)  # the Lua run of every variant, after begin dropped the old record
    code = gates.main(["--root", str(root), "--tests-mark", "write", "--state", str(state), "--native", "0",
                       "--lua", "0"])
    return code, capsys.readouterr().out


def test_lua_stamp_is_the_one_test_lua_cmd_builds(work, monkeypatch):
    root = work / "mod"
    write(root, "tests/lua/runlua.c", "int main() { return 0; }\n")
    write(root, "tests/lua/native_coop.cpp", "#include \"lua.hpp\"\n#include \"coop_routes.h\"\n#include <string>\n"
                                             "  #include \"coop_indented.h\"\n#include \"coop_lua_fn.h\" // a comment\n")
    write(root, "engine/src/xrCoop/coop_routes.h", "#pragma once\n")
    write(root, "engine/src/xrCoop/coop_lua_fn.h", "#pragma once\nint f();\n")
    write(root, "engine/src/xrCoop/coop_indented.h", "#pragma once\n")  # only a line that starts with #include
    write(root, "tools/test_lua.cmd", "@echo off\n")
    write(work, "lib/lua51.lib", "!<arch>\nthe engine's LuaJIT\n")
    monkeypatch.setenv("LUA51_LIB", str(work / "lib" / "lua51.lib"))
    sha = lambda path: hashlib.sha1(path.read_bytes()).hexdigest()[:8]  # noqa: E731
    assert gates.lua_stamp(root) == "".join(sha(root / r) for r in (
        "tests/lua/runlua.c", "tests/lua/native_coop.cpp", "engine/src/xrCoop/coop_routes.h",
        "engine/src/xrCoop/coop_lua_fn.h", "tools/test_lua.cmd")) + sha(work / "lib" / "lua51.lib")


def test_lua51_lib_is_the_variable_or_engine_ci_build(work, monkeypatch):
    # one place resolves the lib the runner links, and no old build stands in for a missing one
    root = work / "mod"
    built = ("_build", "_game", "bin_dbg", "x64", "Release-AVX", "lua51.lib")
    write(root, "/".join(("engine",) + built), "!<arch>\nan old build\n")
    monkeypatch.delenv("LUA51_LIB", raising=False)
    ci = root.joinpath("engine-ci", *built)
    assert gates.lua51_lib(root) == ci
    assert gates.lua_stamp(root).endswith("missing0")
    write(root, "/".join(("engine-ci",) + built), "!<arch>\nengine-ci's build\n")
    assert gates.lua_stamp(root).endswith(hashlib.sha1(ci.read_bytes()).hexdigest()[:8])
    monkeypatch.setenv("LUA51_LIB", str(work / "gone.lib"))
    assert gates.lua51_lib(root) == work / "gone.lib" and gates.lua_stamp(root).endswith("missing0")


def test_lua_stamp_prints_the_lib_and_the_stamp_test_lua_cmd_reads(monkeypatch, capsys):
    # tests/tools/test_lua_runners.py builds a runner from these two lines
    monkeypatch.setenv("LUA51_LIB", str(ROOT / "tools" / "check_gates.py"))  # any file: only its bytes are hashed
    assert gates.main(["--root", str(ROOT), "--lua-stamp"]) == 0
    assert capsys.readouterr().out.splitlines() == [f"lib={ROOT / 'tools' / 'check_gates.py'}",
                                                    f"stamp={gates.lua_stamp(ROOT)}"]


def test_lj_vm_obj_is_the_variable_else_engine_ci_else_engine(work, monkeypatch, capsys):
    # one place resolves the LuaJIT VM object tools/test_luajit.cmd packs; with none, engine-ci's path is named
    root = work / "mod"
    rel = ("src", "3rd party", "luajit-2", "src", "lj_vm.obj")
    ci, own = root.joinpath("engine-ci", *rel), root.joinpath("engine", *rel)
    monkeypatch.delenv("LJ_VM_OBJ", raising=False)
    assert gates.lj_vm_obj(root) == ci
    write(root, "/".join(("engine",) + rel), "the VM object gen_luajit_artifacts.bat made in engine\n")
    assert gates.lj_vm_obj(root) == own
    write(root, "/".join(("engine-ci",) + rel), "the VM object of the engine build\n")
    assert gates.lj_vm_obj(root) == ci
    monkeypatch.setenv("LJ_VM_OBJ", str(work / "named.obj"))
    assert gates.lj_vm_obj(root) == work / "named.obj"
    assert gates.main(["--root", str(root), "--lj-vm"]) == 0
    assert capsys.readouterr().out.splitlines() == [f"lj_vm={work / 'named.obj'}"]


def test_tests_mark_refuses_a_run_on_a_stale_lua_runner(repos, capsys):
    root, engine, _ = repos
    marks = root / "temp" / "gates"
    write(root, "tests/lua/runlua.c", "int main() { return 0; }\n")
    write(root, "tests/lua/native_coop.cpp", "#include \"coop_routes.h\"\n")
    write(engine, "src/xrCoop/coop_routes.h", "#pragma once\n")
    commit(root, "runner sources")
    commit(engine, "a header")
    fake_lua_runner(root)
    write(engine, "src/xrCoop/coop_routes.h", "#pragma once\nint changed();\n")
    commit(engine, "the header changed: the runner must be rebuilt")

    code, out = run_tests_mark(root, capsys)  # test_lua.cmd could not rebuild: it ran the old runner, exit 0
    assert code == 1 and "stale runner" in out and not (marks / "tests.ok").exists(), out
    fake_lua_runner(root)  # rebuilt from the sources now
    code, out = run_tests_mark(root, capsys)
    assert code == 0 and (marks / "tests.ok").exists(), out
    (root.joinpath(*gates.LUA_RUNNER)).unlink()
    code, out = run_tests_mark(root, capsys)
    assert code == 1 and "no temp\\lua\\runlua.exe" in out, out


def test_tests_mark_refuses_a_runner_linked_to_another_lua51_lib(repos, capsys, monkeypatch):
    root, engine, _ = repos
    marks = root / "temp" / "gates"
    monkeypatch.delenv("LUA51_LIB", raising=False)
    lib = root.joinpath("engine-ci", "_build", "_game", "bin_dbg", "x64", "Release-AVX", "lua51.lib")
    lib.parent.mkdir(parents=True)
    lib.write_bytes(b"!<arch>\nthe LuaJIT of the engine build\n")
    write(root, "tests/lua/runlua.c", "int main() { return 0; }\n")
    write(root, "tests/lua/native_coop.cpp", "#include \"coop_routes.h\"\n")
    write(engine, "src/xrCoop/coop_routes.h", "#pragma once\n")
    commit(root, "runner sources")
    commit(engine, "a header")
    fake_lua_runner(root)
    code, out = run_tests_mark(root, capsys)
    assert code == 0 and (marks / "tests.ok").exists(), out
    # engine-ci was built again: the runner still holds the LuaJIT it was linked with
    lib.write_bytes(b"!<arch>\nthe LuaJIT of a newer engine build\n")
    code, out = run_tests_mark(root, capsys)
    assert code == 1 and "stale runner" in out and not (marks / "tests.ok").exists(), out
    # a runner stamp that only starts with the gate's (one part more, as a lib the gate did not hash) is another stamp
    fake_lua_runner(root, gates.lua_stamp(root) + "a6a7dcdf")
    code, out = run_tests_mark(root, capsys)
    assert code == 1 and "stale runner" in out and not (marks / "tests.ok").exists(), out
    fake_lua_runner(root)  # rebuilt with the new lib
    code, out = run_tests_mark(root, capsys)
    assert code == 0 and (marks / "tests.ok").exists(), out
