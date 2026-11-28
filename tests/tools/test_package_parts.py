"""raylink_parts.txt: tools/package.ps1 writes from tools/sets.txt which part of the package goes into which build of
the game (the launcher installs the "*" parts and the parts of the chosen build, never another build's part), and
tools/release.py verify refuses a package without that file or with another text. One function builds the text
(release.parts_text, over check_sets.parse_sets): the package runs it on its stage and verify compares with it. One
map holds the parts and the project folders they come from (release.PARTS): the package stages what it lists.

Run from the repo root: python -m pytest tests/tools/test_package_parts.py -q
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Optional

import pytest

import release
from conftest import ROOT

FIXTURES = ROOT / "tests" / "tools" / "fixtures" / "package_parts"
PARTS = "Anomaly Coop - Core/raylink_parts.txt"
HEADER = ("; written by tools/package.ps1 from tools/sets.txt: which part of this package goes into which build of "
          "the game")
ENGINE, CORE, GAMMA = "Anomaly Coop - Engine", "Anomaly Coop - Core", "Anomaly Coop - GAMMA"
RAID = "Anomaly Coop - Raid"
VERSION = "0.57.0-dev"  # release.names_for("dev", "57")


def parts_text(core: str, engine: str, gamma: str) -> str:
    return f"{HEADER}\n[parts]\n{CORE} = {core}\n{ENGINE} = {engine}\n{GAMMA} = {gamma}\n"


# the launcher builds against these exact bytes
CONTRACT = parts_text("*", "*", "gamma")

needs_powershell = pytest.mark.skipif(shutil.which("powershell") is None, reason="needs Windows PowerShell")


# ---- tools/package.ps1 ---------------------------------------------------------------------------------------------

def put(root: Path, name: str, body: str) -> None:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")


def project(work: Path, sets: Optional[Path]) -> Path:
    """A small project the packager accepts, with `sets` as its tools/sets.txt (None: no declaration at all)."""
    root = work / "project"
    inputs = {
        "gamedata/scripts/coop_main.script": "-- Package fixture.\n",
        "gamedata_gamma/scripts/coop_mods_fixture.script": "-- Build set fixture.\n",
        "engine/gamedata/scripts/axr_main.script": "-- Engine package fixture.\n",
        "engine/src/xrCoop/coop_protocol.h": "constexpr auto kProtocolVersion = 33;\n",
        "fomod/ModuleConfig.xml": "<config/>\n",
        "fomod/info.xml": "<fomod><Version>0.0.0</Version></fomod>\n",
        "packaging/readme_gamma.txt": "The package fixture includes three parts.\n",
    }
    for name, body in inputs.items():
        put(root, name, body)
    (root / "tools").mkdir()
    # the packager and the writer of the parts text it runs, with what that writer imports
    for tool in ("package.ps1", "release.py", "check_sets.py", "check_layers.py"):
        shutil.copy2(ROOT / "tools" / tool, root / "tools")
    if sets is not None:
        shutil.copy2(sets, root / "tools" / "sets.txt")
    return root


def pack(root: Path) -> tuple[subprocess.CompletedProcess, Path]:
    exe = root / "input.exe"
    exe.write_bytes(b"MZ\0RayLink Engine b57\0RayLink Engine b999 - Fatal Error\0")
    powershell = shutil.which("powershell")
    # PowerShell and the Python that writes the parts text; no git: the package names both commits "unknown (no git)"
    path = os.pathsep.join((str(Path(powershell).parent), str(Path(sys.executable).parent)))
    assert shutil.which("git", path=path) is None, path
    run = subprocess.run([powershell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                          str(root / "tools" / "package.ps1"), "-Version", VERSION, "-BuiltExe", str(exe), "-Force"],
                         cwd=root, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
                         env=dict(os.environ, PATH=path))
    return run, root / "releases" / f"anomaly-coop-{VERSION}.zip"


def says(run: subprocess.CompletedProcess, diagnostic: str) -> bool:
    """The refused package's output holds `diagnostic`; PowerShell wraps its error text at the window's width, even in
    the middle of a word, so whitespace is compared nowhere."""
    return "".join(diagnostic.split()) in "".join((run.stdout + run.stderr).split())


def packed_parts(root: Path) -> tuple[bytes, list[str]]:
    run, zip_path = pack(root)
    assert run.returncode == 0, run.stdout + run.stderr
    with zipfile.ZipFile(zip_path) as archive:
        return archive.read(PARTS), archive.namelist()


@needs_powershell
def test_the_real_declaration_yields_the_three_parts(work):
    data, names = packed_parts(project(work, ROOT / "tools" / "sets.txt"))
    assert data == CONTRACT.encode("utf-8")
    assert not data.startswith(b"\xef\xbb\xbf") and b"\r" not in data
    # every top-level part folder of the archive has exactly one line, and no line names another folder
    folders = sorted({n.split("/", 1)[0] for n in names if "/" in n} - {"fomod"})
    lines = data.decode("utf-8").splitlines()[2:]
    assert [line.split(" = ", 1)[0] for line in lines] == folders == [CORE, ENGINE, GAMMA]


@needs_powershell
@pytest.mark.parametrize(("sets", "expected"), [
    ("build_named.txt", parts_text("*", "*", "raid")),   # a build set's part goes into the build named in sets.txt
    ("anomaly.txt", parts_text("*", "*", "*")),          # an anomaly set goes into every build
], ids=["build-set", "anomaly-set"])
def test_parts_follow_the_declared_sets(work, sets, expected):
    data, _ = packed_parts(project(work, FIXTURES / sets))
    assert data.decode("utf-8") == expected


# a declaration check_sets.parse_sets refuses (the rows, a build without its map, a second set of one kind, a name
# declared twice, overlapping folders) stops the package exactly as it stops tools/check_sets.py
REFUSED_DECLARATIONS = [
    ("bad_row.txt", "tools/sets.txt: sets.txt line 3: expected '<name> <common|anomaly|build> <folder> [<map>]'"),
    ("no_map.txt", "tools/sets.txt: sets.txt line 3: a build set names its provider map, other sets do not"),
    ("second_common.txt", "tools/sets.txt: sets.txt line 3: a second common set"),
    ("twice.txt", "tools/sets.txt: sets.txt line 4: set gamma declared twice"),
    ("overlap.txt", "tools/sets.txt: sets.txt line 4: folder gamedata/scripts overlaps the folder of set common"),
]
REFUSED_IDS = ["bad-row", "no-map", "second-common", "declared-twice", "overlapping-folders"]


UNCARRIED = "set raid of tools/sets.txt (gamedata_raid/) is in no part of the package"
RAID_SCRIPT = "gamedata_raid/scripts/coop_mods_raid.script"


@needs_powershell
@pytest.mark.parametrize(("sets", "diagnostic"), [
    ("no_gamma.txt", f"part {GAMMA}: no set of tools/sets.txt declares the folder it comes from (gamedata_gamma/)"),
    *REFUSED_DECLARATIONS,
    (None, "tools/sets.txt: [Errno 2] No such file or directory"),
], ids=["undeclared-folder", *REFUSED_IDS, "no-declaration"])
def test_the_package_stops_on_a_part_the_declaration_does_not_cover(work, sets, diagnostic):
    root = project(work, FIXTURES / sets if sets else None)
    run, zip_path = pack(root)
    assert run.returncode != 0
    assert says(run, f"tools\\release.py refused the package: {diagnostic}"), run.stdout + run.stderr
    # a refused package leaves nothing behind
    assert not zip_path.exists() and not (root / "releases").exists()


@needs_powershell
def test_a_set_whose_folder_exists_and_that_no_part_carries_stops_the_package(work):
    # the set's scripts are in the project: a package without them leaves that build without its set
    root = project(work, FIXTURES / "uncarried.txt")
    put(root, RAID_SCRIPT, "-- Raid set fixture.\n")
    run, zip_path = pack(root)
    assert run.returncode != 0
    assert says(run, f"tools\\release.py refused the package: {UNCARRIED}"), run.stdout + run.stderr
    assert not zip_path.exists() and not (root / "releases").exists()


@needs_powershell
def test_a_set_declared_ahead_of_its_folder_has_no_line_and_stops_nothing(work):
    # tools/sets.txt: a declared folder that does not exist yet is not an error
    data, names = packed_parts(project(work, FIXTURES / "uncarried.txt"))
    assert data == CONTRACT.encode("utf-8")
    assert {n.split("/", 1)[0] for n in names if "/" in n} == {"fomod", CORE, ENGINE, GAMMA}


@needs_powershell
def test_a_part_folder_without_a_line_stops_the_package(work):
    # a part that a later edit of package.ps1 adds, from no project folder the release tool knows
    root = project(work, ROOT / "tools" / "sets.txt")
    script = root / "tools" / "package.ps1"
    text = script.read_text(encoding="utf-8")
    anchor = "# fomod: ModuleConfig as is, info.xml with this version\n"
    assert text.count(anchor) == 1
    extra = "New-Item -ItemType Directory -Force -Path (Join-Path $stage 'Anomaly Coop - Raid\\gamedata') | Out-Null\n"
    script.write_text(text.replace(anchor, extra + anchor), encoding="utf-8")
    run, zip_path = pack(root)
    assert run.returncode != 0
    diagnostic = "part Anomaly Coop - Raid: no row in PARTS of tools/release.py"
    assert says(run, diagnostic), run.stdout + run.stderr
    assert not zip_path.exists() and not (root / "releases").exists()


def add_raid_part(root: Path) -> None:
    """Adds the part of the raid build set to the project's tools/release.py: one row of PARTS, after the GAMMA row."""
    tool = root / "tools" / "release.py"
    text = tool.read_text(encoding="utf-8")
    rows = re.findall(r"^    Part\(\"Anomaly Coop - GAMMA\".*\n", text, re.M)
    assert len(rows) == 1, rows
    tool.write_text(text.replace(rows[0], rows[0] + f'    Part("{RAID}", "gamedata_raid"),\n'), encoding="utf-8")


