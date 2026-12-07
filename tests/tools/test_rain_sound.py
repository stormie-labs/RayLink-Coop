"""Run the real rain frame and sound-position precondition with silent/vetoed audio.

Rain is shared by player clients in both modes. Headless processes skip it;
missing audio must not stop the visible rain state machine.
"""
import subprocess

import pytest
from native_slice import ROOT, build, definition


@pytest.fixture(scope="module")
def rain_runner(module_work):
    code = r'''
#include <algorithm>
#include <cmath>
#include <iostream>
#include <stdexcept>
#include <string>
#define PROF_EVENT(...) ((void)0)
#define IC inline
#define VERIFY(value) do { if (!(value)) throw std::runtime_error("missing sound feedback"); } while (0)
#define _max std::max
const float EPS_L=0.0001f, EPS_S=0.00001f, source_offset=20.0f;
const unsigned sm_Looped=1;
template<class T> void clamp(T& value,T low,T high) { value=std::max(low,std::min(value,high)); }
struct Fvector { float x=0,y=0,z=0; Fvector& set(float a,float b,float c) { x=a;y=b;z=c;return *this; } };
struct Ros { float cube[6]={1,1,1,1,1,1}; float* get_luminocity_hemi_cube() { return cube; } };
struct CObject { Ros ros; Ros* renderable_ROS() { return &ros; } };
struct Level { CObject object; CObject* CurrentViewEntity() { return &object; } } level;
Level* g_pGameLevel=&level;
struct EnvironmentData { float rain_density=0.8f,wind_velocity=400.0f; } weather;
struct Env { EnvironmentData* CurrentEnv=&weather; } environment;
struct Persistent {
    float multiplier=1.0f; int callbacks=0; std::string file;
    Env& Environment() { return environment; }
    float OnRainSound(const char* name) { ++callbacks;file=name;return multiplier; }
} persistent;
Persistent* g_pGamePersistent=&persistent;
struct DeviceData { float fTimeDelta=1; } Device;
bool g_dedicated_server=false;
struct SoundCore { bool i_locked() { return false; } } core;
SoundCore* Sound=&core;
struct Handle { const char* file_name() { return "ambient/rain"; } } handle;
struct Emitter {
    int positions=0,ranges=0,volumes=0; float volume=0;
    void set_position(const Fvector& p) { VERIFY(p.x==0 && p.y==0 && p.z==0);++positions; }
} emitter;
struct ref_sound {
    bool has_handle=true,can_play=true,playing=false;
    int plays=0,stops=0;
    Handle* _handle() { return has_handle ? &handle : nullptr; }
    Emitter* _feedback() { return playing ? &emitter : nullptr; }
    void play(CObject*,unsigned flags) { VERIFY(flags==sm_Looped);++plays;playing=has_handle && can_play; }
    void set_position(const Fvector&);
    void set_range(float a,float b) { VERIFY(_feedback());VERIFY(a==source_offset && b==source_offset*2);++emitter.ranges; }
    void set_volume(float value) { VERIFY(_feedback());emitter.volume=value;++emitter.volumes; }
    void stop() { ++stops;playing=false; }
};
struct CEffect_Rain {
    enum States { stIdle,stWorking }; States state=stIdle;
    ref_sound snd_Ambient;
    float rain_volume=0,rain_hemi=0,rain_volume_mult=1;
    void OnFrame();
};
'''
    code += definition(ROOT / "engine/src/xrSound/Sound.h", "IC void ref_sound::set_position") + "\n"
    code += definition(ROOT / "engine/src/xrEngine/Rain.cpp", "void CEffect_Rain::OnFrame()") + "\n"
    code += r'''
void check(bool value,const char* why) { if (!value) throw std::runtime_error(why); }
int main(int argc,char** argv) {
    try {
        check(argc==3,"arguments");
        std::string scenario=argv[1],mode=argv[2];
        CEffect_Rain rain;
        if (mode=="map_server" || mode=="world_server") {
            g_dedicated_server=true;
            rain.OnFrame();
            check(rain.state==CEffect_Rain::stIdle && persistent.callbacks==0 && rain.snd_Ambient.plays==0,"headless skip");
            return 0;
        }
        if (scenario=="nosound") rain.snd_Ambient.has_handle=false;
        if (scenario=="no_emitter") rain.snd_Ambient.can_play=false;
        if (scenario=="veto") persistent.multiplier=0;
        if (scenario=="attenuated") persistent.multiplier=0.25f;
        rain.OnFrame();
        check(rain.state==CEffect_Rain::stWorking,"silent audio stopped rain state");
        check(persistent.callbacks==1,"onset callback count");
        check(persistent.file==(scenario=="nosound" ? "" : "ambient/rain"),"callback filename");
        const bool audible=scenario=="normal" || scenario=="attenuated";
        check(rain.snd_Ambient.plays==(scenario=="veto" ? 0 : 1),"veto ignored");
        check(emitter.positions==(audible ? 1 : 0) && emitter.ranges==(audible ? 1 : 0),"emitter configuration");
        if (audible) check(std::fabs(emitter.volume-0.6f*persistent.multiplier)<0.0001f,"volume attenuation");
        rain.OnFrame();
        check(persistent.callbacks==1,"callback repeated on continuation");
        check(rain.state==CEffect_Rain::stWorking,"continuation stopped rain");
        check(emitter.volumes==(audible ? 2 : 0),"volume without feedback");
        weather.rain_density=0;
        rain.OnFrame();
        check(rain.state==CEffect_Rain::stIdle && rain.rain_volume==0,"rain did not stop");
        check(rain.snd_Ambient.stops==1,"sound did not stop");
        weather.rain_density=0.8f;
        rain.OnFrame();
        check(persistent.callbacks==2 && rain.state==CEffect_Rain::stWorking,"rain restart");
        return 0;
    } catch (const std::exception& e) { std::cerr<<e.what()<<'\n';return 1; }
}
'''
    source = module_work / "rain.cpp"
    source.write_text(code, encoding="utf-8")
    return build(module_work, "cl /nologo /EHsc /std:c++14 /Od /utf-8 /W3", [source], module_work / "rain.exe")


@pytest.mark.parametrize("mode", ["coop_host", "coop_client", "server_client", "none"])
@pytest.mark.parametrize("scenario", ["nosound", "no_emitter", "veto", "normal", "attenuated"])
def test_rain_audio_lifecycle(rain_runner, mode, scenario):
    result = subprocess.run([str(rain_runner), scenario, mode], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, f"{mode}/{scenario}: {result.stdout}{result.stderr}"


@pytest.mark.parametrize("mode", ["map_server", "world_server"])
def test_headless_rain_skips_audio(rain_runner, mode):
    result = subprocess.run([str(rain_runner), "nosound", mode], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, f"{mode}: {result.stdout}{result.stderr}"