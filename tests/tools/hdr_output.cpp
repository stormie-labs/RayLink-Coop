#include <dxgi1_6.h>
#include <cassert>
#include <cstring>
#define USE_DX11
using u32 = unsigned;
int ps_r4_hdr10_on = 0;
const char* last_message = "";
void Msg(const char* format, ...) { last_message = format; }
// The engine's R_CHK ends the game on a failure: here it fails the test.
#define R_CHK(expr) assert(SUCCEEDED(expr))

// Compile the DX11 path against the SDK interfaces, without DX12 declarations.
struct CHW
{
    IDXGIFactory2* m_pFactory;
    IUnknown* pDevice;
    HWND m_hWnd;
    IDXGISwapChain1* m_pSwapChain;
    DXGI_SWAP_CHAIN_DESC1 m_ChainDesc;
    DXGI_SWAP_CHAIN_FULLSCREEN_DESC m_ChainDescFullscreen;
    DXGI_RATIONAL selectRefresh(UINT, UINT, DXGI_FORMAT) { return {60, 1}; }
};
#include "../../engine/src/Layers/xrRender/coop/device_output_chain.h"

struct Chain
{
    HRESULT check = S_OK, set = S_OK;
    UINT support = DXGI_SWAP_CHAIN_COLOR_SPACE_SUPPORT_FLAG_PRESENT;
    unsigned sets = 0, resizes = 0;
    bool sdr = false;
    HRESULT resize = S_OK;
    HRESULT ResizeBuffers(UINT count, UINT width, UINT height, DXGI_FORMAT format, UINT flags)
    {
        assert(count == 2 && width == 1280 && height == 720 && flags == 2);
        assert(format == DXGI_FORMAT_R8G8B8A8_UNORM);
        ++resizes;
        return resize;
    }
    HRESULT CheckColorSpaceSupport(DXGI_COLOR_SPACE_TYPE space, UINT* flags)
    {
        assert(space == DXGI_COLOR_SPACE_RGB_FULL_G2084_NONE_P2020);
        *flags = support;
        return check;
    }
    HRESULT SetColorSpace1(DXGI_COLOR_SPACE_TYPE space)
    {
        sdr = space == DXGI_COLOR_SPACE_RGB_FULL_G22_NONE_P709;
        assert(sdr || space == DXGI_COLOR_SPACE_RGB_FULL_G2084_NONE_P2020);
        ++sets;
        return set;
    }
};

