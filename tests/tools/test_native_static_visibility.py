"""Compare static visibility with exhaustive traversal and count work on leaves."""
import subprocess

from native_slice import ROOT, build, definition, scratch


def test_tree_bindings():
    source = ROOT / "tests/tools/native_tree_bindings.cpp"
    with scratch("tree-bindings") as work:
        exe = build(work, "cl /nologo /EHsc /std:c++17 /DRAYLINK_DX12", [source], work / "tree.exe")
        subprocess.run([exe], cwd=work, check=True, timeout=15)


def test_static_visibility():
    source = ROOT / "engine/src/Layers/xrRender/PortalVisibility.h"
    body = definition(source, "class PortalViews") + ";"
    with scratch("static-visibility") as work:
        unit = work / "visibility.cpp"
        unit.write_text(STUBS + body + CHECKS, encoding="utf-8")
        exe = build(work, "cl /nologo /EHsc /std:c++17", [unit], work / "visibility.exe")
        subprocess.run([exe], cwd=work, check=True, timeout=15)


STUBS = r"""
#ifdef NDEBUG
#error These checks require assertions
#endif
#include <cassert>
#include <vector>
#include <random>
#include <algorithm>
#include <cstdlib>
#include <new>
#undef assert
#define assert(expr) do { if (!(expr)) std::exit(__LINE__); } while (false)
static unsigned allocations;
void* operator new(size_t size) {
    ++allocations;
    if (void* p = std::malloc(size)) return p;
    throw std::bad_alloc();
}
void operator delete(void* p) noexcept { std::free(p); }
void operator delete(void* p, size_t) noexcept { std::free(p); }
using u32 = unsigned;
template<class T> using xr_vector = std::vector<T>;
enum EFC_Visible { fcvNone, fcvPartial, fcvFully };
struct vis_data {
    struct { int P, R; } sphere;
    std::vector<int> box;
};
static unsigned calls;
struct CFrustum {
    EFC_Visible result;
    EFC_Visible testSAABB(int, int, const int*, u32& mask) const {
        ++calls;
        mask = result == fcvPartial ? (mask & 1u) : 0;
        return result;
    }
};
"""

CHECKS = r"""
int main() {
    vis_data vis{};
    // Siblings reuse the same storage. A narrow or rejected sibling must
    // never inherit earlier masks. Dense branches grow only once per level.
    for (u32 n : {8u, 9u, 67u, 256u}) {
        xr_vector<CFrustum> views(n);
        PortalViews parent(xr_vector<u32>(n, 7)), child;
        const auto before = allocations;
        for (u32 surviving : {n, 2u, 0u, n}) {
            for (u32 i=0; i<n; ++i)
                views[i].result = i < surviving ? fcvPartial : fcvNone;
            assert(parent.Classify(vis, views, &child) == (surviving ? fcvPartial : fcvNone));
            assert(unsigned(child.end() - child.begin()) == surviving);
            u32 index = 0;
            for (auto entry : child) {
                assert(entry.index == index && entry.planes == 1);
                ++index;
            }
        }
        assert(allocations - before == (n > 8 ? 1u : 0u));
    }
    std::mt19937 rand(42);
    for (unsigned count : {0u, 1u, 2u, 9u, 67u}) {
        for (int trial=0; trial<500; ++trial) {
            xr_vector<CFrustum> frustums(count);
            xr_vector<u32> masks(count), expected(count);
            EFC_Visible result = fcvNone;
            unsigned firstHit = 0, tested = 0;
            for (unsigned i=0; i<count; ++i) {
                frustums[i].result = EFC_Visible(rand()%3);
                const unsigned choice = rand()%16;
                masks[i] = choice == 0 ? ~0u : choice < 6 ? 0u : 7u;
                if (!masks[i]) continue;
                u32 mask = masks[i];
                auto hit = fcvFully;
                if (mask != ~0u) {
                    ++tested;
                    hit = frustums[i].testSAABB(0,0,nullptr,mask);
                }
                if (hit == fcvNone) continue;
                if (result == fcvNone) firstHit = tested;
                if (hit == fcvFully || result == fcvNone) result = hit;
                expected[i] = mask;
            }
            const auto original = masks;
            PortalViews active(masks), children;
            calls = 0;
            const auto leaf = active.Classify(vis, frustums, nullptr);
            assert((leaf != fcvNone) == (result != fcvNone));
            assert(calls == (result == fcvNone ? tested : firstHit));
            const auto branch = active.Classify(vis, frustums, &children);
            assert(branch == result && masks == original);
            if (branch == fcvPartial) {
                xr_vector<u32> actual(count);
                u32 previous = 0;
                for (auto entry : children) {
                    assert(entry.index < count && entry.index + 1 > previous && entry.planes);
                    previous = entry.index + 1;
                    actual[entry.index] = entry.planes;
                }
                assert(actual == expected);
            }
            if (branch == fcvNone) assert(children.begin() == children.end());
        }
    }
}
"""


def test_static_traversal():
    source = ROOT / "engine/src/Layers/xrRender/r__dsgraph_build.cpp"
    signatures = (
        "void CDSGraphManager::add_Static_MultiFrustum(",
        "void CDSGraphManager::add_leaf_Static(",
        "void CDSGraphManager::add_leafs_Static(xr_vector<IRenderVisual*>&",
    )
    bodies = "\n".join(definition(source, signature) for signature in signatures)
    with scratch("static-traversal") as work:
        unit = work / "traversal.cpp"
        unit.write_text(GRAPH + '\n#include "PortalVisibility.h"\n' + bodies + TRAVERSAL, encoding="utf-8")
        exe = build(work, "cl /nologo /EHsc /std:c++17", [unit], work / "traversal.exe", [source.parent])
        subprocess.run([exe], cwd=work, check=True, timeout=15)