@needs_powershell
def test_a_new_build_sets_part_is_one_row_of_the_release_tools_map(work, monkeypatch):
    root = project(work, FIXTURES / "uncarried.txt")
    put(root, RAID_SCRIPT, "-- Raid set fixture.\n")
    add_raid_part(root)
    run, zip_path = pack(root)
    assert run.returncode == 0, run.stdout + run.stderr
    with zipfile.ZipFile(zip_path) as archive:
        names = archive.namelist()
        data = archive.read(PARTS).decode("utf-8")
        text = archive.read("anomaly-coop-release.txt").decode("utf-8")
    # the package stages the part from its project folder and the parts text gives it its build
    assert f"{RAID}/gamedata/scripts/coop_mods_raid.script" in names
    assert data == f"{HEADER}\n[parts]\n{CORE} = *\n{ENGINE} = *\n{GAMMA} = gamma\n{RAID} = raid\n"
    parts = f"{ENGINE}, {CORE}, {GAMMA} (G.A.M.M.A. only), {RAID}"
    assert f"parts         4 MO2 mods, one installer run per part: {parts}\r\n" in text
    assert f"{GAMMA}\\gamedata 1, {RAID}\\gamedata 1\r\n" in text
    # and verify, with the same map, compares the part with its folder
    monkeypatch.setattr(release, "SETS", FIXTURES / "uncarried.txt")
    monkeypatch.setattr(release, "PARTS", (*release.PARTS, release.Part(RAID, "gamedata_raid")))
    exe_hash = hashlib.sha256((root / "input.exe").read_bytes()).hexdigest()
    got = release.check_package(root, release.names_for("dev", "57"), zip_path, exe_hash, "unknown", "unknown", 33)
    assert got["compared"] == 4


