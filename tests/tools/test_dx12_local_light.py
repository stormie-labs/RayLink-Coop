"""Local light optimizations must preserve retained packets and follow the active shader."""
import os
import subprocess

from native_slice import ROOT, build, definition, scratch

LAYERS = ROOT / "engine/src/Layers"
DX12 = LAYERS / "xrRenderDX12"


def test_adjacent_local_trees_preserve_retained_packet_order():
    with scratch("local-trees") as work:
        source = work / "trees.cpp"
        source.write_text(TREES, encoding="utf-8")
        exe = build(work, "cl /nologo /EHsc /std:c++17 /W4 /WX", [source], work / "trees.exe", [DX12])
        for setting in ("", "0", "11", "1"):
            env = dict(os.environ, RAYLINK_DX12_LOCAL_TREES=setting)
            subprocess.run([exe, "on" if setting == "1" else "off"], cwd=work, env=env, check=True, timeout=15)


TREES = r"""
#define NOMINMAX
#include <windows.h>
#include <cassert>
#include <vector>
#include "../xrRender/ShadowMode.h"
using R_dsgraph::ShadowMode;
enum { MT_TREE_ST=1 };
struct CRender { enum { PHASE_NORMAL, PHASE_SMAP }; int phase=PHASE_SMAP; } RImplementation;
struct State { bool depth=true; bool WritesOnlyDepth() const { return depth; } };
struct Visual { int Type=MT_TREE_ST; };
bool rowsAvailable=true;
std::vector<int> order;
int draws=0;
struct R_constant {};
namespace dx12 { void RecordTreeShadowDraw(unsigned){std::abort();} }
struct FTreeVisual_ST : Visual {
    struct { void* value=nullptr; void* _get() const { return value; } } rm_geom;
    int vBase{},vCount{},iBase{},dwPrimitives{},id{};
    static R_constant* ShadowRows(){static R_constant rows;return rowsAvailable ? &rows : nullptr;}
    static bool RenderCanopy(FTreeVisual_ST**,unsigned){std::abort();}
    void Render(float){std::abort();}
    static bool RenderShadowBatch(FTreeVisual_ST** trees,unsigned n,R_constant*){
        assert(n>=2 && n<=16);
        ++draws;
        for(unsigned i=0;i<n;++i) order.push_back(trees[i]->id);
        return true;
    }
};
namespace R_dsgraph {
    struct RenderPacket {
        struct { Visual* pVisual; } item;
        State* pState;
        int pVS{},pGS{},pHS{},pDS{},pPS{},pCS{},pTextures{};
    };
}
#include "CanopyPackets.inl"
int main(int argc,char** argv){
    assert(argc==2);
    const bool enabled=argv[1][1]=='n';
    FTreeVisual_ST trees[21];
    State state,other;
    R_dsgraph::RenderPacket packets[21]{};
    for(int i=0;i<21;++i){
        trees[i].id=i;
        packets[i].item.pVisual=&trees[i];
        packets[i].pState=&state;
    }
    auto consumed=[&](bool stat=true,bool clear=false,ShadowMode mode=ShadowMode::Local){
        dx12::TreePass pass(stat,clear,mode);
        auto* cursor=packets;
        if(!pass.Draw(cursor,packets+2)){assert(cursor==packets);return 0;}
        return int(cursor-packets+1);
    };
    assert(consumed()==(enabled ? 2 : 0));
    assert(!consumed(false) && !consumed(true,true) && !consumed(true,false,ShadowMode::None));
    RImplementation.phase=CRender::PHASE_NORMAL;
    assert(!consumed());
    RImplementation.phase=CRender::PHASE_SMAP;
    state.depth=false;assert(!consumed());state.depth=true;
    rowsAvailable=false;assert(!consumed());rowsAvailable=true;
    packets[1].pState=&other;assert(!consumed());packets[1].pState=&state;
    packets[0].pState=nullptr;assert(!consumed());packets[0].pState=&state;
    for(auto* field:{&packets[1].pVS,&packets[1].pPS,&packets[1].pGS,&packets[1].pHS,
                     &packets[1].pDS,&packets[1].pCS,&packets[1].pTextures,
                     &trees[1].vBase,&trees[1].vCount,&trees[1].iBase,&trees[1].dwPrimitives}){
        *field=1;assert(!consumed());*field=0;
    }
    packets[0].pGS=packets[1].pGS=1;assert(!consumed());packets[0].pGS=packets[1].pGS=0;
    trees[1].rm_geom.value=&state;assert(!consumed());trees[1].rm_geom.value=nullptr;
    trees[1].Type=2;assert(!consumed());trees[1].Type=MT_TREE_ST;
    trees[2].iBase=7;
    // The isolated mesh cannot move across either neighbor. Replay the same
    // persistent light queue with changed per-instance data on the next frame.
    for(int frame=0;frame<2;++frame){
        for(int i=0;i<21;++i) trees[i].id=frame*100+i;
        order.clear();draws=0;
        dx12::TreePass pass(true,false,ShadowMode::Local);
        for(auto* cursor=packets;cursor!=packets+21;++cursor){
            if(!pass.Draw(cursor,packets+21)){
                order.push_back(static_cast<FTreeVisual_ST*>(cursor->item.pVisual)->id);
                ++draws;
            }
        }
        // Runs of 2, 1 and 18 instances become 2, 1, 8, 8 and 2.
        assert(order.size()==21 && draws==(enabled ? 5 : 21));
        for(int i=0;i<21;++i){
            assert(order[i]==frame*100+i);
            assert(packets[i].item.pVisual==&trees[i]);
        }
    }
}
"""


