"""The Lua suite's script variants: the inputs tools/check_gates.py names (STOCK_SCRIPTS and <BUILD>_SCRIPTS, the one
resolver tests/lua/support/script_sets.lua reads), the record a Lua run leaves for tests.ok (every variant, no filter),
the runner's rows per variant and its table of known failures (it only shrinks; a listed run that passes fails), and no
Lua test opening a script input by a path of its own.
Run: python -B -m pytest -q -p no:cacheprovider tests/tools/test_lua_variants.py
"""
import os
import re
import subprocess
from pathlib import Path

import pytest

import check_gates as gates
import check_sets
from conftest import ROOT
from gate_support import fake_lua_record, fake_lua_runner, write

LUA = ROOT / "tests" / "lua"
# the calls of script_sets.lua that need the run's variant (tests/lua/run_all.lua lists the same)
VARIANT_CALLS = ("game_script(", "game_script_names(", "script_variant(", "variant_input_dir(", "variant_set_scripts(")
# the rows tests/lua/support/known_failures.lua may hold: the table only shrinks (lower this when a row goes)
KNOWN_FAILURES_CEILING = 0
# Lua test files of other work that still open a script input by a path of their own; a file leaves the list when it is
# moved to script_sets.lua (the test fails while a listed file is clean), and no file joins it
OWN_PATH_DEBT = set()
# what names a script input by its place instead of asking script_sets.lua
OWN_PATH = re.compile(r"review[/\\]+corpus|corpus[/\\]+merged|stock_scripts|stock_configs|gamma_ref|anomaly_unpack|"
                      r"anomaly-ref|RayLinkGames|E:[/\\]+GAMMA|[A-Z]:[/\\]+Projects")


def declared_builds(root: Path) -> list[str]:
    sets = check_sets.parse_sets((root / "tools" / "sets.txt").read_text(encoding="utf-8"))
    return [s.name for s in sets if s.kind == "build"]


def test_the_variants_are_a_plain_install_and_every_declared_build():
    builds = declared_builds(ROOT)
    assert builds, "tools/sets.txt declares no build: the suite would never run a build's scripts"
    assert gates.lua_variants(ROOT) == [gates.PLAIN_VARIANT] + builds


