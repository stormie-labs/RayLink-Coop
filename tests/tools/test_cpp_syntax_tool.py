"""A syntax sweep replays compiler input from a fixture CI tlog."""
import importlib
import io
import os
from pathlib import Path
import subprocess
import sys

import pytest


@pytest.fixture
def tool(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "tools"))
    return importlib.import_module("check_cpp_syntax")


@pytest.fixture
def fixture_tlog(tmp_path):
    engine = tmp_path / "working engine"
    ci = tmp_path / "ci engine"
    rel = Path("src/xrGame/coop/spaced source.cpp")
    source = engine / rel
    source.parent.mkdir(parents=True)
    source.write_text("int syntax_only;\n", encoding="ascii")
    (source.parent.parent / "xrGame.vcxproj").touch()
    flags = (f'/c /I"{ci / "src/common includes"}" /I .\\relative /DVALUE=1 '
             '/FI"forced header.h" /Yu"stdafx.h" /Yc "stdafx.h" /Fp"scratch.pch" '
             '/Fo "object file.obj" /Fd"debug.pdb" /Fa"assembly.asm" /FR"browsing.sbr" /Zi /MP8 /GL '
             f'"{ci / rel}" /link /OUT:"unexpected.exe" /PDB:"unexpected.pdb"')
    for configuration, command in (("Release-AVX", flags), ("Release", flags.replace("VALUE=1", "VALUE=99"))):
        tlog = ci / f"_build/intermediate/{configuration}/xrGame/xrGame.tlog/CL.command.1.tlog"
        tlog.parent.mkdir(parents=True)
        tlog.write_text(f"^{ci / rel}\n{command}\n", encoding="utf-16")
    return engine, ci, rel


@pytest.mark.parametrize("toolset_copy", [False, True])
def test_syntax_only_replays_chosen_command_without_outputs(tool, fixture_tlog, tmp_path, monkeypatch, capsys,
                                                           toolset_copy):
    engine, ci, rel = fixture_tlog
    if toolset_copy:
        # The engine also keeps src/xrGame/vs2022/xrGame.vcxproj; the solution builds src/xrGame/xrGame.vcxproj.
        (engine / "src/xrGame/vs2022").mkdir()
        (engine / "src/xrGame/vs2022/xrGame.vcxproj").touch()
    out = tmp_path / "syntax output"
    compiler = tmp_path / "fake cl.exe"
    compiler.touch()
    observed = []
    monkeypatch.setattr(tool, "compiler_environment", lambda: (compiler, {"INCLUDE": "fixture-vc-include"}))

    def run(args, **kwargs):
        assert args[0] == str(compiler)
        assert len(args) == 2 and args[1].startswith("@")
        response = Path(args[1][1:])
        assert response.parent == out
        body = response.read_text(encoding="ascii")
        assert body.startswith("/Zs ")
        assert "/DVALUE=1" in body and "/DVALUE=99" not in body
        assert '/FI"forced header.h"' in body
        for dropped in ("/c ", "/Yu", "/Yc", "/Fp", "/Fo", "/Fd", "/Fa", "/FR", "/Zi", "/MP",
                        "/GL", "/link", "/OUT", "/PDB", "object file.obj"):
            assert dropped not in body
        assert f'/I"{engine / "src/common includes"}"' in body
        assert f'/I"{ci / "src/common includes"}"' in body
        assert f'"{engine / rel}"' in body
        assert str(ci / rel) not in body
        assert kwargs["cwd"] == engine / "src/xrGame"
        assert "fixture-vc-include" in kwargs["env"]["INCLUDE"].split(os.pathsep)
        observed.append(response)
        return subprocess.CompletedProcess(args, 0, b"", b"")

    monkeypatch.setattr(tool.subprocess, "run", run)
    assert tool.main(["--engine-root", str(engine), "--ci-root", str(ci), "--out", str(out), str(rel)]) == 0
    assert list(out.iterdir()) == observed
    assert "1 file(s), 0 failed" in capsys.readouterr().out


def test_compiler_text_the_console_cannot_show_does_not_end_the_sweep(tool, fixture_tlog, tmp_path, monkeypatch):
    engine, ci, rel = fixture_tlog
    compiler = tmp_path / "fake cl.exe"
    compiler.touch()
    monkeypatch.setattr(tool, "compiler_environment", lambda: (compiler, {}))
    # cl.exe text decoded with replacement characters, shown on a cp1251 console (Windows PowerShell's pipe)
    monkeypatch.setattr(tool.locale, "getpreferredencoding", lambda _do_setlocale=False: "ascii")
    monkeypatch.setattr(tool.subprocess, "run",
                        lambda args, **kwargs: subprocess.CompletedProcess(args, 0, b"note: \xff template\n", b""))
    console = io.TextIOWrapper(io.BytesIO(), encoding="cp1251")
    monkeypatch.setattr(sys, "stdout", console)
    assert tool.main(["--engine-root", str(engine), "--ci-root", str(ci), "--out", str(tmp_path / "out"), str(rel)]) == 0
    console.flush()
    shown = console.buffer.getvalue().decode("cp1251")
    assert "note: ? template" in shown and "1 file(s), 0 failed" in shown


@pytest.mark.parametrize("missing", ["provider", "command"])
def test_names_missing_syntax_input(tool, fixture_tlog, tmp_path, capsys, missing):
    engine, ci, rel = fixture_tlog
    if missing == "provider":
        ci = tmp_path / "unbuilt ci"
        expected = "no CL.command.1.tlog"
    else:
        rel = Path("src/xrUnknown/unrecorded.cpp")
        (engine / rel).parent.mkdir(parents=True)
        (engine / rel).touch()
        expected = "no recorded command"
    assert tool.main(["--engine-root", str(engine), "--ci-root", str(ci), str(rel)]) != 0
    error = capsys.readouterr().err
    assert expected in error
