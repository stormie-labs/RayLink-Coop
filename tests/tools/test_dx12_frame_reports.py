"""Exercise concurrent level loading, frame publication and console reads."""
import subprocess

import pytest

from native_slice import ROOT, build, code, definition, scratch


@pytest.mark.native
def test_frame_reports():
    layers = ROOT / "engine/src/Layers"
    dx = layers / "xrRenderDX12"
    command = definition(layers / "RayLinkFsr", "class CCC_FrameTimes final")
    reports = definition(dx, "class FrameReports")
    request = definition(dx, "FrameReport RequestFrameReport() {")
    set_sun = definition(dx,
                         "void SetFarSunTimings(unsigned frames, unsigned saved, unsigned reused, unsigned failures)\n{")
    with scratch("frame_reports") as work:
        unit = work / "reports.cpp"
        unit.write_text(PROBE.replace("@REPORTS@", reports).replace("@REQUEST@", request)
                        .replace("@SET_SUN@", set_sun).replace("@COMMAND@", command), encoding="utf-8")
        exe = build(work, "cl /nologo /std:c++17 /EHsc /W4 /WX", [unit], work / "reports.exe", [dx])
        subprocess.run([exe], cwd=work, check=True, timeout=15)


PROBE = r'''
#include "Device.h"
#include "FrameLatency.h"
#include <atomic>
#include <cassert>
#include <mutex>
#include <thread>
#include <vector>
#include <string>
namespace dx12 {
@REPORTS@;
FrameReports reports;
@REQUEST@
@SET_SUN@
}
struct IWriter {};
struct IConsole_Command {
    explicit IConsole_Command(LPCSTR) {}
    virtual ~IConsole_Command() = default;
    virtual void Execute(LPCSTR) = 0;
    virtual void Save(IWriter*) = 0;
    BOOL bEmptyArgsHandled{};
};
bool g_dedicated_server{};
std::vector<std::string> messages;
void Msg(const char* format, ...) {
    char line[512];
    va_list args;
    va_start(args,format);
    vsnprintf(line,sizeof(line),format,args);
    va_end(args);
    messages.emplace_back(line);
}
@COMMAND@;
int main() {
    using namespace dx12;
    CCC_FrameTimes command("r4_frame_times");
    auto invoke = [&] { messages.clear(); command.Execute(""); };
    FrameReport data{};
    data.available=true;
    data.output.submitUs=42;
    data.temporalGpuUs=43;
    data.fenceWaits.samples[static_cast<UINT>(native::FenceWait::Readback)]={3, 4.5};
    std::thread(SetFarSunTimings,44u,22u,11u,1u).join();
    g_dedicated_server=true;
    std::thread(invoke).join();
    assert(messages.size()==1 && messages[0].find("unavailable")!=std::string::npos);
    assert(!reports.Publish(data,1));
    g_dedicated_server=false;
    std::thread(invoke).join();
    assert(messages[0].find("submit 42")!=std::string::npos);
    assert(messages[1].find("temporal 43")!=std::string::npos);
    assert(messages[2].find("barriers (latest output")!=std::string::npos);
    assert(messages[3].find("frame latency: no waitable object")!=std::string::npos);
    assert(messages[4].find("readback 3/4.50")!=std::string::npos);
    assert(messages.back().find("frames 44, saved 22, reused 11, failures 1")!=std::string::npos);
    std::thread(SetFarSunTimings,0u,0u,0u,0u).join();
    assert(reports.Request().farSun.frames==44); // published snapshot is immutable
    assert(reports.Publish(data,2));
    assert(!reports.Request().farSun.frames);
    data.passes.submission=3;
    assert(reports.Publish(data,4));
    assert(reports.Request().passes.submission==3);
    assert(reports.Publish(data,5));
    for(unsigned i=1;i<=600;++i) {
        const bool active=reports.Publish(data,5+i);
        assert(active==(i<600));
    }
    assert(!reports.Request().passes.submission);
    assert(reports.Publish(data,606));
    data.passes.submission=605; // late retirement from before rearming
    assert(reports.Publish(data,607));
    assert(!reports.Request().passes.submission);
    data.passes.submission=607;
    assert(reports.Publish(data,608));
    assert(reports.Request().passes.submission==607);
    SetFarSunTimings(77,66,55,44);
    reports.Reset();
    assert(!reports.Request().available);
    reports.Reset();
    data={};
    data.available=true;
    assert(!reports.Publish(data,1));
    assert(!reports.Request().farSun.frames);
    std::atomic<unsigned> ready{};
    std::thread loader([&] {
        ++ready;
        while(ready<3) std::this_thread::yield();
        for(unsigned i=1;i<=10000;++i) {
            if(i%17==0) SetFarSunTimings(0,0,0,0);
            else SetFarSunTimings(i,2*i,3*i,4*i);
        }
    });
    std::thread reader([&] {
        ++ready;
        while(ready<3) std::this_thread::yield();
        for(int i=0;i<10000;++i) {
            const auto snapshot=reports.Request();
            assert(snapshot.output.submitUs==snapshot.temporalGpuUs);
            const auto& sun=snapshot.farSun;
            assert(sun.saved==2*sun.frames && sun.reused==3*sun.frames && sun.failures==4*sun.frames);
        }
    });
    ++ready;
    while(ready<3) std::this_thread::yield();
    for(int i=1;i<=10000;++i) {
        data.output.submitUs=data.temporalGpuUs=i;
        reports.Publish(data,UINT64(i));
    }
    reader.join();
    loader.join();
    reports.Publish(data,10001);
    assert(reports.Request().farSun.frames==10000);
}
'''