// A swap chain without IDXGISwapChain3 and without an output, whose buffer resize answers `resize`.
struct FakeSwap : IDXGISwapChain1
{
    HRESULT resize = S_OK, resize_hdr = S_OK, describe = S_OK;
    unsigned resizes = 0, descriptions = 0;
    DXGI_SWAP_CHAIN_DESC1 actual{};
    HRESULT STDMETHODCALLTYPE QueryInterface(REFIID, void** out) override { *out = nullptr; return E_NOINTERFACE; }
    ULONG STDMETHODCALLTYPE AddRef() override { return 1; }
    ULONG STDMETHODCALLTYPE Release() override { return 1; }
    HRESULT STDMETHODCALLTYPE SetPrivateData(REFGUID, UINT, const void*) override { return E_NOTIMPL; }
    HRESULT STDMETHODCALLTYPE SetPrivateDataInterface(REFGUID, const IUnknown*) override { return E_NOTIMPL; }
    HRESULT STDMETHODCALLTYPE GetPrivateData(REFGUID, UINT*, void*) override { return E_NOTIMPL; }
    HRESULT STDMETHODCALLTYPE GetParent(REFIID, void**) override { return E_NOTIMPL; }
    HRESULT STDMETHODCALLTYPE GetDevice(REFIID, void**) override { return E_NOTIMPL; }
    HRESULT STDMETHODCALLTYPE Present(UINT, UINT) override { return E_NOTIMPL; }
    HRESULT STDMETHODCALLTYPE GetBuffer(UINT, REFIID, void**) override { return E_NOTIMPL; }
    HRESULT STDMETHODCALLTYPE SetFullscreenState(BOOL, IDXGIOutput*) override { return E_NOTIMPL; }
    HRESULT STDMETHODCALLTYPE GetFullscreenState(BOOL*, IDXGIOutput**) override { return E_NOTIMPL; }
    HRESULT STDMETHODCALLTYPE GetDesc(DXGI_SWAP_CHAIN_DESC*) override { return E_NOTIMPL; }
    HRESULT STDMETHODCALLTYPE ResizeBuffers(UINT count, UINT width, UINT height, DXGI_FORMAT format, UINT flags) override
    {
        assert(count == 2 && flags == 2);
        assert((width == 1280 && height == 720) || (width == actual.Width && height == actual.Height) || !width);
        ++resizes;
        if (format == DXGI_FORMAT_R10G10B10A2_UNORM)
            return resize_hdr;
        assert(format == DXGI_FORMAT_R8G8B8A8_UNORM);
        return resize;
    }
    HRESULT STDMETHODCALLTYPE ResizeTarget(const DXGI_MODE_DESC*) override { return E_NOTIMPL; }
    HRESULT STDMETHODCALLTYPE GetContainingOutput(IDXGIOutput** out) override { *out = nullptr; return DXGI_ERROR_UNSUPPORTED; }
    HRESULT STDMETHODCALLTYPE GetFrameStatistics(DXGI_FRAME_STATISTICS*) override { return E_NOTIMPL; }
    HRESULT STDMETHODCALLTYPE GetLastPresentCount(UINT*) override { return E_NOTIMPL; }
    HRESULT STDMETHODCALLTYPE GetDesc1(DXGI_SWAP_CHAIN_DESC1* desc) override
    {
        ++descriptions;
        *desc = actual;
        return describe;
    }
    HRESULT STDMETHODCALLTYPE GetFullscreenDesc(DXGI_SWAP_CHAIN_FULLSCREEN_DESC*) override { return E_NOTIMPL; }
    HRESULT STDMETHODCALLTYPE GetHwnd(HWND*) override { return E_NOTIMPL; }
    HRESULT STDMETHODCALLTYPE GetCoreWindow(REFIID, void**) override { return E_NOTIMPL; }
    HRESULT STDMETHODCALLTYPE Present1(UINT, UINT, const DXGI_PRESENT_PARAMETERS*) override { return E_NOTIMPL; }
    BOOL STDMETHODCALLTYPE IsTemporaryMonoSupported() override { return FALSE; }
    HRESULT STDMETHODCALLTYPE GetRestrictToOutput(IDXGIOutput**) override { return E_NOTIMPL; }
    HRESULT STDMETHODCALLTYPE SetBackgroundColor(const DXGI_RGBA*) override { return E_NOTIMPL; }
    HRESULT STDMETHODCALLTYPE GetBackgroundColor(DXGI_RGBA*) override { return E_NOTIMPL; }
    HRESULT STDMETHODCALLTYPE SetRotation(DXGI_MODE_ROTATION) override { return E_NOTIMPL; }
    HRESULT STDMETHODCALLTYPE GetRotation(DXGI_MODE_ROTATION*) override { return E_NOTIMPL; }
};

// The stock Reset checked its buffer resize with CHK_DX, which a release build skips. A 10-bit chain that cannot
// drop to SDR on reset keeps its buffers and descriptor, says so in the log and the game runs on.
static void sdr_selection_on_reset()
{
    FakeSwap swap;
    CHW hw{};
    hw.m_pSwapChain = &swap;
    hw.m_ChainDesc.BufferCount = hw.m_ChainDesc.Flags = 2;
    hw.m_ChainDesc.Width = 1280;
    hw.m_ChainDesc.Height = 720;
    hw.m_ChainDesc.Format = DXGI_FORMAT_R10G10B10A2_UNORM;
    swap.resize = DXGI_ERROR_INVALID_CALL;
    coop_render::configure_output(hw);
    assert(swap.resizes == 1 && hw.m_ChainDesc.Format == DXGI_FORMAT_R10G10B10A2_UNORM);
    assert(std::strstr(last_message, "SDR output selection failed"));
    swap.resize = S_OK;
    coop_render::configure_output(hw);
    assert(swap.resizes == 2 && hw.m_ChainDesc.Format == DXGI_FORMAT_R8G8B8A8_UNORM);
}

