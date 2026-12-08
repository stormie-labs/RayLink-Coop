// Compile the actual graph traversal and box/plane tests with observable owner callbacks.
#define NOMINMAX
#include <windows.h>
#include <ppl.h>
#include <algorithm>
#include <array>
#include <cassert>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <cstdlib>
#undef assert
#define assert(expr) do { if (!(expr)) { std::fprintf(stderr, "failed at line %d\n", __LINE__); std::exit(1); } } while (false)
#include <random>
#include <vector>

using u32 = unsigned;
template<class T> using xr_vector = std::vector<T>;
#define RAYLINK_DX12
#define RENDER 4
#define R_R1 1
#define ICF inline
#define _abs std::abs
struct Fvector
{
    float x{}, y{}, z{};
    void set(float a, float b, float c) { x = a; y = b; z = c; }
};
enum EFC_Visible { fcvNone, fcvPartial, fcvFully };
u32 frustum_aabb_remap[8][6] = {{3,4,5,0,1,2},{},{},{},{0,4,5,3,1,2}};
struct CFrustum
{
    struct fplane
    {
        float x, y, z, d;
        u32 aabb_overlap_id;
        float classify(const Fvector& p) const { return x*p.x + y*p.y + z*p.z + d; }
    };
    fplane planes[4]{{1,0,0,-10,0},{-1,0,0,-10,4},{0,1,0,-10,0},{0,0,1,-10,0}};
    int p_count = 4;
    // OVERLAP
    EFC_Visible testSAABB(Fvector&, float, const float*, u32&) const;
};
// CLASSIFY

struct Flags16 { bool noShadow = false; bool test(int) const { return noShadow; } };
enum IRenderVisualFlags { eNoShadow };
struct IRenderVisual { Flags16 flags; };
struct vis_data
{
    struct Sphere { Fvector P; float R; } sphere;
    std::array<float,6> box;
    int id;
    bool hidden;
};
enum { MT_NORMAL, MT_HIERRARHY, MT_LOD, MT_TREE_ST, MT_TREE_PM };
struct dxRender_Visual : IRenderVisual { u32 Type = MT_NORMAL; vis_data vis{}; };
struct FHierrarhyVisual : dxRender_Visual { xr_vector<IRenderVisual*> children; };
struct FLOD : FHierrarhyVisual { float lod_factor = 1; };
float r_ssaLOD_A = 2, r_ssaLOD_B = .5f, r_ssaDISCARD = .01f;
float CalcSSA(float& d, Fvector&, dxRender_Visual*) { d = 2; return 1; }
const DWORD owner = GetCurrentThreadId();
std::vector<int> events;
bool measuring = false, skipLast = false;
unsigned checksum = 0, batches = 0, messages = 0;
void record(int id)
{
    if (!measuring)
    {
        assert(GetCurrentThreadId() == owner);
        events.push_back(id);
    }
    checksum = checksum * 31 + unsigned(id);
}
struct CDSGraphManager
{
    enum { fl_normal, fl_shmap };
    bool i_mask[2]{true,false};
    struct Queue
    {
        struct Lod
        {
            void emplace_back(float, float, void*, dxRender_Visual* v, void*, void*, bool)
            { record(1000000 + v->vis.id); }
        } mapLOD;
    } RGraph;
    void r_dsgraph_insert_static(dxRender_Visual* v) { record(-v->vis.id); }
    void add_Static(IRenderVisual*, CFrustum&, u32);
    void add_StaticNode(IRenderVisual*, CFrustum&, u32, bool);
    void add_leaf_Static(dxRender_Visual*);
    void add_leafs_Static(xr_vector<IRenderVisual*>&);
};
struct Renderer
{
    enum { PHASE_NORMAL, PHASE_SMAP };
    u32 phase = PHASE_NORMAL;
    CDSGraphManager GMBase;
    struct Cascade { CDSGraphManager GMCascade; } m_sun_cascades[3];
    struct Occlusion
    {
        bool visible(vis_data& v) { record(v.id); return !v.hidden; }
    } HOM;
} RImplementation;
struct View
{
    struct Second { bool active = false, scope = false; bool IsSVPActive() const { return scope; } bool IsSVPFrame() const { return active; } } m_SecondViewport;
} Device;
template<class F> void xr_parallel_for(unsigned first, unsigned end, F fn)
{
    ++batches;
    concurrency::parallel_for(first, skipLast ? end - 1 : end, fn);
}
template<class... Args> void Msg(const char* fmt, Args... args)
{
    ++messages;
    std::printf(fmt, args...);
    std::puts("");
}
#include "StaticVisibility.h"
// TRAVERSAL

