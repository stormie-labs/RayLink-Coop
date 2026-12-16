"""Execute the engine sound properties with and without a live playback channel."""
import re
import subprocess
from pathlib import Path

import pytest

from native_slice import ROOT, build, code, declaration

GAME = ROOT / "engine/src/xrGame"


@pytest.fixture(scope="module")
def script_sound(module_work):
    source = (Path(__file__).parent / "fixtures/script_sound.cpp").read_text(encoding="utf-8")
    source = source.replace("// PARAMS", declaration(GAME, "IC const CSound_params* GetParams();"))
    bodies = [code(GAME, "IC const CSound_params* CScriptSound::GetParams()")]
    for name in ("Volume", "Frequency", "MinDistance", "MaxDistance"):
        bodies.append(code(GAME, f"IC const float CScriptSound::Get{name}()"))
    bodies.append(code(GAME, "Fvector CScriptSound::GetPosition() const"))
    binding = code(GAME, "void CScriptSound::script_register(")
    if "coop::script_sound::properties()" in binding:
        binding = code(GAME / "coop", "inline luabind::class_<CScriptSound> properties()")
        bodies.append(code(GAME / "coop", "namespace coop::script_sound"))
        assert '.def("get_position", &position)' in binding
    for name in ("volume", "frequency", "min_distance", "max_distance", "position"):
        getter, = re.findall(r'\.property\("' + name + r'",\s*&([\w:]+),', binding)
        source = source.replace(f"GET_{name}", f"std::invoke(&{getter}, &s)")
    path = module_work / "sound.cpp"
    path.write_text(source.replace("// READS", "\n".join(bodies)), encoding="utf-8")
    return build(module_work, "cl /nologo /std:c++17 /Od /utf-8 /EHs-c-", [path], module_work / "sound.exe")


@pytest.mark.parametrize("state", ["empty", "ready", "playing", "stopped", "restarted"])
def test_script_sound_properties(script_sound, state):
    result = subprocess.run([script_sound, state], capture_output=True, timeout=10)
    assert result.returncode == 0, (state, result.returncode, result.stderr)
