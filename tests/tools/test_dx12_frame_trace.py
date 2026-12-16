"""Exercise bounded frame recording, late GPU completion and parallel task ownership."""
import csv
import re
import subprocess
import sys

import pytest

from dx12_trace_summary import select, summarize

from native_slice import ROOT, build, definition, scratch

pytestmark = pytest.mark.native

DX12 = ROOT / "engine/src/Layers/xrRenderDX12"


def test_scheduler_messages_are_not_frame_errors():
    runner = (ROOT / "tools/stand/perf_frame_pair.ps1").read_text(encoding="utf-8-sig")
    errors = re.compile(re.search(r"\$FrameError = '([^']+)'", runner)[1], re.I)
    output = definition(ROOT / "engine/src/xrEngine", "inline void Save()")
    messages = re.findall(r'Msg\("([^"]+peak [^"]+)"', output)
    assert messages and errors.search("! [frame-probe] allocation failed")
    for message in messages:
        assert not errors.search(message), message


def test_sun_call_boundaries():
    sun = DX12.parent / "xrRender/R_sun.cpp"
    render = definition(DX12.parent / "xrRenderPC_R4/r4_R_render.cpp", "void CRender::Render()")
    start = render.index("render_sun_cascades();")
    blend = "Target->accum_direct_blend();"
    code = SUN.replace("// SUN_PASS", render[start:render.index(blend, start) + len(blend)])
    accum = definition(sun.with_name("SunShadowMap.h"), "inline void accumulate_cascade(")
    code += "namespace sun {\n" + accum + "\n}\n"
    code += definition(sun, "void CRender::render_sun_cascades()") + "\n"
    code += definition(sun, "void CRender::render_sun_cascade(") + "\n"
    with scratch("sun-boundaries") as work:
        unit = work / "sun.cpp"
        unit.write_text(code, encoding="utf-8")
        for mode in ("native", "legacy"):
            flags = "cl /nologo /EHsc /std:c++17 /W4 /WX"
            if mode == "native":
                flags += " /DRAYLINK_DX12"
            exe = build(work, flags, [unit], work / (mode + ".exe"), [DX12])
            subprocess.run([exe], cwd=work, check=True, timeout=15)


