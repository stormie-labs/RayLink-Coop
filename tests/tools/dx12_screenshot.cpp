// GPU and VFS boundaries only. The Python harness inserts the engine methods below.
#define NOMINMAX
#define RAYLINK_DX12
#define USE_DX11
#include <windows.h>
#include <dxgi.h>
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>
#include "Capture.h"
#include "Native/Frames.h"
#include "Scene/Encode.h"
using u32 = unsigned;
using u16 = unsigned short;
using string_path = char[256];
using string64 = char[64];
using Bytes = std::vector<BYTE>;
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "line %d: %s\n", __LINE__, #x); exit(1); } } while (false)
#define VERIFY CHECK
#define R_ASSERT CHECK
#define _RELEASE(p) (p)->Release()
#define xr_sprintf snprintf
// SIZES
void Msg(const char*, ...) {}
void Log(const char*) {}
void strconcat(size_t size, char* out, LPCSTR a, LPCSTR b) { snprintf(out, size, "%s%s", a, b); }
void xr_strcpy(char* out, size_t size, LPCSTR a) { snprintf(out, size, "%s", a); }
auto strext(LPCSTR path) { return strrchr(path, '.'); }
void clamp(int& value, int lo, int hi) { value = std::clamp(value, lo, hi); }
struct Fvector2 { float x, y; };
struct { UINT dwWidth = 5, dwHeight = 3; bool b_is_Ready = true; } Device;
struct { LPCSTR UserName = "user"; } Core;
struct Level { std::string name() { return "level"; } } level, *g_pGameLevel = nullptr;
LPCSTR timestamp(char*) { return "stamp"; }
u32 ps_r_screenshot_token;

float ps_r4_hdr10_whitepoint_nits = 400;
struct IWriter
{
    Bytes bytes;
    void w(const void* p, u32 n)
    {
        const auto* b = static_cast<const BYTE*>(p);
        bytes.insert(bytes.end(), b, b + n);
    }
};
struct CMemoryWriter : IWriter {};
struct
{
    IWriter file;
    int opens = 0, closes = 0;
    bool fail = false;
    std::string path;
    IWriter* w_open(LPCSTR name) { ++opens; path = name; file.bytes.clear(); return fail ? nullptr : &file; }
    IWriter* w_open(LPCSTR root, LPCSTR name) { return w_open((std::string(root) + "/" + name).c_str()); }
    void w_close(IWriter*& p) { ++closes; p = nullptr; }
    void update_path(char* out, LPCSTR root, LPCSTR name)
    { xr_strcpy(out, sizeof(string_path), (std::string(root) + "/" + name).c_str()); }
} FS;
#include "../xrRender/tga.h"
// TGA
#define ENGINE_API
#include "xrImage_Resampler.h"
void actual_resample(UINT*, UINT, UINT, UINT*, UINT, UINT, EIMF_Type);
int resizes;
void imf_Process(UINT* out, UINT w, UINT h, UINT* in, UINT sw, UINT sh, EIMF_Type filter)
{
    CHECK(filter == imf_lanczos3);
    ++resizes;
    actual_resample(out, w, h, in, sw, sh, filter);
}
struct IRender_interface
{
    // MODES
};
namespace dx12::scene
{
constexpr int D3D12_RESOURCE_DIMENSION_TEXTURE2D = 3;
struct Desc
{
    UINT Width = 5, Height = 3;
    DXGI_FORMAT Format = DXGI_FORMAT_R8G8B8A8_UNORM;
    int Dimension = D3D12_RESOURCE_DIMENSION_TEXTURE2D;
    DXGI_SAMPLE_DESC SampleDesc{1, 0};
};
struct Recorder
{
    bool active = false, fail = false, failResume = false;
    Recorder* List() { return active ? this : nullptr; }
    HRESULT Begin() { if (failResume && !active) return E_FAIL; active = true; return S_OK; }
    HRESULT Submit(bool wait, ::dx12::native::FenceWait reason)
    {
        CHECK(wait && reason == ::dx12::native::FenceWait::Readback);
        active = false;
        return fail ? E_FAIL : S_OK;
    }
    Recorder& Frames() { return *this; }
};
struct Resource { int refs = 1; void Release() { --refs; } };
struct Image : Resource
{
    Desc desc;
    UINT rows[3][8]{};
    Image* Native() { return this; }
    Desc GetDesc() { return desc; }
    Image& Surface() { return *this; }
    HRESULT Readback(Recorder&, UINT index, Image** out) { CHECK(index == 0); *out = this; return S_OK; }
};
using ID3D12Resource = Image;
template<class T> struct ComPtr { T* p{}; T** operator&() { return &p; } T* Get() { return p; } };
namespace native
{
using ::dx12::native::FenceWait;
struct Texture
{
    static HRESULT ReadPixels(Image* src, Desc d, UINT, UINT* out, size_t size, size_t pitch, UINT)
    {
        CHECK(size == d.Width * d.Height * 4 && pitch == d.Width * 4);
        for (UINT y = 0; y < d.Height; ++y) memcpy(out + y * d.Width, src->rows[y], pitch);
        return S_OK;
    }
};
}
// READ
}
using ID3DResource = dx12::scene::Resource;
using ID3DTexture2D = dx12::scene::Image;
ID3DTexture2D front, savedImage;
struct Context
{
    dx12::scene::Recorder rec;
    bool fail = false;
    auto& Recording() { return rec; }
    HRESULT CopyResource(ID3DTexture2D* dst, ID3DResource* src)
    {
        CHECK(dst == &savedImage && src == &front);
        if (fail) return E_FAIL;
        dst->desc = front.desc;
        memcpy(dst->rows, front.rows, sizeof(dst->rows));
        rec.Begin();
        return S_OK;
    }
} context;
struct Base { void GetResource(ID3DResource** p) { ++front.refs; *p = &front; } } base;
struct { Context* pContext = &context; Base* pBaseRT = &base;
    struct { DXGI_FORMAT Format = DXGI_FORMAT_R8G8B8A8_UNORM; } m_ChainDesc;
} HW;
struct CRenderTarget { ID3DTexture2D* t_ss_async = &savedImage; } renderTarget;
struct CRender : IRender_interface
{
    bool m_bMakeAsyncSS = false;
    CRenderTarget* Target = &renderTarget;
    void ScreenshotImpl(ScreenshotMode, LPCSTR, CMemoryWriter*);
    void Screenshot(ScreenshotMode, CMemoryWriter&);
    void ScreenshotAsyncEnd(CMemoryWriter&);
    void TakeScreenshot(LPCSTR, Fvector2, DxEncoding);
};
#include "../xrRender/coop/device_output_mode.h"
#include "Screenshot.h"
// PUBLIC

