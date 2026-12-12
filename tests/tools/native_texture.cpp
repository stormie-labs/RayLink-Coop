#include "Frames.h"
#include "Texture.h"
#include <dxgi1_4.h>
#include <array>
#include <cstdio>
using Microsoft::WRL::ComPtr;
#define CHECK(x) do { if (!(x)) { std::printf("Failed line %d: %s\n", __LINE__, #x); return 1; } } while (false)
#define OK(x) CHECK(SUCCEEDED(x))

int main()
{
    ComPtr<IDXGIFactory4> factory;
    ComPtr<IDXGIAdapter> adapter;
    ComPtr<ID3D12Device> device;
    OK(CreateDXGIFactory1(IID_PPV_ARGS(&factory)));
    OK(factory->EnumWarpAdapter(IID_PPV_ARGS(&adapter)));
    OK(D3D12CreateDevice(adapter.Get(), D3D_FEATURE_LEVEL_11_0, IID_PPV_ARGS(&device)));
    ComPtr<ID3D12CommandQueue> queue;
    D3D12_COMMAND_QUEUE_DESC q{};
    OK(device->CreateCommandQueue(&q, IID_PPV_ARGS(&queue)));
    dx12::native::Frames frames;
    OK(frames.Initialize(device.Get(), queue.Get(), 1));
    for (bool compressed : {false, true})
    {
        D3D12_RESOURCE_DESC desc{D3D12_RESOURCE_DIMENSION_TEXTURE2D, 0, 16, 16, 2, 2,
            compressed ? DXGI_FORMAT_BC1_UNORM : DXGI_FORMAT_R8G8B8A8_UNORM, {1,0},
            D3D12_TEXTURE_LAYOUT_UNKNOWN, D3D12_RESOURCE_FLAG_NONE};
        dx12::native::Texture texture;
        OK(texture.Create(device.Get(), desc, D3D12_RESOURCE_STATE_COMMON));
        // Cache the resolved native description, including automatic mip counts.
        dx12::native::Texture alias;
        auto automatic = desc;
        automatic.MipLevels = 0;
        OK(alias.Create(device.Get(), automatic, D3D12_RESOURCE_STATE_COMMON));
        CHECK(alias.Description().MipLevels == alias.Get()->GetDesc().MipLevels);
        CHECK(alias.Description().MipLevels > 2);
        OK(alias.Attach(texture.Get(), D3D12_RESOURCE_STATE_COMMON));
        CHECK(FAILED(alias.Attach(nullptr, D3D12_RESOURCE_STATE_COMMON)));
        CHECK(alias.Description().MipLevels == 2 && alias.Description().Format == desc.Format);
        auto moved = std::move(alias);
        CHECK(moved.Description().SampleDesc.Count == 1 && moved.Description().DepthOrArraySize == 2);
        OK(frames.Begin(0));
        OK(texture.Transition(frames, D3D12_RESOURCE_STATE_COPY_DEST, 3));
        OK(frames.Submit());
        OK(frames.Begin(0));
        CHECK(!texture.RecordedIn(frames, D3D12_RESOURCE_STATE_COMMON));
        OK(texture.Transition(frames, D3D12_RESOURCE_STATE_COPY_SOURCE));
        CHECK(texture.RecordedIn(frames, D3D12_RESOURCE_STATE_COPY_SOURCE));
        CHECK(!texture.RecordedIn(frames, D3D12_RESOURCE_STATE_COMMON));
        dx12::native::Frames unrelated;
        CHECK(!texture.RecordedIn(unrelated, D3D12_RESOURCE_STATE_COPY_SOURCE));
        OK(texture.Transition(frames, D3D12_RESOURCE_STATE_COMMON, 3));
        CHECK(!texture.RecordedIn(frames, D3D12_RESOURCE_STATE_COPY_SOURCE));
        OK(frames.Discard());
        CHECK(!texture.RecordedIn(frames, D3D12_RESOURCE_STATE_COPY_SOURCE));
        OK(frames.Begin(0));
        OK(texture.Transition(frames, D3D12_RESOURCE_STATE_COMMON));
        CHECK(texture.RecordedIn(frames, D3D12_RESOURCE_STATE_COMMON));
        OK(frames.Submit());
        CHECK(!texture.RecordedIn(frames, D3D12_RESOURCE_STATE_COMMON));
        OK(frames.Begin(0));
        OK(texture.Transition(frames, D3D12_RESOURCE_STATE_COPY_DEST, 3));
        OK(frames.Submit());
        CHECK(texture.IsInState(0, D3D12_RESOURCE_STATE_COMMON));
        CHECK(texture.IsInState(3, D3D12_RESOURCE_STATE_COPY_DEST));
        {
            dx12::native::Frames abandoned;
            OK(abandoned.Initialize(device.Get(), queue.Get(), 1));
            OK(abandoned.Begin(0));
            OK(texture.Transition(abandoned, D3D12_RESOURCE_STATE_COPY_SOURCE));
        }
        CHECK(texture.IsInState(3, D3D12_RESOURCE_STATE_COPY_DEST));
        OK(frames.Begin(0));
        CHECK(FAILED(texture.Transition(frames, D3D12_RESOURCE_STATE_COPY_DEST, 4)));
        std::array<unsigned char, 40 * 8> src{};
        std::array<unsigned char, 48 * 8> dst{};
        for (size_t i = 0; i < src.size(); ++i) src[i] = static_cast<unsigned char>(i + 1);
        ComPtr<ID3D12Resource> upload, readback;
        CHECK(FAILED(texture.Upload(frames, 3, src.data(), 1, 40, 0, &upload)));
        OK(texture.Upload(frames, 3, src.data(), src.size(), 40, 0, &upload));
        OK(texture.Readback(frames, 3, &readback));
        OK(texture.Transition(frames, D3D12_RESOURCE_STATE_COMMON));
        OK(frames.Submit());
        OK(frames.WaitIdle());
        CHECK(texture.IsInState(3, D3D12_RESOURCE_STATE_COMMON));
        OK(device->GetDeviceRemovedReason());
        OK(texture.ReadPixels(readback.Get(), desc, 3, dst.data(), dst.size(), 48, 0));
        for (size_t y = 0; y < (compressed ? 2u : 8u); ++y)
            for (size_t x = 0; x < 48; ++x)
                CHECK(dst[y * 48 + x] == (x < (compressed ? 16u : 32u) ? src[y * 40 + x] : 0));
    }
    const D3D12_RESOURCE_DESC lineDesc{D3D12_RESOURCE_DIMENSION_TEXTURE2D, 0, 3, 1, 1, 1,
        DXGI_FORMAT_R8G8B8A8_UNORM, {1, 0}, D3D12_TEXTURE_LAYOUT_UNKNOWN, D3D12_RESOURCE_FLAG_NONE};
    dx12::native::Texture line;
    OK(line.Create(device.Get(), lineDesc, D3D12_RESOURCE_STATE_COPY_DEST));
    const std::array<unsigned char, 12> linePixels{21,22,23,24,25,26,27,28,29,30,31,32};
    ComPtr<ID3D12Resource> staging, lineRead;
    OK(frames.Begin(0));
    OK(line.Upload(frames, 0, linePixels.data(), linePixels.size(), 0, 1, &staging));
    OK(line.Readback(frames, 0, &lineRead));

    auto volumeDesc = lineDesc;
    volumeDesc.Dimension = D3D12_RESOURCE_DIMENSION_TEXTURE3D;
    volumeDesc.DepthOrArraySize = 2;
    dx12::native::Texture volume;
    OK(volume.Create(device.Get(), volumeDesc, D3D12_RESOURCE_STATE_COPY_DEST));
    std::array<unsigned char, 28> volumePixels{};
    volumePixels[0] = 61;
    volumePixels[16] = 124;
    CHECK(FAILED(volume.Upload(frames, 0, volumePixels.data(), volumePixels.size(), 0, 11, &staging)));
    OK(volume.Upload(frames, 0, volumePixels.data(), volumePixels.size(), 0, 16, &staging));
    ComPtr<ID3D12Resource> volumeRead;
    OK(volume.Readback(frames, 0, &volumeRead));
    OK(frames.Submit());
    OK(frames.WaitIdle());
    std::array<unsigned char, 12> lineResult{};
    OK(line.ReadPixels(lineRead.Get(), lineDesc, 0, lineResult.data(), lineResult.size(), 0, 2));
    CHECK(linePixels == lineResult);
    std::array<unsigned char, 24> volumeResult{};
    OK(volume.ReadPixels(volumeRead.Get(), volumeDesc, 0, volumeResult.data(), volumeResult.size(), 0, 12));
    CHECK(volumeResult[0] == 61 && volumeResult[12] == 124);

    auto chainDesc = lineDesc;
    chainDesc.MipLevels = 2;
    dx12::native::Texture chain;
    OK(chain.Create(device.Get(), chainDesc, D3D12_RESOURCE_STATE_COMMON));
    OK(frames.Begin(0));
    dx12::native::TextureUpload chainData[] = {
        {linePixels.data(), linePixels.size(), 0, 0},
        {linePixels.data() + 8, 3, 0, 0},
    };
    CHECK(FAILED(chain.UploadAll(frames, chainData, 2)));
    CHECK(chain.IsInState(0, D3D12_RESOURCE_STATE_COMMON) && chain.IsInState(1, D3D12_RESOURCE_STATE_COMMON));
    chainData[1].bytes = 4;
    OK(chain.UploadAll(frames, chainData, 2));
    CHECK(chain.IsInState(0, D3D12_RESOURCE_STATE_COPY_DEST) && chain.IsInState(1, D3D12_RESOURCE_STATE_COPY_DEST));
    ComPtr<ID3D12Resource> mipRead;
    OK(chain.Readback(frames, 0, &lineRead));
    OK(chain.Readback(frames, 1, &mipRead));
    OK(frames.Submit());
    OK(frames.WaitIdle());
    OK(chain.ReadPixels(lineRead.Get(), chainDesc, 0, lineResult.data(), lineResult.size(), 0, 0));
    CHECK(linePixels == lineResult);
    std::array<unsigned char, 4> mipResult{};
    OK(chain.ReadPixels(mipRead.Get(), chainDesc, 1, mipResult.data(), mipResult.size(), 0, 0));
    for (size_t i = 0; i < mipResult.size(); ++i) CHECK(mipResult[i] == linePixels[i + 8]);
    std::puts("WARP RGBA8 and BC1 mip/array round trips, pitches and batch upload passed");
}