void bounds(dxRender_Visual& v, int id, float x, float width, bool hidden = false)
{
    v.vis = {{{x,0,0}, width*2}, {x-width,-width,-width,x+width,width,width}, id, hidden};
}
struct Scene
{
    FHierrarhyVisual root;
    std::array<FHierrarhyVisual,8> branches;
    std::array<FHierrarhyVisual,64> groups;
    std::vector<dxRender_Visual> leaves;
    FLOD lod;
    explicit Scene(int count, bool occluded) : leaves(count)
    {
        root.Type = MT_HIERRARHY;
        bounds(root, 1, 0, 40);
        for (int i = 0; i < 8; ++i)
        {
            auto& branch = branches[i];
            branch.Type = MT_HIERRARHY;
            bounds(branch, 10+i, 0, 30, occluded && i%3 == 1);
            root.children.push_back(&branch);
        }
        for (int i = 0; i < 64; ++i)
        {
            auto& group = groups[i];
            group.Type = MT_HIERRARHY;
            bounds(group, 20+i, 0, 20, occluded && i%7 == 0);
            branches[i%8].children.push_back(&group);
        }
        std::mt19937 rng(42);
        for (int i = 0; i < count; ++i)
        {
            auto& leaf = leaves[i];
            leaf.Type = i%2 ? MT_TREE_ST : MT_NORMAL;
            bounds(leaf, 100+i, float(int(rng()%41)-20), 1, occluded && i%5 == 0);
            groups[rng()%64].children.push_back(&leaf);
        }
        lod.Type = MT_LOD;
        bounds(lod, 90, 10, 1);
        lod.children.push_back(&leaves.front());
        groups[0].children.push_back(&lod);
        groups[9].children.push_back(nullptr);
        groups[9].children.push_back(&lod);
        // Repeated visits to the same subtree must keep both HOM calls.
        branches.back().children.push_back(&groups.front());
    }
};

void compare(CDSGraphManager& graph, FHierrarhyVisual& root, u32 mask, bool scheduled)
{
    CFrustum view;
    events.clear();
    graph.add_StaticNode(&root, view, mask, false);
    const auto expected = events;
    events.clear();
    batches = 0;
    graph.add_Static(&root, view, mask);
    assert(events == expected);
    assert(batches == (scheduled ? 1u : 0u));
}

void benchmark(int count, bool occluded)
{
    measuring = true;
    batches = checksum = 0;
    Scene scene(count, occluded);
    CFrustum view;
    auto& graph = RImplementation.GMBase;
    using Clock = std::chrono::steady_clock;
    constexpr int repetitions = 100;
    std::array<double,repetitions> samples{};
    ULONG64 before{}, after{};
    for (int i = -10; i < repetitions; ++i)
    {
        if (i == 0) assert(QueryProcessCycleTime(GetCurrentProcess(), &before));
        const auto start = Clock::now();
        graph.add_Static(&scene.root, view, 15);
        const auto elapsed = std::chrono::duration<double,std::micro>(Clock::now()-start).count();
        if (i >= 0) samples[i] = elapsed;
    }
    assert(QueryProcessCycleTime(GetCurrentProcess(), &after));
    std::sort(samples.begin(), samples.end());
    std::printf("leaves=%d occluded=%d batches=%u median_us=%.2f p95_us=%.2f cycles_per_pass=%llu checksum=%u\n",
        count, int(occluded), batches, samples[50], samples[94], (after-before)/repetitions, checksum);
}