def test_light_names_are_owned_but_constant_handles_follow_shader_changes():
    with scratch("local-constants") as work:
        source = work / "constants.cpp"
        spot = definition(LAYERS / "xrRenderPC_R4/r4_rendertarget_accum_spot.cpp",
                          "void CRenderTarget::accum_spot(")
        start = spot.index("#ifdef RAYLINK_DX12", spot.index("float att_factor"))
        block = spot[start:spot.index("#endif", start) + len("#endif")]
        source.write_text(CONSTANTS.replace("// APPLY", block), encoding="utf-8")
        for native in (True, False):
            flags = "cl /nologo /EHsc /std:c++17 /W4 /WX"
            if native:
                flags += " /DRAYLINK_DX12"
            exe = build(work, flags, [source], work / ("native.exe" if native else "legacy.exe"), [DX12])
            subprocess.run([exe], cwd=work, check=True, timeout=15)


CONSTANTS = r"""
#include <cassert>
#include <string>
#include <vector>
int interned=0,live=0;
struct shared_str {
    std::string name;
    explicit shared_str(const char* s):name(s){++interned;++live;}
    shared_str(const shared_str&)=delete;
    ~shared_str(){--live;}
};
struct Fvector {float x,y,z;};
struct Fmatrix {float _11,_21,_31,_41,_12,_22,_32,_42;};
struct Cache {
    int generation=0,lookups=0,handle=0;
    bool missing=false;
    std::vector<std::string> writes;
    void set_c(shared_str& n,float x,float y,float z,float w){
        if(n.name=="Ldynamic_pos") assert(x==1 && y==2 && z==3 && w==4);
        else assert(x==5 && y==6 && z==7 && w==8);
        writes.push_back(n.name);
    }
    void set_c(shared_str& n,const Fmatrix& m){
        assert(m._11==(n.name=="m_texgen" ? 11 : n.name=="m_texgen_J" ? 12 : 13));
        writes.push_back(n.name);
    }
    void set_c(shared_str& n,int value){assert(value==(generation%2 ? -1 : 42));writes.push_back(n.name);}
    int* get_c(shared_str& n){assert(n.name=="m_lmap");++lookups;handle=generation;return missing ? nullptr : &handle;}
    void set_ca(int* c,unsigned row,float x,float y,float z,float w){
        assert(x==1+4*row && y==2+4*row && z==3+4*row && w==4+4*row);
        if(missing){assert(!c);return;}
        assert(c && *c==generation);writes.push_back(row ? "row1" : "row0");
    }
    template<class... Args> void set_c(const char* name,Args... args){
        shared_str key(name);set_c(key,args...);
    }
    void set_ca(const char* name,unsigned row,float x,float y,float z,float w){
        shared_str key(name);set_ca(get_c(key),row,x,y,z,w);
    }
} RCache;
struct { struct { bool IsSVPFrame() const {return RCache.generation%2!=0;} } m_SecondViewport; } Device;
#include "LocalLightConstants.h"
int main(){
    for(int reset=0;reset<2;++reset){
#ifdef RAYLINK_DX12
        struct { dx12::LocalLightConstants localConstants; } lighting;
#endif
        Fvector L_pos{1,2,3},L_clr{5,6,7};
        float att_factor=4,L_spec=8;
        Fmatrix m_Texgen{11},m_Texgen_J{12},m_Shadow{13},m_Lmap{1,2,3,4,5,6,7,8};
        struct Light { int sss_id=42; } source,*L=&source;
        for(int i=0;i<100;++i){
            RCache.generation=i;RCache.missing=i%3==1;RCache.writes.clear();
// APPLY
            std::vector<std::string> expected={"Ldynamic_pos","Ldynamic_color","m_texgen","m_texgen_J","m_shadow"};
            if(!RCache.missing){expected.push_back("row0");expected.push_back("row1");}
            expected.push_back("sss_id");
            assert(RCache.writes==expected);
        }
#ifdef RAYLINK_DX12
        assert(live==7 && interned==7*(reset+1) && RCache.lookups==100*(reset+1));
#else
        assert(live==0 && interned==800*(reset+1) && RCache.lookups==200*(reset+1));
#endif
    }
    assert(live==0);
}
"""