def test_frame_trace():
    with scratch("frame-trace") as work:
        unit = work / "trace.cpp"
        mark = definition(DX12 / "Device.cpp", "void MarkPass(")
        graphics = definition(DX12 / "Native/Pipelines.cpp", "HRESULT Pipelines::Graphics(")
        unit.write_text(PROBE.replace("// MARK_PASS", mark).replace("// GRAPHICS", graphics), encoding="utf-8")
        level = work / "level.cpp"
        level.write_text(LEVEL, encoding="utf-8")
        exe = build(work, "cl /nologo /EHsc /std:c++17 /W4 /WX /DRAYLINK_DX12", [unit, level],
                    work / "trace.exe", [DX12])
        subprocess.run([exe], cwd=work, check=True, timeout=15)
        files = list(work.glob("frame_probe_*.csv"))
        assert len(files) == 1
        with files[0].open(newline="", encoding="utf-8") as stream:
            reader = csv.DictReader(stream)
            assert reader.fieldnames and len(set(reader.fieldnames)) == len(reader.fieldnames)
            rows = [{key: int(value) for key, value in row.items()} for row in reader]
        assert len(rows) == 3600
        assert all(None not in row and len(row) == len(reader.fieldnames) for row in rows)
        assert [rows[0][k] for k in ("focused", "cap_requested_fps", "cap_background_fps",
                                     "cap_effective_fps", "cap_target_us", "cap_reason", "paused",
                                     "menu_active")] == [0, 0, 60, 60, 16667, 2, 0, 0]
        assert [rows[0]["camera_" + k] for k in ("valid", "yaw_mdeg", "pitch_mdeg", "fov_mdeg")] == [
            1, 359000, -2500, 70000]
        assert rows[1]["camera_valid"] == 0 and rows[1]["camera_yaw_mdeg"] == -1
        assert [row["camera_turn_mdeg"] for row in rows[:5]] == [-1, -1, -1, 2000, 0]
        for part in ("move", "render", "output", "join", "pre_render", "transforms", "bones", "game",
                     "lua_gc", "opaque", "sun", "lights", "combine", "lights_emissive", "lights_normal",
                     "lights_pending", "lights_volumetric_blur"):
            assert rows[0][part + "_cycles"] >= 0
        end = rows[0]["game_start"]
        for key in ("game_hud", "game_sound", "game_scheduler", "game_parallel", "game_callbacks"):
            assert end <= rows[0][key + "_start"] <= rows[0][key + "_end"] <= rows[0]["game_end"]
            assert rows[0][key + "_tid"] == rows[0]["game_tid"]
            assert rows[0][key + "_cycles"] >= 0
            assert rows[1][key + "_start"] == rows[1][key + "_end"] == 0
            assert rows[1][key + "_cycles"] == -1
            end = rows[0][key + "_end"]
        assert [rows[0]["scheduler_" + k] for k in (
            "batch", "calls", "oldest_ms", "pending_ms", "ticks", "peak_ticks", "peak_index"
        )] == [4, 3, 17, 9, 12, 8, 2]
        assert rows[1]["scheduler_calls"] == rows[1]["scheduler_pending_ms"] == -1
        assert rows[0]["scheduler_peak_binder_ticks"] == 6
        assert rows[1]["scheduler_peak_binder_ticks"] == -1
        assert rows[0]["bones_tid"] != rows[0]["tid"]
        assert rows[0]["lights_normal_gpu_us"] == 0 and rows[1]["lights_normal_gpu_us"] == -1
        assert rows[1]["lights_volumetric_blur_cycles"] == rows[1]["bones_cycles"] == -1
        assert rows[0]["lua_gc_heap_begin_bytes"] == rows[0]["lua_gc_heap_end_bytes"] == 123456
        assert rows[0]["lua_gc_step_budget"] == rows[0]["lua_gc_call_limit"] == -1
        assert rows[0]["lua_gc_stop_reason"] == 1 and rows[0]["lua_gc_path"] == 1
        assert rows[1]["lua_gc_stop_reason"] == 0
        assert rows[0]["move_client_receive_us"] >= 0
        assert rows[0]["move_game_events_us"] >= 0
        assert rows[0]["move_spawn_events_us"] == 0
        assert rows[0]["move_level_inherited_us"] >= 0
        assert rows[0]["move_spawn_sort_wait_us"] >= 0
        assert rows[0]["move_spawn_sort_us"] == 0
        assert rows[0]["move_objects_us"] > 0 and rows[0]["move_scheduler_us"] > 0
        parts = ("move_scheduler_actor_rest_us", "move_scheduler_actor_binder_dispatch_us", "move_scheduler_other_us")
        assert all(rows[0][key] > 0 and rows[1][key] == -1 for key in parts)
        assert abs(sum(rows[0][key] for key in parts) - rows[0]["move_scheduler_us"]) <= 2
        cycles = [rows[0][key[:-3] + "_cycles"] for key in parts]
        assert min(cycles) >= 0 and sum(cycles) == rows[0]["move_scheduler_cycles"]
        assert rows[0]["move_spawn_events_cycles"] == 0 and rows[1]["move_spawn_events_cycles"] == -1
        assert rows[1]["move_objects_us"] == rows[1]["move_scheduler_us"] == -1
        for field in ("client_receive", "game_events", "spawn_events", "level_inherited", "spawn_sort_wait", "spawn_sort"):
            assert rows[1][f"move_{field}_us"] == -1
        assert rows[0]["opaque_pso_creates"] == 2 and rows[0]["opaque_pso_create_us"] == 1300
        assert rows[0]["opaque_pso_max_us"] == 900 and rows[0]["opaque_static_packets"] == 17
        assert rows[0]["opaque_dynamic_sort_us"] == 420 and rows[0]["opaque_sort_wait_us"] == 13
        assert [r["lua_gc_steps"] for r in rows[:2]] == [2, 0]
        assert rows[0]["lua_gc_steps_us"] > rows[0]["lua_gc_step_max_us"] > 0
        assert rows[1]["lua_gc_steps_us"] == rows[1]["lua_gc_step_max_us"] == 0
        assert 1 <= rows[0]["lua_gc_peak_step"] <= 2
        assert rows[0]["lua_gc_peak_end"] > rows[0]["lua_gc_peak_start"]
        assert rows[0]["lua_gc_cycle_end"] >= rows[0]["lua_gc_peak_end"]
        assert rows[0]["lua_gc_cycle_bytes"] == 123456
        assert rows[1]["lua_gc_cycle_bytes"] == -1
        assert rows[1]["lua_gc_peak_step"] == rows[1]["lua_gc_cycle_end"] == 0
        assert rows[1]["opaque_pso_creates"] == 0
        assert rows[2]["opaque_pso_creates"] == -1
        for field, value in (("draw_commands", 11), ("target_prepares", 3), ("target_binds", 2),
                             ("pso_selects", 7), ("pso_binds", 6)):
            assert [row["opaque_" + field] for row in rows[:3]] == [value, 0, -1]
        assert [row["sun_passes"] for row in rows[:3]] == [2, 1, 0]
        assert [row["sun_far_restores"] for row in rows[:3]] == [1, 0, -1]
        for i, name in enumerate(("near", "middle", "far")):
            assert [r[f"sun_{name}_static_packets"] for r in rows[:3]] == [2*i, -1, -1]
            assert [r[f"sun_{name}_dynamic_packets"] for r in rows[:3]] == [2*i+1, -1, -1]
        assert rows[0]["sun_blend_calls"] == 2 and rows[0]["sun_blend_us"] == 3
        for field in ("pso_creates", "pso_create_us"):
            values = [r["sun_far_accum_" + field] for r in rows[:4]]
            assert values[1:] == [-1, -1, 0]
        assert rows[0]["sun_far_accum_pso_creates"] == 2
        assert rows[0]["sun_far_accum_pso_create_us"] >= 1000
        assert rows[0]["sun_far_accum_direct_us"] == 3
        assert rows[2]["sun_far_accum_direct_us"] == -1
        assert rows[0]["sun_rays_us"] == 1
        for cascade in ("near", "middle", "far"):
            assert rows[0][f"sun_{cascade}_calls"] == 2
            for stage in ("prepare", "traverse", "capture", "map", "accum"):
                field = f"sun_{cascade}_{stage}_us"
                assert rows[0][field] >= 0 and rows[2][field] == -1
        for index, cascade in enumerate(("near", "middle", "far")):
            for offset, stage in enumerate(("prepare", "traverse", "capture", "map", "accum"), 1):
                assert rows[3][f"sun_{cascade}_{stage}_us"] == 10 * index + offset
        assert rows[1]["sun_far_map_us"] == 0 and rows[1]["sun_far_capture_us"] == -1
        assert rows[1]["sun_blend_calls"] == 0 and rows[1]["sun_blend_us"] == -1
        assert rows[2]["sun_near_calls"] == -1 and rows[2]["sun_blend_calls"] == -1
        assert rows[-1]["fence"] == 0 and rows[-1]["sun_gpu_us"] == -1
        for row in rows[:-1]:
            assert row["fence"] == row["frame"] + 100
            assert row["sun_gpu_us"] == row["frame"]
            assert row["marked_gpu_us"] == 4100
            assert (row["submit_us"], row["present_us"], row["fence_wait_total_us"]) == (
                11, 23, 7 * row["frame"])
            assert row["sun_end"] - row["sun_start"] == 2
        selected = select(rows)
        assert len(selected) == 40
        assert all(row["limit_us"] is not None and row["inactive_us"] is None for row in selected)
        assert all(row["game_tid"] == row["main_tid"] for row in selected)
        # Pin the exported distinction between measured zero and absent data,
        # independent of which frames happen to land near the median.
        details = [summarize(row, None) for row in rows[:3]]
        assert details[0]["move_client_receive_us"] == rows[0]["move_client_receive_us"]
        assert details[0]["move_spawn_events_us"] == 0
        assert details[1]["move_game_events_us"] is None
        assert [row["opaque_pso_creates"] for row in details] == [2, 0, None]
        assert details[0]["opaque_pso_create_us"] == 1300
        assert [row["opaque_pso_binds"] for row in details] == [6, 0, None]
        assert details[0]["opaque_us"] > 0
        summary = work / "summary.csv"
        tool = ROOT / "tests/tools/dx12_trace_summary.py"
        subprocess.run([sys.executable, "-B", tool, files[0], summary], cwd=work, check=True, timeout=15)
        with summary.open(newline="", encoding="utf-8") as stream:
            exported = list(csv.DictReader(stream))
        assert len(exported) == 40
        for record, expected in zip(exported, selected):
            assert record == {key: "" if value is None else str(value) for key, value in expected.items()}
            assert record["submit_us"] == "11" and record["present_us"] == "23"
            matched = int(record["frame"]) < 3600
            assert record["marked_gpu_us"] == ("4100" if matched else "")
            assert record["sun_gpu_us"] == (record["frame"] if matched else "")
            assert float(record["sun_us"]) > 0
            if int(record["frame"]) > 1:
                assert record["fence_wait_delta_us"] == "7"


