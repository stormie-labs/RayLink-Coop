"""The P106 inventory generator, including the import's grep filters."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import ROOT
from gate_support import commit, init

SCRIPT = ROOT / "tools/gen_mod_names.py"


def write(root: Path, path: str, data: bytes = b"") -> None:
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)


@pytest.fixture
def inventory(work: Path) -> Path:
    (work / "stand scripts").mkdir()
    (work / "stock scripts").mkdir()
    write(work, "import.txt")
    write(work, "tools/layers.txt", b"stock-list tools/stock_files.txt\nstock engine/src/**\n")
    write(work, "tools/stock_files.txt", b"engine/src/stock.cpp\n")
    return work


def generate(root: Path, import_ref: str | None = None) -> subprocess.CompletedProcess[str]:
    import_args = ["--import", import_ref] if import_ref else ["--import-words", str(root / "import.txt")]
    return subprocess.run(
        [sys.executable, "-I", str(SCRIPT), "--root", str(root),
         "--stand-scripts", str(root / "stand scripts"), "--stock-scripts", str(root / "stock scripts"),
         "--build", "fixture-b2", *import_args],
        env=dict(os.environ, TEMP=str(root), TMP=str(root)), capture_output=True, text=True, encoding="utf-8", timeout=60,
    )


def test_generator_filters_and_merges_idempotently(inventory: Path):
    hand = b"  name DAO  # a nickname \r\nignore beta_mod\t# generic word\n debt R1 zonepath  "
    seed = b"build fixture-b1 2026-11-25 old stand 10 1\nscript earlier_mod fixture-b1\n" + hand
    write(inventory, "tools/mod_names.txt", seed)
    write(inventory, "stock scripts/stock_only.script")
    write(inventory, "stock scripts/case_only.script")
    write(inventory, "engine/gamedata/scripts/fork_mod.script")
    write(inventory, "gamedata/scripts/coop_fixture.script")
    write(inventory, "gamedata_gamma/scripts/gamma_patch.script")
    for stem in ("stock_only", "Case_Only", "fork_mod", "coop_fixture", "gamma_patch", "engine_word",
                 "new_mod", "beta_mod", "hyphen-mod", "3starts_with_digit"):
        write(inventory, f"stand scripts/{stem}.script")
    write(inventory, "engine/src/stock.cpp", b"void engine_word(); // DAO\n")
    engine = inventory / "engine"
    init(engine)
    imported = commit(engine, "imported sources")
    write(inventory, "engine/src/coop.cpp", b"beta_mod();\n// new_mod\n")
    write(inventory, "engine/src/stock.cpp", b"new_mod();\n")
    result = generate(inventory, imported)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "engine_word" in result.stdout and "earlier_mod" in result.stdout
    path = inventory / "tools/mod_names.txt"
    first = path.read_bytes()
    assert hand in first
    assert b"build fixture-b1 2026-11-25 old stand 10 1\n" in first
    assert b"build fixture-b2 " in first
    assert [line for line in first.splitlines() if line.startswith(b"script ")] == [
        b"script beta_mod fixture-b2", b"script earlier_mod fixture-b1", b"script new_mod fixture-b2",
    ]
    result = generate(inventory, imported)
    assert result.returncode == 0 and path.read_bytes() == first, result.stdout + result.stderr


def test_generator_skips_our_own_coop_layer_names(inventory: Path):
    # A stand that still carries an old co-op layer: our scripts of an earlier build, renamed or removed since, are
    # named like ours (check_layers.OUR_SCRIPT) but are no longer in the repository. They are not mod scripts: they
    # never become rows, do not count as the stand's scripts, and a row an earlier run took from such a stand goes.
    seed = (b"build fixture-b1 2026-11-25 old stand 10 1\n"
            b"script coop_compat_old fixture-b1\nscript earlier_mod fixture-b1\n")
    write(inventory, "tools/mod_names.txt", seed)
    write(inventory, "gamedata/scripts/coop_current.script")
    write(inventory, "gamedata_gamma/scripts/coop_mods_current.script")
    for stem in ("coop_current", "coop_mods_current", "coop_removed_layer", "COOP_Upper_Case", "modxml_coop_old_dialogs",
                 "coopish_mod", "modxml_other", "real_mod"):
        write(inventory, f"stand scripts/{stem}.script")
    result = generate(inventory)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "dropping 1 earlier row(s) named like ours: coop_compat_old" in result.stdout, result.stdout
    lines =(inventory / "tools/mod_names.txt").read_bytes().splitlines()
    assert [line for line in lines if line.startswith(b"script ")] == [
        b"script coopish_mod fixture-b2", b"script earlier_mod fixture-b1", b"script modxml_other fixture-b2",
        b"script real_mod fixture-b2",
    ]
    stand = (inventory / "stand scripts").resolve().as_posix().encode()
    assert [line.split(None, 3)[3] for line in lines if line.startswith(b"build fixture-b2 ")] == [stand + b" 3 3"]


@pytest.mark.parametrize("source", [b"clash_mod();\n", b'auto name = "clash_" "mod";\n'])
def test_generator_refuses_new_nonstock_collision(inventory: Path, source: bytes):
    write(inventory, "stand scripts/clash_mod.script")
    write(inventory, "engine/src/coop.cpp", source)
    result = generate(inventory)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "clash_mod" in result.stdout and "engine/src/coop.cpp:1" in result.stdout
    assert not (inventory / "tools/mod_names.txt").exists()


@pytest.mark.parametrize("row", ["name engine_word", "debt R1 engine_word"])
def test_generator_refuses_unscoped_hand_row_in_import(inventory: Path, row: str):
    write(inventory, "import.txt", b"engine_word\n")
    before = (row + "\n").encode()
    write(inventory, "tools/mod_names.txt", before)
    result = generate(inventory)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "engine_word" in result.stdout and "import" in result.stdout
    assert (inventory / "tools/mod_names.txt").read_bytes() == before


def test_generator_accepts_scoped_debt_for_an_import_word(inventory: Path):
    write(inventory, "import.txt", b"script_zone\n")
    write(inventory, "tools/mod_names.txt", b"debt R4 script_zone engine/src/coop.h\n")
    result = generate(inventory)
    assert result.returncode == 0, result.stdout + result.stderr


def test_replace_file_cleans_up_pending_on_success_and_failure(work: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from gen_mod_names import replace_file

    target = work / "list.txt"
    target.write_bytes(b"old\n")
    target.with_name(".list.txt.pending").write_bytes(b"stale\n")

    replace_file(target, b"new\n")
    assert list(work.iterdir()) == [target]
    assert target.read_bytes() == b"new\n"

    def fake_replace(self: Path, destination: Path) -> Path:
        assert self.parent == target.parent and self.name == ".list.txt.pending"
        assert destination == target
        raise PermissionError

    monkeypatch.setattr(Path, "replace", fake_replace)
    with pytest.raises(PermissionError):
        replace_file(target, b"rejected\n")
    assert list(work.iterdir()) == [target]
    assert target.read_bytes() == b"new\n"


def check_stock(root: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-I", str(SCRIPT), "--root", str(root), "--stock-scripts", str(root / "stock scripts"),
         "--check"],
        env=dict(os.environ, TEMP=str(root), TMP=str(root)), capture_output=True, text=True, encoding="utf-8",
        timeout=60,
    )


def test_generator_writes_the_stock_script_list_and_checks_it(inventory: Path):
    for stem in ("stock_only", "Case_Only", "dialogs"):
        write(inventory, f"stock scripts/{stem}.script")
    write(inventory, "stock scripts/readme.txt")
    result = generate(inventory)
    assert result.returncode == 0, result.stdout + result.stderr
    path = inventory / "tools/stock_scripts.txt"
    text = path.read_text(encoding="utf-8")
    assert [line for line in text.splitlines() if not line.startswith("#")] == ["Case_Only", "dialogs", "stock_only"]
    assert text.startswith("# ") and "the 3 .script files" in text
    assert str(inventory) not in text and inventory.as_posix() not in text and "stock scripts" not in text
    first = path.read_bytes()
    result = check_stock(inventory)
    assert result.returncode == 0 and "up to date" in result.stdout, result.stdout + result.stderr

    write(inventory, "stock scripts/new_stock.script")
    result = check_stock(inventory)
    assert result.returncode == 1 and "tools/stock_scripts.txt" in result.stdout, result.stdout + result.stderr
    assert path.read_bytes() == first
    result = generate(inventory)
    assert result.returncode == 0 and "new_stock" in path.read_text(encoding="utf-8"), result.stdout


def test_the_stock_script_list_of_the_repository_is_sorted_and_has_no_mod_script():
    text = (ROOT / "tools/stock_scripts.txt").read_text(encoding="utf-8")
    stems = [line for line in text.splitlines() if not line.startswith("#")]
    assert stems == sorted(stems) and len(stems) > 300
    rows = (ROOT / "tools/mod_names.txt").read_text(encoding="utf-8").splitlines()
    mods = {line.split()[1].casefold() for line in rows if line.startswith("script ")}
    assert mods.isdisjoint(stem.casefold() for stem in stems)


@pytest.mark.external_input
def test_generator_queries_real_gsc_import(work, monkeypatch):
    import tempfile

    from gen_mod_names import read_import_code_words, read_import_words

    engine = ROOT / "engine"
    ref = "ad9d8416"
    assert (engine / ".git").exists(), f"engine Git checkout is required: {engine}"
    probe = subprocess.run(["git", "-C", str(engine), "cat-file", "-e", f"{ref}^{{commit}}"],
                           capture_output=True, text=True, timeout=30)
    assert probe.returncode == 0, f"the engine checkout must contain import {ref}: {probe.stderr}"
    monkeypatch.setattr(tempfile, "tempdir", str(work))
    names = {"3DSS", "script_zone", "drx_da_main"}
    assert read_import_words(engine, ref, names) == {"3DSS", "script_zone"}
    assert read_import_code_words(engine, ref, {"3DSS", "script_zone"}) == {"script_zone"}