GRAPH = r"""
#ifdef NDEBUG
#error These checks require assertions
#endif
#include <cassert>
#include <vector>
#define RENDER 4
#define R_R1 1
using u32 = unsigned;
template<class T> using xr_vector = std::vector<T>;
enum EFC_Visible { fcvNone, fcvPartial, fcvFully };
enum { MT_HIERRARHY, MT_LOD, MT_TREE_ST, MT_TREE_PM };
enum IRenderVisualFlags { eNoShadow };
struct Flags16 {
    bool noShadow = false;
    bool test(IRenderVisualFlags) const { return noShadow; }
};
struct vis_data {
    struct { int P, R; } sphere;
    std::vector<int> box;
};
struct IRenderVisual { Flags16 flags; };
struct dxRender_Visual : IRenderVisual {
    int Type;
    vis_data vis{};
    dxRender_Visual(int id, int type = MT_TREE_ST) : Type(type) { vis.sphere.P = id; }
};
struct FHierrarhyVisual : dxRender_Visual {
    using dxRender_Visual::dxRender_Visual;
    xr_vector<IRenderVisual*> children;
};
struct FLOD : FHierrarhyVisual {
    using FHierrarhyVisual::FHierrarhyVisual;
    float lod_factor = 1;
};

using Trace = std::vector<int>;
static Trace tested, hom, drawn;
struct CFrustum {
    int view;
    bool full = false;
    EFC_Visible testSAABB(int id, int, const int*, u32& mask) const {
        tested.push_back(10 * id + view);
        assert(mask == (id == 1 ? 7u : id == 2 ? 3u : 1u));
        mask >>= 1;
        if (full) return fcvFully;
        // Only the second view sees leaf 3. Leaf 5 is outside both.
        if ((id == 3 && view == 1) || id == 5) return fcvNone;
        return fcvPartial;
    }
};
struct {
    struct {
        bool visible(vis_data& v) {
            hom.push_back(v.sphere.P);
            return v.sphere.P != 4;
        }
    } HOM;
} RImplementation;
constexpr float r_ssaDISCARD = 1, r_ssaLOD_B = 3, r_ssaLOD_A = 6;
float CalcSSA(float& distance, int id, FLOD*) { distance = float(id); return 4; }
struct {
    struct {
        void emplace_back(float d, float ssa, void*, dxRender_Visual* v, void*, void*, bool) {
            assert(d == 7 && ssa == 4 * static_cast<FLOD*>(v)->lod_factor);
            drawn.push_back(-v->vis.sphere.P);
        }
    } mapLOD;
} RGraph;
void r_dsgraph_insert_static(dxRender_Visual* v) { drawn.push_back(v->vis.sphere.P); }
struct CDSGraphManager {
    enum { fl_normal, fl_shmap };
    bool i_mask[2] = {true, false};
    void add_Static_MultiFrustum(IRenderVisual*, const xr_vector<CFrustum>&, const xr_vector<u32>&);
    void add_leaf_Static(dxRender_Visual*);
    void add_leafs_Static(xr_vector<IRenderVisual*>&);
};
"""

TRAVERSAL = r"""
int main() {
    CDSGraphManager graph;
    FHierrarhyVisual root(1, MT_HIERRARHY), nested(2, MT_HIERRARHY);
    dxRender_Visual second(3), hidden(4), outside(5), normalOnly(6, MT_TREE_PM), detail(8);
    normalOnly.flags.noShadow = true;
    FLOD lod(7, MT_LOD);
    lod.children = {&detail};
    nested.children = {&second, &hidden, &outside, &normalOnly, &lod};
    root.children = {&nested};
    auto run = [&](bool full = false) {
        tested.clear(); hom.clear(); drawn.clear();
        graph.add_Static_MultiFrustum(&root, {{1}, {2, full}}, {7, 7});
    };
    run();
    assert(tested == Trace({11,12,21,22,31,32,41,51,52,61,71}));
    assert(hom == Trace({1,2,3,4,6,7,8}));
    assert(drawn == Trace({3,6,-7,8}));

    // A later full hit supersedes earlier partial masks throughout the subtree.
    run(true);
    assert(tested == Trace({11,12}));
    assert(hom == Trace({1,2,3,4,5,6,7,8}));
    assert(drawn == Trace({3,5,6,-7,8}));

    lod.lod_factor = 0.5f;
    run();
    assert(drawn == Trace({3,6,-7}));
    graph.i_mask[0] = false;
    graph.i_mask[1] = true;
    run();
    assert(hom.empty());
    assert(tested == Trace({11,12,21,22,31,32,41,51,52,71}));
    assert(drawn == Trace({3,4,-7,8}));
    // A repeated pointer has two visits. A fully accepted parent does not
    // reapply the child shadow filter. A null link remains a no-op.
    nested.children.push_back(nullptr);
    nested.children.push_back(&second);
    run();
    assert(drawn == Trace({3,4,-7,8,3}));
    run(true);
    assert(drawn == Trace({3,4,5,6,-7,8,3}));
    nested.children.resize(5);
    lod.lod_factor = 0.125f;
    run();
    assert(drawn == Trace({3,4}));
}
"""