void shadowChecks(bool active, bool verify)
{
    RImplementation.phase = Renderer::PHASE_SMAP;
    Scene scene(16384, true);
    scene.branches[2].flags.noShadow = true;
    scene.lod.flags.noShadow = true;
    scene.leaves[5].flags.noShadow = true;
    // Fully accepted hierarchies delegate their whole subtree, including
    // flagged children. Partial ones must check flags before descending.
    bounds(scene.groups[1], 21, 0, 2);
    scene.groups[1].children.push_back(&scene.lod);
    for (auto& cascade : RImplementation.m_sun_cascades)
    {
        auto& graph = cascade.GMCascade;
        graph.i_mask[CDSGraphManager::fl_normal] = false;
        // All fixture LOD values exceed r_ssaLOD_B. With fl_normal off,
        // clearing fl_shmap gives the same leaf policy via the unmodified loop.
        graph.i_mask[CDSGraphManager::fl_shmap] = false;
        CFrustum reference;
        events.clear();
        graph.add_Static(&scene.root, reference, 15);
        const auto first = events;
        graph.i_mask[CDSGraphManager::fl_shmap] = true;
        compare(graph, scene.root, 15, active);
        assert(events == first);
        assert(std::find(first.begin(), first.end(), 1000090) != first.end());
        scene.branches[3].flags.noShadow = !scene.branches[3].flags.noShadow;
        compare(graph, scene.root, 15, active);
        assert(events != first);
        compare(graph, scene.root, 1, active);
        compare(graph, scene.root, 0, false);
        CFrustum view;
        events.clear();
        assert(dx12::static_view::TryChildren(graph, scene.root.children, view, 15) == (active && !verify));
        assert(events.empty() == (!active || verify));
        skipLast = true;
        compare(graph, scene.root, 15, active);
        skipLast = false;
        Device.m_SecondViewport.scope = true;
        compare(graph, scene.root, 15, false);
        Device.m_SecondViewport.scope = false;
        Device.m_SecondViewport.active = true;
        compare(graph, scene.root, 15, false);
        Device.m_SecondViewport.active = false;
    }
    CDSGraphManager local;
    local.i_mask[CDSGraphManager::fl_normal] = false;
    local.i_mask[CDSGraphManager::fl_shmap] = true;
    compare(local, scene.root, 15, false);
    // Fully accepted descendants bypass eNoShadow. Keep nulls, repeated
    // pointers and the order on both sides of the prefetch threshold.
    for (unsigned width = 1; width <= 160; ++width)
    {
        xr_vector<IRenderVisual*> children;
        std::vector<int> expected;
        for (unsigned i = 0; i < width; ++i)
        {
            auto* child = i % 7 ? &scene.leaves[i % 12] : nullptr;
            children.push_back(child);
            if (child) expected.push_back(-child->vis.id);
        }
        events.clear();
        const bool handled = dx12::VisitShadowLeaves(local, children);
        if (width == 1) assert(!handled);
        if (width == 160) assert(handled);
        assert(events == (handled ? expected : std::vector<int>{}));
        events.clear();
        local.add_leafs_Static(children);
        assert(events == expected);

        CFrustum view;
        events.clear();
        local.i_mask[CDSGraphManager::fl_shmap] = false;
        for (auto* child : children)
            local.add_StaticNode(child, view, 15, false);
        const auto partial = events;
        local.i_mask[CDSGraphManager::fl_shmap] = true;
        events.clear();
        const bool tested = dx12::VisitShadowChildren(local, children, view, 15);
        if (width == 1) assert(!tested);
        if (width == 160) assert(tested);
        assert(events == (tested ? partial : std::vector<int>{}));
    }
    scene.lod.flags.noShadow = false;
    scene.root.children.assign(150000, &scene.lod);
    compare(RImplementation.m_sun_cascades[0].GMCascade, scene.root, 15, active);
}

