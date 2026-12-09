"""Build the real collision tree over generated geometry and compare every ordered node."""
import os
import shutil
import subprocess

from native_slice import ROOT, build, declaration, definition, scratch
from collision_load_probe import load_probe


def build_probe(work, *, count_bounds=False):
    src = ROOT / "engine/src/xrCDB"
    (work / "stdafx.h").write_text(SHIM, encoding="utf-8")
    unit = work / "probe.cpp"
    extra = [definition(src / "OPC_AABB.cpp", "AABB& AABB::Add("),
             definition(src / "OPC_Triangle.cpp", "bool IndexedTriangle::IsDegenerate()")]
    unit.write_text(PROBE + "\n".join(extra) + load_probe(src), encoding="utf-8")
    sources = [unit]
    for name in ("OPC_AABBTree", "OPC_TreeBuilders", "OPC_OptimizedTree", "OPC_Model"):
        source = work / (name + ".cpp")
        if count_bounds and name == "OPC_TreeBuilders":
            original = src / source.name
            body = definition(original, "bool AABBTreeOfTrianglesBuilder::ComputeGlobalBox(")
            counted = body.replace("{", "{\n\tif (nb_prims == 1) ++leaf_bounds;", 1)
            source.write_text(original.read_text(encoding="utf-8-sig").replace(body, counted), encoding="utf-8")
        else:
            shutil.copyfile(src / source.name, source)
        sources.append(source)
    flags = " /DCOUNT_BOUNDS" if count_bounds else ""
    return build(work, "cl /nologo /std:c++17 /EHsc /O2 /arch:AVX /fp:fast /DWIN32 /DNOMINMAX" + flags,
                sources, work / "probe.exe", [src])


def test_collision_tree_identity():
    with scratch("collision_build") as work:
        exe = build_probe(work, count_bounds=True)
        for enabled in ("0", "1", "denied", "budget", "outside"):
            env = dict(os.environ, RAYLINK_CDB_CENTERS=str(int(enabled != "0")))
            subprocess.run([exe, enabled], cwd=work, env=env, check=True, timeout=40)
            assert (work / enabled).read_bytes() == (work / "0").read_bytes()
        for stats in ("0", "1"):
            env = dict(os.environ, RAYLINK_CDB_CENTERS="1", RAYLINK_CDB_LOAD_STATS=stats)
            subprocess.run([exe, "load", stats], cwd=work, env=env, check=True, timeout=30)


def test_mandatory_collision_failure():
    with scratch("collision_failure") as work:
        exe = build_probe(work)
        done = subprocess.run([exe, "fail", "success", "teardown"], cwd=work, check=True, timeout=30,
                              env=dict(os.environ, RAYLINK_CDB_LOAD_STATS="1"), capture_output=True, text=True)
        assert done.stderr.count("ready=1") == 1
        for stage, reason in (("indices", "triangle indices"), ("tree", "collision tree")):
            for mode in ("plain", "query", "worker", "teardown"):
                for stats in ("0", "1"):
                    env = dict(os.environ, RAYLINK_CDB_CENTERS="1", RAYLINK_CDB_LOAD_STATS=stats)
                    done = subprocess.run([exe, "fail", stage, mode], cwd=work, env=env,
                                          capture_output=True, text=True, timeout=30)
                    assert done.returncode == (0 if mode == "teardown" else 94), (stage, mode, done.stderr)
                    assert reason in done.stderr
                    assert done.stderr.count("ready=0") == int(mode != "plain" and stats == "1")
                    assert "ready=1" not in done.stderr


