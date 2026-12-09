"""Replay both mesh draws. Only the bound VS capability and GPU calls are stand-ins."""
import subprocess

from native_slice import ROOT, build, definition, scratch


def test_shadow_mesh_ranges_follow_the_current_vertex_shader():
    render = ROOT / "engine/src/Layers/xrRender"
    code = PROBE.replace("@STATIC@", definition(render / "FVisual.cpp", "void Fvisual::Render("))
    code = code.replace("@PROGRESSIVE@", definition(render / "FProgressive.cpp", "void FProgressive::Render("))
    with scratch("shadow_geometry") as work:
        unit = work / "shadow.cpp"
        unit.write_text(code, encoding="utf-8")
        for backend, flags in (("dx11", ""), ("dx12", " /DRAYLINK_DX12")):
            exe = build(work, "cl /nologo /EHsc /std:c++17 /DUSE_DX11" + flags,
                        [unit], work / f"{backend}.exe", [render])
            subprocess.run([exe], cwd=work, check=True, timeout=15)


PROBE = r"""
#include <algorithm>
#include <cassert>
#include <cmath>
#include <cstdio>
#define R_R1 1
#define R_R2 2
#define R_R3 3
#define R_R4 4
#define RENDER R_R4
#define VERIFY assert
#define PROF_EVENT(name) ((void)0)
constexpr int D3DPT_TRIANGLELIST=4;
int iFloor(float x) { return int(std::floor(x)); }
float clampr(float x,float lo,float hi) { return std::clamp(x,lo,hi); }
void clamp(float& x,float lo,float hi) { x=clampr(x,lo,hi); }
struct CRender { enum Phase { PHASE_NORMAL, PHASE_SMAP } phase=PHASE_SMAP; } RImplementation;
enum Shader { opaque, aref };
#ifdef RAYLINK_DX12
struct Context {
    Shader vs=opaque;
    bool CanUsePositionOnlyMesh() const { return vs==opaque; }
} context;
struct Hardware { Context* pContext; } HW{&context};
constexpr bool dx12MeshCheck=true;
void bind(Shader shader) { context.vs=shader; }
#else
constexpr bool dx12MeshCheck=false;
void bind(Shader) {}
#endif
struct Cache {
    bool tess=false;
    bool is_TessEnabled() const { return tess; }
    struct Stats {
        struct Render {
            struct Counter { int total{}; void add(int n) { total+=n; } } s_static;
        } r;
    } stat;
    int mesh{},base{},vertices{},index{},triangles{},binds{},draws{};
    void set_Geometry(int id) { mesh=id; ++binds; }
    void Render(int type,int vb,int first,int count,int ib,int tris) {
        assert(type==D3DPT_TRIANGLELIST && !first && binds==1);
        ++draws;
        base=vb; vertices=count; index=ib; triangles=tris;
    }
} RCache;
#include "ShadowGeometry.h"
struct Mesh { int rm_geom,vBase,vCount,iBase,dwPrimitives; };
struct Fvisual : Mesh {
    Mesh* m_fast{};
    void Render(float);
};
struct FSlideWindow { int offset,num_verts,num_tris; };
struct Windows { int count; FSlideWindow* sw; };
struct FProgressive : Fvisual {
    Windows nSWI{}, *xSWI{};
    int last_lod{};
    void Render(float);
};
@STATIC@
@PROGRESSIVE@

int failures;
void expect(const char* label,int mesh,int vb,int vertices,int index,int tris) {
    if (RCache.draws!=1 || RCache.mesh!=mesh || RCache.base!=vb || RCache.vertices!=vertices ||
        RCache.index!=index || RCache.triangles!=tris || RCache.stat.r.s_static.total!=vertices) {
        std::fprintf(stderr,"%s: got mesh %d vb %d vertices %d index %d tris %d, expected %d %d %d %d %d\n",
            label,RCache.mesh,RCache.base,RCache.vertices,RCache.index,RCache.triangles,
            mesh,vb,vertices,index,tris);
        ++failures;
    }
    RCache={};
}

int main() {
    Mesh fast{2,200,30,2000,9};
    Fvisual visual{{1,100,90,1000,27},&fast};
    bind(opaque);
    visual.Render(1);
    expect("opaque",2,200,30,2000,9);
    bind(aref);
    visual.Render(1);
    if (dx12MeshCheck) expect("aref",1,100,90,1000,27);
    else expect("legacy aref",2,200,30,2000,9);
    bind(opaque);
    visual.Render(1);
    expect("opaque again",2,200,30,2000,9);
    RCache.tess=true;
    visual.Render(1);
    expect("tessellated",1,100,90,1000,27);

    FSlideWindow normal[]={{0,90,27},{12,60,15},{30,21,6}};
    FSlideWindow small[]={{0,30,9},{6,12,3}};
    Windows alternate{2,small};
    FProgressive lod{visual,{3,normal},&alternate,0};
    RImplementation.phase=CRender::PHASE_NORMAL;
    visual.Render(1);
    expect("normal",1,100,90,1000,27);
    lod.Render(.5f);
    expect("normal middle",1,100,60,1012,15);
    assert(lod.last_lod==1);

    RImplementation.phase=CRender::PHASE_SMAP;
    bind(aref);
    lod.Render(-1);
    if (dx12MeshCheck) expect("progressive aref retained LOD",1,100,60,1012,15);
    else expect("legacy negative fast LOD",2,200,12,2006,3);
    lod.Render(0);
    if (dx12MeshCheck) expect("progressive aref coarse",1,100,21,1030,6);
    else expect("legacy coarse",2,200,12,2006,3);
    assert(lod.last_lod==(dx12MeshCheck ? 2 : 1));
    bind(opaque);
    // The full index 2 is outside the two-window fast table. Its negative
    // LOD clamps to zero and selects the last fast window independently.
    lod.Render(-1);
    expect("progressive opaque negative LOD",2,200,12,2006,3);
    assert(lod.last_lod==(dx12MeshCheck ? 2 : 1));
    lod.Render(1);
    expect("progressive opaque",2,200,30,2000,9);
    lod.Render(.5f);
    expect("progressive alternate windows",2,200,12,2006,3);
    // A fast draw must not overwrite the last full-geometry window.
    lod.m_fast=nullptr;
    lod.xSWI=nullptr;
    lod.Render(-1);
    if (dx12MeshCheck) expect("saved full LOD",1,100,21,1030,6);
    else expect("legacy saved full LOD",1,100,60,1012,15);
    visual.m_fast=nullptr;
    visual.Render(1);
    expect("missing fast mesh",1,100,90,1000,27);
    return failures ? 1 : 0;
}
"""
