"""Texture ownership survives failed uploads, and legacy completion keeps its callback order."""
import subprocess

from native_slice import ROOT, build, definition, scratch

LAYERS = ROOT / "engine/src/Layers"


def run_probe(code):
    with scratch("texture_publication") as work:
        unit = work / "publication.cpp"
        unit.write_text(code, encoding="utf-8")
        exe = build(work, "cl /nologo /EHsc /std:c++17 /W4 /WX", [unit],
                    work / "publication.exe", [LAYERS / "xrRenderDX12"])
        subprocess.run([exe], cwd=work, check=True, timeout=15)


def test_staging_owns_bytes_until_upload_succeeds():
    texture = LAYERS / "xrRenderDX12/TextureImages.cpp"
    decode = definition(texture, "ID3DBaseTexture* ReadMaterialDds(")
    surface = LAYERS / "xrRenderDX10/dx10SH_Texture.cpp"
    methods = [definition(texture, "bool CTexture::LoadMaterial()"),
               definition(texture, "void CTexture::ProcessStaging()")]
    methods.extend(definition(surface, sig) for sig in (
        "void CTexture::desc_update()", "void CTexture::surface_set(",
        "ID3DBaseTexture* CTexture::surface_borrow()", "ID3DBaseTexture* CTexture::surface_get()"))
    wait = definition(LAYERS / "xrRender/SH_Texture.h", "void wait_for_loading() const")
    code = STAGING.replace("@DECODE@", decode).replace("@WAIT@", wait)
    run_probe(code.replace("@METHODS@", "\n".join(methods)))


def test_legacy_load_completion():
    source = LAYERS / "xrRenderDX10/dx10SH_Texture.cpp"
    load = definition(source, "void CTexture::Load()")
    body = definition(source, "bool CTexture::LoadBody()")
    # Keep the real early exits and publication order. The format decoders are
    # outside this test, so count entry into decoding instead of opening media.
    body = body[:body.index("\tPreload();")] + "\t++decoded;\n" + body[body.rindex("\treturn true;"):]
    run_probe(LEGACY.replace("@METHODS@", load + "\n" + body))