// The previous staging path packed from read-only rows into a second buffer.
std::vector<UINT> reference(const ID3DTexture2D& image, bool alpha, UINT w = 0, UINT h = 0)
{
    const auto d = image.desc;
    std::vector<UINT> pixels(d.Width * d.Height);
    dx12::PackCapture(image.rows, sizeof(image.rows[0]), d.Width, d.Height,
        d.Format == DXGI_FORMAT_R10G10B10A2_UNORM, 400, alpha, pixels.data());
    if (!w) return pixels;
    std::vector<UINT> scaled(w * h);
    imf_Process(scaled.data(), w, h, pixels.data(), d.Width, d.Height, imf_lanczos3);
    return scaled;
}
Bytes dds(UINT w, UINT h, DXGI_FORMAT format)
{
    Bytes bytes;
    const auto pixels = w == 5 && h == 3 ? reference(front, true) : reference(front, true, w, h);
    CHECK(SUCCEEDED(dx12::scene::EncodeDds(pixels.data(), w, h, format, bytes)));
    return bytes;
}
int main()
{
    using R = CRender;
    using namespace dx12::scene;
    R r;
    UINT seed = 0x11223344;
    for (auto& row : front.rows) for (auto& p : row) p = (seed += 0x182b3c4d);
    savedImage = front;
    savedImage.rows[0][0] ^= 0xabcdef;
    for (const auto format : {DXGI_FORMAT_R8G8B8A8_UNORM, DXGI_FORMAT_R10G10B10A2_UNORM})
        for (bool active : {false, true})
        {
            savedImage.desc.Format = format;
            context.rec.active = active;
            HW.m_ChainDesc.Format = format;
            CMemoryWriter actual, expected;
            actual.bytes = expected.bytes = {99};
            const auto pixels = reference(savedImage, false);
            const UINT header[] = {5, 3};
            expected.w(header, sizeof(header));
            expected.w(pixels.data(), 60);
            r.ScreenshotAsyncEnd(actual);
            CHECK(actual.bytes == expected.bytes && context.rec.active == active && savedImage.refs == 1);
        }
    r.ScreenshotImpl(R::SM_NORMAL, nullptr, nullptr);
    r.TakeScreenshot("blocked", {}, R::eDXE_DXT1);
    CHECK(!FS.opens);
    HW.m_ChainDesc.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
    for (UINT token : {0u, 1u, 99u})
    {
        ps_r_screenshot_token = token;
        g_pGameLevel = token ? &level : nullptr;
        const auto format = !token ? Bitmap::Jpeg : token == 1 ? Bitmap::Png : Bitmap::Tga;
        Bytes expected;
        CHECK(SUCCEEDED(EncodeBitmap(reference(front, true).data(), 5, 3, format, expected)));
        r.ScreenshotImpl(R::SM_NORMAL, nullptr, nullptr);
        CHECK(FS.file.bytes == expected && FS.path == std::string("$screenshots$/ss_user_stamp_(") +
              (token ? "level" : "mainmenu") + ")." + (!token ? "jpg" : token == 1 ? "png" : "tga"));
    }
    r.ScreenshotImpl(R::SM_FOR_GAMESAVE, "save.dds", nullptr);
    CHECK(FS.path == "save.dds" && FS.file.bytes == dds(128, 128, DXGI_FORMAT_BC1_UNORM));
    CMemoryWriter memory;
    memory.bytes = {17};
    int opens = FS.opens;
    r.Screenshot(R::SM_FOR_MPSENDING, memory);
    CHECK(FS.opens == opens && memory.bytes.front() == 17);
    r.ScreenshotImpl(R::SM_FOR_MPSENDING, "net", nullptr);
    CHECK(FS.path == "net" && FS.file.bytes == dds(640, 480, DXGI_FORMAT_BC1_UNORM));
    CHECK(Bytes(memory.bytes.begin() + 1, memory.bytes.end()) == FS.file.bytes);
    const DXGI_FORMAT formats[] = {DXGI_FORMAT_R8G8B8A8_UNORM, DXGI_FORMAT_BC1_UNORM,
        DXGI_FORMAT_BC3_UNORM, DXGI_FORMAT_BC7_UNORM, DXGI_FORMAT_R8G8B8A8_UNORM};
    for (UINT i = 0; i < 5; ++i)
    {
        r.TakeScreenshot("custom", {0, 2}, R::DxEncoding(i));
        CHECK(FS.path == "$game_textures$/custom.dds" && FS.file.bytes == dds(5, 2, formats[i]));
    }
    resizes = 0;
    r.TakeScreenshot("custom.raw", {99, -1}, R::eDXE_DXT5);
    CHECK(!resizes && FS.path == "$game_textures$/custom.raw" && FS.file.bytes == dds(5, 3, DXGI_FORMAT_BC3_UNORM));
    for (auto mode : {R::SM_FOR_CUBEMAP, R::SM_FOR_LEVELMAP})
    {
        front.desc.Width = mode == R::SM_FOR_CUBEMAP ? 5 : 3;
        auto pixels = reference(front, true, 3, 3);
        TGAdesc tga;
        tga.width = tga.height = 3; tga.scanlenght = 12; tga.data = pixels.data(); tga.format = IMG_24B;
        IWriter expected;
        tga.maketga(expected);
        resizes = 0;
        r.ScreenshotImpl(mode, "map", nullptr);
        CHECK(resizes == 1 && FS.path == "$screenshots$/map.tga" && FS.file.bytes == expected.bytes);
        CHECK(context.rec.active && savedImage.refs == 1);
    }
    opens = FS.opens;
    context.fail = true;
    r.ScreenshotImpl(R::SM_FOR_CUBEMAP, "stale", nullptr);
    context.fail = false;
    context.rec.fail = true;
    r.ScreenshotImpl(R::SM_NORMAL, nullptr, nullptr);
    CMemoryWriter failed;
    r.ScreenshotAsyncEnd(failed);
    r.Screenshot(R::SM_FOR_MPSENDING, failed);
    CHECK(FS.opens == opens && failed.bytes.empty());
    context.rec.fail = false;
    context.rec.active = context.rec.failResume = true;
    r.ScreenshotAsyncEnd(failed);
    CHECK(failed.bytes.empty() && !context.rec.active);
    context.rec.failResume = false;
    r.Target->t_ss_async = nullptr;
    r.ScreenshotAsyncEnd(failed);
    CHECK(failed.bytes.empty());
    r.Target->t_ss_async = &savedImage;
    Device.b_is_Ready = false;
    r.TakeScreenshot("not-ready", {}, R::eDXE_DXT1);
    Device.b_is_Ready = true;
    CHECK(FS.opens == opens);
    FS.fail = true;
    r.ScreenshotImpl(R::SM_FOR_LEVELMAP, "denied", nullptr);
    r.ScreenshotImpl(R::SM_FOR_GAMESAVE, "denied", nullptr);
    CHECK(FS.opens == opens + 2 && FS.closes == opens && front.refs == 1 && savedImage.refs == 1);
}
