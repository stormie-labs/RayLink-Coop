#include "Views.h"
#include <dxgi1_4.h>
#include <d3d12sdklayers.h>
#include <vector>
#include <cstdio>

using namespace dx12::scene;
using Microsoft::WRL::ComPtr;
#define CHECK(x)                                                                                                       \
    do                                                                                                                 \
    {                                                                                                                  \
        if (!(x))                                                                                                      \
        {                                                                                                              \
            std::printf("Failed line %d: %s\n", __LINE__, #x);                                                         \
            return 1;                                                                                                  \
        }                                                                                                              \
    } while (false)
#define OK(x) CHECK(SUCCEEDED(x))

// Use the same typed views and clear values as the main scene and the shadow map.
// Inspect only this interval. The tests below deliberately use other clear colors.
static int SceneClears(Recorder& rec, Resources& resources, Views& views, ID3D12InfoQueue* info)
{
    const UINT64 first = info ? info->GetNumStoredMessages() : 0;
    D3D11_TEXTURE2D_DESC d{8, 8, 1, 1, DXGI_FORMAT_UNKNOWN, {1, 0}, D3D11_USAGE_DEFAULT,
                            D3D11_BIND_RENDER_TARGET | D3D11_BIND_SHADER_RESOURCE, 0, 0};
    D3D12_CPU_DESCRIPTOR_HANDLE handle{};
    for (auto format : {DXGI_FORMAT_R8G8B8A8_UNORM, DXGI_FORMAT_R10G10B10A2_UNORM, DXGI_FORMAT_R16G16B16A16_FLOAT,
                        DXGI_FORMAT_R11G11B10_FLOAT, DXGI_FORMAT_R16_FLOAT, DXGI_FORMAT_R8_UNORM})
    {
        d.Format = format;
        ComPtr<Image> image;
        ComPtr<RenderTargetView> view;
        OK(resources.CreateTexture2D(&d, nullptr, &image));
        OK(views.CreateRenderTargetView(image.Get(), nullptr, &view));
        OK(view->Transition(rec, D3D12_RESOURCE_STATE_RENDER_TARGET));
        OK(view->Handle(rec, &handle));
        const float black[4]{};
        rec.List()->ClearRenderTargetView(handle, black, 0, nullptr);
        const auto barriers = rec.Frames().Barriers();
        OK(view->Transition(rec, D3D12_RESOURCE_STATE_RENDER_TARGET));
        CHECK(rec.Frames().Barriers().barriers == barriers.barriers);
    }
    d.BindFlags = D3D11_BIND_DEPTH_STENCIL;
    ComPtr<ID3D12Resource> depthPixels;
    D3D12_RESOURCE_DESC depthDesc{};
    for (auto format : {DXGI_FORMAT_D24_UNORM_S8_UINT, DXGI_FORMAT_R24G8_TYPELESS, DXGI_FORMAT_R32_TYPELESS,
                        DXGI_FORMAT_R16_TYPELESS, DXGI_FORMAT_R32G8X24_TYPELESS})
    {
        d.Format = format;
        d.SampleDesc.Count = format == DXGI_FORMAT_R24G8_TYPELESS ? 4 : 1;
        ComPtr<Image> image;
        ComPtr<DepthStencilView> view;
        OK(resources.CreateTexture2D(&d, nullptr, &image));
        OK(views.CreateDepthStencilView(image.Get(), nullptr, &view));
        OK(view->Transition(rec, D3D12_RESOURCE_STATE_DEPTH_WRITE));
        OK(view->Handle(rec, &handle));
        auto flags = D3D12_CLEAR_FLAG_DEPTH;
        if (format != DXGI_FORMAT_R32_TYPELESS && format != DXGI_FORMAT_R16_TYPELESS)
            flags |= D3D12_CLEAR_FLAG_STENCIL;
        rec.List()->ClearDepthStencilView(handle, flags, 1.f, 0, 0, nullptr);
        const auto barriers = rec.Frames().Barriers();
        OK(view->Transition(rec, D3D12_RESOURCE_STATE_DEPTH_WRITE));
        CHECK(rec.Frames().Barriers().barriers == barriers.barriers);
        if (format == DXGI_FORMAT_R32_TYPELESS)
        {
            depthDesc = image->Native()->GetDesc();
            OK(image->Surface().Readback(rec.Frames(), 0, &depthPixels));
        }
    }
    OK(rec.Submit(true));
    float samples[64]{};
    OK(dx12::native::Texture::ReadPixels(depthPixels.Get(), depthDesc, 0, samples, sizeof(samples), 8 * sizeof(float), 0));
    for (float sample : samples) CHECK(sample == 1.f);
    if (info)
    {
        unsigned color = 0, depth = 0;
        for (UINT64 i = first; i < info->GetNumStoredMessages(); ++i)
        {
            SIZE_T size = 0;
            OK(info->GetMessage(i, nullptr, &size));
            std::vector<BYTE> storage(size);
            auto* message = reinterpret_cast<D3D12_MESSAGE*>(storage.data());
            OK(info->GetMessage(i, message, &size));
            CHECK(message->Severity > D3D12_MESSAGE_SEVERITY_ERROR);
            color += message->ID == D3D12_MESSAGE_ID_CLEARRENDERTARGETVIEW_MISMATCHINGCLEARVALUE;
            depth += message->ID == D3D12_MESSAGE_ID_CLEARDEPTHSTENCILVIEW_MISMATCHINGCLEARVALUE;
        }
        std::printf("Scene clear warnings: %u color, %u depth\n", color, depth);
        CHECK(!color && !depth);
    }
    else
        std::puts("Scene clears: debug layer unavailable, validation messages not checked");
    return 0;
}

int main()
{
    ComPtr<ID3D12Debug> debug;
    if (SUCCEEDED(D3D12GetDebugInterface(IID_PPV_ARGS(&debug)))) debug->EnableDebugLayer();
    ComPtr<IDXGIFactory4> factory;
    ComPtr<IDXGIAdapter> adapter;
    ComPtr<ID3D12Device> device;
    ComPtr<ID3D12CommandQueue> queue;
    OK(CreateDXGIFactory1(IID_PPV_ARGS(&factory)));
    OK(factory->EnumWarpAdapter(IID_PPV_ARGS(&adapter)));
    OK(D3D12CreateDevice(adapter.Get(), D3D_FEATURE_LEVEL_11_0, IID_PPV_ARGS(&device)));
    D3D12_COMMAND_QUEUE_DESC q{};
    OK(device->CreateCommandQueue(&q, IID_PPV_ARGS(&queue)));
    Recorder rec;
    OK(rec.Initialize(device.Get(), queue.Get()));
    Resources resources(rec);
    Views views(rec);
    ComPtr<ID3D12InfoQueue> info;
    if (debug) OK(device.As(&info));
    CHECK(!SceneClears(rec, resources, views, info.Get()));
    D3D11_TEXTURE2D_DESC td{8,
                            8,
                            2,
                            2,
                            DXGI_FORMAT_R8G8B8A8_UNORM,
                            {1, 0},
                            D3D11_USAGE_DEFAULT,
                            D3D11_BIND_RENDER_TARGET | D3D11_BIND_SHADER_RESOURCE | D3D11_BIND_UNORDERED_ACCESS,
                            0,
                            0};
    ComPtr<Image> color;
    OK(resources.CreateTexture2D(&td, nullptr, &color));
    D3D11_RENDER_TARGET_VIEW_DESC rt{};
    rt.ViewDimension = D3D11_RTV_DIMENSION_TEXTURE2DARRAY;
    rt.Texture2DArray = {1, 1, 1};
    ComPtr<RenderTargetView> rtv;
    OK(views.CreateRenderTargetView(color.Get(), &rt, &rtv));
    ComPtr<Resource> owner;
    rtv->GetResource(&owner);
    CHECK(owner.Get() == color.Get());
    OK(rtv->Transition(rec, D3D12_RESOURCE_STATE_RENDER_TARGET));
    CHECK(color->Surface().IsInState(3, D3D12_RESOURCE_STATE_RENDER_TARGET));
    CHECK(!color->Surface().IsInState(0, D3D12_RESOURCE_STATE_RENDER_TARGET));
    D3D12_CPU_DESCRIPTOR_HANDLE h{};
    OK(rtv->Handle(rec, &h));
    rtv.Reset();
    rt.Texture2DArray.ArraySize = 2;
    CHECK(FAILED(views.CreateRenderTargetView(color.Get(), &rt, &rtv)));
    OK(views.CreateRenderTargetView(color.Get(), nullptr, &rtv));
    D3D12_CPU_DESCRIPTOR_HANDLE other{};
    OK(rtv->Handle(rec, &other));
    CHECK(h.ptr != other.ptr);
    const float red[4]{1, 0, 0, 1};
    rec.List()->ClearRenderTargetView(h, red, 0, nullptr);
    ComPtr<ID3D12Resource> read;
    OK(color->Surface().Readback(rec.Frames(), 3, &read));
    ComPtr<UnorderedAccessView> uav;
    OK(views.CreateUnorderedAccessView(color.Get(), nullptr, &uav));
    OK(uav->Transition(rec, D3D12_RESOURCE_STATE_UNORDERED_ACCESS));
    CHECK(color->Surface().IsInState(2, D3D12_RESOURCE_STATE_UNORDERED_ACCESS));
    CHECK(color->Surface().IsInState(3, D3D12_RESOURCE_STATE_COPY_SOURCE));
    OK(rec.Submit(true));
    UINT pixels[16]{};
    OK(dx12::native::Texture::ReadPixels(read.Get(), color->Native()->GetDesc(), 3, pixels, sizeof(pixels), 16, 0));
    for (auto pixel : pixels)
        CHECK(pixel == 0xff0000ff);

    td.Format = DXGI_FORMAT_R24G8_TYPELESS;
    td.BindFlags = D3D11_BIND_DEPTH_STENCIL | D3D11_BIND_SHADER_RESOURCE;
    {
        auto ms = td;
        ms.ArraySize = ms.MipLevels = 1;
        ms.SampleDesc.Count = 4;
        ms.BindFlags = D3D11_BIND_DEPTH_STENCIL;
        ComPtr<Image> surface;
        OK(resources.CreateTexture2D(&ms, nullptr, &surface));
        CHECK(!surface->ShaderReadable());
        ComPtr<DepthStencilView> depthOnly;
        OK(views.CreateDepthStencilView(surface.Get(), nullptr, &depthOnly));
    }
    ComPtr<Image> depth;
    OK(resources.CreateTexture2D(&td, nullptr, &depth));
    CHECK(depth->ShaderReadable());
    D3D11_DEPTH_STENCIL_VIEW_DESC ds{};
    ds.ViewDimension = D3D11_DSV_DIMENSION_TEXTURE2DARRAY;
    ds.Flags = D3D11_DSV_READ_ONLY_DEPTH;
    ds.Texture2DArray = {1, 1, 1};
    ComPtr<DepthStencilView> dsv;
    OK(views.CreateDepthStencilView(depth.Get(), &ds, &dsv));
    OK(dsv->Transition(rec, D3D12_RESOURCE_STATE_DEPTH_WRITE));
    CHECK(depth->Surface().IsInState(3, D3D12_RESOURCE_STATE_DEPTH_READ));
    CHECK(depth->Surface().IsInState(7, D3D12_RESOURCE_STATE_DEPTH_WRITE));
    OK(dsv->Handle(rec, &h));
    rec.List()->ClearDepthStencilView(h, D3D12_CLEAR_FLAG_STENCIL, 0, 42, 0, nullptr);
    D3D11_SHADER_RESOURCE_VIEW_DESC stencil{};
    stencil.Format = DXGI_FORMAT_X24_TYPELESS_G8_UINT;
    stencil.ViewDimension = D3D11_SRV_DIMENSION_TEXTURE2DARRAY;
    stencil.Texture2DArray = {1, UINT_MAX, 1, 1};
    ComPtr<ShaderResourceView> srv;
    OK(views.CreateShaderResourceView(depth.Get(), &stencil, &srv));
    OK(srv->Transition(rec, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE));
    CHECK(depth->Surface().IsInState(7, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE));
    CHECK(depth->Surface().IsInState(3, D3D12_RESOURCE_STATE_DEPTH_READ));

    td.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
    td.BindFlags = D3D11_BIND_SHADER_RESOURCE;
    td.ArraySize = 12;
    td.MiscFlags = D3D11_RESOURCE_MISC_TEXTURECUBE;
    ComPtr<Image> cube;
    OK(resources.CreateTexture2D(&td, nullptr, &cube));
    OK(views.CreateShaderResourceView(cube.Get(), nullptr, &srv));
    srv->GetDesc(&stencil);
    CHECK(stencil.ViewDimension == D3D11_SRV_DIMENSION_TEXTURECUBEARRAY && stencil.TextureCubeArray.NumCubes == 2);
    OK(srv->Handle(rec, &h));
    D3D12_GPU_DESCRIPTOR_HANDLE gpu{};
    OK(rec.Bindings().Table(D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV, &h, 1, &gpu));

    td.ArraySize = 2;
    td.MiscFlags = 0;
    td.BindFlags |= D3D11_BIND_RENDER_TARGET;
    td.MipLevels = 1;
    td.SampleDesc.Count = 4;
    ComPtr<Image> ms;
    OK(resources.CreateTexture2D(&td, nullptr, &ms));
    OK(views.CreateShaderResourceView(ms.Get(), nullptr, &srv));
    srv->GetDesc(&stencil);
    CHECK(stencil.ViewDimension == D3D11_SRV_DIMENSION_TEXTURE2DMSARRAY && stencil.Texture2DMSArray.ArraySize == 2);
    OK(views.CreateRenderTargetView(ms.Get(), nullptr, &rtv));
    OK(rtv->Transition(rec, D3D12_RESOURCE_STATE_RENDER_TARGET));
    OK(rtv->Handle(rec, &h));
    rec.List()->ClearRenderTargetView(h, red, 0, nullptr);

    D3D11_TEXTURE3D_DESC volumeDesc{8, 8, 4, 2, td.Format, D3D11_USAGE_DEFAULT, td.BindFlags, 0, 0};
    ComPtr<Image> volume;
    OK(resources.CreateTexture3D(&volumeDesc, nullptr, &volume));
    rt.ViewDimension = D3D11_RTV_DIMENSION_TEXTURE3D;
    rt.Texture3D = {1, 1, 2};
    CHECK(FAILED(views.CreateRenderTargetView(volume.Get(), &rt, &rtv)));
    rt.Texture3D.WSize = UINT_MAX;
    OK(views.CreateRenderTargetView(volume.Get(), &rt, &rtv));
    rtv->GetDesc(&rt);
    CHECK(rt.Texture3D.WSize == 1);
    OK(rtv->Transition(rec, D3D12_RESOURCE_STATE_RENDER_TARGET));
    CHECK(volume->Surface().IsInState(1, D3D12_RESOURCE_STATE_RENDER_TARGET));
    CHECK(!volume->Surface().IsInState(0, D3D12_RESOURCE_STATE_RENDER_TARGET));
    OK(rtv->Handle(rec, &h));
    rec.List()->ClearRenderTargetView(h, red, 0, nullptr);

    D3D11_SAMPLER_DESC sd{};
    sd.AddressU = sd.AddressV = sd.AddressW = D3D11_TEXTURE_ADDRESS_CLAMP;
    sd.ComparisonFunc = D3D11_COMPARISON_NEVER;
    sd.MaxLOD = D3D11_FLOAT32_MAX;
    ComPtr<SamplerState> sampler;
    OK(views.CreateSamplerState(&sd, &sampler));
    OK(sampler->Handle(rec, &h));
    OK(rec.Bindings().Table(D3D12_DESCRIPTOR_HEAP_TYPE_SAMPLER, &h, 1, &gpu));
    const SIZE_T stride = device->GetDescriptorHandleIncrementSize(D3D12_DESCRIPTOR_HEAP_TYPE_SAMPLER);
    ComPtr<SamplerState> adjacent;
    OK(views.CreateSamplerState(&sd, &adjacent));
    OK(adjacent->Handle(rec, &other));
    CHECK(other.ptr == h.ptr + stride);
    for (UINT i = 0; i < 260; ++i)
    {
        OK(views.CreateSamplerState(&sd, &adjacent));
        OK(adjacent->Handle(rec, &other));
        CHECK(other.ptr != h.ptr);
    }
    D3D11_BUFFER_DESC bd{64, D3D11_USAGE_DYNAMIC, D3D11_BIND_SHADER_RESOURCE, D3D11_CPU_ACCESS_WRITE, 0, 0};
    ComPtr<Buffer> buffer;
    OK(resources.CreateBuffer(&bd, nullptr, &buffer));
    D3D11_SHADER_RESOURCE_VIEW_DESC typed{};
    typed.Format = DXGI_FORMAT_R32_FLOAT;
    typed.ViewDimension = D3D11_SRV_DIMENSION_BUFFER;
    typed.Buffer.NumElements = 16;
    OK(views.CreateShaderResourceView(buffer.Get(), &typed, &srv));
    OK(srv->Handle(rec, &h));
    D3D11_MAPPED_SUBRESOURCE mapped{};
    OK(resources.Map(buffer.Get(), 0, D3D11_MAP_WRITE_DISCARD, 0, &mapped));
    OK(resources.Unmap(buffer.Get(), 0));
    OK(srv->Handle(rec, &other));
    CHECK(h.ptr != other.ptr);
    OK(rec.Submit(true));
    bd = {64,
          D3D11_USAGE_DEFAULT,
          D3D11_BIND_SHADER_RESOURCE | D3D11_BIND_UNORDERED_ACCESS,
          0,
          D3D11_RESOURCE_MISC_BUFFER_STRUCTURED,
          16};
    OK(resources.CreateBuffer(&bd, nullptr, &buffer));
    OK(views.CreateShaderResourceView(buffer.Get(), nullptr, &srv));
    OK(views.CreateUnorderedAccessView(buffer.Get(), nullptr, &uav));
    srv->GetDesc(&typed);
    CHECK(typed.Buffer.NumElements == 4 && typed.Format == DXGI_FORMAT_UNKNOWN);
    bd.MiscFlags = D3D11_RESOURCE_MISC_BUFFER_ALLOW_RAW_VIEWS;
    bd.StructureByteStride = 0;
    OK(resources.CreateBuffer(&bd, nullptr, &buffer));
    typed.Format = DXGI_FORMAT_R32_TYPELESS;
    typed.ViewDimension = D3D11_SRV_DIMENSION_BUFFEREX;
    typed.BufferEx = {0, 17, D3D11_BUFFEREX_SRV_FLAG_RAW};
    CHECK(FAILED(views.CreateShaderResourceView(buffer.Get(), &typed, &srv)));
    typed.BufferEx.NumElements = 16;
    OK(views.CreateShaderResourceView(buffer.Get(), &typed, &srv));
    OK(device->GetDeviceRemovedReason());
    std::puts("Native descriptor lifetime, clear, ranges, depth planes, cube, sampler and rename passed");
}
