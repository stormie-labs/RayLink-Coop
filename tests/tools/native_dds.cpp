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

Bytes OddBlocks(UINT code, const Bytes& first, const Bytes& last)
{
    auto file = Header(5, 3, 1, code);
    file.insert(file.end(), first.begin(), first.end());
    file.insert(file.end(), last.begin(), last.end());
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
    const auto submission = frames.LastSubmission();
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
    const auto pixelDesc = image.texture.Get()->GetDesc();

    // Two horizontal blocks cover a 5x3 image. The visible column of the second block
    // must survive clipping with its own color and the format's alpha values.
    const Bytes red{0x00, 0xf8, 0, 0, 0, 0, 0, 0};
    const Bytes transparent{0, 0, 0, 0, 3, 3, 3, 3};
    const Bytes green{0xe0, 0x07, 0, 0, 0, 0, 0, 0};
    // The bottom-right block has just one visible column and three rows.
    // Reusing the conversion scratch for smaller mips must not overwrite earlier copies.
    auto corner = Header(5, 7, 3, 0x31545844);
    for (const auto* block : {&red, &red, &red, &green, &red, &green})
        corner.insert(corner.end(), block->begin(), block->end());
    CHECK(FAILED(image.Load(frames, corner.data(), corner.size() - 1)));
    OK(load(corner));
    const auto cornerDesc = image.texture.Description();
    CHECK(cornerDesc.MipLevels == 3 && image.bytes == (35 + 6 + 1) * 4);
    ComPtr<ID3D12Resource> cornerReads[3];
    for (UINT mip = 0; mip < 3; ++mip)
        OK(image.texture.Readback(frames, mip, &cornerReads[mip]));

    const auto withAlpha = [&](Bytes alpha)
    {
        alpha.insert(alpha.end(), green.begin(), green.end());
        return alpha;
    };
    const auto bc2 = withAlpha({0x0a, 0, 0x07, 0, 0x03, 0, 0x0f, 0});
    const auto bc3 = withAlpha({16, 200, 6, 0x70, 0, 0x01, 0, 0});
    const auto bc3High = withAlpha({240, 16, 2, 0, 0, 0, 0, 0});
    auto srgb = Extended(DXGI_FORMAT_BC3_UNORM_SRGB, 1, false);
    Word(srgb, 12, 3);
    Word(srgb, 16, 5);
    Word(srgb, 28, 1);
    srgb.insert(srgb.end(), bc3High.begin(), bc3High.end());
    srgb.insert(srgb.end(), bc3.begin(), bc3.end());
    struct OddCase
    {
        Bytes file;
        unsigned char edge[4];
        unsigned char interior[4];
        DXGI_FORMAT format = DXGI_FORMAT_R8G8B8A8_UNORM;
    };
    const OddCase odd[] = {
        {OddBlocks(0x31545844, red, transparent), {0, 0, 0, 0}, {255, 0, 0, 255}},
        {OddBlocks(0x33545844, bc2, bc2), {0, 255, 0, 170}, {0, 255, 0, 170}},
        {OddBlocks(0x35545844, bc3High, bc3), {0, 255, 0, 0}, {0, 255, 0, 208}},
        {srgb, {0, 255, 0, 0}, {0, 255, 0, 208}, DXGI_FORMAT_R8G8B8A8_UNORM_SRGB},
    };
    constexpr size_t oddCount = sizeof(odd) / sizeof(*odd);
    ComPtr<ID3D12Resource> oddReads[oddCount];
    D3D12_RESOURCE_DESC oddDescs[oddCount]{};
    for (size_t i = 0; i < oddCount; ++i)
    {
        auto& oddDesc = oddDescs[i];
        OK(image.Inspect(odd[i].file.data(), odd[i].file.size(), 8, oddDesc));
        CHECK(oddDesc.Width == 5 && oddDesc.Height == 3 && oddDesc.Format == odd[i].format);
        CHECK(image.bytes == 60 && image.skippedMips == 0);
        CHECK(FAILED(image.Load(frames, odd[i].file.data(), odd[i].file.size() - 1)));
        OK(load(odd[i].file, 8, 5));
        CHECK(image.srv.Format == odd[i].format);
        OK(image.texture.Readback(frames, 0, &oddReads[i]));
    }

    // Legacy RGB exporters can alias all three color masks to one luminance byte.
    auto luma = Header(2, 1, 1, 0);
    Word(luma, 8, 0x100f);
    Word(luma, 20, 4);
    Word(luma, 80, 0x41);
    Word(luma, 88, 16);
    for (auto offset : {92, 96, 100}) Word(luma, offset, 0xff);
    Word(luma, 104, 0xff00);
    luma.insert(luma.end(), {20, 240, 180, 33});
    CHECK(FAILED(image.Load(frames, luma.data(), luma.size() - 1)));
    OK(load(luma));
    const auto lumaDesc = image.texture.Description();
    CHECK(lumaDesc.Format == DXGI_FORMAT_R8G8_UNORM);
    CHECK(image.srv.Shader4ComponentMapping == D3D12_ENCODE_SHADER_4_COMPONENT_MAPPING(0, 0, 0, 1));
    ComPtr<ID3D12Resource> lumaRead;
    OK(image.texture.Readback(frames, 0, &lumaRead));
    Word(luma, 100, 0xf0);
    CHECK(FAILED(load(luma)));

    // A legacy block-compressed surface with a redundant volume flag has just one slice.
    auto single = Header(4, 4, 0, 0x33545844);
    Word(single, 8, 0x881007);
    Word(single, 20, 16);
    Word(single, 24, 1);
    Word(single, 112, 0x200000);
    single.insert(single.end(), bc2.begin(), bc2.end());
    OK(load(single));
    const auto singleDesc = image.texture.Description();
    CHECK(singleDesc.Dimension == D3D12_RESOURCE_DIMENSION_TEXTURE2D && singleDesc.Format == DXGI_FORMAT_BC2_UNORM);
    CHECK(image.srv.ViewDimension == D3D12_SRV_DIMENSION_TEXTURE2D && image.bytes == 16);
    ComPtr<ID3D12Resource> singleRead;
    OK(image.texture.Readback(frames, 0, &singleRead));
    Word(single, 24, 2);
    single.insert(single.end(), bc2.begin(), bc2.end());
    CHECK(FAILED(load(single)));

    auto volume = Extended(DXGI_FORMAT_R8_UNORM, 1, false);
    Word(volume, 12, 2);
    Word(volume, 16, 2);
    Word(volume, 24, 2);
    Word(volume, 28, 2);
    Word(volume, 112, 0x200000);
    Word(volume, 132, D3D12_RESOURCE_DIMENSION_TEXTURE3D);
    volume.insert(volume.end(), {3, 5, 7, 11, 13, 17, 19, 23, 29});
    CHECK(FAILED(image.Load(frames, volume.data(), volume.size() - 1)));
    OK(load(volume));
    const auto volumeDesc = image.texture.Description();
    CHECK(volumeDesc.Dimension == D3D12_RESOURCE_DIMENSION_TEXTURE3D &&
        volumeDesc.DepthOrArraySize == 2 && volumeDesc.MipLevels == 2);
    CHECK(image.srv.ViewDimension == D3D12_SRV_DIMENSION_TEXTURE3D && image.bytes == 9);
    ComPtr<ID3D12Resource> depthRead, smallRead;
    OK(image.texture.Readback(frames, 0, &depthRead));
    OK(load(volume, 1, 1));
    const auto smallDesc = image.texture.Description();
    CHECK(smallDesc.DepthOrArraySize == 1 && image.skippedMips == 1 && image.bytes == 1);
    OK(image.texture.Readback(frames, 0, &smallRead));
    Word(volume, 140, 2);
    CHECK(FAILED(load(volume)));

    auto legacyVolume = Header(2, 1, 1, 0);
    Word(legacyVolume, 24, 2);
    Word(legacyVolume, 80, 0x40);
    Word(legacyVolume, 88, 24);
    Word(legacyVolume, 92, 0xff);
    Word(legacyVolume, 96, 0xff00);
    Word(legacyVolume, 100, 0xff0000);
    Word(legacyVolume, 112, 0x200000);
    legacyVolume.insert(legacyVolume.end(), {8, 16, 24, 32, 40, 48, 56, 64, 72, 80, 88, 96});
    OK(load(legacyVolume));
    const auto legacyVolumeDesc = image.texture.Description();
    CHECK(legacyVolumeDesc.Format == DXGI_FORMAT_R8G8B8A8_UNORM && image.bytes == 16);
    ComPtr<ID3D12Resource> legacyRead;
    OK(image.texture.Readback(frames, 0, &legacyRead));

    auto lookup = Extended(DXGI_FORMAT_R8_UNORM, 1, false);
    Word(lookup, 12, 1);
    Word(lookup, 16, 3);
    Word(lookup, 28, 1);
    Word(lookup, 132, D3D12_RESOURCE_DIMENSION_TEXTURE1D);
    lookup.insert(lookup.end(), {24, 48, 96});
    OK(load(lookup));
    const auto lookupDesc = image.texture.Description();
    CHECK(lookupDesc.Dimension == D3D12_RESOURCE_DIMENSION_TEXTURE2D &&
        lookupDesc.Width == 3 && lookupDesc.Height == 1);
    ComPtr<ID3D12Resource> lookupRead;
    OK(image.texture.Readback(frames, 0, &lookupRead));

    CHECK(frames.LastSubmission() == submission);
    OK(frames.Submit());
    CHECK(frames.LastSubmission() == submission + 1);
    OK(frames.WaitIdle());
    OK(device->GetDeviceRemovedReason());
    for (UINT mip = 0; mip < 3; ++mip)
    {
        const UINT width = 5u >> mip;
        const UINT height = 7u >> mip;
        unsigned char rgba[5 * 7 * 4]{};
        OK(Texture::ReadPixels(cornerReads[mip].Get(), cornerDesc, mip, rgba, sizeof(rgba), width * 4, 0));
        for (UINT y = 0; y < height; ++y)
            for (UINT x = 0; x < width; ++x)
            {
                const auto* pixel = rgba + (y * width + x) * 4;
                const bool isGreen = mip == 2 || (x == 4 && y >= 4);
                CHECK(pixel[0] == (isGreen ? 0 : 255) && pixel[1] == (isGreen ? 255 : 0));
                CHECK(pixel[2] == 0 && pixel[3] == 255);
            }
    }
    unsigned char result[16]{};
    OK(Texture::ReadPixels(lumaRead.Get(), lumaDesc, 0, result, 4, 4, 0));
    CHECK(std::memcmp(result, luma.data() + 128, 4) == 0);
    OK(Texture::ReadPixels(singleRead.Get(), singleDesc, 0, result, 16, 16, 0));
    CHECK(std::memcmp(result, bc2.data(), 16) == 0);
    OK(Texture::ReadPixels(expanded.Get(), rgbDesc, 0, result, 4, 4, 0));
    CHECK(result[0] == 7 && result[1] == 8 && result[2] == 9 && result[3] == 255);
    OK(Texture::ReadPixels(pixels.Get(), pixelDesc, 0, result, sizeof(result), 8, 0));
    for (UINT i = 0; i < 16; ++i) CHECK(result[i] == i + 1);
    for (size_t i = 0; i < oddCount; ++i)
    {
        unsigned char unpacked[60]{};
        OK(Texture::ReadPixels(oddReads[i].Get(), oddDescs[i], 0, unpacked, sizeof(unpacked), 20, 0));
        CHECK(std::memcmp(unpacked, odd[i].interior, 4) == 0);
        CHECK(std::memcmp(unpacked + 16, odd[i].edge, 4) == 0);
        if (i == 1) CHECK(unpacked[39] == 119 && unpacked[59] == 51);
    }
    OK(Texture::ReadPixels(depthRead.Get(), volumeDesc, 0, result, 8, 2, 4));
    const unsigned char expectedDepth[] = {3, 5, 7, 11, 13, 17, 19, 23};
    CHECK(std::memcmp(result, expectedDepth, sizeof(expectedDepth)) == 0);
    OK(Texture::ReadPixels(smallRead.Get(), smallDesc, 0, result, 1, 0, 0));
    CHECK(result[0] == 29);
    OK(Texture::ReadPixels(legacyRead.Get(), legacyVolumeDesc, 0, result, 16, 0, 8));
    const unsigned char expectedLegacy[] = {8, 16, 24, 255, 32, 40, 48, 255, 56, 64, 72, 255, 80, 88, 96, 255};
    CHECK(std::memcmp(result, expectedLegacy, sizeof(expectedLegacy)) == 0);
    OK(Texture::ReadPixels(lookupRead.Get(), lookupDesc, 0, result, 3, 0, 0));
    CHECK(result[0] == 24 && result[1] == 48 && result[2] == 96);
    for (UINT i = 0; i < 18; ++i)
    {
        OK(Texture::ReadPixels(reads[i].Get(), desc, i, result, 8, 8, 0));
        for (UINT j = 0; j < 8; ++j) CHECK(result[j] == 10 * (i / 3) + i % 3 + 1);
    }
    std::puts("WARP DDS cube mips, BC arrays, odd BC textures, volumes, LUTs, padded BGRA and malformed inputs passed");
}
