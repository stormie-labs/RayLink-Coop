"""Synthetic repositories, files and commands shared by the gate tests."""
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

from native_slice import ROOT

import check_gates as gates
import ci_sync as ci_tool

# the checkers of the code rules and their packages: a fake repository that runs a checker needs its packages too
CHECKERS = ("check_layers.py", "check_static.py")
CHECKER_PACKAGES = ("layers", "static_rules")
# the tools another tool imports: the gate compares engine-ci with engine HEAD through tools/ci_sync.py
TOOL_IMPORTS = {"check_gates.py": ("ci_sync.py",)}
# what tools/ci_sync.py needs of an engine: the build number header and an ignored build output folder
ENGINE_CI_FILES = {".gitignore": "_build/\n", ci_tool.BUILD_HEADER: "#pragma once\n#define RAYLINK_BUILD 0\n"}


def copy_tools(root: Path, *names: str) -> None:
    """Copy tools/<name> into a fake repository; a checker brings its packages (tools/layers, tools/static_rules), a
    tool the tools it imports."""
    (root / "tools").mkdir(parents=True, exist_ok=True)
    for name in names:
        shutil.copy2(ROOT / "tools" / name, root / "tools" / name)
        for imported in TOOL_IMPORTS.get(name, ()):
            shutil.copy2(ROOT / "tools" / imported, root / "tools" / imported)
        if name in CHECKERS:
            for package in CHECKER_PACKAGES:
                shutil.copytree(ROOT / "tools" / package, root / "tools" / package, dirs_exist_ok=True,
                                ignore=shutil.ignore_patterns("__pycache__"))


