#include <dxgi1_6.h>
#include <cassert>
#define USE_DX11
using u32 = unsigned;
int ps_r4_hdr10_on = 0;
void Msg(const char*, ...) {}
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

int main()
{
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
