"""Main opaque sorting may move to a worker only between the last static PPL sort and dynamic draw."""
import argparse
import os
import subprocess

from native_slice import ROOT, block, build, declaration, definition, scratch

LAYERS = ROOT / "engine/src/Layers"
GRAPH = LAYERS / "xrRender"
DX12 = LAYERS / "xrRenderDX12"


def test_main_view_uses_queue_sort():
    source = (LAYERS / "xrRenderPC_R4/r4_R_render.cpp").read_text(encoding="utf-8-sig")
    assert source.count("dx12::QueueSort::Render(GMBase)") == 1
    assert (source.index("scene_pass::Capture(GMBase,") <
            source.index("dx12::QueueSort::Render(GMBase)") < source.index("GMBase.r_dsgraph_capture_hud()"))


def probe(work):
    types = (GRAPH / "r__dsgraph_types.h").read_text(encoding="utf-8-sig")
    manager = (GRAPH / "r__dsgraph_manager.h").read_text(encoding="utf-8-sig")
    render = GRAPH / "r__dsgraph_render.cpp"
    packet = block(types, "struct RenderPacket", "\t")
    # Keep the actual storage and comparison. Seed deliberately colliding keys directly.
    packet = packet.replace(definition(packet, "RenderPacket(const DSGraphItem"), "")
    graph = definition(render, "void CDSGraphManager::r_dsgraph_render_graph(RenderQueueArray&")
    queues = definition(render, "void R_dsgraph::DrawQueues(")
    # Keep sorting, binding, iteration, recording lifetime and clear. Replace only the visual draw.
    visual = definition(queues, "[static_geometry](RenderPacket& packet)")
    queues = queues.replace(visual, "[&](RenderPacket& packet) { Draw(packet, static_geometry, iPass); }")
    draw_pass = definition(GRAPH / "QueuePass.h", "template<class Draw>")
    wrappers = "\n".join(definition(manager, name) for name in (
        "IC void r_dsgraph_render_graph(u32", "IC void r_dsgraph_render_static(", "IC void\tr_dsgraph_render_dynamic("))
    unit = (PROBE.replace("// DECLARE_GRAPH", declaration(manager, "void r_dsgraph_render_graph(R_dsgraph::RenderQueueArray&"))
            .replace("// KEY", block(types, "struct alignas(16) RenderPacketSortKey", "\t"))
            .replace("// PACKET", packet)
            .replace("// WRAPPERS", wrappers)
            .replace("// GRAPH", "namespace R_dsgraph {\n" + draw_pass + "\n}\n" + graph + "\n" + queues))
    cpp = work / "queue.cpp"
    cpp.write_text(unit, encoding="utf-8")
    return build(work, "cl /nologo /EHsc /std:c++17 /O2 /W4 /WX", [cpp], work / "queue.exe", [DX12])


def test_queue_ties_join_and_comparison_switch():
    with scratch("queue-sort") as work:
        exe = probe(work)
        for setting in ("", "0", "11", "1"):
            env = dict(os.environ, RAYLINK_DX12_QUEUE_SORT=setting)
            subprocess.run([exe, "on" if setting == "1" else "off"], cwd=work, env=env, check=True, timeout=30)


