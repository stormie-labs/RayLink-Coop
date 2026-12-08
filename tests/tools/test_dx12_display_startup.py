"""Exercise display discovery and the runtime failure route without a desktop."""
import subprocess

from native_slice import ROOT, build, definition, scratch


def test_disconnected_display_and_device_failure():
    layers = ROOT / "engine/src/Layers"
    device = layers / "xrRenderDX12/Device.cpp"
    runtime = layers / "xrRenderPC_R4/r2_test_hw.cpp"
    functions = [
        definition(device, "template<class Visitor>"),
        definition(device, "HRESULT CheckDisplays()"),
        definition(device, "bool Probe()"),
        definition(layers / "xrRenderDX12/Failure.h", "inline void RequireStartup("),
    ]
    with scratch("display_startup") as work:
        unit = work / "startup.cpp"
        unit.write_text(STUB + "\n".join(functions) + "\n}\n" +
                        definition(runtime, "BOOL xrRender_test_hw()") + MAIN, encoding="utf-8")
        exe = build(work, "cl /nologo /EHsc /std:c++17", [unit], work / "startup.exe")
        subprocess.run([exe], cwd=work, check=True, timeout=15)


STUB = r"""
#include <windows.h>
#include <dxgitype.h>
#include <cassert>
#include <cstdio>
#include <cstring>
#undef IID_PPV_ARGS
#define IID_PPV_ARGS(x) (x)
#define DX_TRY(x) do { HRESULT hr = (x); if (FAILED(hr)) return hr; } while (false)
#define ExitProcess(code) throw int(code)

struct ID3D12Device {};
template<class T> struct ComPtr {
    T* p{};
    T* Get() { return p; }
    T* operator->() { return p; }
    T** operator&() { return &p; }
};
int D3D_FEATURE_LEVEL_11_0;
int adapters, calls, flushes;
HRESULT factoryResult, enumeration, second;
char message[512];
template<class... Args> void Msg(const char* fmt, Args... args) {
    sprintf_s(message, fmt, args...);
}
namespace xrLogger { void FlushLog() { ++flushes; } }
constexpr UINT DXGI_ADAPTER_FLAG_SOFTWARE = 2;
struct DXGI_ADAPTER_DESC1 { UINT Flags; };
struct DXGI_OUTPUT_DESC { BOOL AttachedToDesktop; HMONITOR Monitor; };
struct IDXGIOutput {
    bool attached, monitor;
    HRESULT GetDesc(DXGI_OUTPUT_DESC* desc) {
        *desc = {attached, monitor ? reinterpret_cast<HMONITOR>(1) : nullptr};
        return S_OK;
    }
} outputs[] = {{false, true}, {true, false}, {true, true}, {true, true}};
struct IDXGIAdapter1 {
    bool software, connected;
    HRESULT GetDesc1(DXGI_ADAPTER_DESC1* desc) {
        desc->Flags = software ? DXGI_ADAPTER_FLAG_SOFTWARE : 0;
        return S_OK;
    }
    HRESULT EnumOutputs(UINT i, IDXGIOutput** out) {
        if (i >= (connected ? 4u : 2u)) return DXGI_ERROR_NOT_FOUND;
        *out = outputs + i;
        return S_OK;
    }
} devices[] = {{true, true}, {false, false}, {false, true}, {false, true}};
struct IDXGIFactory2 {
    HRESULT EnumAdapters1(UINT i, IDXGIAdapter1** out) {
        if (i >= UINT(adapters + 2)) return enumeration;
        *out = devices + i;
        return S_OK;
    }
} factory;
HRESULT CreateDXGIFactory2(int, IDXGIFactory2** out) { *out = &factory; return factoryResult; }
HRESULT D3D12CreateDevice(IDXGIAdapter1* adapter, int, ID3D12Device**) {
    assert(adapter == &devices[2 + calls]);
    return ++calls == 2 ? second : S_OK;
}
namespace dx12 {
"""

MAIN = r"""
int main() {
    enumeration = DXGI_ERROR_NOT_FOUND;
    assert(dx12::CheckDisplays() == DXGI_ERROR_NOT_FOUND);
    assert(!dx12::Probe() && !flushes);
    try { xrRender_test_hw(); return 1; }
    catch (int code) { assert(code == 54034 && flushes == 1 && strstr(message, "display")); }
    adapters = 2;
    assert(xrRender_test_hw() && calls == 2 && flushes == 1);
    calls = 0;
    second = E_ACCESSDENIED;
    assert(dx12::CheckDisplays() == E_ACCESSDENIED);
    calls = 0;
    assert(!dx12::Probe());
    calls = 0;
    second = S_OK;
    enumeration = E_FAIL;
    assert(dx12::CheckDisplays() == E_FAIL);
    factoryResult = E_OUTOFMEMORY;
    assert(dx12::CheckDisplays() == E_OUTOFMEMORY);
}
"""