@needs_powershell
def test_the_package_keeps_its_layout_and_release_text(work):
    # the archive and its release text for the parts of the map: the layout the installer and the readmes describe
    root = project(work, ROOT / "tools" / "sets.txt")
    run, zip_path = pack(root)
    assert run.returncode == 0, run.stdout + run.stderr
    with zipfile.ZipFile(zip_path) as archive:
        names = set(archive.namelist())
        text = archive.read("anomaly-coop-release.txt").decode("utf-8")
    assert {n.split("/", 1)[0] for n in names} == {"fomod", ENGINE, CORE, GAMMA, "anomaly-coop-release.txt"}
    assert {f"{ENGINE}/bin/AnomalyCoopDX11AVX.exe", f"{ENGINE}/gamedata/scripts/axr_main.script",
            f"{CORE}/gamedata/scripts/coop_main.script", PARTS, f"{GAMMA}/gamedata/scripts/coop_mods_fixture.script",
            f"{GAMMA}/readme_gamma.txt", "fomod/info.xml", "fomod/ModuleConfig.xml"} <= names
    parts = f"{ENGINE}, {CORE}, {GAMMA} (G.A.M.M.A. only)"
    assert f"parts         3 MO2 mods, one installer run per part: {parts}\r\n" in text
    assert f"files         {ENGINE}\\gamedata 1, {CORE}\\gamedata 1, {GAMMA}\\gamedata 1\r\n" in text
    # a part whose project folder is absent is an empty gamedata folder: its place is ready before its files are
    shutil.rmtree(root / "gamedata_gamma")
    zip_path.unlink()
    run, zip_path = pack(root)
    assert run.returncode == 0, run.stdout + run.stderr
    with zipfile.ZipFile(zip_path) as archive:
        gamma = sorted(n for n in archive.namelist() if n.startswith(f"{GAMMA}/"))
        assert gamma == [f"{GAMMA}/gamedata/", f"{GAMMA}/readme_gamma.txt"]
        assert archive.read(PARTS) == CONTRACT.encode("utf-8")