def test_local_upload_fallback_does_not_change_sun_counters():
    geometry = definition(DX12 / "CanopyDraw.inl", "static void drawTreeInstances(")
    draw = definition(LAYERS / "xrRender/FTreeVisual.cpp", "bool FTreeVisual_ST::RenderShadowBatch(")
    dispatch = definition(DX12 / "CanopyPackets.inl", "static void drawShadowBatch(")
    with scratch("local-upload") as work:
        source = work / "upload.cpp"
        source.write_text("\n".join((UPLOAD, geometry, draw, "namespace dx12 {", dispatch, "}", CHECK_UPLOAD)),
                          encoding="utf-8")
        exe = build(work, "cl /nologo /EHsc /std:c++17 /W4 /WX", [source], work / "upload.exe", [DX12])
        subprocess.run([exe], cwd=work, check=True, timeout=15)


UPLOAD = r"""
#include <cassert>
#include <vector>
#include "../xrRender/ShadowMode.h"
#define VERIFY assert
using u32=unsigned;
constexpr int D3DPT_TRIANGLELIST=1;
struct R_constant {};
bool fail=false;
unsigned sunDraws=0,sunInstances=0,singleDraws=0;
int uploaded[45]{};
std::vector<int> order;
namespace dx12 {
constexpr unsigned TreeShadowLimit=16;
struct GrassArray {
    explicit GrassArray(R_constant*){}
    int* Map(unsigned n){assert(n==6);return fail ? nullptr : uploaded;}
};
void TreeRows(int* row,int value){*row=value;}
void RecordTreeShadowDraw(unsigned n){++sunDraws;sunInstances+=n;}
}
struct FTreeVisual {
    int xform=0;
    virtual void Render(float){order.push_back(xform);}
};
struct FTreeVisual_ST : FTreeVisual {
    int rm_geom=0,vBase=0,iBase=0,dwPrimitives=1;
    unsigned vCount=3;
    void Render(float lod) override {assert(lod==0.f);FTreeVisual::Render(lod);++singleDraws;}
    static bool RenderShadowBatch(FTreeVisual_ST* const*,u32,R_constant*);
};
using R_dsgraph::ShadowMode;
struct RenderPacket { struct { FTreeVisual_ST* pVisual; } item; };
struct {
    void set_Geometry(int){}
    void Render(int,int,int,unsigned,int,int,unsigned n){
        assert(n==3);order.push_back(uploaded[0]);order.push_back(uploaded[3]);
    }
    struct {struct {struct {void add(unsigned n){assert(n==9);}} s_flora;} r;} stat;
} RCache;
"""
CHECK_UPLOAD = r"""
int main(){
    R_constant rows;
    FTreeVisual_ST trees[3];
    RenderPacket batch[3]{};
    for(unsigned i=0;i<3;++i) batch[i].item.pVisual=&trees[i];
    trees[0].xform=7;trees[1].xform=3;trees[2].xform=9;
    for(auto mode:{R_dsgraph::ShadowMode::Local,R_dsgraph::ShadowMode::Sun}){
        for(bool error:{false,true}){
            fail=error;order.clear();singleDraws=0;
            dx12::drawShadowBatch(batch,3,&rows,mode);
            assert(order==std::vector<int>({7,3,9}));
            assert(singleDraws==(error ? 3u : 0u));
        }
        if(mode==R_dsgraph::ShadowMode::Local) assert(!sunDraws && !sunInstances);
    }
    order.clear();singleDraws=0;
    dx12::drawShadowBatch(batch,1,&rows,ShadowMode::Sun);
    assert(order==std::vector<int>({7}) && singleDraws==1);
    assert(sunDraws==5 && sunInstances==7);
}
"""


def test_shadow_rows_follow_target_lifetime_and_reject_incompatible_shaders():
    rows = definition(LAYERS / "xrRender/FTreeVisual.cpp", "R_constant* FTreeVisual_ST::ShadowRows()")
    header = (LAYERS / "xrRenderPC_R4/r4_rendertarget.h").read_text(encoding="utf-8-sig")
    member, = [line for line in header.splitlines() if "dx12::LightingState lighting;" in line]
    with scratch("local-rows") as work:
        # Substitute the GPU depth copy. Keep the actual reset, history and name owners.
        state = (DX12 / "LightingState.h").read_text(encoding="utf-8-sig")
        (work / "LightingState.h").write_text(state.replace('#include "../xrRender/FarSun.h"', ''), encoding="utf-8")
        source = work / "rows.cpp"
        source.write_text(ROWS.replace("// MEMBER", member) + rows + CHECK_ROWS, encoding="utf-8")
        exe = build(work, "cl /nologo /EHsc /std:c++17 /W4 /WX", [source], work / "rows.exe", [DX12])
        subprocess.run([exe], cwd=work, check=True, timeout=15)