@pytest.mark.native
def test_level_workers_only_request_shadow_reset():
    r4 = ROOT / "engine/src/Layers/xrRenderPC_R4"
    for callback in ("level_Load", "level_Unload"):
        body = code(r4, f"void CRender::{callback}(")
        assert "Target->lighting.RequestSunReset()" in body
        assert "lighting.farSun" not in body
    render = code(r4, "void CRender::Render()")
    lighting = "scene_pass::BeginLighting(*Target);"
    assert render.count(lighting) == 1
    assert render.index("lens_pass::draw(*this)") < render.index(lighting) < render.index("rmNormal()")
    scene = r4.parent / "xrRenderDX12"
    begin = definition(scene, "inline void BeginLighting(")
    with scratch("lighting-view") as work:
        unit = work / "lighting.cpp"
        unit.write_text(r"""
struct { unsigned dwFrame=21; } Device;
namespace coop::lens_view { bool lens=true; bool drawing(){return lens;} }
struct CRenderTarget {
    struct {
        unsigned calls=0, frame=0;
        void BeginFrame(unsigned value){ ++calls; frame=value; }
    } lighting;
};
""" + begin + r"""
int main(){
    CRenderTarget target;
    BeginLighting(target);
    if(target.lighting.calls) return 1;
    coop::lens_view::lens=false;
    BeginLighting(target);
    if(target.lighting.calls!=1 || target.lighting.frame!=21) return 2;
}
""", encoding="utf-8")
        exe = build(work, "cl /nologo /std:c++17 /EHsc /W4 /WX /DRAYLINK_DX12",
                    [unit], work / "lighting.exe")
        subprocess.run([exe], cwd=work, check=True, timeout=15)


def test_combine_timestamps_partition_the_existing_pass():
    layers = ROOT / "engine/src/Layers"
    r4 = layers / "xrRenderPC_R4"
    body = code(r4, "void CRenderTarget::phase_combine()")
    order = ("Pass::Lighting", "Pass::Ambient", "phase_ssfx_ao();", "Pass::Indirect",
             "phase_ssfx_il();", "Pass::Reflections", "phase_ssfx_ssr();", "combine::water(*this)",
             "render_forward();", "combine::resolveScene(*this)", "Pass::Atmosphere",
             "phase_sunshafts();", "Pass::Blur", "phase_blur();", "Pass::Final",
             "combine::antialias(*this)", "Pass::Post", "phase_pp();")
    cursor = 0
    for operation in order:
        cursor = body.index(operation, cursor) + len(operation)
    water = code(r4, "inline void water(")
    assert water.index("Pass::Water") < water.index("phase_ssfx_water_blur();")
    aa = code(r4, "inline void antialias(")
    assert aa.index("Pass::Antialias") < aa.index("phase_ssfx_taa();")