def test_the_parts_text_has_one_writer():
    # TOOL-4, OWN-10: release.parts_text is the one writer of the text and check_sets.parse_sets the one reader of
    # tools/sets.txt; package.ps1 runs that writer, so no other tool carries the header or reads the rows itself
    assert release.PARTS_HEADER == HEADER
    words = "which part of this package goes into which build"
    carriers = sorted(path.relative_to(ROOT).as_posix() for path in (ROOT / "tools").rglob("*")
                      if path.suffix in (".py", ".ps1", ".sh", ".cmd")
                      and words in path.read_text(encoding="utf-8", errors="replace"))
    assert carriers == ["tools/release.py"]
    packager = (ROOT / "tools" / "package.ps1").read_text(encoding="utf-8-sig")
    assert "release.write_parts" in packager and "common|anomaly|build" not in packager


def powershell_code(text: str) -> str:
    """The script without its help block and its comments."""
    text = re.sub(r"<#.*?#>", "", text, flags=re.S)
    return "\n".join(re.sub(r"(^|\s)#.*$", "", line) for line in text.splitlines())


def test_the_parts_and_their_project_folders_have_one_map():
    # TOOL-4, OWN-10: release.PARTS is the one map of the parts and the project folders they come from; package.ps1
    # stages what release.print_layout gives it and names no part, no project folder of one and no readme of one
    code = powershell_code((ROOT / "tools" / "package.ps1").read_text(encoding="utf-8-sig"))
    assert "release.print_layout" in code
    named = [word for word in ("Anomaly Coop - ", "gamedata_gamma", "engine\\gamedata", "'gamedata'", "readme_gamma")
             if word in code]
    assert named == []