STAGING = r"""
#define RAYLINK_DX12
#include "Scene/TextureLoads.h"
#include <string>
#include <cassert>
#include <memory>
#include <algorithm>
#include <cstring>
using u32=unsigned;
#define Msg(...) ((void)0)
#define CHK_DX(expr) assert(SUCCEEDED(expr))
#define _RELEASE(p) do { if (p) (p)->Release(); (p)=nullptr; } while (false)
enum D3D_RESOURCE_DIMENSION { D3D_RESOURCE_DIMENSION_TEXTURE2D };
#define xr_strlwr(s) _strlwr_s(s,strlen(s)+1)
int get_texture_load_lod(const char* name) { assert(!strcmp(name,"test.dds")); return 2; }
struct IReader {
    int data=37;
    void* pointer() { return &data; }
};
struct {
    int closes{};
    void r_close(IReader*& r) { ++closes; r->data=-1; r=nullptr; }
} FS;
struct { struct { bool no_ram_textures{}; } o; } RImplementation;
bool badDecode{}, badUpload{};
UINT64 byteCount=12345;
namespace dx12::scene {
struct Image {
    int refs{};
    void AddRef() { ++refs; }
    void Release() { assert(refs>0); --refs; }
    bool ShaderReadable() const { return true; }
    void GetType(D3D_RESOURCE_DIMENSION* type) { *type=D3D_RESOURCE_DIMENSION_TEXTURE2D; }
    void GetDesc(int* out) { *out=23; }
};
struct StagedImage {
    UINT64 bytes=byteCount;
    int desc=17;
    int data{};
    HRESULT Assign(void* p,u32 size,int lod) {
        assert(size==sizeof(int) && lod==2);
        data=*static_cast<int*>(p);
        return badDecode ? E_FAIL : S_OK;
    }
};
}
using dx12::scene::Image;
using Stage=std::unique_ptr<dx12::scene::StagedImage>;
using ID3DBaseTexture=Image;
using ID3DTexture2D=Image;
Image testImage,testView;
struct Device {
    HRESULT CreateShaderResourceView(Image* image,std::nullptr_t,Image** dest) {
        assert(image==&testImage && image->refs>0 && !testView.refs);
        *dest=&testView;
        testView.AddRef();
        return S_OK;
    }
    struct {
        unsigned calls{}, immediateCalls{};
        HRESULT LoadImmediate(Device&, void* p, u32 length, int lod, UINT64& bytes, Image** dest) {
            assert(length==sizeof(int) && lod==2 && *static_cast<int*>(p)==37);
            ++immediateCalls;
            if (badDecode || badUpload) return E_FAIL;
            bytes=byteCount;
            *dest=&testImage;
            ++testImage.refs;
            return S_OK;
        }
        HRESULT Load(Device&,dx12::scene::StagedImage& src,Image** dest) {
            assert(src.data==37);
            ++calls;
            if (badUpload) return E_FAIL;
            *dest=&testImage;
            ++testImage.refs;
            return S_OK;
        }
    } images;
} device;
struct { Device* pDevice=&device; } HW;
struct CTexture {
    dx12::scene::TextureLoadState load;
    struct Name : std::string {
        const char* operator*() const { return c_str(); }
    } cName{"TEST.DDS"};
    struct { bool bUser{},bLoadedAsStaging{}; u32 MemoryUsage{}; } flags;
    Stage staged;
    Image *pSurface{}, *m_pSRView{}, *desc_cache{};
    int desc{};
    @WAIT@
    bool LoadMaterial();
    void ProcessStaging();
    void desc_update();
    void surface_set(Image*);
    Image* surface_borrow();
    Image* surface_get();
};
namespace dx12 {
@DECODE@
// Stand in for VFS selection only. Both publication and upload use the production methods.
Image* LoadMaterialImage(const char* name,u32& size,Stage* out) {
    char path[64];
    strcpy_s(path,name);
    IReader source;
    return ReadMaterialDds(path,&source,sizeof(int),size,out);
}
}
@METHODS@
int main() {
    CTexture t;
    assert(t.load.Reserve());
    t.load.Run([&]{ assert(!t.LoadMaterial()); });
    assert(t.load.Ready() && t.flags.bLoadedAsStaging && t.staged && t.desc==17);
    assert(t.flags.MemoryUsage==12345 && FS.closes==1);
    assert(!device.images.calls && !testImage.refs);
    auto* retained=t.staged.get();
    badUpload=true;
    assert(!t.surface_borrow());
    assert(t.flags.bLoadedAsStaging && t.staged.get()==retained && t.desc==17);
    assert(!t.pSurface && !t.m_pSRView && !testImage.refs && !testView.refs && device.images.calls==1);
    badUpload=false;
    assert(t.surface_borrow()==&testImage);
    assert(!t.flags.bLoadedAsStaging && !t.staged && t.pSurface==&testImage && testImage.refs==1);
    assert(t.m_pSRView==&testView && testView.refs==1 && t.desc_cache==t.pSurface && t.desc==23);
    assert(t.surface_borrow()==&testImage && testImage.refs==1);
    auto* held=t.surface_get();
    assert(held==&testImage && testImage.refs==2 && device.images.calls==2 && FS.closes==1);
    t.surface_set(nullptr);
    assert(!testView.refs && testImage.refs==1 && !t.surface_borrow());
    held->Release();
    u32 bytes=0;
    auto read=[&](Stage* out) { return dx12::LoadMaterialImage("TEST.DDS",bytes,out); };
    badDecode=true;
    assert(!read(&t.staged) && !t.staged && FS.closes==2 && device.images.calls==2);
    badDecode=false;
    badUpload=true;
    assert(!read(nullptr) && FS.closes==3 && !testImage.refs);
    badUpload=false;
    byteCount=UINT64(UINT_MAX)+17;
    assert(read(nullptr)==&testImage && bytes==UINT_MAX && testImage.refs==1);
    testImage.Release();
    RImplementation.o.no_ram_textures=true;
    CTexture immediate;
    assert(immediate.LoadMaterial() && !immediate.staged && FS.closes==5);
    assert(device.images.immediateCalls==3 && device.images.calls==2);
    assert(!immediate.flags.bLoadedAsStaging && immediate.flags.MemoryUsage==(1u<<27)-1);
    assert(immediate.surface_borrow()==&testImage && testImage.refs==1);
    immediate.surface_set(nullptr);
    assert(!testImage.refs);
}
"""

LEGACY = r"""
#include <cassert>
#include <cstring>
#define PROF_EVENT(x) ((void)0)
#define stricmp _stricmp
bool g_dedicated_server{};
struct CTexture {
    struct { bool bLoaded{},bLoading{},bUser{}; unsigned MemoryUsage=17; } flags;
    const char* name="base";
    const char** cName=&name;
    int desc_cache=1,pSurface{},decoded{},posted{};
    void PostLoad() { assert(flags.bLoading && !flags.bLoaded); ++posted; }
    void Load();
    bool LoadBody();
};
@METHODS@
int main() {
    for (int kind=0;kind!=5;++kind) {
        CTexture t;
        if (kind==0) t.pSurface=1;
        if (kind==1) t.name="$null";
        if (kind==2) t.name="$user$target";
        g_dedicated_server=kind==3;
        t.Load();
        t.Load();
        assert(t.flags.bLoaded && !t.flags.bLoading && !t.desc_cache);
        assert(t.flags.bUser==(kind==2));
        assert(t.flags.MemoryUsage==(kind==0 ? 17u : 0u));
        assert(t.posted==(kind>=3) && t.decoded==(kind==4));
    }
}
"""