int main(int argc, char** argv)
{
    assert(argc == 2);
    if (!std::strncmp(argv[1], "sun-", 4))
    {
        shadowChecks(std::strcmp(argv[1], "sun-off") != 0, !std::strcmp(argv[1], "sun-verify"));
        return 0;
    }
    if (!std::strcmp(argv[1], "bench"))
    {
        for (int count : {512, 4096, 8192, 16384, 32768})
            for (bool hidden : {false,true}) benchmark(count, hidden);
        return 0;
    }
    const bool active = std::strcmp(argv[1], "off") != 0;
    const bool verify = std::strcmp(argv[1], "verify") == 0;
    auto& graph = RImplementation.GMBase;
    Scene tinyScene(4096, false);
    compare(graph, tinyScene.root, 15, false);
    Scene scene(16384, true);
    compare(graph, scene.root, 15, active);
    if (active) assert(messages > 0);
    CFrustum view;
    events.clear();
    assert(dx12::static_view::TryChildren(graph, scene.root.children, view, 15) == (active && !verify));
    assert(events.empty() == (!active || verify));
    skipLast = true;
    compare(graph, scene.root, 15, active);
    skipLast = false;
    FHierrarhyVisual wrapper;
    wrapper.Type = MT_HIERRARHY;
    bounds(wrapper, 95, 0, 40);
    wrapper.children.push_back(&scene.root);
    compare(graph, wrapper, 15, active);
    compare(graph, scene.root, 1, active);
    compare(graph, scene.root, 0, false);
    Device.m_SecondViewport.active = true;
    compare(graph, scene.root, 15, false);
    Device.m_SecondViewport.active = false;
    RImplementation.phase = Renderer::PHASE_SMAP;
    compare(graph, scene.root, 15, false);
    RImplementation.phase = Renderer::PHASE_NORMAL;
    CDSGraphManager other;
    compare(other, scene.root, 15, false);
    graph.i_mask[CDSGraphManager::fl_normal] = false;
    graph.i_mask[CDSGraphManager::fl_shmap] = true;
    compare(graph, scene.root, 15, false);
    graph.i_mask[CDSGraphManager::fl_normal] = true;
    graph.i_mask[CDSGraphManager::fl_shmap] = false;
    scene.root.vis.hidden = true;
    compare(graph, scene.root, 15, false);
    scene.root.vis.hidden = false;
    // Fully covered hierarchy delegates its entire subtree to the original leaf traversal.
    bounds(scene.groups[0], 20, 0, 2);
    compare(graph, scene.root, 15, active);
    // The independent verifier must reject a damaged subtree jump and a reordered visit.
    auto lane = std::make_unique<dx12::static_view::Lane>();
    assert(lane->Collect(&scene.branches.front(), view, 15));
    unsigned cursor = 0;
    assert(lane->Matches(&scene.branches.front(), view, 15, cursor));
    assert(cursor == lane->count);
    lane->visits[0].end = 0;
    cursor = 0;
    assert(!lane->Matches(&scene.branches.front(), view, 15, cursor));
    lane->visits[0].end = lane->count;
    lane->visits[1].visual = nullptr;
    cursor = 0;
    assert(!lane->Matches(&scene.branches.front(), view, 15, cursor));
    scene.root.children = {&scene.lod};
    compare(graph, scene.root, 15, false);
    // Capacity exhaustion must fall back before mutating any child state.
    scene.root.children.assign(150000, &scene.lod);
    events.clear();
    assert(!dx12::static_view::TryChildren(graph, scene.root.children, view, 15));
    assert(events.empty());
    compare(graph, scene.root, 15, active);
}
