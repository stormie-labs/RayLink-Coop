from pathlib import Path
from subprocess import CompletedProcess
from unittest.mock import Mock

import native_slice


def test_msvc_env_normalizes_mixed_case_path(monkeypatch):
    monkeypatch.setattr(native_slice.check_gates, "vcvars", lambda: Path(__file__))
    done = CompletedProcess("cmd", 0, stdout="VCToolsInstallDir=msvc\r\nPath=msvc\\bin;windows\\system32\r\n", stderr="")
    monkeypatch.setattr(native_slice.subprocess, "run", Mock(return_value=done))

    env = native_slice.msvc_env.__wrapped__()

    assert env["PATH"] == r"msvc\bin;windows\system32"
    assert "Path" not in env
