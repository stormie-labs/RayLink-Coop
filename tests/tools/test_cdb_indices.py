"""Check scratch ownership at the actual Opcode boundary and at publication."""
import subprocess

import pytest

from native_slice import ROOT, build, definition, scratch


@pytest.mark.native
def test_cdb_index_lifetime():
    src = ROOT / "engine/src/xrCDB"
    helper = definition(src / "CollisionModelBuild.inl", "static bool BuildIndexed(")
    publish = definition(src / "xrCDB.cpp", "void MODEL::BuildTree(")
    with scratch("cdb_indices") as work:
        unit = work / "indices.cpp"
        unit.write_text(PROBE.replace("@BUILD@", helper + "\n" + publish), encoding="utf-8")
        exe = build(work, "cl /nologo /std:c++17 /EHsc", [unit], work / "indices.exe", [src])
        subprocess.run([exe], cwd=work, check=True, timeout=15)


PROBE = r"""
#include <windows.h>
#include <cassert>
#include <climits>
#include <atomic>
#include <algorithm>
using u32=unsigned;
#define PROF_EVENT(...)
void* live;
bool deny, fail;
int calls, releases, rejected, completed;
void* allocate(HANDLE heap,DWORD flags,size_t bytes) {
    assert(!live && bytes==6*sizeof(u32));
    return live=deny ? nullptr : HeapAlloc(heap,flags,bytes);
}
BOOL release(HANDLE heap,DWORD flags,void* p) {
    assert(p && p==live);
    live=nullptr;
    ++releases;
    return HeapFree(heap,flags,p);
}
#define HeapAlloc allocate
#define HeapFree release
#include "CollisionIndices.h"
using namespace CDB;
constexpr size_t stride=3*sizeof(u32), limit=SIZE_MAX/stride;
static_assert(IndexBytes(limit)==limit*stride && !IndexBytes(limit+1) && !IndexBytes(SIZE_MAX));
struct TRI { u32 verts[3], material; };
struct Point {};
namespace collision_failure { enum class Code { Indices, Tree }; }
namespace Opcode {
enum { SPLIT_COMPLETE=1,SPLIT_SPLATTERPOINTS=2,SPLIT_GEOMCENTER=4 };
struct OPCODECREATE {
    unsigned NbTris,NbVerts,Rules;
    const u32* Tris=nullptr;
    Point* Verts;
    bool NoLeaf,Quantized;
};
struct LevelBuild {
    struct Clock { int Mark() { assert(live); return 1; } } times;
    int indexed{};
    void Complete(bool ok) { assert(ok && indexed && !live && releases==1); ++completed; }
};
}
using namespace Opcode;
struct ModelTree {
    std::atomic<bool> firstQuery{false};
    void Reject(collision_failure::Code why) {
        assert(!live && releases==!deny);
        assert(why==(deny ? collision_failure::Code::Indices : collision_failure::Code::Tree));
        ++rejected;
    }
    struct Builder {
        bool BuildWithContext(const OPCODECREATE& in,LevelBuild* level) {
            const u32 expected[]={4,2,0,3,1,2};
            assert(in.Tris==live && std::equal(expected,expected+6,in.Tris));
            assert(in.NbTris==2 && in.NbVerts==5 && in.Verts);
            assert(in.Rules==7 && in.NoLeaf && !in.Quantized);
            assert(!level || level->indexed);
            ++calls;
            return !fail;
        }
    } model;
};
bool timed;
struct MODEL {
    ModelTree owner;
    ModelTree* tree=&owner;
    Point verts[5];
    TRI tris[2]={{{4,2,0},99},{{3,1,2},88}};
    int verts_count=5,tris_count=2;
    enum { S_BUILD,S_READY,S_TIMED_READY };
    struct Publication {
        int value=S_BUILD;
        void operator=(int next) {
            assert(!live && releases==1 && completed==int(timed) && !rejected);
            value=next;
        }
    } status;
    void BuildTree(LevelBuild*);
};
@BUILD@
int main() {
    assert(!AllocateIndices(-1) && !AllocateIndices(0));
    bool (*build)(ModelTree&,OPCODECREATE,const TRI*,LevelBuild*)=&BuildIndexed;
    (void)build;
    for (int mode=0;mode<2;++mode) for (int error=0;error<3;++error) {
        timed=mode;
        deny=error==1;
        fail=error==2;
        calls=releases=rejected=completed=0;
        MODEL m;
        m.owner.firstQuery=timed;
        LevelBuild level;
        m.BuildTree(timed ? &level : nullptr);
        assert(!live && calls==!deny && releases==!deny && rejected==int(error!=0));
        assert(completed==(timed && !error));
        assert(m.status.value==(error ? MODEL::S_BUILD : timed ? MODEL::S_TIMED_READY : MODEL::S_READY));
    }
}
"""