SUN = r"""
#include "SunWork.h"
#include <array>
#include <cassert>
#define PROF_EVENT(x)
using u32=unsigned;
struct light { light* _get(){return this;} };
struct { light sun_adapted; } Lights;
struct { int mView{},mProject{}; } Device;
struct { void set_xform_world(int){} void set_xform_view(int){} void set_xform_project(int){} } RCache;
enum { PHASE_SMAP, SE_SUN_NEAR, SE_SUN_MIDDLE, SE_SUN_FAR };
int corners,facetable,Fidentity,step;
struct CRender;
namespace sun {
struct Graph {
    void traverse(int,int,int,int){assert(step++%5==1);}
    void r_dsgraph_capture(bool a,bool b){assert(!a && b && step++%5==2);}
};
struct cascade { bool reset_chain{}; int rays{},cull_frustum{},cull_COP{},cull_xform{},xform{},bias{}; Graph GMCascade; };
void prepare_sun_rays(int,int,int){step=0;}
void draw_shadow_map(CRender&,unsigned i,light&){
    RL_SUN_SCOPE(cascades[i].map);
    assert(i==unsigned(step/5) && step++%5==3);
}
void report_history(int){}
}
struct TargetStub {
    struct { int farSun{}; } lighting;
    bool need_to_render_sunshafts(){return false;}
    void phase_accumulator(){dx12::sun_work::Span create(dx12::sun_work::farGraphics);}
    void accum_direct_cascade(int,int,int,int){assert(step++%5==4);}
    void increment_light_marker(){assert(step==15);}
    void accum_direct_blend(){++step;}
};
struct CRender {
    int phase{},pOutdoorSector{};
    std::array<sun::cascade,3> m_sun_cascades{};
    TargetStub storage,*Target=&storage;
    void render_sun_cascades();
    void render_sun_cascade(unsigned);
    void run(){ // SUN_PASS
    }
};
static void prepare_sun_cascade(CRender&,unsigned i){assert(i==unsigned(step/5) && step++%5==0);}
int main(){
    CRender render;
    render.run();
    assert(step==16);
    dx12::sun_work::Work w;
    dx12::sun_work::Mark(&w,true);
    render.run();
    dx12::sun_work::Mark(&w,false);
    assert(step==16);
#ifdef RAYLINK_DX12
    assert(w.farGraphics.calls==1 && w.farDirect.calls==1 && !dx12::sun_work::farGraphics);
    assert(w.rays.calls==1 && w.blend.calls==1);
    for(auto& c:w.cascades)
        assert(c.prepare.calls==1 && c.traverse.calls==1 && c.capture.calls==1 &&
               c.map.calls==1 && c.accum.calls==1);
#else
    assert(!w.rays.calls && !w.blend.calls);
#endif
}
"""