SHIM = r"""
#pragma once
#include <windows.h>
#include <cassert>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <algorithm>
#include <atomic>
#include <chrono>
#include <memory>
#include <vector>
#include <ppl.h>
#include <future>
#include <mutex>
#include <string>
#include <cstdarg>
using u32=unsigned;
using u64=unsigned long long;
template<class T> using xr_vector=std::vector<T>;
namespace Opcode { class AABBTreeNode; class AABBNoLeafNode; }
inline std::atomic<int> pools{},packedArrays{};
template<class T> void allocation(int delta) {
    if constexpr (std::is_same_v<T,Opcode::AABBTreeNode>) pools+=delta;
    if constexpr (std::is_same_v<T,Opcode::AABBNoLeafNode>) packedArrays+=delta;
}
template<class T> T* xr_alloc(size_t count) {
    auto* p=static_cast<T*>(malloc(sizeof(T)*count));
    if (p) allocation<T>(1);
    return p;
}
template<class T> void xr_free(T*& p) { if (p) allocation<T>(-1); free(p); p=nullptr; }
#define ICF inline
#define flt_min (-FLT_MAX)
#define flt_max FLT_MAX
#define _min std::min
#define _max std::max
#define _abs std::abs
#define _sqrt std::sqrt
#define _sin std::sin
#define _cos std::cos
#define VERIFY assert
#define R_ASSERT assert
#define CNEW(type) new type
#define CDELETE(p) do { delete p; p=nullptr; } while(false)
#define CFREE xr_free
#define CALLOC(type,n) xr_alloc<type>(n)
#include "opcode.h"
#define XRCORE_API
void Msg(const char*,...);
#include "CollisionModel.h"
// Faults affect mandatory geometry only. Optional center allocation keeps
// its independent failure probe below.
inline thread_local unsigned leaf_bounds{};
inline const char* failStage{};
template<class T> T* allocateGeometry(size_t count) {
    if (!failStage) return xr_alloc<T>(count);
    if constexpr (std::is_same_v<T,u32>) {
        if (!strcmp(failStage,"split")) return nullptr;
        if (count==6) ExitProcess(95); // Mandatory indices must bypass the CRT new-handler.
    }
    if constexpr (std::is_same_v<T,Opcode::AABBNoLeafNode>)
        if (!strcmp(failStage,"tree")) return nullptr;
    return xr_alloc<T>(count);
}
#undef CALLOC
#define CALLOC(type,n) allocateGeometry<type>(n)
inline std::mutex logLock;
inline std::vector<std::string> messages;
inline void* temporaryIndices{};
inline void Msg(const char* fmt,...) {
    if (failStage && strstr(fmt,"[CDB-load]")) assert(!temporaryIndices);
    char text[1024];
    va_list args;
    va_start(args,fmt);
    vsnprintf(text,sizeof(text),fmt,args);
    va_end(args);
    std::lock_guard<std::mutex> lock(logLock);
    messages.emplace_back(text);
}
inline bool deny{};
inline bool attemptedIndices{};
inline void* TestAlloc(HANDLE heap,DWORD flags,SIZE_T size) {
    // The test mesh needs 24 bytes for both indices and optional centers.
    // Only the first allocation is mandatory.
    if (failStage && !attemptedIndices) {
        assert(heap==GetProcessHeap() && flags==0 && size==6*sizeof(u32));
        attemptedIndices=true;
        if (!strcmp(failStage,"indices")) return nullptr;
        return temporaryIndices=HeapAlloc(heap,flags,size);
    }
    return deny ? nullptr : HeapAlloc(heap,flags,size);
}
inline BOOL TestFree(HANDLE heap,DWORD flags,void* ptr) {
    if (failStage && ptr==temporaryIndices) {
        assert(heap==GetProcessHeap() && flags==0);
        temporaryIndices=nullptr;
    }
    return HeapFree(heap,flags,ptr);
}
#define HeapAlloc TestAlloc
#define HeapFree TestFree
"""

