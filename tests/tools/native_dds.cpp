#include "Dds.h"
#include "Frames.h"
#include <dxgi1_4.h>
#include <cstdio>
#include <cstring>

using namespace dx12::native;
using Microsoft::WRL::ComPtr;
#define CHECK(x) do { if (!(x)) { std::printf("Failed line %d: %s\n", __LINE__, #x); return 1; } } while (false)
#define OK(x) CHECK(SUCCEEDED(x))

namespace
{
using Bytes = std::vector<unsigned char>;
void Word(Bytes& file, size_t offset, UINT value)
{
    std::memcpy(file.data() + offset, &value, 4);
}

Bytes Header(UINT width, UINT height, UINT mips, UINT code)
{
    Bytes file(128);
    Word(file, 0, 0x20534444);
    Word(file, 4, 124);
    Word(file, 8, 0x21007);
    Word(file, 12, height);
    Word(file, 16, width);
    Word(file, 28, mips);
    Word(file, 76, 32);
    Word(file, 80, 4);
    Word(file, 84, code);
    Word(file, 108, 0x401008);
    return file;
}

Bytes Extended(DXGI_FORMAT format, UINT count, bool cube)
{
    Bytes file = Header(8, 8, 4, 0x30315844);
    file.resize(148);
    Word(file, 128, format);
    Word(file, 132, 3);
    Word(file, 136, cube ? 4 : 0);
    Word(file, 140, count);
    return file;
}
}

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
    Frames frames;
    OK(frames.Initialize(device.Get(), queue.Get(), 1));
    Dds image;
    auto load = [&](const Bytes& file, UINT skip = 0, UINT limit = 0)
    {
        return image.Load(frames, file.data(), file.size(), skip, limit);
    };
    auto cube = Header(8, 8, 4, 0x31545844);
    Word(cube, 112, 0xfe00);
    for (unsigned char face = 0; face < 6; ++face)
    {
        cube.insert(cube.end(), 32, 255);
        for (unsigned char mip = 1; mip <= 3; ++mip)
            cube.insert(cube.end(), 8, static_cast<unsigned char>(10 * face + mip));
    }
    CHECK(FAILED(load(cube)));
    OK(frames.Begin(0));
    OK(load(cube, 1));
    CHECK(image.srv.ViewDimension == D3D12_SRV_DIMENSION_TEXTURECUBE &&
        image.srv.TextureCube.MipLevels == 3 && image.srv.Format == DXGI_FORMAT_BC1_UNORM);
    CHECK(image.bytes == 144 && image.skippedMips == 1);
    ComPtr<ID3D12Resource> reads[18];
    const auto desc = image.texture.Get()->GetDesc();
    CHECK(desc.Width == 4 && desc.DepthOrArraySize == 6);
    for (UINT i = 0; i < 18; ++i)
    {
        CHECK(image.texture.IsInState(i, D3D12_RESOURCE_STATE_ALL_SHADER_RESOURCE));
        OK(image.texture.Readback(frames, i, &reads[i]));
    }
    auto* previous = image.texture.Get();
    CHECK(FAILED(image.Load(frames, nullptr, 128)));
    for (size_t n = 0; n < cube.size(); ++n)
        CHECK(FAILED(image.Load(frames, cube.data(), n, 1)));
    Word(cube, 112, 0x600);
    CHECK(FAILED(load(cube)));
    CHECK(image.texture.Get() == previous && image.bytes == 144);

    for (auto format : {DXGI_FORMAT_BC1_UNORM_SRGB, DXGI_FORMAT_BC2_UNORM, DXGI_FORMAT_BC3_UNORM,
        DXGI_FORMAT_BC4_SNORM, DXGI_FORMAT_BC5_UNORM, DXGI_FORMAT_BC6H_UF16, DXGI_FORMAT_BC7_UNORM_SRGB})
    {
        const bool arrayCube = format == DXGI_FORMAT_BC7_UNORM_SRGB;
        const UINT layers = arrayCube ? 12 : 2;
        const UINT block = format == DXGI_FORMAT_BC1_UNORM_SRGB || format == DXGI_FORMAT_BC4_SNORM ? 8 : 16;
        auto file = Extended(format, 2, arrayCube);
        file.resize(148 + layers * 7 * block, 45);
        CHECK(FAILED(image.Load(frames, file.data(), file.size() - 1)));
        OK(load(file, 0, 4));
        CHECK(image.bytes == layers * 3 * block && image.skippedMips == 1 && image.srv.Format == format);
        if (arrayCube)
            CHECK(image.srv.ViewDimension == D3D12_SRV_DIMENSION_TEXTURECUBEARRAY &&
                image.srv.TextureCubeArray.NumCubes == 2);
        else
            CHECK(image.srv.ViewDimension == D3D12_SRV_DIMENSION_TEXTURE2DARRAY &&
                image.srv.Texture2DArray.ArraySize == 2);
        Word(file, 140, UINT_MAX);
        CHECK(FAILED(load(file)));
        Word(file, 140, 1);
        Word(file, 28, 33);
        CHECK(FAILED(load(file)));
        Word(file, 28, 1);
        Word(file, 128, DXGI_FORMAT_UNKNOWN);
        CHECK(FAILED(load(file)));
    }

    auto rgb = Header(2, 1, 2, 0);
    Word(rgb, 80, 0x40);
    Word(rgb, 88, 24);
    Word(rgb, 92, 255);
    Word(rgb, 96, 0xff00);
    Word(rgb, 100, 0xff0000);
    rgb.insert(rgb.end(), {1,2,3,4,5,6,7,8,9});
    rgb.insert(rgb.begin(), 0); // Unaligned VFS span.
    OK(image.Load(frames, rgb.data() + 1, rgb.size() - 1, UINT_MAX));
    CHECK(image.skippedMips == 1 && image.bytes == 4 && image.srv.Format == DXGI_FORMAT_R8G8B8A8_UNORM);
    const auto rgbDesc = image.texture.Get()->GetDesc();
    ComPtr<ID3D12Resource> expanded;
    OK(image.texture.Readback(frames, 0, &expanded));

    auto bgra = Header(2, 2, 1, 0);
    Word(bgra, 8, 0x100f);
    Word(bgra, 20, 12);
    Word(bgra, 80, 65);
    Word(bgra, 88, 32);
    Word(bgra, 92, 0xff0000);
    Word(bgra, 96, 0xff00);
    Word(bgra, 100, 0xff);
    Word(bgra, 104, 0xff000000);
    bgra.insert(bgra.end(), {1,2,3,4,5,6,7,8,0,0,0,0,9,10,11,12,13,14,15,16,0,0,0,0});
    CHECK(FAILED(load(bgra, 0, 1)));
    OK(load(bgra, UINT_MAX));
    CHECK(image.srv.Format == DXGI_FORMAT_B8G8R8A8_UNORM && image.srv.ViewDimension ==
        D3D12_SRV_DIMENSION_TEXTURE2D && !image.skippedMips && image.bytes == 16);
    ComPtr<ID3D12Resource> pixels;
    OK(image.texture.Readback(frames, 0, &pixels));
    OK(frames.Submit());
    OK(frames.WaitIdle());
    OK(device->GetDeviceRemovedReason());
    unsigned char result[16]{};
    OK(Texture::ReadPixels(expanded.Get(), rgbDesc, 0, result, 4, 4, 0));
    CHECK(result[0] == 7 && result[1] == 8 && result[2] == 9 && result[3] == 255);
    OK(Texture::ReadPixels(pixels.Get(), image.texture.Get()->GetDesc(), 0, result, sizeof(result), 8, 0));
    for (UINT i = 0; i < 16; ++i) CHECK(result[i] == i + 1);
    for (UINT i = 0; i < 18; ++i)
    {
        OK(Texture::ReadPixels(reads[i].Get(), desc, i, result, 8, 8, 0));
        for (UINT j = 0; j < 8; ++j) CHECK(result[j] == 10 * (i / 3) + i % 3 + 1);
    }
    std::puts("WARP DDS cube mip readback, BC arrays, padded BGRA and malformed inputs passed");
}
