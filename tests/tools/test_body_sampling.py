"""Exercise late object snapshots through the client sampler, including its first sample."""
from pathlib import Path
import math
import subprocess

import pytest

from native_slice import ROOT, build, declaration, definition


def sampling_source(core):
    sample = definition(core, "bool sample_at(const ClientBody&")
    limit = declaration(core, "constexpr u32 kMaxExtrapolateMs")
    return limit + "\n" + sample


def test_relocated_body_sampler(module_work):
    core = module_work / "relocated"
    core.mkdir()
    limit = "constexpr u32 kMaxExtrapolateMs = 150;"
    sample = "bool sample_at(const ClientBody& body) { return true; }"
    (core / "limits.h").write_text(limit, encoding="utf-8")
    (core / "pose.cpp").write_text(sample, encoding="utf-8")
    assert sampling_source(core) == limit + "\n" + sample


def test_late_ragdoll_keeps_joint_spacing(module_work):
    source = sampling_source(ROOT / "engine/src/xrGame/coop")
    (module_work / "sampling.inc").write_text(source, encoding="utf-8")
    fixture = Path(__file__).parent / "fixtures/body_sampling.cpp"
    exe = build(module_work, "cl /nologo /EHsc /std:c++17 /Od /utf-8", [fixture],
                module_work / "sampling.exe", includes=[module_work])
    lines = subprocess.check_output([exe], text=True).splitlines()
    assert len(lines) == 16
    for line in lines:
        history, creature, now, distance, x, y, velocity = map(float, line.split())
        dt = min(now - 1000, 150) / 1000
        assert x == pytest.approx(dt, abs=1e-6), line
        assert velocity == 6, line
        if creature:
            assert distance == pytest.approx(0.5), line
        else:
            assert y == pytest.approx(6 * dt), line
            assert distance == pytest.approx(math.hypot(0.5, 6 * dt), abs=1e-6), line