def test_video_upload_preserves_row_padding():
    source = LAYERS / "xrRenderDX10/dx10SH_Texture.cpp"
    methods = "\n".join(definition(source, "void CTexture::apply_" + fmt + "(") for fmt in ("theora", "avi"))
    run_probe(VIDEO.replace("@UPLOAD@", "").replace("@METHODS@", methods))
    image = LAYERS / "xrRenderDX12/TextureImages.cpp"
    upload = "\n".join(definition(image, sig) for sig in (
        "template<class Fill> void WriteVideoFrame(", "void UploadVideo(ID3DTexture2D* surface, CTheoraSurface&",
        "void UploadVideo(ID3DTexture2D* surface, CAviPlayerCustom&"))
    code = VIDEO.replace("@UPLOAD@", "namespace dx12 {\n" + upload + "\n}").replace("@METHODS@", methods)
    run_probe("#define RAYLINK_DX12\n" + code)


VIDEO = r"""
#define USE_DX11
#include <windows.h>
#include <algorithm>
#include <cassert>
#pragma warning(disable:4018)
using u32=unsigned;
#define R_ASSERT assert
#define VERIFY assert
#define R_CHK(call) assert(SUCCEEDED(call))
enum D3D_RESOURCE_DIMENSION { D3D_RESOURCE_DIMENSION_TEXTURE2D };
enum { D3D_MAP_WRITE_DISCARD };
struct D3D_MAPPED_TEXTURE2D { void* pData; u32 RowPitch; };
struct ID3DTexture2D {
    void GetType(D3D_RESOURCE_DIMENSION* type) { *type=D3D_RESOURCE_DIMENSION_TEXTURE2D; }
} image;
struct Context {
    u32 pixels[16], stride{}, writes{};
    bool mapped{};
    HRESULT Map(ID3DTexture2D* tex,int,int,int,D3D_MAPPED_TEXTURE2D* out) {
        assert(tex==&image && !mapped);
        mapped=true;
        std::fill_n(pixels,16,99u);
        *out={pixels,stride*4};
        return S_OK;
    }
    HRESULT Unmap(ID3DTexture2D* tex,int) {
        assert(tex==&image && mapped);
        mapped=false;
        ++writes;
        return S_OK;
    }
} context;
struct { Context* pContext=&context; } HW;
struct { u32 dwTimeContinual{}; } Device;
struct CTheoraSurface {
    bool Update(u32) { return true; }
    u32 Width(bool real) { return real ? 3 : 4; }
    u32 Height(bool) { return 2; }
    void DecompressFrame(u32* out,u32 pad,int& count) {
        assert(context.mapped);
        for (u32 i=0;i<6;++i) { out[count++]=i; if (i%3==2) count+=pad; }
    }
} theora;
struct CAviPlayerCustom {
    u32 m_dwWidth=3,m_dwHeight=2,source[6]={0,1,2,3,4,5};
    bool NeedUpdate() { return true; }
    void GetFrame(BYTE** p) { assert(context.mapped); *p=reinterpret_cast<BYTE*>(source); }
} avi;
struct CTexture {
    ID3DTexture2D* pSurface=&image;
    CTheoraSurface* pTheora=&theora;
    CAviPlayerCustom* pAVI=&avi;
    u32 m_play_time{},binds{};
    void wait_for_loading() {}
    void Apply(u32 stage) { assert(stage==7 && !context.mapped && ++binds==context.writes); }
    void apply_theora(u32);
    void apply_avi(u32);
};
@UPLOAD@
@METHODS@
int main() {
    CTexture texture;
    for (bool video:{false,true}) for (bool padded:{false,true}) {
        context.stride=video ? 4 : 3;
#ifdef RAYLINK_DX12
        if (padded) context.stride=8;
#else
        if (padded) continue;
#endif
        if (video) texture.apply_theora(7); else texture.apply_avi(7);
        for (u32 i=0;i<16;++i) {
            u32 row=i/context.stride,col=i%context.stride;
            assert(context.pixels[i]==(row<2 && col<3 ? row*3+col : 99u));
        }
    }
}
"""
