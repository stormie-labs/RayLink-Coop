"""A rebuilt scene starts with empty solar shadow cascades."""

import subprocess

import pytest

from native_slice import ROOT, build, definition


R4 = ROOT / "engine/src/Layers/xrRenderPC_R4"


@pytest.mark.parametrize("path, signature", [
    ("r4_loader.cpp", "void CRender::level_Unload()"),
    ("r4.cpp", "void CRender::reset_begin()"),
])
def test_scene_teardown_invalidates_sun_cascades(path, signature):
    teardown = definition(R4 / path, signature)
    assert "sun_cache::invalidate();" in teardown


def test_invalidate_discards_all_kept_depth(work):
    invalidate = definition(R4 / "r4_sun_cache.cpp", "void invalidate()")
    source = work / "sun_cache.cpp"
    source.write_text(
        "struct entry { bool valid = true; };\n"
        "entry s_e[3];\n"
        + invalidate
        + "\nint main() { invalidate(); for (const entry& e : s_e) if (e.valid) return 1; }\n",
        encoding="utf-8",
    )
    exe = build(work, "cl /nologo /std:c++17 /utf-8", [source], work / "sun_cache.exe")
    subprocess.run([exe], check=True, timeout=10)