def test_script_inputs_are_the_variables_else_one_default_place(monkeypatch, work, capsys):
    monkeypatch.delenv("STOCK_SCRIPTS", raising=False)
    monkeypatch.delenv("GAMMA_SCRIPTS", raising=False)
    inputs = dict(gates.script_inputs(ROOT))
    assert inputs["STOCK_SCRIPTS"] == Path(os.path.normpath(ROOT / ".." / "anomaly-ref" / "unpacked" / "scripts"))
    assert inputs["GAMMA_SCRIPTS"] == gates.DEFAULT_STAND / "gamedata" / "scripts"
    monkeypatch.setenv("STOCK_SCRIPTS", str(work / "stock"))
    monkeypatch.setenv("GAMMA_SCRIPTS", str(work / "gamma"))
    assert dict(gates.script_inputs(ROOT)) == {"STOCK_SCRIPTS": work / "stock", "GAMMA_SCRIPTS": work / "gamma"}
    assert gates.main(["--root", str(ROOT), "--script-inputs"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        f"input=STOCK_SCRIPTS={work / 'stock'}", f"input=GAMMA_SCRIPTS={work / 'gamma'}",
        f"variants={' '.join(gates.lua_variants(ROOT))}"]


def test_a_build_without_a_stand_has_no_default_input(monkeypatch, work):
    # a build named only by its set: no folder is guessed, so the helper names RAID_SCRIPTS when a test needs it
    write(work, "tools/sets.txt", "common common gamedata\nraid build gamedata_raid tools/builds/raid.txt\n")
    monkeypatch.delenv("RAID_SCRIPTS", raising=False)
    assert [v for v, _ in gates.script_inputs(work)] == ["STOCK_SCRIPTS"]
    assert gates.lua_variants(work) == ["anomaly", "raid"]
    monkeypatch.setenv("RAID_SCRIPTS", str(work / "raid"))
    assert dict(gates.script_inputs(work))["RAID_SCRIPTS"] == work / "raid"


def test_lua_cmd_exports_the_inputs_check_gates_names():
    text = (ROOT / "tools" / "test_lua.cmd").read_text(encoding="utf-8")
    assert "--script-inputs" in text and 'if "%%A"=="input" set "%%B=%%C"' in text
    run_all = (ROOT / "tools" / "run_all_tests.cmd").read_text(encoding="utf-8")
    assert 'set "COOP_LUA_RECORD=%GATES%\\lua.record"' in run_all and 'set "COOP_LUA_VARIANTS="' in run_all


@pytest.mark.parametrize("override, why", [
    (None, "left no record of its variants"),
    ({"variants": ""}, "covered the variants []"),
    ({"variants": "anomaly gamma"}, "covered the variants [anomaly gamma]"),
    ({"filter": "npc_"}, "was filtered (npc_)"),
    ({"failed": "2"}, "recorded 2 failed file(s)"),
])
def test_tests_mark_needs_a_full_lua_run_of_every_variant(repos, capsys, override, why):
    root, engine, _ = repos
    marks = root / "temp" / "gates"
    state = marks / "tests.state"
    fake_lua_runner(root)
    fake_lua_record(marks, root)  # an old record: begin drops it with the old verdict
    assert gates.main(["--root", str(root), "--tests-mark", "begin"]) == 0
    state.write_text(capsys.readouterr().out, encoding="utf-8")
    assert not (marks / gates.LUA_RECORD).exists()
    if override is not None:
        fake_lua_record(marks, root, **override)
    code = gates.main(["--root", str(root), "--tests-mark", "write", "--state", str(state), "--native", "0", "--lua", "0"])
    out = capsys.readouterr().out
    assert code == 1 and why in out and not (marks / "tests.ok").exists(), out
    fake_lua_record(marks, root)
    code = gates.main(["--root", str(root), "--tests-mark", "write", "--state", str(state), "--native", "0", "--lua", "0"])
    out = capsys.readouterr().out
    assert code == 0, out
    assert f"lua_variants={' '.join(gates.lua_variants(root))}" in (marks / "tests.ok").read_text(encoding="ascii")


def known_failure_rows() -> list[str]:
    text = (LUA / "support" / "known_failures.lua").read_text(encoding="utf-8")
    return re.findall(r'^\s*\["([^"]+)"\]\s*=', text, re.M)


def runs_per_variant(name: str) -> bool:
    """What tests/lua/run_all.lua decides: the test asks for its run's variant (VARIANT_CALLS) itself or through a support
    file it loads."""
    def asks(text: str) -> bool:
        return any(call in text for call in VARIANT_CALLS)
    text = (LUA / name).read_text(encoding="utf-8", errors="replace")
    if asks(text):
        return True
    for rel in re.findall(r"support[/\\]([\w]+)\.lua", text):
        support = LUA / "support" / f"{rel}.lua"
        if rel != "script_sets" and support.is_file() and asks(support.read_text(encoding="utf-8")):
            return True
    return False


def test_known_failures_name_runs_of_the_suite_and_only_shrink():
    rows = known_failure_rows()
    assert len(rows) <= KNOWN_FAILURES_CEILING, (
        f"{len(rows)} known failures, the ceiling is {KNOWN_FAILURES_CEILING}: fix the new failure or report it")
    assert len(rows) == len(set(rows))
    variants = gates.lua_variants(ROOT)
    for row in rows:
        stem, *tail = row.split("@")
        assert tail and tail[-1] in variants, f"{row}: the last part is no variant of {variants}"
        assert len(tail) <= 2 and all(t in ("hostplay", "srv_world", "srv_map", "none") for t in tail[:-1]), row
        name = f"test_{stem}.lua"
        assert (LUA / name).is_file(), f"{row}: there is no tests/lua/{name}"
        assert runs_per_variant(name), f"{row}: tests/lua/{name} runs once, it has no variant rows"


def test_no_lua_test_opens_a_script_input_by_its_own_path():
    found = {}
    for path in sorted(LUA.rglob("*.lua")):
        if path.name == "script_sets.lua":
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            if OWN_PATH.search(line):
                found.setdefault(path.relative_to(LUA).as_posix(), number)
    new = {f: n for f, n in found.items() if f not in OWN_PATH_DEBT}
    assert not new, "ask tests/lua/support/script_sets.lua (stock_script, build_script, game_script, stock_data_dir) " \
                    f"instead: {new}"
    stale = sorted(OWN_PATH_DEBT - set(found))
    assert not stale, f"no longer open their own paths, take them off OWN_PATH_DEBT: {stale}"


# Tests of our common code that run it on stock-named scripts: each meets the version the run's variant has (a plain
# install's and every build's), so pinning one to a build's replacement would hide a defect of the plain install
STOCK_NAMED_PER_VARIANT = {
    "test_trader_supplies.lua": ("xr_logic", "xr_conditions", "trade_manager"),
    "test_trader_rep_modes.lua": ("xr_logic", "xr_conditions"),
    "test_mods_pdata_actor.lua": ("bind_stalker_ext", "surge_manager"),
}


@pytest.mark.parametrize("name, scripts", sorted(STOCK_NAMED_PER_VARIANT.items()))
def test_common_code_meets_the_stock_named_scripts_of_every_variant(name, scripts):
    text = (LUA / name).read_text(encoding="utf-8", errors="replace")
    for script in scripts:
        pinned = re.search(r'build_script\(\s*"\w+"\s*,\s*"' + script + r'"\s*\)', text)
        assert not pinned, f"tests/lua/{name} pins {script} to one build ({pinned.group(0)}): use game_script"
        assert f'game_script("{script}")' in text or f'stock_script("{script}")' in text, \
            f"tests/lua/{name} reads {script} through neither game_script nor stock_script"
    assert runs_per_variant(name), f"tests/lua/{name} runs once: it never meets a plain install's scripts"


def test_mission_compat_takes_the_build_scripts_by_the_provider_map():
    # which file exists never picks the input: build_script decides by the build's provider map
    text = (LUA / "test_mission_compat.lua").read_text(encoding="utf-8", errors="replace")
    assert "if not src and r.archive" not in text, "test_mission_compat.lua falls back to stock when a file is missing"
    assert not re.search(r"GAMMA_DIR\s*\.\.[^\n]*\.script", text), \
        "test_mission_compat.lua builds a build script's path itself: ask build_script"


RUNNER_TESTS = {
    # loads a stock-named script: one row per variant, COOP_LUA_VARIANT set
    "test_alpha.lua": 'dofile("tests/lua/support/script_sets.lua")\n'
                      'print("variant=" .. script_variant() .. " path=" .. game_script("probe"))\n'
                      'print("1 passed, 0 failed")\n',
    # no foreign script: one row, no variant
    "test_beta.lua": 'print("variant=" .. tostring(os.getenv("COOP_LUA_VARIANT")))\nprint("1 passed, 0 failed")\n',
    # fails on the plain install only: listed as known there
    "test_gamma.lua": 'dofile("tests/lua/support/script_sets.lua")\nlocal v = script_variant()\n'
                      'if v == "anomaly" then print("  FAIL stock") print("0 passed, 1 failed") os.exit(1) end\n'
                      'print("1 passed, 0 failed")\n',
}


def runner_tree(root: Path, known: dict[str, str]) -> None:
    write(root, "tools/sets.txt", "common common gamedata\nkit build gamedata_kit tools/builds/kit.txt\n")
    write(root, "tools/builds/kit.txt", "script probe | Kit mod | stock | \n")
    write(root, "tests/lua/run_all.lua", (LUA / "run_all.lua").read_text(encoding="utf-8"))
    write(root, "tests/lua/support/script_sets.lua", (LUA / "support" / "script_sets.lua").read_text(encoding="utf-8"))
    rows = "".join(f'\t["{k}"] = "{v}",\n' for k, v in known.items())
    write(root, "tests/lua/support/known_failures.lua", "return {\n" + rows + "}\n")
    for name, text in RUNNER_TESTS.items():
        write(root, f"tests/lua/{name}", text)
    write(root, "stock/probe.script", "-- the stock probe\n")
    write(root, "stock/_g.script", "-- stock _g\n")
    write(root, "kit/probe.script", "-- the kit's probe\n")


def run_runner(root: Path, **env: str) -> tuple[int, str, str]:
    exe = ROOT.joinpath(*gates.LUA_RUNNER)
    assert exe.is_file(), f"the Lua runner is required: {exe} (tools\\test_lua.cmd builds it)"
    record = root / "lua.record"
    # The driver writes the runner and output paths unquoted into its cmd lanes, as tools\test_lua.cmd passes them:
    # relative to the working folder, so a checkout under a folder with spaces runs the same.
    done = subprocess.run([str(exe), "tests\\lua\\run_all.lua"], cwd=root, capture_output=True, text=True, timeout=300,
                          errors="replace", env=dict(os.environ, COOP_LUA_RUNLUA=os.path.relpath(exe, root), COOP_LUA_OUT="out",
                                                     COOP_LUA_FILTER="", COOP_LUA_RECORD=str(record),
                                                     STOCK_SCRIPTS=str(root / "stock"), KIT_SCRIPTS=str(root / "kit"),
                                                     **env))
    return done.returncode, done.stdout + done.stderr, record.read_text(encoding="utf-8") if record.is_file() else ""


@pytest.mark.skipif(os.name != "nt", reason="the runner is a Windows exe started through cmd")
def test_runner_shows_each_variant_and_keeps_known_failures_honest(work):
    root = work / "mod"
    runner_tree(root, {"gamma@anomaly": "the stock probe lacks what the kit's has"})
    code, out, record = run_runner(root)
    assert code == 0, out
    rows = {m.group(2): m.group(1) for m in re.finditer(r"^  (ok|known|FAIL) +(\S+)", out, re.M)}
    assert rows == {"alpha@anomaly": "ok", "alpha@kit": "ok", "beta": "ok", "gamma@anomaly": "known", "gamma@kit": "ok"}, out
    assert "known failure: the stock probe lacks what the kit's has" in out
    texts = {p.stem: p.read_text(encoding="utf-8", errors="replace") for p in (root / "out").glob("*.txt")}
    assert "variant=anomaly" in texts["alpha@anomaly"] and str(root / "stock" / "probe.script") in texts["alpha@anomaly"]
    assert "variant=kit" in texts["alpha@kit"] and str(root / "kit" / "probe.script") in texts["alpha@kit"]
    assert "variant=nil" in texts["beta"]
    assert "[test_lua] variant anomaly: 2 runs, 0 failed, 1 known failures" in out
    assert "[test_lua] variant kit: 2 runs, 0 failed, 0 known failures" in out
    assert record.splitlines() == ["variants=anomaly kit", "filter=", "failed=0", "known=1"]

    # a listed run that passes fails the suite: the row must go
    runner_tree(root, {"gamma@kit": "listed by mistake"})
    code, out, record = run_runner(root)
    assert code == 2 and re.search(r"^  FAIL +gamma@kit .*\[variant kit\]", out, re.M), out
    assert "listed in tests\\lua\\support\\known_failures.lua (listed by mistake) but passed: remove the row" in out
    assert re.search(r"^  FAIL +gamma@anomaly .*\[variant anomaly\]", out, re.M), out
    assert "failed=2" in record

    # one variant only is a partial run: the record says so, the gate refuses it
    runner_tree(root, {"gamma@anomaly": "the stock probe lacks what the kit's has"})
    code, out, record = run_runner(root, COOP_LUA_VARIANTS="kit")
    assert code == 0 and "alpha@anomaly" not in out and "alpha@kit" in out, out
    assert record.splitlines()[0] == "variants=kit"


@pytest.mark.skipif(os.name != "nt", reason="the runner is a Windows exe started through cmd")
def test_a_missing_input_fails_the_test_and_names_it(work):
    root = work / "mod"
    runner_tree(root, {})
    (root / "kit" / "probe.script").unlink()
    code, out, _ = run_runner(root)
    assert code == 2, out  # gamma@anomaly fails unlisted, alpha@kit fails on its input
    text = (root / "out" / "alpha@kit.txt").read_text(encoding="utf-8", errors="replace")
    assert "build kit provides probe.script, but it is missing" in text and "(input KIT_SCRIPTS)" in text, text
