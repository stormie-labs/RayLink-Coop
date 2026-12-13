"""Compare complete moving-body messages with bytes captured from the engine serializer."""
import subprocess
from pathlib import Path

import pytest

from native_slice import ROOT, build, definition

SRC = ROOT / "engine/src"
GAME = SRC / "xrGame/coop"
CORE = SRC / "xrCore"
# MSVC x64 /arch:AVX, d0963d37e. Each pose has position, quaternion, linear and angular velocity.
FRACTIONS = "0000803f000000c00000003f000000000000ff7f" "ffff0c00f3ff0000f3ff0c00"
LIMITS = "000080bf000000400000000000c0004001800000" "0180ff7f00000180ff7fffff"
SAMPLES = {"coop": ("3412", FRACTIONS, LIMITS), "server": ("7856", LIMITS, FRACTIONS)}


@pytest.fixture(scope="module", params=["/Od", "/O2"])
def serializer(module_work, request):
    math = (definition(CORE, "ICF int iFloor(") + "\ntemplate <class T>\n" + definition(CORE, "IC T clampr("))
    (module_work / "math.inc").write_text(math, encoding="utf-8")
    signatures = ["enum class StateKind :", "enum SampleFlags :", "struct Pose\n{\n\tFvector p;", "class Batcher\n",
                  "u16 pack_velocity("]
    definitions = ";\n".join(definition(GAME, signature) for signature in signatures)
    (module_work / "objects.inc").write_text(definitions + ";\n", encoding="utf-8")
    return build(module_work, "cl /nologo /std:c++17 /EHsc /utf-8 /arch:AVX " + request.param,
                 [Path(__file__).parent / "fixtures/rl_entity_state.cpp"], module_work / "entity.exe",
                 includes=[module_work, SRC / "xrCoop"])


@pytest.mark.parametrize("seat", ["coop", "server"])
@pytest.mark.parametrize("count", [2, 35, 36, 42, 43])
def test_entity_state_bytes(serializer, seat, count):
    # A single large body crosses the batch budget intact. The transport handles fragmentation.
    run = subprocess.run([serializer, seat, "-0.0", str(count)], capture_output=True, text=True, timeout=10, check=True)
    entity, first, rest = SAMPLES[seat]
    expected = f"2901017856341201{entity}01{count:02x}" + first + rest * (count - 1)
    assert bytes.fromhex(run.stdout) == bytes.fromhex(expected)