PROBE = r"""
#include "stdafx.h"
namespace Opcode {
#include "OPC_TreeBuilders.h"
}
#include "CollisionBuild.h"
#include "CollisionIndices.h"
using namespace Opcode;
int failureProbe(const char*,const char*);
int loadProbe(bool stats);
void visit(const AABBTreeNode& node,std::vector<bool>& seen) {
    if (node.IsLeaf()) {
        assert(node.GetNbPrimitives()==1);
        const auto id=*node.GetPrimitives();
        assert(id<seen.size() && !seen[id]);
        seen[id]=true;
        return;
    }
    assert(node.GetPos() && node.GetNeg());
    visit(*node.GetPos(),seen);
    visit(*node.GetNeg(),seen);
}
void checkSource(const OPCODE_Model& model,unsigned triangles) {
    // Fail before following any child pointer if Build already freed the pool.
    assert(pools>0 && model.GetSourceTree());
    std::vector<bool> seen(triangles);
    visit(*model.GetSourceTree(),seen);
    assert(std::find(seen.begin(),seen.end(),false)==seen.end());
}
void rebuild(OPCODECREATE create,bool keep,const char* fault) {
    OPCODE_Model model;
    create.KeepOriginal=true;
    assert(model.Build(create));
    checkSource(model,create.NbTris);
    assert(!model.Build(OPCODECREATE{})); // Rejected before replacing a valid tree.
    checkSource(model,create.NbTris);
    create.KeepOriginal=keep;
    LevelBuild failed(collision_load::LoadTimes{0,collision_load::Tick()});
    failStage=fault;
    attemptedIndices=true; // Direct Opcode builds already have their indices.
    assert(!model.BuildWithContext(create,&failed));
    failStage=nullptr;
    assert(failed.split && !failed.packed);
    assert(!model.GetSourceTree() && !model.GetTree() && !pools && !packedArrays);
    assert(model.Build(create) && packedArrays==1);
    if (keep) checkSource(model,create.NbTris);
    create.KeepOriginal=false;
    assert(model.Build(create) && packedArrays==1 && !pools && !model.GetSourceTree());
}
void independentSources(OPCODECREATE create) {
    OPCODE_Model first;
    create.KeepOriginal=true;
    {
        OPCODE_Model second;
        auto copy=create;
        {
            std::vector<udword> ids(create.Tris,create.Tris+3*create.NbTris);
            std::vector<Point> verts(create.Verts,create.Verts+create.NbVerts);
            copy.Tris=ids.data();
            copy.Verts=verts.data();
            LevelBuild level(collision_load::LoadTimes{});
            assert(first.BuildWithContext(copy,&level));
        }
        checkSource(first,create.NbTris);
        const int blocks=pools;
        assert(second.Build(create) && pools==2*blocks && packedArrays==2);
        checkSource(second,create.NbTris);
    }
    assert(packedArrays==1);
    checkSource(first,create.NbTris);
}
int main(int,char** argv) {
    constexpr size_t stride=3*sizeof(u32), limit=SIZE_MAX/stride;
    static_assert(CDB::IndexBytes(0)==0 && CDB::IndexBytes(2)==2*stride);
    static_assert(CDB::IndexBytes(limit)==limit*stride && CDB::IndexBytes(limit+1)==0);
    static_assert(CDB::IndexBytes(SIZE_MAX)==0);
    assert(!CDB::AllocateIndices(-1) && !CDB::AllocateIndices(0));
    if (!strcmp(argv[1],"fail")) return failureProbe(argv[2],argv[3]);
    if (!strcmp(argv[1],"load")) return loadProbe(*argv[2]=='1');
    auto* out=fopen(argv[1],"wb");
    assert(out);
    const bool outside=!strcmp(argv[1],"outside"), budget=!strcmp(argv[1],"budget");
    deny=!strcmp(argv[1],"denied");
    if (budget) assert(collision_load::CenterBudget::Reserve(collision_load::CenterBudget::limit));
    for (unsigned pass=0;pass<4;++pass) {
        const unsigned side=pass<2 ? 2 : 224;
        std::vector<Point> vertices;
        std::vector<udword> indices;
        for (u32 y=0;y<=side;++y) for (u32 x=0;x<=side;++x) {
            vertices.emplace_back(float(x)-100.f,float((x*13+y*17)%47)*0.03125f,float(y)-100.f);
            if (x==side || y==side) continue;
            const u32 a=y*(side+1)+x, b=a+side+1;
            indices.insert(indices.end(),{a,b,a+1,b,b+1,a+1});
        }
        if (!pass) for (auto& vertex:vertices) vertex=Point(0.f,-0.f,0.f);
        if (pass==3) {
            // Same counts, different geometry and order. No data may survive the preceding build.
            std::reverse(indices.begin(),indices.end());
            for (auto& vertex:vertices) vertex.y=vertex.x*0.00012345f+vertex.y*113.231f;
        }
        OPCODECREATE create;
        create.NbTris=u32(indices.size()/3);
        create.NbVerts=u32(vertices.size());
        create.Tris=indices.data();
        create.Verts=vertices.data();
        create.Rules=SPLIT_COMPLETE|SPLIT_SPLATTERPOINTS|SPLIT_GEOMCENTER;
        create.NoLeaf=true;
        create.Quantized=false;
#ifdef COUNT_BOUNDS
        // A retained source, a tree with explicit leaves and non-level builds
        // still need the original box calculation, even with cached centers.
        for (int kind=0;kind<3;++kind) {
            OPCODECREATE other=create;
            other.KeepOriginal=kind==0;
            other.NoLeaf=kind!=1;
            LevelBuild level(collision_load::LoadTimes{0,collision_load::Tick()});
            OPCODE_Model variant;
            leaf_bounds=0;
            assert(kind==2 ? variant.Build(other) : variant.BuildWithContext(other,&level));
            assert(leaf_bounds==other.NbTris);
            assert((variant.GetSourceTree()!=nullptr)==other.KeepOriginal);
            if (other.KeepOriginal) checkSource(variant,other.NbTris);
            assert(variant.HasLeafNodes()==!other.NoLeaf);
            if (kind!=2) {
                assert(level.checked && level.checked<=level.prepared && level.prepared<=level.split);
                assert(level.split<=level.packed);
            }
        }
        if (pass==1) independentSources(create);
        assert(!pools && !packedArrays);
        if (!pass) for (bool keep:{false,true}) for (auto fault:{"split","tree"}) {
            rebuild(create,keep,fault);
            assert(!pools && !packedArrays);
        }
        leaf_bounds=0;
#endif
        OPCODE_Model model;
        const auto start=std::chrono::steady_clock::now();
        if (outside) assert(model.Build(create));
        else {
            LevelBuild scope(collision_load::LoadTimes{});
            assert(model.BuildWithContext(create,&scope));
            const char* expected=deny ? "allocation" : budget ? "budget" : *argv[1]=='1' ? "used" : "off";
            assert(!strcmp(scope.centers,expected));
        }
        const auto ms=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-start).count();
        fprintf(stderr,"%s triangles=%u ms=%.3f\n",argv[1],create.NbTris,ms);
#ifdef COUNT_BOUNDS
        assert(leaf_bounds==(outside ? create.NbTris : 0));
#endif
        auto* tree=static_cast<const AABBNoLeafTree*>(model.GetTree());
        assert(tree->GetNbNodes()==create.NbTris-1);
        auto* nodes=tree->GetNodes();
        for (u32 i=0;i<tree->GetNbNodes();++i) {
            const auto& node=nodes[i];
            const u32 children[]={node.HasLeaf() ? 2*node.GetPrimitive()+1 : 2*u32(node.GetPos()-nodes),
                node.HasLeaf2() ? 2*node.GetPrimitive2()+1 : 2*u32(node.GetNeg()-nodes)};
            assert(fwrite(&node.mAABB,sizeof(node.mAABB),1,out)==1);
            assert(fwrite(children,sizeof(children),1,out)==1);
        }
    }
    if (budget) collision_load::CenterBudget::Release(collision_load::CenterBudget::limit);
    assert(collision_load::CenterBudget::Reserve(collision_load::CenterBudget::limit));
    auto competing=std::async(std::launch::async,[]{ return collision_load::CenterBudget::Reserve(1); });
    assert(!competing.get());
    collision_load::CenterBudget::Release(collision_load::CenterBudget::limit);
    assert(!fclose(out));
}
"""