def test_the_layout_the_package_stages_is_the_map(capsys):
    assert release.print_layout() == 0
    said = capsys.readouterr().out
    # one line of JSON; its escapes carry a part named in any language past the console's code page
    assert said.isascii() and said.count("\n") == 1
    layout = json.loads(said)
    assert (layout["engine"], layout["core"], layout["parts_file"]) == (ENGINE, CORE, PARTS)
    assert [tuple(part.values()) for part in layout["parts"]] == [tuple(part) for part in release.PARTS]
    assert [(part["folder"], part["source"]) for part in layout["parts"]] == [
        (ENGINE, "engine/gamedata"), (CORE, "gamedata"), (GAMMA, "gamedata_gamma")]


# ---- tools/release.py write_parts: what the package runs on its stage ----------------------------------------------

def stage_of(work: Path, *folders: str) -> Path:
    stage = work / "stage"
    for folder in folders:
        (stage / folder).mkdir(parents=True)
    (stage / "readme_eng.txt").write_text("not a part\n", encoding="utf-8")
    return stage


def test_write_parts_writes_the_contract_into_the_core_part(work, capsys):
    stage = stage_of(work, "fomod", GAMMA, ENGINE, CORE)
    assert release.write_parts(str(stage)) == 0
    assert (stage / PARTS).read_bytes() == CONTRACT.encode("utf-8")
    assert capsys.readouterr().out == f"{PARTS}: {CORE} = *; {ENGINE} = *; {GAMMA} = gamma\n"


def test_write_parts_refuses_and_writes_nothing(work, monkeypatch, capsys):
    monkeypatch.setattr(release, "SETS", FIXTURES / "no_map.txt")
    stage = stage_of(work, "fomod", GAMMA, ENGINE, CORE)
    assert release.write_parts(str(stage)) == 1
    assert not (stage / PARTS).exists()
    assert capsys.readouterr().out.startswith(REFUSED_DECLARATIONS[1][1])


# ---- tools/release.py verify: the package's check ------------------------------------------------------------------

def archive(work: Path, parts: Optional[bytes],
            extra: Optional[dict[str, bytes]] = None) -> tuple[Path, release.Names, str]:
    """A package of the three parts without layer files (nothing to compare against the tree), and `parts` as its
    raylink_parts.txt (None: none)."""
    n = release.names_for("dev", "57")
    exe = b"MZ RayLink Engine b57\0"
    exe_hash = hashlib.sha256(exe).hexdigest()
    path = work / n.asset
    with zipfile.ZipFile(path, "w") as z:
        z.writestr(f"{ENGINE}/bin/{release.EXE_NAME}", exe)
        z.writestr("anomaly-coop-release.txt", f"Anomaly Coop {n.version}\n{'1' * 7} {exe_hash}\n"
                                               f"engine        {n.exe_labels[0]}, commit {'2' * 7}\n")
        z.writestr("fomod/info.xml", f"<fomod><Version>{n.version}</Version></fomod>")
        z.writestr("fomod/ModuleConfig.xml", "<config/>")
        z.writestr(f"{GAMMA}/gamedata/", "")
        if parts is not None:
            z.writestr(PARTS, parts)
        for name, data in (extra or {}).items():
            z.writestr(name, data)
    return path, n, exe_hash


def check(work: Path, parts: Optional[bytes], extra: Optional[dict[str, bytes]] = None) -> dict:
    path, n, exe_hash = archive(work, parts, extra)
    return release.check_package(work, n, path, exe_hash, "1" * 40, "2" * 40, None)


def test_verify_takes_the_contract_text(work):
    assert check(work, CONTRACT.encode("utf-8"))["entries"] == 6


def test_verify_refuses_a_package_without_the_parts_file(work):
    with pytest.raises(release.Refused, match=f"the package has no {PARTS}"):
        check(work, None)


