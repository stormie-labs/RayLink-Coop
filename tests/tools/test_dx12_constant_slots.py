"""Compile the real table switch and invalidation against a recording context."""
import subprocess

from native_slice import ROOT, build, definition, scratch


def run(*args, native=True):
    layers = ROOT / "engine/src/Layers"
    backend = layers / "xrRender"
    runtime = layers / "xrRenderDX10/dx10R_Backend_Runtime.h"
    members = (backend / "R_Backend.h").read_text(encoding="utf-8-sig")
    members = members[members.index("ref_cbuffer m_aVertexConstants"):members.index("D3D_PRIMITIVE_TOPOLOGY m_PrimitiveTopology")]
    invalidate = definition(backend / "R_Backend_Runtime.cpp", "void CBackend::Invalidate()")
    clear = invalidate.split("m_pInputSignature = NULL;", 1)[1].split("StateManager.Reset();", 1)[0]
    code = PROBE.replace("@MEMBERS@", members).replace("@CLEAR@", clear)
    code = code.replace("@SWITCH@", definition(runtime, "IC bool CBackend::CBuffersNeedUpdate") + "\n" +
                        definition(runtime, "IC void CBackend::set_Constants(R_constant_table* C)"))
    with scratch("constant_slots") as work:
        unit = work / "slots.cpp"
        unit.write_text(code, encoding="utf-8")
        flags = "cl /nologo /EHsc /O2 /std:c++17" + (" /DRAYLINK_DX12" if native else "")
        exe = build(work, flags, [unit], work / "slots.exe",
                    [layers / "xrRenderDX12"])
        subprocess.run([exe, *args], cwd=work, check=True, timeout=15)


def test_slot_changes():
    run()


def test_legacy_switch():
    run(native=False)