LAYERS = """\
stock-list tools/stock_files.txt
stock engine/src/**
core engine/src/xrGame/coop/**
core engine/src/xrCoop/**
srv engine/src/xrGame/coop/coop_mapserver.cpp
srv engine/src/xrGame/coop/coop_levels_xfer.cpp
srv engine/src/xrGame/coop/coop_trunk.cpp
srv engine/src/xrGame/coop/coop_mapserver_stats.cpp
srv engine/src/xrGame/coop/coop_far.cpp
srv engine/src/xrCoop/coop_scope.h
srv engine/src/xrCoop/coop_scope_detail.h
hostplay engine/src/xrCoop/coop_local_link.h
srv engine/src/xrGame/coop/srv/**
srv engine/src/xrCoop/srv/**
dying engine/src/xrCoop/coop_soft_move.h
srv gamedata/scripts/coop_srv_*.script
hostplay gamedata/scripts/coop_hostplay_*.script
srv gamedata/scripts/coop_storyline.script
gate-core gamedata/scripts/coop_storyline.script
"""
ALLOW = """\
# ceiling: 1
L1|engine/src/xrGame/coop/coop_mapserver_mixed.cpp|if (is_map_server()) x();|1
"""
FILES = {
    "engine/src/xrGame/coop/coop_items.cpp": "int items() { return 1; }\n",
    "engine/src/xrGame/coop/coop_mapserver.cpp": "int ms() { return 2; }\n",
    "engine/src/xrGame/coop/coop_mapserver_mixed.cpp": "void f() { if (is_map_server()) x(); }\n",
    "engine/src/xrGame/coop/coop_levels_xfer.cpp": "namespace coop::levels {\nbool online_at_server(u16 id)\n{\n\treturn id != 0;\n}\n}\n",
    "engine/src/xrCoop/coop_local_link.h": "#pragma once\n",
    "engine/src/xrCoop/coop_protocol.h": "constexpr int kProtocolVersion = 32;\n",
    "engine/src/xrCoop/coop_soft_move.h": "#pragma once\n",
    "engine/src/xrGame/Level.cpp": "void CLevel::f() {}\n",
    # a srv header that an Ядро file includes, and one that it includes in turn (compiled into Ядро too)
    "engine/src/xrCoop/coop_scope.h": "#pragma once\n#include \"coop_scope_detail.h\"\ninline bool reaches() { return true; }\n",
    "engine/src/xrCoop/coop_scope_detail.h": "#pragma once\ninline int detail() { return 1; }\n",
    "engine/src/xrGame/coop/coop_router.cpp": "#include \"xrCoop/coop_scope.h\"\n#include \"xrCoop/coop_local_link.h\"\n"
                                              "int route() { return reaches() ? 1 : 0; }\n",
    # server code that runs in the co-op process although srv_entry.txt does not name it: mapserver::host_incoming
    # (the engine's coop_levels.cpp:505) and mapserver_stats_frame (coop_manager.cpp:910)
    "engine/src/xrGame/coop/coop_trunk.cpp": "namespace coop\n{\nnamespace mapserver\n{\nbool host_incoming(int from)\n{\n"
                                             "\treturn from != 0;\n}\n}\n}\n",
    "engine/src/xrGame/coop/coop_levels.cpp": "namespace coop::levels\n{\nbool incoming(int from)\n{\n"
                                              "\treturn mapserver::host_incoming(from);\n}\n}\n",
    "engine/src/xrGame/coop/coop_mapserver_stats.cpp": "namespace coop\n{\nvoid mapserver_stats_frame()\n{\n}\n}\n",
    "engine/src/xrGame/coop/coop_manager.cpp": "namespace coop\n{\nvoid frame()\n{\n\tmapserver_stats_frame();\n}\n}\n",
    # server code that nothing of Ядро reaches
    "engine/src/xrGame/coop/coop_far.cpp": "namespace coop::far\n{\nint far_only() { return 3; }\n}\n",
}
MOD_FILES = {
    "gamedata/scripts/coop_items.script": "function f() end\n",
    "gamedata/scripts/coop_srv_far.script": "function f() end\n",
    "gamedata/scripts/coop_hostplay_menu.script": "function f() end\n",
    "gamedata/scripts/coop_storyline.script": "function f() end\n",
    "gamedata/configs/coop_route_npc.ltx": "[route_scripts]\ncoop_npc_adapters = host\nxr_x = view\n",
    "docs/NOTES.md": "notes\n",
    "tests/test_items.cpp": "TEST(a)\n{\n}\nTEST(b)\n{\n}\n",
    "tests/lua/test_items.lua": "-- t\n",
}


def sh(cwd: Path, *args: str) -> str:
    done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def freeze_checks(root: Path) -> None:
    """Take a fake repository's findings of both checkers as its allow lists (the lead's --write-allow --reset-ceiling
    on a tree that lands a checker): a run of T on it then judges only what changes after."""
    for checker in CHECKERS:
        done = subprocess.run([sys.executable, "-I", str(root / "tools" / checker), "--root", str(root), "--write-allow",
                               "--reset-ceiling"], capture_output=True, text=True, encoding="utf-8", errors="replace")
        assert done.returncode == 0, done.stdout + done.stderr


def write(base: Path, rel: str, text: str) -> None:
    path = base / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def init(repo: Path) -> None:
    sh(repo, "init", "-q", "-b", "main")
    sh(repo, "config", "user.name", "t")
    sh(repo, "config", "user.email", "t@example.invalid")
    sh(repo, "config", "core.autocrlf", "false")
    sh(repo, "config", "core.quotePath", "true")  # git's default: a non-ASCII path is printed quoted (B11)


def commit(repo: Path, message: str) -> str:
    sh(repo, "add", "-A")
    sh(repo, "commit", "-q", "--allow-empty", "-m", message)
    return sh(repo, "rev-parse", "HEAD")