@pytest.mark.parametrize("parts", [
    parts_text("*", "*", "*").encode("utf-8"),                     # the GAMMA set into every build
    parts_text("*", "gamma", "gamma").encode("utf-8"),             # the engine into one build
    parts_text("*", "*", "gamma, raid").encode("utf-8"),           # a build sets.txt does not declare
    CONTRACT.replace(f"{GAMMA} = gamma\n", "").encode("utf-8"),    # a part folder without a line
    (CONTRACT + "Anomaly Coop - Raid = raid\n").encode("utf-8"),   # a line for a part the package lacks
    CONTRACT.replace("\n", "\r\n").encode("utf-8"),                # CRLF
    b"\xef\xbb\xbf" + CONTRACT.encode("utf-8"),                    # a BOM
    CONTRACT.replace(HEADER + "\n", "").encode("utf-8"),           # no header
], ids=["gamma-everywhere", "engine-in-one-build", "undeclared-build", "line-missing", "line-extra", "crlf", "bom",
        "no-header"])
def test_verify_refuses_another_parts_text(work, parts):
    with pytest.raises(release.Refused, match="is not what tools/sets.txt yields"):
        check(work, parts)


@pytest.mark.parametrize(("sets", "diagnostic"), [
    ("no_gamma.txt", f"part {GAMMA}: no set of tools/sets.txt declares the folder it comes from (gamedata_gamma/)"),
    *REFUSED_DECLARATIONS,
], ids=["undeclared-folder", *REFUSED_IDS])
def test_verify_refuses_a_part_the_declaration_does_not_cover(work, monkeypatch, sets, diagnostic):
    monkeypatch.setattr(release, "SETS", FIXTURES / sets)
    with pytest.raises(release.Refused) as refused:
        check(work, CONTRACT.encode("utf-8"))
    assert str(refused.value).startswith(diagnostic)


def test_verify_refuses_a_set_whose_folder_exists_and_that_no_part_carries(work, monkeypatch):
    monkeypatch.setattr(release, "SETS", FIXTURES / "uncarried.txt")
    put(work, RAID_SCRIPT, "-- Raid set fixture.\n")
    with pytest.raises(release.Refused) as refused:
        check(work, CONTRACT.encode("utf-8"))
    assert str(refused.value) == UNCARRIED


def test_verify_takes_a_set_declared_ahead_of_its_folder(work, monkeypatch):
    # the project of verify (its root) has no gamedata_raid/: the set has no part yet and no line
    monkeypatch.setattr(release, "SETS", FIXTURES / "uncarried.txt")
    assert check(work, CONTRACT.encode("utf-8"))["entries"] == 6
    assert release.parts_text([CORE, ENGINE, GAMMA], work) == CONTRACT


def test_verify_refuses_a_top_level_folder_of_no_part(work):
    with pytest.raises(release.Refused, match="part docs: no row in PARTS of tools/release.py"):
        check(work, CONTRACT.encode("utf-8"), {"docs/readme.txt": b"x"})


@needs_powershell
@pytest.mark.parametrize("sets", ["sets.txt", "build_named.txt", "anomaly.txt"])
def test_verify_takes_what_the_package_writes(work, monkeypatch, sets):
    source = ROOT / "tools" / "sets.txt" if sets == "sets.txt" else FIXTURES / sets
    root = project(work, source)
    run, zip_path = pack(root)
    assert run.returncode == 0, run.stdout + run.stderr
    monkeypatch.setattr(release, "SETS", source)
    n = release.names_for("dev", "57")
    exe_hash = hashlib.sha256((root / "input.exe").read_bytes()).hexdigest()
    # no git on PATH: the package names both commits "unknown (no git)"
    got = release.check_package(root, n, zip_path, exe_hash, "unknown", "unknown", 33)
    assert got["compared"] == 3