PROBE = r'''
#include <atomic>
#include <cassert>
#include <chrono>
#include <cstdio>
#include <vector>
#ifdef RAYLINK_DX12
#include "ConstantBindings.h"
#endif
#define USE_DX11
#define IC
#define VERIFY assert
#define PROF_EVENT(x)
#define PGO(x)
using u32 = unsigned;
using ID3DBuffer = int;
enum { CB_BufferIndexMask=15, CB_BufferTypeMask=112, CB_BufferPixelShader=16, CB_BufferVertexShader=32,
       CB_BufferGeometryShader=48, CB_BufferHullShader=64, CB_BufferDomainShader=80, CB_BufferComputeShader=96 };
struct dx10ConstantBuffer {
    std::atomic<int> refs{};
    int data{};
    void Flush() { ++data; }
    int* GetBuffer() { return &data; }
} buffers[10];
unsigned changes{};
struct ref_cbuffer {
    dx10ConstantBuffer* p{};
    ref_cbuffer(dx10ConstantBuffer* v=nullptr) { _set(v); }
    ref_cbuffer(const ref_cbuffer& v) { _set(v.p); }
    ~ref_cbuffer() { _set(nullptr); }
    void _set(dx10ConstantBuffer* v) {
        if (v) { ++changes; ++v->refs; }
        if (p) { ++changes; --p->refs; }
        p=v;
    }
    auto _get() const { return p; }
    auto operator->() const { return p; }
    operator bool() const { return p!=nullptr; }
    bool operator==(const ref_cbuffer& v) const { return p==v.p; }
    bool operator!=(const ref_cbuffer& v) const { return p!=v.p; }
    ref_cbuffer& operator=(const ref_cbuffer& v) { _set(v.p); return *this; }
};
struct Context {
    int* slots[6][14]{};
    unsigned calls{};
    __declspec(noinline) void set(unsigned stage, unsigned first, unsigned n, int* const* values) {
        assert(n && first+n<=14);
        ++calls;
        for (unsigned j=0; j<n; ++j) slots[stage][first+j]=values[j];
    }
#define SET(prefix,i) void prefix##SetConstantBuffers(unsigned f,unsigned n,int* const* v){set(i,f,n,v);}
    SET(PS,0) SET(VS,1) SET(GS,2) SET(HS,3) SET(DS,4) SET(CS,5)
} context;
namespace r4gpu { using DeviceContext1 = Context; }
struct { Context* pContext=&context; } HW;
struct R_constant {
    struct Handler { void setup(R_constant*) {} } *handler{};
};
struct R_constant_table {
    using cb_table=std::vector<std::pair<unsigned,ref_cbuffer>>;
    using c_table=std::vector<R_constant*>;
    cb_table m_CBTable;
    c_table table;
};
struct CBackend {
    enum { MaxCBuffers=14 };
    @MEMBERS@
    R_constant_table* ctable{};
    struct { void unmap(){} void UnmapConstants(){} } xforms,hemi,tree,LOD,StateManager;
    bool CBuffersNeedUpdate(ref_cbuffer*,ref_cbuffer*,u32&,u32&);
    void set_Constants(R_constant_table*);
    void invalidate() { ctable=nullptr;
        @CLEAR@
    }
} cache;
@SWITCH@
#ifdef RAYLINK_DX12
void draw() { dx12::BindAll(cache,&context); }
void bench() {
    R_constant_table a{{{16,buffers},{17,buffers+1},{32,buffers+2},{39,buffers+3}}}, same=a, changed=a;
    changed.m_CBTable[0].second=buffers+4;
    for (int mode=0; mode<3; ++mode) {
        cache.set_Constants(&a);
        changes=context.calls=0;
        constexpr unsigned count=120000;
        auto start=std::chrono::steady_clock::now();
        for (unsigned i=0;i<count;++i) {
            if(mode) cache.set_Constants(i%2 ? &a : mode==1 ? &same : &changed);
            draw();
        }
        auto ns=std::chrono::duration<double,std::nano>(std::chrono::steady_clock::now()-start).count();
        std::printf("%d %.2f ns, %.2f ref ops, %u setters\n",mode,ns/count,double(changes)/count,context.calls/count);
    }
}
int main(int argc,char**) {
    if(argc>1) { bench(); return 0; }
    R_constant_table a;
    for(unsigned i=0;i<6;++i) a.m_CBTable.emplace_back(16*(i+1)+13,buffers+i);
    a.m_CBTable.emplace_back(17,buffers+6);
    a.m_CBTable.emplace_back(18,buffers+7);
    auto same=a;
    cache.set_Constants(&a);
    changes=context.calls=0;
    cache.set_Constants(&same);
    assert(changes==0 && context.calls==0);
    int direct{};
    for(auto& stage:context.slots) stage[13]=stage[5]=&direct;
    draw();
    for(unsigned i=0;i<6;++i) {
        assert(context.slots[i][13]==&buffers[i].data && context.slots[i][5]==&direct);
        assert(buffers[i].data==1);
    }
    assert(context.calls==7);
    R_constant_table next{{{17,buffers+8},{17,buffers+9},{18,buffers+7}}};
    cache.set_Constants(&next);
    assert(context.slots[0][1]==&buffers[9].data && context.slots[0][2]==&buffers[7].data);
    assert(!context.slots[0][5]); // hole inside the old changed range [1,13]
    for(auto& stage:context.slots) assert(!stage[13]);
    next.m_CBTable.clear();
    assert(buffers[9].refs==1);
    cache.set_Constants(nullptr); // existing contract keeps the last bindings
    context.slots[0][1]=&direct;
    draw();
    assert(context.slots[0][1]==&buffers[9].data);
    cache.invalidate();
    assert(buffers[9].refs==0);
    context.calls=0;
    draw();
    assert(!context.calls);
    cache.set_Constants(&a);
    cache.set_Constants(&next);
    for(auto& stage:context.slots) assert(!stage[13]);
    assert(!context.slots[0][1] && !context.slots[0][2]);
}
#else
int main() {
    R_constant_table a{{{17,buffers},{29,buffers+1}}}, empty;
    cache.set_Constants(&a);
    assert(context.slots[0][1]==&buffers[0].data && context.slots[0][13]==&buffers[1].data);
    cache.set_Constants(&empty);
    assert(!context.slots[0][1] && !context.slots[0][13]);
    cache.invalidate();
}
#endif
'''
