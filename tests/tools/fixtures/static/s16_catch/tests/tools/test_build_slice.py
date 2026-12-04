"""A test with its own copies of the helpers."""
import subprocess

from test_weapon_brief_info import ROOT
import test_trader_identity_api as identity


def definition(where, signature):
    return ""


def test_build():
    subprocess.run(["cmd", "/c", "vcvars64.bat"], cwd=ROOT)
    from test_stand_processes import FAKE_PROCESS
    assert identity and FAKE_PROCESS
