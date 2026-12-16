"""Run device teardown without a swap chain, including repeated and partial startup."""
import subprocess

from native_slice import ROOT, build, definition


def test_headless_dx12_shutdown(module_work):
    layers = ROOT / "engine/src/Layers"
    renderer = layers / "xrRenderDX10"
    dx12 = layers / "xrRenderDX12"
    fixture = r"""
#include <cstddef>
#include <cstdlib>
#include <memory>

#define USE_DX11
#define RAYLINK_DX12
using BOOL = int;
using HRESULT = int;
constexpr int FALSE = 0;
constexpr HRESULT S_OK = 0;
#define DX_TRY(expr) do { HRESULT result = (expr); if (result) return result; } while (false)

struct Resource {
    bool released = false;
    void Release() { if (released) std::exit(7); released = true; }
    void SetFullscreenState(BOOL, void*) { std::exit(7); }
};
static void release(Resource*& value) {
    if (value) value->Release();
    value = nullptr;
}
#define _RELEASE(x) release(x)
#define _SHOW_REF(msg, x) ((void)0)

struct State {
    void Reset() {}
    void ClearStateArray() {}
} StateManager, RSManager, DSSManager, BSManager, SSManager;

namespace coop_render {
bool installed = false;
void remove_device_lost_note() { installed = false; }
}

int waits = 0, detached = 0, resets = 0;
namespace dx12 {
namespace compare { void Cancel() {} }
namespace latency { void Detach() { ++detached; } }
struct Reports { void Reset() {} } reports;
struct Context { void ClearState() {} } context;
struct Gpu {
    bool samplePasses = false;
    Context* context = &dx12::context;
    struct { void Reset() {} } color;
};
std::unique_ptr<Gpu> gpu;
HRESULT WaitIdle() { ++waits; return S_OK; }
namespace RayLinkFsr {
HRESULT Suspend() { std::exit(7); }
HRESULT BeforeResize() { return S_OK; }
HRESULT Shutdown() { ++resets; return S_OK; }
}
void Require(HRESULT status, const char*) { if (status != S_OK) std::exit(7); }
HRESULT BeforeResize(bool keepSceneViews = false);
"""
    fixture += definition(dx12, "HRESULT BeforeResize(bool keepSceneViews)") + "\n"
    fixture += definition(dx12, "HRESULT Shutdown()\n{") + "\n}\n"
    fixture += r"""
struct Mode { char* name; };
Mode* vid_mode_token = nullptr;
int frees = 0;
template <class T> void xr_free(T* p) {
    if (!p) std::exit(7);
    delete[] p;
    ++frees;
}
struct CHW {
    struct { BOOL Windowed = FALSE; } m_ChainDescFullscreen;
    Resource *pBaseZB = nullptr, *pBaseRT = nullptr, *m_pSwapChain = nullptr;
    Resource *pContext = nullptr, *pDevice = nullptr, *pAnnotation = nullptr;
    void DestroyDevice();
    Resource *m_pOutput = nullptr, *m_pAdapter = nullptr, *m_pFactory = nullptr;
    void DestroyD3D();
} HW;
"""
    fixture += definition(renderer, "void free_vid_mode_list()\n{") + "\n"
    fixture += definition(renderer, "void CHW::DestroyD3D()") + "\n"
    fixture += definition(renderer, "void CHW::DestroyDevice()") + "\n"
    fixture += r"""
int main() {
    HW.DestroyDevice();
    if (waits || resets || !detached) return 1;

    Resource factory, adapter, output;
    HW.m_pFactory = &factory;
    HW.m_pAdapter = &adapter;
    HW.m_pOutput = &output;
    HW.DestroyDevice();
    if (!factory.released || !adapter.released || !output.released || waits) return 2;

    Resource base, device, context, annotation;
    HW.pBaseRT = &base;
    HW.pDevice = &device;
    HW.pContext = &context;
    HW.pAnnotation = &annotation;
    coop_render::installed = true;
    vid_mode_token = new Mode[2]{{new char[1]}, {nullptr}};
    dx12::gpu = std::make_unique<dx12::Gpu>();
    HW.DestroyDevice();
    if (!base.released || !device.released || !context.released || !annotation.released) return 3;
    if (HW.pDevice || HW.pContext || HW.pAnnotation || dx12::gpu || coop_render::installed) return 4;
    if (vid_mode_token || frees != 2 || !waits || resets != 1) return 5;
    int previous_waits = waits;
    HW.DestroyDevice();
    if (waits != previous_waits || resets != 1 || frees != 2) return 6;
    return 0;
}
"""
    src = module_work / "headless.cpp"
    src.write_text(fixture, encoding="utf-8")
    exe = build(module_work, "cl /nologo /EHsc /std:c++17 /W4 /WX", [src], module_work / "headless.exe")
    subprocess.run([exe], check=True, timeout=30)