# xrGame is compiled separately without the renderer define. Its calls must
# share the active Move destination with xrEngine and still run outside Move.
LEVEL = r"""
#undef RAYLINK_DX12
#include "../../xrEngine/frame_move_trace.h"
int heapReads = 0;
enum { LUA_GCCOUNT, LUA_GCCOUNTB };
struct State {
    State& script_engine() { return *this; }
    State* lua() { return this; }
};
State& ai() { static State state; return state; }
int lua_gc(State*, int query, int) {
    ++heapReads;
    return query == LUA_GCCOUNT ? 120 : 576;
}
#include "../../xrGame/coop/coop_lua_heap_trace.inl"
int receive() {
    int calls = 0;
    RL_MOVE_CALL(ClientReceive, ++calls);
    return calls;
}
"""

PROBE = r"""
int receive();
#include "../../xrEngine/frame_trace_scope.h"
#include <cassert>
#include <thread>
#include <cstdio>
#include <cstring>
using string_path = char[512];
#define xr_sprintf sprintf_s
void Msg(const char*, ...) {}
struct {
    void update_path(string_path& path, const char*, const char* name) { strcpy_s(path, name); }
} FS;
#include "../../xrEngine/frame_trace_output.h"
extern int heapReads;
using namespace dx12::trace;
namespace dx12 {
struct FakeGpu {
    bool inLens = false;
    bool samplePasses = false;
    struct Recorder {
        Recorder& Frames() { return *this; }
        unsigned calls{};
        void MarkPass(native::Pass, bool) { ++calls; }
    } recorder;
} *gpu = nullptr;
// MARK_PASS
}

// Exercise the real cache-miss callback without a GPU. Failed driver calls
// still cost recording time, while a cache hit must contribute nothing.
#include <d3d12.h>
namespace dx12::native {
struct Driver {
    int CreateGraphicsPipelineState(const D3D12_GRAPHICS_PIPELINE_STATE_DESC*, REFIID, void**) {
        std::this_thread::sleep_for(std::chrono::milliseconds(1));
        return -1;
    }
};
struct Cache {
    bool graphics;
    Driver* device;
    int Create(const D3D12_GRAPHICS_PIPELINE_STATE_DESC& desc, ID3D12PipelineState** state) {
        return device->CreateGraphicsPipelineState(&desc, __uuidof(ID3D12PipelineState), reinterpret_cast<void**>(state));
    }
    template<class Make>
    int Lookup(bool hit, const D3D12_GRAPHICS_PIPELINE_STATE_DESC&, ID3D12PipelineState** out, bool, Make make) {
        return hit ? 0 : make(out);
    }
};
struct Pipelines {
    Cache* cache;
    HRESULT Graphics(const D3D12_GRAPHICS_PIPELINE_STATE_DESC&, ID3D12PipelineState**);
};
// GRAPHICS
void exerciseGraphics() {
    Driver device;
    Cache cache{true, &device};
    Pipelines p{&cache};
    ID3D12PipelineState* state;
    assert(p.Graphics({}, &state)==0);
    cache.graphics=false;
    assert(p.Graphics({}, &state)==-1);
}
}

void measureSun(unsigned frame) {
    using namespace dx12::sun_work;
    constexpr auto pass = dx12::native::Pass::Sun;
    assert(!current);
    if (frame == 1) {
        for (unsigned view=0; view<2; ++view) {
            dx12::MarkPass(pass, true);
            assert(current);
            current->rays.Add(400);
            current->blend.Add(1250);
            for (unsigned i=0; i<3; ++i) {
                RL_SUN_MEASURE(cascades[i].prepare, (void)0);
                RL_SUN_MEASURE(cascades[i].traverse, (void)0);
                RL_SUN_MEASURE(cascades[i].capture, (void)0);
                struct Queue { unsigned n{}; unsigned size() const { return n; } };
                struct { Queue mapStaticPasses[2][2], mapDynamicPasses[2][2]; } queues{};
                queues.mapStaticPasses[1][1].n = i;
                queues.mapDynamicPasses[0][0].n = i;
                queues.mapDynamicPasses[1][0].n = view;
                Queued(i, queues);
                RL_SUN_MEASURE(cascades[i].map, (void)0);
                RL_SUN_ACCUM(i);
                dx12::native::exerciseGraphics();
                if (i == 2) {
                    current->farDirect.Add(1500);
                    std::thread other([] { assert(!farGraphics); });
                    other.join();
                }
            }
            if (view) Restored(2);
            std::thread worker([] {
                assert(!current);
                RL_SUN_SCOPE(blend);
                Restored(2);
            });
            worker.join();
            dx12::MarkPass(pass, false);
            assert(!current);
        }
    } else if (frame == 2) {
        dx12::MarkPass(pass, true);
        current->cascades[2].map.Add(0);
        dx12::MarkPass(pass, false);
    } else if (frame == 4) {
        dx12::MarkPass(pass, true);
        for (unsigned i=0; i<3; ++i) {
            auto& c = current->cascades[i];
            unsigned us = 10*i;
            for (auto* sample : {&c.prepare, &c.traverse, &c.capture, &c.map, &c.accum})
                sample->Add(++us * 1000);
        }
        dx12::MarkPass(pass, false);
    }
}
int main() {
    // The second camera must consume just one pair of slots, even if the
    // main view starts immediately after it in the same command list.
    dx12::FakeGpu device;
    dx12::gpu = &device;
    device.samplePasses = true;
    using P = dx12::native::Pass;
    dx12::MarkPass(P::Lens, true);
    dx12::MarkPass(P::Opaque, true);
    dx12::MarkPass(P::Opaque, false);
    dx12::MarkPass(P::Lens, false);
    dx12::MarkPass(P::Opaque, true);
    dx12::MarkPass(P::Opaque, false);
    assert(device.recorder.calls == 4 && !device.inLens);
    dx12::gpu = nullptr;
    dx12::MarkPass(dx12::native::Pass::Sun, true);
    assert(!dx12::sun_work::current);
    dx12::MarkPass(dx12::native::Pass::Sun, false);
    Capture<2, 1> c;
    assert(!c.Begin() && !c.Current());
    assert(c.Request() && !c.Request());
    auto* a = c.Begin();
    assert(a && a->ticket);
    const auto old = a->ticket;
    std::thread worker([&] { Span timer(c.Current(), Part::Bones); });
    { Span timer(a, Part::Render); }
    worker.join();
    assert(a->parts[int(Part::Bones)].thread != a->parts[int(Part::Render)].thread);
    Interval migrated;
    migrated.Start();
    std::thread finish([&] { migrated.Stop(); });
    finish.join();
    assert(migrated.cycles == -1);
    assert(!c.End(10));
    auto* b = c.Begin();
    assert(b && b != a);
    dx12::native::PassTimings gpu;
    gpu.submission = 71;
    c.Receive(old, gpu);
    assert(a->gpu.submission == 71 && !b->gpu.submission);
    assert(!c.End(11));
    assert(!c.Begin() && !c.Current() && !c.Request());
    gpu.submission = 72;
    c.Receive(b->ticket, gpu);
    assert(c.End(12));
    assert(c.Rows()[0].frame == 10 && c.Rows()[1].frame == 11);
    assert(c.Rows()[1].gpu.submission == 72);
    c.Release();
    assert(c.Request());
    auto* next = c.Begin();
    c.Receive(old, gpu);
    assert(next->ticket != old && !next->gpu.submission);

    int disabledCalls = 0;
    assert(RL_LUA_STEP(++disabledCalls) == 1 && disabledCalls == 1 && heapReads == 0);

    // Drive the real exporter to capacity with a one-frame delay and an
    // unmatched last submission. Feed its CSV straight to the Python reader.
    assert(capture.Request());
    UINT64 pending = 0;
    for (unsigned frame = 1; frame <= capacity; ++frame) {
        BeginFrame();
        auto* row = capture.Current();
        assert(row);
        assert(activeGc.load() == &row->gc);
        if (frame >= 3 && frame <= 5)
            row->camera = coop::frame_probe::camera(frame == 3 ? 359.f : 1.f, 0.f, 70.f);
        if (frame == 1) {
            row->camera = coop::frame_probe::camera(-1.f, -2.5f, 70.f);
            row->cap = coop::frame_probe::pacing(false, 0, 60, 60, 0, 0, 1.f / 60);
            std::thread bones([] { Span task(Part::Bones); });
            { Span task(Part::PreRender); }
            { Span task(Part::Transforms); }
            { Span task(Part::Render); }
            { Span task(Part::Output); }
            bones.join();
            using P = dx12::native::Pass;
            for (auto pass : {P::Opaque, P::Lights, P::LightsEmissive, P::LightsNormal, P::LightsPending,
                              P::LightsVolumetricBlur, P::Combine}) {
                dx12::MarkPass(pass, true);
                dx12::MarkPass(pass, false);
            }
            Span move(Part::Move);
            auto& received = row->move[unsigned(MovePart::ClientReceive)];
            assert(!received.measured && receive() == 1 && received.measured);
            // Seed a known tick count so overwriting the first call fails even on a coarse clock.
            const UINT64 seed = UINT64{1} << 50;
            received.Add(seed, 0);
            assert(receive() == 1 && received.ticks >= seed);
            received.ticks -= seed;
            RL_MOVE_CALL(GameEvents, (void)0);
            row->move[unsigned(MovePart::SpawnEvents)].Add(0, 0);
            auto& wait = row->move[unsigned(MovePart::SpawnSortWait)];
            RL_MOVE_CALL(SpawnSortWait, (void)0);
            assert(wait.measured);
            wait.Add(seed, 0);
            UINT64 stopped;
            {
                MoveCall timer(MovePart::SpawnSortWait);
                timer.Stop();
                stopped = wait.ticks;
                Sleep(1);
                timer.Stop();
            }
            assert(wait.ticks == stopped && stopped >= seed);
            wait.ticks -= seed;
            row->move[unsigned(MovePart::SpawnSort)].Add(0, 0);
            RL_MOVE_CALL(LevelInherited, (void)0);
            LARGE_INTEGER before, after;
            QueryPerformanceCounter(&before);
            {
                MoveWork objects(MovePart::Objects);
                int actor = 0, other = 0;
                { MoveWork outside(MovePart::SchedulerActor, &actor); }
                assert(!row->move[unsigned(MovePart::SchedulerActor)].measured);
                MoveWork scheduler(MovePart::Scheduler);
                Sleep(2);
                MoveWork acting(MovePart::SchedulerActor, &actor);
                Sleep(2);
                { MoveWork foreign(MovePart::SchedulerBinder, &other); }
                assert(!row->move[unsigned(MovePart::SchedulerBinder)].measured);
                MoveWork binding(MovePart::SchedulerBinder, &actor);
                Sleep(2);
                { MoveWork again(MovePart::SchedulerActor, &other); }
                MoveWork nested(MovePart::Objects);
                MoveWork recursive(MovePart::Objects);
                const auto charged = row->move[unsigned(MovePart::Scheduler)].ticks;
                { MoveWork ignored(MovePart::SchedulerBinder, &actor); }
                assert(row->move[unsigned(MovePart::Scheduler)].ticks == charged);
                Sleep(2);
            }
            QueryPerformanceCounter(&after);
            const auto objectsTicks = row->move[unsigned(MovePart::Objects)].ticks;
            const auto schedulerTicks = row->move[unsigned(MovePart::Scheduler)].ticks;
            assert(schedulerTicks == row->move[unsigned(MovePart::SchedulerActor)].ticks
                + row->move[unsigned(MovePart::SchedulerBinder)].ticks
                + row->move[unsigned(MovePart::SchedulerOther)].ticks);
            assert(objectsTicks + schedulerTicks <= UINT64(after.QuadPart - before.QuadPart));
            Span gc(Part::LuaGC);
            for (int i = 0; i < 2; ++i) {
                const int result = RL_LUA_STEP((Sleep(1), i));
                assert(result == i && heapReads == 2 + 2*i);
                if (!i) assert(row->gc.stop == coop::gc_trace::Stop::None);
            }
        }
        assert(!activeMove && receive() == 1);
        MoveCall(MovePart::SpawnSort).Stop();
        measureSun(frame);
        if (pending) {
            gpu.markedUs = 4100;
            gpu.submission = frame - 1 + 100;
            gpu.us[unsigned(dx12::native::Pass::Sun)] = frame - 1;
            gpu.us[unsigned(dx12::native::Pass::LightsNormal)] = frame == 2 ? 0 : -1;
            capture.Receive(pending, gpu);
        }
        pending = row->ticket;
        Queue(Part::Game);
        {
            Span game(Part::Game);
            if (frame == 1) {
                { Span hud(Part::GameHud); }
                { Span sound(Part::GameSound); }
                {
                    Span scheduler(Part::GameScheduler);
                    assert(activeScheduler);
                    activeScheduler->Batch(4, 17);
                    activeScheduler->Update(10, 13, "first");
                    activeScheduler->Update(15, 23, "peak", 6);
                    activeScheduler->Update(24, 25, "last");
                    assert(std::string(activeScheduler->name) == "peak");
                    activeScheduler->Backlog(9);
                }
                assert(!activeScheduler);
                SchedulerSample empty;
                empty.Batch(0, 7);
                empty.Backlog(7);
                assert(empty.calls == 0 && empty.pending == 7 && empty.peakIndex == -1);
                SchedulerSample delays;
                delays.Batch(3, 0);
                delays.Update(1, 4, "a\nb");
                delays.Update(4, 7, nullptr, 3);
                assert(delays.peakBinder == 0);
                assert(delays.peakIndex == 1 && std::string(delays.name) == "a_b");
                delays.Update(7, 11, std::string(256, 'x').c_str());
                assert(std::string(delays.name).size() == 63 && delays.peakIndex == 3);
                { Span parallel(Part::GameParallel); }
                { Span callbacks(Part::GameCallbacks); }
            }
        }
        { Span limit(Part::Limit); }
        { Span join(Part::Join); }
        if (frame <= 2) {
            dx12::opaque::Begin();
            if (frame == 1) {
                auto& w = dx12::opaque::current;
                w.drawCommands=11; w.targetPrepares=3; w.targetBinds=2; w.psoSelects=7; w.psoBinds=6;
                w.creates=2; w.createNs=1300000; w.maxCreateNs=900000;
                w.statics.packets=17; w.dynamics.sortNs=420000; w.waitNs=13000;
            }
            row->opaque = dx12::opaque::End();
        }
        row->submitUs = 11;
        row->presentUs = 23;
        row->totalWaitUs = 7 * frame;
        auto& opaque = row->passes[unsigned(dx12::native::Pass::Opaque)];
        opaque.start = row->start;
        opaque.end = row->start + 1;
        auto& sun = row->passes[unsigned(dx12::native::Pass::Sun)];
        sun.start = opaque.end;
        sun.end = sun.start + 2;
        while (Now() < sun.end) SwitchToThread();
        EndFrame(frame);
        assert(!activeGc.load());
    }
    for (unsigned i = 1; i <= 8; ++i) {
        BeginFrame();
        assert(!capture.Current());
        EndFrame(capacity + i);
        assert(bool(capture.Rows()) == (i != 8));
    }
}
"""