PROBE = r"""
#define NOMINMAX
#define RAYLINK_DX12
#define USE_DX11
#define SHADER_PASSES_MAX 2
#define IC inline
#define PROF_EVENT(name)
#include <windows.h>
#include <ppl.h>
#include <algorithm>
#include <array>
#include <atomic>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>
#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "line %d: %s\n", __LINE__, #x); std::exit(1); } } while (false)
using u32 = unsigned;
using u64 = unsigned long long;
namespace R_dsgraph {
    template<class T, bool> struct DSGraphItem { T id; char payload[44]; };
    using ID3DState = int;
    using R_constant_table = int;
    using STextureList = int;
    using gs_type = int*;
    using hs_type = int*;
    using ds_type = int*;
    using vs_type = int*;
    using ps_type = int*;
    // KEY
    // PACKET
    using RenderQueue = std::vector<RenderPacket>;
    using RenderQueueArray = std::array<std::array<RenderQueue, SHADER_PASSES_MAX>, 2>;
}
using namespace R_dsgraph;
const DWORD owner = GetCurrentThreadId();
unsigned groups, jobs, joins, parallelCalls, parallelAtStart;
bool cancelJob, throwDraw, measuring, expectJob;
unsigned firstOverlapPass;
struct xr_task_group {
    concurrency::task_group tasks;
    explicit xr_task_group(concurrency::cancellation_token token) : tasks(token) { ++groups; }
    template<class F> void run(F fn) {
        ++jobs;
        parallelAtStart = parallelCalls;
        if (!cancelJob) tasks.run(fn);
    }
    auto wait() { ++joins; return tasks.wait(); }
};
template<class It> void xr_parallel_sort(It first, It end) {
    CHECK(GetCurrentThreadId() == owner);
    CHECK(!jobs || joins);
    ++parallelCalls;
    concurrency::parallel_sort(first, end);
}
namespace dx12 { void Device(); }
struct CDSGraphManager {
    struct { RenderQueueArray mapStaticPasses, mapDynamicPasses; } RGraph;
    // DECLARE_GRAPH
    // WRAPPERS
};
// The common graph API must work without renderer-specific arguments.
using GraphDraw = void (CDSGraphManager::*)(RenderQueueArray&, u32, bool, bool);
constexpr GraphDraw commonDraw = &CDSGraphManager::r_dsgraph_render_graph;
static_assert(std::is_same_v<decltype(&CDSGraphManager::r_dsgraph_render_static), void (CDSGraphManager::*)(u32, bool)>);
struct { struct { bool active{}; bool IsSVPFrame() const { return active; } } m_SecondViewport; } Device;
struct {
    void set_xform_world(int) {}
    void set_States(int*) {}
    void set_GS(int*) {}
    void set_HS(int*) {}
    void set_DS(int*) {}
    void set_VS(int*) {}
    void set_PS(int*) {}
    void set_Constants(int*) {}
    void set_Textures(int*) {}
} RCache;
struct { void apply_lmaterial() {} } RImplementation;
int Fidentity;
#include "QueueSort.h"
namespace dx12 {
struct ExpectedPass { bool stat, clear; ShadowMode mode; };
const ExpectedPass* expectedPass;
struct TreePass {
    TreePass(bool stat, bool clear, ShadowMode mode) {
        if (!expectedPass) {
            CHECK(mode == ShadowMode::None);
            return;
        }
        CHECK(stat == expectedPass->stat && clear == expectedPass->clear && mode == expectedPass->mode);
        expectedPass = nullptr;
    }
    bool Draw(RenderPacket*, RenderPacket*) const { return false; }
};
}
std::vector<unsigned> order;
unsigned drawSink;
void Draw(const RenderPacket& packet, bool isStatic, unsigned pass) {
    if (measuring) {
        // Fixed CPU work per static packet stands in for recording commands.
        drawSink = (drawSink ^ packet.item.id) * 16777619u;
        if (isStatic)
            for (int i = 0; i < 128; ++i) drawSink = drawSink * 1664525u + 1013904223u;
        return;
    }
    CHECK(GetCurrentThreadId() == owner);
    if (!isStatic) CHECK(jobs == joins);
    if (expectJob && isStatic && pass >= firstOverlapPass) CHECK(jobs == 1 && joins == 0);
    if (throwDraw && isStatic) throw 1;
    order.push_back(packet.item.id + 100000 * pass + (isStatic ? 0 : 1000000));
}
// GRAPH
void Fill(RenderQueue& queue, unsigned count) {
    for (unsigned i = 0; i < count; ++i) {
        RenderPacket packet{};
        packet.item.id = i;
        const unsigned mix = (i * 2654435761u) >> 24;
        packet.sortKey = {mix % 5, count >= 4096 ? count-i : mix};
        queue.push_back(packet);
    }
}
void CheckPass(dx12::ExpectedPass expected) {
    CDSGraphManager graph;
    auto& queues = expected.stat ? graph.RGraph.mapStaticPasses : graph.RGraph.mapDynamicPasses;
    Fill(queues[0][0], 1);
    dx12::expectedPass = &expected;
    if (expected.stat)
        DrawQueues(queues, 0, expected.clear, true, expected.mode);
    else
        graph.r_dsgraph_render_dynamic(0);
    CHECK(!dx12::expectedPass && queues[0][0].empty() == expected.clear);
}
void Case(unsigned s0, unsigned s1, unsigned d0, unsigned d1, bool start, bool apply) {
    CDSGraphManager graph;
    auto& r = graph.RGraph;
    Fill(r.mapStaticPasses[0][0], s0);
    Fill(r.mapStaticPasses[0][1], s1);
    Fill(r.mapDynamicPasses[0][0], d0);
    Fill(r.mapDynamicPasses[0][1], d1);
    Fill(r.mapDynamicPasses[1][0], 1024);
    auto reference = graph;
    groups = jobs = joins = 0;
    order.clear();
    for (bool isStatic : {true,false}) {
        auto& passes = isStatic ? reference.RGraph.mapStaticPasses[0] : reference.RGraph.mapDynamicPasses[0];
        for (unsigned i = 0; i < passes.size(); ++i) {
            std::sort(passes[i].begin(), passes[i].end());
            for (const auto& packet : passes[i]) Draw(packet, isStatic, i);
        }
    }
    const auto expected = order;
    order.clear();
    parallelCalls = parallelAtStart = 0;
    dx12::compare::observed = false;
    expectJob = start;
    firstOverlapPass = s1 >= 4096 ? 1u : 0u;
    dx12::opaque::Begin();
    dx12::QueueSort::Render(graph);
    const auto measured = dx12::opaque::End();
    CHECK(measured.statics.packets == s0 + s1 && measured.dynamics.packets == d0 + d1);
    CHECK(measured.waits == unsigned(start));
    expectJob = false;
    CHECK(order == expected);
    CHECK(groups == unsigned(start) && jobs == groups && joins == jobs);
    CHECK(dx12::compare::observed.load() == apply);
    if (start) CHECK(parallelAtStart == unsigned(s0 >= 4096) + unsigned(s1 >= 4096));
    for (const auto& q : r.mapStaticPasses[0]) CHECK(q.empty());
    for (const auto& q : r.mapDynamicPasses[0]) CHECK(q.empty());
    CHECK(r.mapDynamicPasses[1][0].size() == 1024);
    for (unsigned i=0; i<1024; ++i) CHECK(r.mapDynamicPasses[1][0][i].item.id == i);
}
void Bench(unsigned count, bool disabled) {
    measuring = true;
    dx12::compare::disabled = disabled ? unsigned(dx12::compare::Queue) : 0u;
    CDSGraphManager graph;
    RenderQueue statics, dynamics;
    Fill(statics, 1024);
    Fill(dynamics, count);
    using Clock = std::chrono::steady_clock;
    std::array<double,200> times{};
    drawSink = jobs = joins = 0;
    ULONG64 before{}, after{};
    for (int i = -20; i < int(times.size()); ++i) {
        if (i == 0) CHECK(QueryProcessCycleTime(GetCurrentProcess(), &before));
        graph.RGraph.mapStaticPasses[0][0] = statics;
        graph.RGraph.mapDynamicPasses[0][0] = dynamics;
        const auto start = Clock::now();
        dx12::QueueSort::Render(graph);
        const auto elapsed = std::chrono::duration<double,std::micro>(Clock::now()-start).count();
        if (i >= 0) times[i] = elapsed;
    }
    CHECK(QueryProcessCycleTime(GetCurrentProcess(), &after));
    std::sort(times.begin(), times.end());
    std::printf("packets=%u disabled=%u jobs=%u median_us=%.2f p95_us=%.2f cycles_with_refill=%llu checksum=%u\n",
        count, unsigned(disabled), jobs, times[100], times[189], (after-before)/times.size(), unsigned(drawSink));
}
int main(int argc, char** argv) {
    CHECK(argc == 2);
    using namespace dx12::compare;
    watching = Queue;
    if (!std::strcmp(argv[1], "bench")) {
        for (unsigned n : {64u,256u,512u,1024u,2048u,4095u,4096u}) {
            Bench(n,true);
            const unsigned reference = drawSink;
            Bench(n,false);
            CHECK(reference == drawSink);
        }
        return 0;
    }
    const bool active = !std::strcmp(argv[1], "on");
    CheckPass({true, true, ShadowMode::Sun});
    CheckPass({true, false, ShadowMode::Local});
    CheckPass({false, true, ShadowMode::None});
    Case(0,0,1024,0,false,false);
    Case(1024,0,32,8,false,false);
    Case(63,0,2048,0,false,false);
    Case(1024,0,511,128,false,false);
    Case(64,0,512,0,false,false);
    Case(64,0,1023,0,false,false);
    Case(64,0,1024,0,active,active);
    Case(2048,0,1024,0,active,active);
    Case(0,1024,0,4095,active,active);
    Case(4096,4096,2048,1024,active,active);
    Case(4096,32,2048,31,active,active);
    Case(2048,0,4096,0,false,false);
    Case(2048,0,4096,1024,active,active);
    disabled = Queue;
    Case(2048,0,1024,0,false,false);
    disabled = 0;
    Device.m_SecondViewport.active = true;
    Case(2048,0,1024,0,false,false);
    Device.m_SecondViewport.active = false;
    cancelJob = true;
    Case(2048,0,1024,0,active,false);
    cancelJob = false;
    if (active) {
        CDSGraphManager graph;
        Fill(graph.RGraph.mapStaticPasses[0][0], 2048);
        Fill(graph.RGraph.mapDynamicPasses[0][0], 2048);
        throwDraw = true;
        try { dx12::QueueSort::Render(graph); return 2; }
        catch (int) { throwDraw = false; }
        Case(2048,0,1024,0,true,true);
    }
}
"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--benchmark", action="store_true")
    if parser.parse_args().benchmark:
        with scratch("queue-bench") as work:
            exe = probe(work)
            subprocess.run([exe, "bench"], cwd=work, env=dict(os.environ, RAYLINK_DX12_QUEUE_SORT="1"),
                           check=True, timeout=60, creationflags=subprocess.BELOW_NORMAL_PRIORITY_CLASS)
    else:
        test_main_view_uses_queue_sort()
        test_queue_ties_join_and_comparison_switch()