static void resize_uses_the_retained_buffers()
{
    FakeSwap swap;
    CHW hw{};
    hw.m_pSwapChain = &swap;
    auto& cd = hw.m_ChainDesc;
    cd.BufferCount = cd.Flags = 2;
    cd.Width = 1280;
    cd.Height = 720;
    cd.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
    const auto request = cd;
    swap.actual = request;
    swap.actual.Width = 1024;
    swap.actual.Height = 768;
    swap.resize = DXGI_ERROR_INVALID_CALL;
    coop_render::resize_output(hw);
    assert(cd.Width == 1024 && cd.Height == 768 && swap.descriptions == 1 && swap.resizes == 1);
    assert(std::strstr(last_message, "ResizeBuffers failed"));

    // The failed SDR retry must not advertise SDR if the retained buffers are still 10-bit.
    cd = request;
    swap.actual.Format = cd.Format = DXGI_FORMAT_R10G10B10A2_UNORM;
    swap.resize_hdr = DXGI_ERROR_UNSUPPORTED;
    coop_render::resize_output(hw);
    assert(cd.Format == DXGI_FORMAT_R10G10B10A2_UNORM && cd.Width == 1024 && cd.Height == 768);
    assert(swap.descriptions == 2 && swap.resizes == 4);

    cd = request;
    cd.Format = DXGI_FORMAT_R10G10B10A2_UNORM;
    swap.resize = S_OK;
    coop_render::resize_output(hw);
    assert(cd.Format == DXGI_FORMAT_R8G8B8A8_UNORM && cd.Width == 1280 && cd.Height == 720);
    assert(swap.descriptions == 2 && swap.resizes == 6);

    // A zero dimension lets DXGI choose the size, even when the resize succeeds.
    cd.Width = 0;
    swap.actual.Format = request.Format;
    coop_render::resize_output(hw);
    assert(cd.Width == 1024 && cd.Height == 768 && swap.descriptions == 3 && swap.resizes == 7);
}

static void resize_propagates_device_and_description_failures()
{
    FakeSwap swap;
    CHW hw{};
    hw.m_pSwapChain = &swap;
    auto& cd = hw.m_ChainDesc;
    cd.BufferCount = cd.Flags = 2;
    cd.Width = 1280;
    cd.Height = 720;
    cd.Format = DXGI_FORMAT_R10G10B10A2_UNORM;
    swap.resize_hdr = DXGI_ERROR_DEVICE_REMOVED;
    assert(coop_render::resize_buffers(hw) == DXGI_ERROR_DEVICE_REMOVED);
    assert(swap.resizes == 1 && swap.descriptions == 0);
    swap.resize_hdr = DXGI_ERROR_UNSUPPORTED;
    swap.resize = DXGI_ERROR_DEVICE_RESET;
    assert(coop_render::resize_buffers(hw) == DXGI_ERROR_DEVICE_RESET);
    assert(swap.resizes == 3 && swap.descriptions == 0);
    swap.resize = DXGI_ERROR_INVALID_CALL;
    swap.describe = E_FAIL;
    assert(coop_render::resize_buffers(hw) == E_FAIL);
    swap.describe = S_OK;
    assert(FAILED(coop_render::resize_buffers(hw)));
    assert(swap.descriptions == 2);
}

int main()
{
    sdr_selection_on_reset();
    resize_propagates_device_and_description_failures();
    resize_uses_the_retained_buffers();
    assert(coop_render::requested_format(nullptr) == DXGI_FORMAT_R8G8B8A8_UNORM);
    ps_r4_hdr10_on = 1;
    assert(coop_render::requested_format(nullptr) == DXGI_FORMAT_R8G8B8A8_UNORM);
    assert(ps_r4_hdr10_on == 1);
    Chain chain;
    assert(coop_render::enable_pq(&chain) == nullptr);
    chain.check = E_FAIL;
    assert(coop_render::enable_pq(&chain));
    chain.check = S_OK;
    chain.support = DXGI_SWAP_CHAIN_COLOR_SPACE_SUPPORT_FLAG_OVERLAY_PRESENT;
    assert(coop_render::enable_pq(&chain));
    assert(chain.sets == 1);
    chain.support |= DXGI_SWAP_CHAIN_COLOR_SPACE_SUPPORT_FLAG_PRESENT;
    chain.set = E_FAIL;
    assert(coop_render::enable_pq(&chain));
    assert(chain.sets == 2);
    assert(coop_render::enable_pq<Chain>(nullptr));
    DXGI_SWAP_CHAIN_DESC1 cd{};
    cd.BufferCount = cd.Flags = 2;
    cd.Width = 1280;
    cd.Height = 720;
    cd.Format = DXGI_FORMAT_R10G10B10A2_UNORM;
    chain.resize = E_FAIL;
    assert(FAILED(coop_render::select_sdr(&chain, &chain, cd)));
    assert(cd.Format == DXGI_FORMAT_R10G10B10A2_UNORM && chain.sets == 2);
    chain.resize = chain.set = S_OK;
    assert(SUCCEEDED(coop_render::select_sdr(&chain, &chain, cd)));
    assert(cd.Format == DXGI_FORMAT_R8G8B8A8_UNORM && chain.sdr);
    chain.set = E_FAIL;
    assert(FAILED(coop_render::select_sdr(&chain, &chain, cd)));
    assert(chain.resizes == 2);
}