def test_actor_scheduler_early_exit_order():
    body = definition(ROOT / "engine/src/xrGame/Actor.cpp", "void CActor::shedule_Update(u32 DT)")
    start = body.index("\n\t}\n", body.index("g_player_hud->detach_item_idx(0);")) + 4
    branch = body[start:body.index("clamp(DT, 0u, 100u);", start)]
    with scratch("actor-early-exit") as work:
        unit = work / "actor.cpp"
        unit.write_text(ACTOR_EXIT.replace("// BRANCH", branch), encoding="utf-8")
        exe = build(work, "cl /nologo /EHsc /std:c++17 /W4 /WX", [unit], work / "actor.exe", [ROOT / "engine/src/xrEngine"])
        subprocess.run([exe], cwd=work, check=True, timeout=15)


ACTOR_EXIT = r"""
#include <cassert>
#include <cstddef>
#include <string>
#include <windows.h>
static UINT64 clockTick;
static BOOL fakeCounter(LARGE_INTEGER* out) {
    out->QuadPart = clockTick++;
    return TRUE;
}
#define QueryPerformanceCounter fakeCounter
static ULONG64 cycles;
static BOOL fakeCycles(HANDLE, ULONG64* value) {
    *value = (cycles += 17);
    return TRUE;
}
#define QueryThreadCycleTime fakeCycles
#include "frame_move_trace.h"
#undef QueryThreadCycleTime
#undef QueryPerformanceCounter

static void check_scheduler_partition() {
    using namespace dx12::trace;
    int a = 0, b = 0, dispatched = 0;
    { MoveWork disabled(MovePart::SchedulerActor, &a); }
    ActorBinderDispatch(&a, [&] { ++dispatched; });
    MoveTime times[unsigned(MovePart::Count)]{};
    activeMove = times;
    { MoveWork outside(MovePart::SchedulerActor, &a); }
    assert(clockTick == 0 && cycles == 0 && dispatched == 1);
    {
        MoveWork scheduler(MovePart::Scheduler);
        MoveWork actor(MovePart::SchedulerActor, &a);
        ActorBinderDispatch(&b, [&] { ++dispatched; });
        ActorBinderDispatch(&a, [&] {
            ++dispatched;
            {
                MoveWork objects(MovePart::Objects);
                ActorBinderDispatch(&a, [&] { ++dispatched; });
            }
            MoveWork recursive(MovePart::SchedulerActor, &b);
        });
    }
    activeMove = nullptr;
    assert(clockTick == 10 && dispatched == 4);
    assert(times[unsigned(MovePart::Objects)].ticks == 1);
    assert(times[unsigned(MovePart::Scheduler)].ticks == 8);
    assert(times[unsigned(MovePart::SchedulerOther)].ticks == 2);
    assert(times[unsigned(MovePart::SchedulerActor)].ticks == 3);
    assert(times[unsigned(MovePart::SchedulerBinder)].ticks == 3);
    assert(cycles == 170);
    for (const auto& part : times)
        if (part.measured) assert(part.cycles == 17 * static_cast<long long>(part.ticks));

    assert(!DeferredUpdate::current);
    {
        DeferredUpdate update;
        activeMove = times;
        ActorBinderDispatch(&a, [&] {
            ++dispatched;
            ActorBinderDispatch(&b, [&] { ++dispatched; });
        });
        assert(update.binder == 1 && dispatched == 6);
        {
            DeferredUpdate child;
            ActorBinderDispatch(&b, [&] { ++dispatched; });
            assert(child.binder == 1 && update.binder == 1);
        }
        ActorBinderDispatch(&a, [&] { ++dispatched; });
        assert(update.binder == 2 && dispatched == 8);
        activeMove = nullptr;
        ActorBinderDispatch(&a, [&] { ++dispatched; });
        assert(update.binder == 3 && dispatched == 9);
    }
    assert(!DeferredUpdate::current);
}

static std::string calls;
static bool passenger, enabled, ready;
static bool m_holder;
static int token;
static int *pCamBobbing, *m_sDefaultObjAction;
namespace coop::vehicles {
bool riding() { calls += 'P'; return passenger; }
}
bool getEnabled() { calls += 'E'; return enabled; }
bool Ready() { calls += 'R'; return ready; }
enum { eCEBobbing };
struct Camera {
    void RemoveCamEffector(int) {
        assert(pCamBobbing && m_sDefaultObjAction);
        calls += 'B';
        passenger = false; // callback must not change the already chosen exit
    }
};
Camera Cameras() { return {}; }
namespace inherited {
void shedule_Update(unsigned dt) {
    assert(dt == 123 && !m_sDefaultObjAction);
    calls += 'I';
}
}
void step(unsigned DT) {
    // BRANCH
    calls += 'C';
}
int main() {
    check_scheduler_partition();
    for (unsigned mask = 0; mask < 32; ++mask) {
        const bool riding = (mask & 1) != 0, sway = (mask & 2) != 0;
        passenger = riding;
        m_holder = (mask & 4) != 0;
        enabled = (mask & 8) != 0;
        ready = (mask & 16) != 0;
        pCamBobbing = sway ? &token : nullptr;
        m_sDefaultObjAction = &token;
        calls.clear();
        step(123);
        const bool controls = !riding && !m_holder && enabled && ready;
        std::string expected = "P";
        if (riding && sway) expected += 'B';
        if (!riding && !m_holder) expected += enabled ? "ER" : "E";
        expected += controls ? 'C' : 'I';
        assert(calls == expected);
        assert(bool(pCamBobbing) == (sway && !riding));
        assert(bool(m_sDefaultObjAction) == controls);
    }
}
"""