def prepare_repos(work: Path) -> None:
    root = work / "mod"
    engine = root / "engine"
    engine.mkdir(parents=True)
    init(root)
    init(engine)
    write(root, ".gitignore", "engine/\nengine-ci/\ntemp/\n__pycache__/\n")
    write(root, "tools/layers.txt", LAYERS)
    write(root, "tools/layers_allow.txt", ALLOW)
    write(root, "tools/srv_entry.txt", "online_at_server\n")
    write(root, "tools/stock_files.txt", "engine/src/xrGame/Level.cpp\n")
    write(root, "tools/sets.txt", "common  common  gamedata\n")  # no build: a full Lua run is the plain variant
    for rel, text in MOD_FILES.items():
        write(root, rel, text)
    for rel, text in FILES.items():
        write(engine, rel[len("engine/"):], text)
    for rel, text in ENGINE_CI_FILES.items():
        write(engine, rel, text)
    commit(engine, "base")
    write(root, "tools/fork_base.txt", sh(engine, "rev-parse", "HEAD") + "\n")  # the fake engine's own fork base
    commit(root, "base")
    sh(root, "tag", "base")
    sh(engine, "tag", "base")
    stand = work / "stand"
    (stand / "gamedata").mkdir(parents=True)
    write(stand, ".raylink-stand.json", json.dumps({"format": 1, "entries": []}))
    exe = gates.stand_exe(stand)
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"MZ the stand exe")


def mark(root: Path, engine: Path, stand_exe: Path, which: str, drop: tuple[str, ...] = (), **override: str) -> None:
    exe = stand_exe
    values = {
        "mode": which,
        "mod_head": sh(root, "rev-parse", "HEAD"),
        "engine_head": sh(engine, "rev-parse", "HEAD"),
        "exe": str(exe),
        "exe_sha256": hashlib.sha256(exe.read_bytes()).hexdigest(),
        "time": "2026-11-18T14:00:00+05:00",
        "scenarios": ",".join(gates.SCENARIOS[which]),
        "dirty": "0",
        # Bind the mark to the scenarios and gamedata deployed from both HEADs.
        "scenarios_sha256": gates.scenarios_digest(root, "HEAD"),
        "gamedata_sha256": gates.gamedata_digest(root, engine, "HEAD", "HEAD"),
        # Bind the mark to the build source and to the deployed stand and profiles.
        "exe_source": sh(engine, "rev-parse", "HEAD"),
        "stand_fingerprint": gates.stand_fingerprint(exe.parent.parent),
        "stand_extra": "0",
        "stand_foreign": "",
        "profile_sha256": gates.profile_digest(root, "HEAD"),
    }
    values.update(override)
    write(root, f"temp/gates/{which}.ok", "".join(f"{k}={v}\n" for k, v in values.items() if k not in drop))


def write_tests_mark(root: Path, engine: Path, drop: tuple[str, ...] = (), **override: str) -> None:
    """A clean test verdict with both repository heads and the suite exit codes."""
    values = {"mode": "tests", "mod_head": sh(root, "rev-parse", "HEAD"), "engine_head": sh(engine, "rev-parse", "HEAD"),
              "time": "2026-11-18T14:00:00+05:00", "dirty": "0", "native": "0", "lua": "0"}
    values.update(override)
    write(root, "temp/gates/tests.ok", "".join(f"{k}={v}\n" for k, v in values.items() if k not in drop))


def run(root: Path, exe: Path, capsys, *args: str) -> tuple[int, str]:
    code = gates.main(["--root", str(root), "--exe", str(exe), "--stand", str(exe.parent.parent), *args])
    return code, capsys.readouterr().out


def ci_sync(engine: Path, ci: Path, build: int = 0) -> None:
    """engine-ci as the lead keeps it: a detached linked worktree of engine, advanced to engine HEAD by tools/ci_sync.py
    itself (the checkout, the build number, the leftovers of past checkouts removed). Its report is not the test's."""
    if not ci.exists():
        sh(engine, "worktree", "add", "-q", "--detach", str(ci), "HEAD")
    with contextlib.redirect_stdout(io.StringIO()):
        ci_tool.sync(engine, ci, build=build, dry=False)