ROWS = r"""
#include <cassert>
#include <cstring>
#include <initializer_list>
#define NOMINMAX
#include <windows.h>
#include <thread>
int live=0;
struct shared_str {
    const char* text;
    explicit shared_str(const char* name):text(name){++live;}
    ~shared_str(){--live;}
};
struct Fvector {float x,y,z;};
struct Fmatrix {float _11,_21,_31,_41,_12,_22,_32,_42;};
unsigned reports=0;
const auto owner=std::this_thread::get_id();
namespace sun {
struct FarSun {
    unsigned frames=0,last=0;
    void expire(unsigned frame){assert(std::this_thread::get_id()==owner);last=frame;}
};
}
struct { bool b_is_Ready=true; } Device;
#include "LightingState.h"
namespace dx12 {
// The texture registry sees the engine device through the shared render headers.
bool RegistryReady(){return Device.b_is_Ready;}
LightingState* requestDuringReset{};
void SetFarSunTimings(unsigned a,unsigned b,unsigned c,unsigned d){
    assert(std::this_thread::get_id()==owner && !a && !b && !c && !d);
    ++reports;
    if (requestDuringReset) {
        requestDuringReset->RequestSunReset();
        requestDuringReset=nullptr;
    }
}
}
struct TargetState {
// MEMBER
};
struct {TargetState* Target;} RImplementation;
constexpr int RC_dest_vertex_cb_index_mask=0xf0,RC_dest_vertex=1,RC_3x4=2;
struct R_constant {
    int destination=RC_dest_vertex;
    struct {int cls=RC_3x4;} vs;
};
R_constant transform,binding;
struct {
    struct {R_constant *c_m_xform=&transform,*c_m_xform_v{},*c_c_scale{},*c_c_bias{},*c_c_sun{};} tree;
    struct {R_constant* c_LOD{};} LOD;
    R_constant* get_c(shared_str& name){assert(!std::strcmp(name.text,"rl_tree_rows"));return &binding;}
} RCache;
namespace dx12 {
constexpr int TreeShadowLimit=16;
int count=45;
struct GrassArray {explicit GrassArray(R_constant*){} int Count() const {return count;}};
}
struct FTreeVisual_ST {static R_constant* ShadowRows();};
"""
CHECK_ROWS = r"""
int main(){
    assert(dx12::RegistryReady());
    auto resolve=FTreeVisual_ST::ShadowRows;
    for(int reset=0;reset<2;++reset){
        assert(!live);
        TargetState target;
        RImplementation.Target=&target;
        assert(live==8 && resolve()==&binding);
        auto& state=target.lighting;
        reports=0;
        state.farSun.frames=4;
        state.BeginFrame(7);
        assert(!reports && state.farSun.frames==4 && state.farSun.last==7);
        assert(state.contactHistory.Advance(0,7,true,false,1,2).reset);
        std::thread worker([&]{state.RequestSunReset();state.RequestSunReset();});
        worker.join();
        assert(!reports && state.farSun.frames==4 && state.farSun.last==7);
        {
            TargetState other;
            other.lighting.BeginFrame(8);
            assert(live==16 && !reports && !other.lighting.contactHistory.NeedsDepth(7));
        }
        dx12::requestDuringReset=&state;
        state.BeginFrame(8);
        assert(live==8 && reports==1 && !state.farSun.frames && state.farSun.last==8);
        assert(state.contactHistory.NeedsDepth(7));
        state.farSun.frames=1;
        state.BeginFrame(9);
        assert(reports==2 && !state.farSun.frames && state.farSun.last==9);
        state.farSun.frames=1;
        state.BeginFrame(10);
        assert(reports==2 && state.farSun.frames==1 && state.farSun.last==10);
        for(auto** other:{&RCache.LOD.c_LOD,&RCache.tree.c_m_xform_v,&RCache.tree.c_c_scale,
                          &RCache.tree.c_c_bias,&RCache.tree.c_c_sun}){
            *other=&binding;assert(!resolve());*other=nullptr;
        }
        transform.vs.cls=0;assert(!resolve());transform.vs.cls=RC_3x4;
        binding.destination|=2;assert(!resolve());binding.destination=RC_dest_vertex;
        dx12::count=42;assert(!resolve());dx12::count=45;
        assert(resolve()==&binding);
    }
    assert(!live);
}
"""