def test_first_query_is_distinct_from_teardown_and_wait():
    src = ROOT / "engine/src/xrCDB"
    # Isolate scheduling with a controllable wait. The full BuildTree path
    # (including the placement of this final store) runs in the loader probe.
    tree = definition(src / "CollisionModelBuild.inl", "void MODEL::BuildTree(")
    publication = declaration(tree, "status = owner.firstQuery.load()")
    methods = definition(src / "CollisionModelBuild.inl", "void MODEL::WaitForTree(")
    release = definition(src / "CollisionModelBuild.inl", "void MODEL::ReleaseTree(")
    sync = definition(src / "xrCDB.h", "void syncronize(")
    destroy = definition(src / "xrCDB.cpp", "MODEL::~MODEL()")
    unit = WAIT.replace("@PUBLISH@", publication)
    unit = unit.replace("@SYNC@", sync).replace("@METHODS@", methods).replace("@DESTROY@", release + "\n" + destroy)
    with scratch("collision_wait") as work:
        source = work / "wait.cpp"
        source.write_text(unit, encoding="utf-8")
        exe = build(work, "cl /nologo /std:c++17 /EHsc", [source], work / "wait.exe", [src])
        subprocess.run([exe], cwd=work, check=True, timeout=15)


WAIT = r"""
#include <windows.h>
#include <atomic>
#include <cassert>
#include <chrono>
#include <cstdio>
#include <cstdarg>
#include <future>
#include <string>
using u64=unsigned long long;
using u32=unsigned;
std::string report;
unsigned records{};
void Msg(const char* fmt,...) {
    char text[1024];
    va_list args;
    va_start(args,fmt);
    vsnprintf(text,sizeof(text),fmt,args);
    va_end(args);
    report=text;
    ++records;
}
#define Log(...) ((void)0)
#include "CollisionLoadTimings.h"
struct MODEL {
    enum { S_READY,S_INIT,S_BUILD,S_TIMED_READY };
    std::atomic<u32> status{S_BUILD};
    struct Tree {
        std::atomic<u64> firstQuery{};
        bool submitted{},plain{};
        std::atomic<bool> checked{};
        enum { Any, QueryAfterJoin, TeardownAfterJoin } expected=Any;
        bool joined{};
        void CheckFailure(bool teardown) {
            if (expected!=Any) {
                assert(joined && teardown==(expected==TeardownAfterJoin));
            }
            checked=true;
        }
    } owned;
    int tris_count{},verts_count{};
    int *tris{},*verts{};
    ~MODEL();
    Tree* tree = &owned;
    static Tree* LoadOwner(Tree* value) { return value; }
    struct {
        Tree& owner;
        unsigned calls{};
        std::promise<void> blocked,finish;
        void wait() {
            ++calls;
            if (!tail) { blocked.set_value(); finish.get_future().wait(); }
            owner.joined=true;
        }
        bool tail{};
    } async_cform_load{owned};
    void PublishTree() { auto& owner = *tree; @PUBLISH@ }
    void ReleaseTree();
    void WaitForTree(u32,bool);
    @SYNC@
};
@METHODS@
// Publication can precede the worker returning to its task group. Check the
// owner is held through that tail even if nobody ever waited for the build.
#define CDELETE(p) do { \
    if ((p)->submitted && async_cform_load.calls!=1) ExitProcess(92); \
    if ((p)->plain && ((p)->checked || async_cform_load.calls)) ExitProcess(93); \
    if ((p)->expected!=Tree::Any && !(p)->checked) ExitProcess(94); \
} while(false)
#define CFREE(p) ((void)0)
@DESTROY@
int main() {
    {
        MODEL published;
        published.tree->submitted=true;
        published.async_cform_load.tail=true;
        published.PublishTree();
        published.syncronize();
        assert(!published.async_cform_load.calls);
    }
    // If teardown enters during the build its first wait already joins the
    // worker. A published tree still needs one wait for the worker tail.
    for (bool published:{false,true}) {
        MODEL retiring;
        retiring.tree->submitted=true;
        retiring.async_cform_load.tail=true;
        retiring.tree->firstQuery=collision_load::Tick();
        if (published) retiring.PublishTree();
        else retiring.tree->expected=MODEL::Tree::TeardownAfterJoin;
    }
    assert(records==2 && report.find("consumer=teardown")!=std::string::npos);
    records=0;
    MODEL plain;
    plain.tree->plain=true;
    plain.PublishTree();
    plain.syncronize();
    assert(!records && !plain.async_cform_load.calls && plain.status==MODEL::S_READY);
    for (bool teardown:{false,true}) {
        MODEL ready;
        ready.tree->firstQuery=collision_load::Tick();
        ready.PublishTree();
        auto before=records;
        if (teardown) ready.WaitForTree(ready.status.load(),true);
        else ready.syncronize();
        ready.syncronize();
        assert(records==before+1 && !ready.async_cform_load.calls && ready.status==MODEL::S_READY);
        assert(report.find(teardown ? "consumer=teardown" : "consumer=query")!=std::string::npos);
        assert(report.find("wait_ms=0.000")!=std::string::npos);
    }
    MODEL pending;
    pending.tree->expected=MODEL::Tree::QueryAfterJoin;
    pending.tree->firstQuery=collision_load::Tick();
    auto task=std::async(std::launch::async,[&]{ pending.syncronize(); });
    pending.async_cform_load.blocked.get_future().wait();
    Sleep(12);
    pending.PublishTree();
    pending.async_cform_load.finish.set_value();
    task.get();
    assert(pending.tree->checked);
    pending.syncronize();
    assert(records==3 && pending.async_cform_load.calls==1 && pending.status==MODEL::S_READY);
    assert(report.find("consumer=query")!=std::string::npos);
    assert(std::stod(report.substr(report.find("wait_ms=")+8))>0);

    MODEL concurrent;
    concurrent.tree->firstQuery=collision_load::Tick();
    concurrent.PublishTree();
    std::promise<void> release;
    auto go=release.get_future().share();
    auto observer=[&]{ go.wait(); concurrent.syncronize(); };
    auto a=std::async(std::launch::async,observer), b=std::async(std::launch::async,observer);
    release.set_value();
    a.get(); b.get();
    assert(records==4 && !concurrent.async_cform_load.calls && concurrent.status==MODEL::S_READY);
}
"""


def test_query_units_need_only_the_opcode_model():
    src = ROOT / "engine/src/xrCDB"
    assert "CollisionModel.h" not in (src / "StdAfx.h").read_text()
    assert "Opcode::OPCODE_Model* tree;" in (src / "xrCDB.h").read_text()
