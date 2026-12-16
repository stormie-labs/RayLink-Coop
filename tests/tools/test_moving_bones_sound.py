"""Run the moving object's sound update with a muted and a working mixer."""
import subprocess

from native_slice import ROOT, build, code, declaration


def test_moving_sound_waits_for_an_emitter(module_work):
    source = ROOT / "engine/src/xrGame"
    sound = ROOT / "engine/src/xrSound"
    cpp = module_work / "motion.cpp"
    cpp.write_text("\n".join([
        STUBS,
        code(sound, "IC void ref_sound::set_position("),
        code(sound, "IC void ref_sound::set_frequency("),
        declaration(source, "static const float sm_factor"),
        declaration(source, "static const float play_threthhold"),
        code(source, "void moving_bones_snd_player::play("),
        code(source, "void moving_bones_snd_player::update("),
        CHECKS,
    ]), encoding="utf-8")
    exe = build(module_work, "cl /nologo /std:c++17 /EHsc /utf-8", [cpp], module_work / "motion.exe")
    subprocess.run([str(exe)], check=True, timeout=15)


STUBS = r"""
#include <cstdlib>
#define VERIFY(x) do { if (!(x)) std::exit(12); } while (false)
#define IC inline
struct Device { bool i_locked() const { return false; } } device;
Device* Sound = &device;
const int sm_Looped = 1;
struct Fvector { float magnitude() const { return 1.f; } };
struct Fmatrix {
    Fvector c;
    void mul_43(const Fmatrix&, const Fmatrix&) {}
    void set(const Fmatrix&) {}
};
struct CGameObject { Fmatrix XFORM() const { return {}; } };
void matrix_diff(Fvector&, Fvector&, const Fmatrix&, const Fmatrix&, float) {}

struct Channel {
    int positions = 0, frequencies = 0;
    void set_position(const Fvector&) { ++positions; }
    void set_frequency(float) { ++frequencies; }
};
struct ref_sound {
    Channel output;
    bool present = false, channel = false;
    int attempts = 0, stops = 0;
    bool _handle() const { return true; }
    Channel* _feedback() { return channel ? &output : nullptr; }
    void play_at_pos(CGameObject*, const Fvector&, int) { ++attempts; channel = present; }
    void set_frequency(float);
    void set_position(const Fvector&);
    void stop_deffered() { ++stops; }
};
struct moving_bones_snd_player {
    Fmatrix previous_position;
    Fmatrix bone_matrix() { return {}; }
    float smothed_velocity = 1.f, base_velocity = 1.f, min_factor = 0.1f, max_factor = 1.5f;
    ref_sound sound;
    void update(float, CGameObject&);
    void play(CGameObject&);
};
"""

CHECKS = r"""
int main() {
    CGameObject object;
    moving_bones_snd_player player;
    auto& sound = player.sound;
    player.update(0.01f, object);
    if (sound.attempts != 1 || sound.output.positions || sound.output.frequencies) return 1;
    sound.present = true;
    player.update(0.01f, object);
    player.update(0.01f, object);
    if (sound.attempts != 2 || sound.output.positions != 2 || sound.output.frequencies != 2) return 2;
    player.smothed_velocity = 0.f;
    player.update(0.01f, object);
    if (sound.stops != 1) return 3;
    sound.channel = false;
    player.update(0.01f, object);
    return sound.attempts != 2 || sound.output.positions != 3;
}
"""
