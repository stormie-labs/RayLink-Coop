"""Check the real composition routing on both backends without a graphics device."""
import subprocess

from native_slice import ROOT, build, definition, scratch


def test_composition_pass_lifetimes_and_buffers():
    layers = ROOT / "engine/src/Layers"
    combine = layers / "xrRenderPC_R4"
    timers = (combine / "CombineTiming.h").read_text(encoding="utf-8")
    passes = definition(layers / "xrRenderDX12/Native/Frames.h", "enum class Pass")
    fake_device = "namespace dx12 { namespace native { " + passes + "; } " + r"""
void MarkPass(native::Pass pass, bool begin) {
    events.push_back((begin ? 1 : -1) * (1 + int(pass)));
}
}
"""
    timers = timers.replace('#include "../xrRenderDX12/Device.h"', fake_device)
    operations = "\n".join(definition(combine / "CombineStages.h", "inline void " + name + "(")
                           for name in ("saveScene", "resolveScene", "antialias", "bindOutput", "hdr"))
    with scratch("combine-stages") as work:
        unit = work / "combine.cpp"
        unit.write_text(STUB + timers + "\nnamespace combine {\n" + operations + "\n}\n" + MAIN,
                        encoding="utf-8")
        for native in (True, False):
            flags = "cl /nologo /EHsc /std:c++17 /W4 /WX"
            if native:
                flags += " /DRAYLINK_DX12"
            exe = build(work, flags, [unit], work / ("native.exe" if native else "legacy.exe"))
            subprocess.run([exe], cwd=work, check=True, timeout=15)


STUB = r"""
#include <cassert>
#include <vector>
using UINT=unsigned;
std::vector<int> events;
struct Surface {
    int id;
    Surface* pTexture=this;
    int surface_borrow() { return id; }
};
constexpr int DXGI_FORMAT_R8G8B8A8_UNORM=28;
struct Hardware {
    Hardware* pContext=this;
    int pBaseRT=99, pBaseZB=98;
    void CopyResource(int to,int from) { events.push_back(100*to+from); }
    void ResolveSubresource(int to,int a,int from,int b,int fmt) {
        assert(!a && !b && fmt==28); events.push_back(100*to+from);
    }
} HW;
struct CRenderTarget {
    Surface a{1},b{2},c{3},d{4},e{5},f{6},g{7};
    Surface *rt_Generic_0=&a,*rt_Generic_0_r=&b,*rt_Generic_1=&c,*rt_Generic_1_r=&d;
    Surface *rt_Generic_temp=&e,*rt_Generic=&f,*rt_Color=&g;
    void phase_smaa(){events.push_back(801);}
    void phase_ssfx_taa(){events.push_back(802);}
    void phase_hdr10_bloom(){events.push_back(803);}
    void phase_hdr10_lens_flare(){events.push_back(804);}
    void u_setrt(Surface* s,int,int,int z){assert(z==98);events.push_back(s->id);}
    void u_setrt(int w,int h,int rt,void*,void*,int z){
        assert(w==1919 && h==1079 && rt==99 && z==98); events.push_back(rt);
    }
};
struct { struct { bool dx10_msaa=false,ssfx_taa=true,dx11_hdr10=true; } o; } RImplementation;
struct { void set_Stencil(int value){assert(!value);events.push_back(805);} } RCache;
constexpr int FALSE=0;
int ps_smaa_quality=1,ps_r4_hdr10_bloom_on=1,ps_r4_hdr10_flare_on=1;
struct { float x=1; } ps_ssfx_taa;
namespace RayLinkFsr {
bool temporal=false;
bool Temporal(){return temporal;}
int SceneWidth(){return 1919;}
int SceneHeight(){return 1079;}
}
namespace coop { namespace lens_view { bool on=false; bool drawing(){return on;} } }
"""
MAIN = r"""
int main() {
    using namespace combine;
    CRenderTarget t;
    {
        Timing mainPass(Pass::Lighting);
        { Timing ao(Pass::Ambient); }
        mainPass.next(Pass::Reflections);
        mainPass.next(Pass::Final);
        antialias(t);
        RayLinkFsr::temporal=true;
        antialias(t);
    }
#ifdef RAYLINK_DX12
    const auto id=[](Pass p){return 1+int(p);};
    const int l=id(Pass::Lighting),a=id(Pass::Ambient),r=id(Pass::Reflections);
    const int f=id(Pass::Final),aa=id(Pass::Antialias);
    assert(events==std::vector<int>({l,a,-a,-l,r,-r,f,aa,801,805,802,-aa,aa,-aa,-f}));
#else
    assert(events==std::vector<int>({801,805,802}));
#endif
    events.clear();
    RayLinkFsr::temporal=false;
    coop::lens_view::on=true;
    antialias(t);
    coop::lens_view::on=false;
#ifdef RAYLINK_DX12
    assert(events==std::vector<int>({aa,801,805,-aa}));
#else
    assert(events==std::vector<int>({801,805}));
#endif
    events.clear();
    saveScene(t); resolveScene(t); bindOutput(t,true); bindOutput(t,false);
    RImplementation.o.dx10_msaa=true;
    saveScene(t); resolveScene(t); bindOutput(t,true); bindOutput(t,false);
    hdr(t);
    RImplementation.o.dx11_hdr10=false;
    hdr(t);
    assert(events==std::vector<int>({501,7,99,502,304,102,6,99,107,803,107,804}));
}
"""


def test_screenshot_keeps_each_backend_source_and_ownership():
    source = ROOT / "engine/src/Layers/xrRenderPC_R4/CombineStages.h"
    copy = definition(source, "inline void screenshot(")
    stub = r"""
#include <cassert>
using LPVOID=void*;
struct __declspec(uuid("00000000-0000-0000-0000-000000000001")) ID3D10Texture2D {};
struct ID3DTexture2D {
    int releases=0;
    void Release(){++releases;}
} back,base,output;
#ifdef RAYLINK_DX12
namespace r4gpu { using Resource=ID3DTexture2D; }
#endif
struct {
    struct RT { void GetResource(ID3DTexture2D** p){*p=&base;} } rt,*pBaseRT=&rt;
    struct Chain { int GetBuffer(int,const _GUID&,LPVOID* p){*p=&back;return 0;} } chain,*m_pSwapChain=&chain;
    struct Context {
        ID3DTexture2D* source=nullptr;
        void CopyResource(ID3DTexture2D* to,ID3DTexture2D* from){assert(to==&output);source=from;}
    } context,*pContext=&context;
} HW;
struct CRenderTarget { ID3DTexture2D* t_ss_async=&output; };
"""
    checks = r"""
int main() {
    CRenderTarget target;
    screenshot(target);
#ifdef RAYLINK_DX12
    assert(HW.context.source==&base && base.releases==1);
#else
    assert(HW.context.source==&back && back.releases==0);
#endif
}
"""
    with scratch("combine-screenshot") as work:
        unit = work / "copy.cpp"
        unit.write_text(stub + copy + checks, encoding="utf-8")
        for native in (True, False):
            flags = "cl /nologo /EHsc /std:c++17 /W4 /WX"
            if native:
                flags += " /DRAYLINK_DX12"
            exe = build(work, flags, [unit], work / ("native.exe" if native else "legacy.exe"))
            subprocess.run([exe], cwd=work, check=True, timeout=15)