def ci_exe(ci: Path, exe: Path, data: bytes = b"MZ the stand exe") -> None:
    """The build: engine-ci's exe written after its sources; the stand's exe is a copy of it."""
    built = ci.joinpath(*gates.CI_EXE)
    built.parent.mkdir(parents=True, exist_ok=True)
    built.write_bytes(data)
    exe.write_bytes(data)
    later = time.time() + 120
    os.utime(built, (later, later))


def ci_build(root: Path, engine: Path, exe: Path) -> Path:
    ci = root / "engine-ci"
    ci_sync(engine, ci)
    ci_exe(ci, exe)
    return ci


def required(out: str) -> str:
    return out.split("required:", 1)[1].splitlines()[0]


STAND = ROOT / "tools" / "stand"


def prepare_scenario_repo(work: Path) -> None:
    """A fake mod repository (with engine/) holding the stand tooling: tools/check_gates.py, check_layers.py,
    stand_common.ps1, tools/stand/ (stand_head.py and one probe), gamedata in all three layers; and a fake stand."""
    root = work / "mod"
    engine = root / "engine"
    engine.mkdir(parents=True)
    init(root)
    init(engine)
    write(root, ".gitignore", "engine/\nengine-ci/\ntemp/\n__pycache__/\ngamedata/scripts/coop_local.script\n")
    (root / "tools" / "stand").mkdir(parents=True)
    copy_tools(root, "check_gates.py", "check_layers.py", "stand_common.ps1", "stand_hostplay.ps1", "stand_srv.ps1",
               "ded_check.ps1", "mo2_stand.py")
    for path in STAND.iterdir():
        if path.is_file():
            shutil.copy2(path, root / "tools" / "stand" / path.name)
    write(root, "gamedata/scripts/coop_items.script", "function pick() return 1 end\n")
    write(root, "gamedata/configs/axr_options.ltx", "[x]\n")  # written by the game: never deployed
    write(root, "gamedata_gamma/scripts/coop_menu_theme.script", "function apply() end\n")
    write(engine, "gamedata/scripts/axr_main.script", "function on_game_start() end\n")
    write(engine, "gamedata/configs/mod_by_engine.ltx", "[engine]\n")
    write(engine, "gamedata/configs/mod_by_a_mod.ltx", "[engine]\n")
    write(engine, "src/x.cpp", "int x;\n")
    for rel, text in ENGINE_CI_FILES.items():
        write(engine, rel, text)
    commit(engine, "base")
    write(root, "tools/fork_base.txt", sh(engine, "rev-parse", "HEAD") + "\n")  # the fake engine's own fork base
    commit(root, "base")
    write(root, "gamedata/scripts/coop_local.script", "-- ignored, never committed\n")
    stand = work / "stand"
    (stand / "gamedata" / "configs").mkdir(parents=True)
    (stand / "bin").mkdir()
    write(stand, "gamedata/scripts/coop_items.script", "function pick() return 0 end\n")      # an older Core file
    write(stand, "gamedata/configs/mod_by_engine.ltx", "[old engine]\n")                      # from the Engine layer
    write(stand, "gamedata/configs/mod_by_a_mod.ltx", "[a mod overrides it]\n")               # a mod wins over Engine
    write(stand, "gamedata/configs/axr_options.ltx", "[the player's]\n")
    entries = [{"rel": "gamedata/configs/mod_by_engine.ltx", "source": "dev-1\\Anomaly Coop - Engine/gamedata\\configs\\mod_by_engine.ltx"},
               {"rel": "gamedata/configs/mod_by_a_mod.ltx", "source": "mo2\\mods\\12- A mod\\gamedata\\configs\\mod_by_a_mod.ltx"},
               {"rel": "gamedata/scripts/coop_items.script", "source": "dev-1\\Anomaly Coop - Core/gamedata\\scripts\\coop_items.script"}]
    (stand / ".raylink-stand.json").write_text(json.dumps({"format": 1, "entries": entries}), encoding="utf-8")
    gates.stand_exe(stand).write_bytes(b"MZ stand exe")


