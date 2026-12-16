"""Finalizers of script objects inside the engine's parallel collector leave the engine side of the object to the frame
drain: the particle instance, the render light and glow, the particle of an entity action. The collector's task steps on a
worker while the frame renders, so a finalizer there must not unregister a spatial entry, delete a render object or release
render data; elsewhere it does so at once. The drain runs on the main thread after the frame's tasks are joined
(test_script_sound_gc.py checks where the drain stands). Lights and glows are held by the engine's own references, cut from
xrCore and xrEngine, so a light keeps the one reference its renderer's queue deletes it by. The list drops nothing: a frame
past the soft bound keeps every finalizer in order and is named in the log (named anew after a session's reset), a
crowded frame gives its room back, frames within the bound allocate nothing on the collector's worker and an empty drain
takes no lock."""
import shutil
import subprocess
from pathlib import Path

import pytest

from native_slice import ROOT, build, definition

CORE = ROOT / "engine/src/xrCore"
ENGINE = ROOT / "engine/src/xrEngine"
GAME = ROOT / "engine/src/xrGame"

# marker in the fixture -> (file, signature of the destructor, the out-of-class name it is built as)
DESTRUCTORS = {
    "// SCRIPT_PARTICLES_DESTRUCTOR": (GAME / "script_particles.cpp", "CScriptParticles::~CScriptParticles()", None),
    "// PARTICLE_ACTION_DESTRUCTOR": (GAME / "script_particle_action.cpp",
                                      "CScriptParticleAction::~CScriptParticleAction()", None),
    "// SCRIPT_LIGHT_DESTRUCTOR": (GAME / "script_light_inline.h", "virtual ~ScriptLight()",
                                   "ScriptLight::~ScriptLight()"),
    "// SCRIPT_GLOW_DESTRUCTOR": (GAME / "script_light_inline.h", "virtual ~ScriptGlow()", "ScriptGlow::~ScriptGlow()"),
}


# marker in the fixture -> (file, the start of the engine's definition): the references lights and glows are held by
REFERENCES = {
    "// RESPTR_BASE": (CORE / "xr_resource.h", "template <class T>\nclass resptr_base"),
    "// RESPTR_CORE": (CORE / "xr_resource.h", "template <class T, typename C>\nclass resptr_core"),
    "// RESPTRCODE_LIGHT": (ENGINE / "Render.h", "struct ENGINE_API resptrcode_light"),
    "// RESPTRCODE_GLOW": (ENGINE / "Render.h", "struct ENGINE_API resptrcode_glow"),
}
TYPEDEFS = ["typedef resptr_core<IRender_Light, resptrcode_light> ref_light;",
            "typedef resptr_core<IRender_Glow, resptrcode_glow> ref_glow;"]


@pytest.fixture(scope="module")
def finalizers(module_work):
    text = (Path(__file__).parent / "fixtures/gc_finalizers.cpp").read_text(encoding="utf-8")
    for marker, (source, start) in REFERENCES.items():
        assert marker in text
        text = text.replace(marker, definition(source, start) + ";")
    render = (ENGINE / "Render.h").read_text(encoding="utf-8-sig")
    for typedef in TYPEDEFS:
        assert typedef in render, typedef
    text = text.replace("std::vector<IRender_Light*> lights;", "\n".join(TYPEDEFS) + "\nstd::vector<IRender_Light*> lights;")
    for marker, (source, signature, out_of_class) in DESTRUCTORS.items():
        body = definition(source, signature)
        if out_of_class:
            body = out_of_class + body[len(signature):]
        assert marker in text
        text = text.replace(marker, body)
    task = definition(ENGINE / "EngineThreading.cpp", "static auto LuaGC = []()")
    text = text.replace("// GC_TASK", task + ";")
    for source in GAME.glob("script_sound_deferred.*"):
        if source.suffix in (".h", ".cpp"):
            shutil.copyfile(source, module_work / source.name)
    (module_work / "stdafx.h").write_text("", encoding="ascii")
    path = module_work / "gc_finalizers.cpp"
    path.write_text(text, encoding="utf-8")
    # GAME: coop/coop_vm_entry.h, the real header of the counter the collector's task books itself in
    return build(module_work, "cl /nologo /EHsc /std:c++17 /W4 /O2 /utf-8", [path], module_work / "gc_finalizers.exe",
                 [GAME])


@pytest.mark.parametrize("case", ["particles", "particle_action", "light", "glow", "one_queue_in_order",
                                  "host_drain", "map_drain_after_reset",
                                  "collector_enters_the_state", "past_the_bound_all_are_kept_and_named",
                                  "a_session_reset_names_crowded_frames_anew", "a_crowded_frame_gives_its_room_back",
                                  "a_finalizer_on_the_collector_allocates_nothing",
                                  "loaded_frames_within_the_bound_allocate_nothing_on_the_collector",
                                  "repeated_crowded_frames_on_the_collector", "an_empty_drain_takes_no_lock"])
def test_finalizers_on_the_collector_leave_the_engine_side_to_the_drain(finalizers, case):
    result = subprocess.run([str(finalizers), case], capture_output=True, text=True, timeout=30)
    if result.stdout:
        print(result.stdout, end="")
    assert result.returncode == 0, result.stdout + result.stderr