def add_manifest(stand: Path, *entries: dict) -> None:
    path = stand / ".raylink-stand.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["entries"] += list(entries)
    path.write_text(json.dumps(data), encoding="utf-8")


def stand_head(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-I", str(root / "tools" / "stand" / "stand_head.py"), *args],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", cwd=root)


def values(out: str) -> dict:
    return dict(l.split("=", 1) for l in out.splitlines() if re.match(r"^[a-z_0-9]+=", l))


def set_source(stand: Path, rel: str, source: str, **more) -> None:
    """The manifest names source as where the launcher took the stand's rel from (one entry per path); more: copy,
    size, modified as the launcher writes them."""
    path = stand / ".raylink-stand.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["entries"] = [e for e in data["entries"] if e["rel"].lower() != rel.lower()] + [{"rel": rel, "source": source,
                                                                                          **more}]
    path.write_text(json.dumps(data), encoding="utf-8")


def mod_link(work: Path, stand: Path, rel: str, data: bytes, readonly: bool = True,
             mod: str = "12- A mod") -> Path:
    """A mod's own file under work/mo2/mods and the stand's name for it as a hard link (the launcher's way), read-only
    like the files of some GAMMA mods; the manifest names the mod as its source (copy=false, its size and time, as the
    launcher writes a link's entry). Returns the mod's file."""
    original = work / "mo2" / "mods" / mod / rel
    original.parent.mkdir(parents=True, exist_ok=True)
    original.write_bytes(data)
    target = stand / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        target.unlink()
    os.link(original, target)
    if readonly:
        os.chmod(original, stat.S_IREAD)
    st = os.stat(original)
    set_source(stand, rel, str(original), copy=False, size=st.st_size, modified=st.st_mtime_ns)
    return original


def mod_copy(work: Path, stand: Path, rel: str, data: bytes, mod: str = "30- A mod") -> Path:
    """A mod's own file and the stand's COPY of it (copy=true: the launcher copies the places the game writes, the
    gamedata and gamedata\\configs roots). Returns the mod's file."""
    original = work / "mo2" / "mods" / mod / rel
    original.parent.mkdir(parents=True, exist_ok=True)
    original.write_bytes(data)
    target = stand / rel
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(original, target)
    st = os.stat(original)
    set_source(stand, rel, str(original), copy=True, size=st.st_size, modified=st.st_mtime_ns)
    return original


def untouched(original: Path, data: bytes, readonly: bool = True) -> bool:
    return original.read_bytes() == data and (not os.access(original, os.W_OK)) == readonly


MOD_ITEMS = b"-- the mod's own coop_items: GAMMA's, not ours\n"
MOD_USER = b"coop_world_server 1\r\ncoop_nick tester\r\n"


def fake_lua_record(marks: Path, root: Path, **override: str) -> Path:
    """The record a full green Lua run leaves for --tests-mark write (tests/lua/run_all.lua, COOP_LUA_RECORD)."""
    values = {"variants": " ".join(gates.lua_variants(root)), "filter": "", "failed": "0", "known": "0"}
    values.update(override)
    record = marks / gates.LUA_RECORD
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text("".join(f"{k}={v}\n" for k, v in values.items()), encoding="utf-8")
    return record


def fake_lua_runner(root: Path, stamp: str = "") -> Path:
    """Write a fixture runner containing a NUL-terminated stamp like the compiled runner."""
    exe = root.joinpath(*gates.LUA_RUNNER)
    exe.parent.mkdir(parents=True, exist_ok=True)
    exe.write_bytes(b"MZ\x00runlua\x00" + (stamp or gates.lua_stamp(root)).encode("ascii") + b"\x00")
    return exe
