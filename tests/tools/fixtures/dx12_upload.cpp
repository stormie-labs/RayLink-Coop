#define NOMINMAX
#include <d3d11.h>
#include <d3d12.h>
#include <dxgi1_4.h>
#include <wrl/client.h>
#include <algorithm>
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <fstream>
#include <iterator>
#include <vector>
#include "squish.h"

using u8 = uint8_t;
using u16 = uint16_t;
using u32 = uint32_t;
#define _max std::max
#define _min std::min
template <class T> using xr_vector = std::vector<T>;
using Microsoft::WRL::ComPtr;
struct ID3DBaseTexture {};
struct ID3DTexture2D : ID3DBaseTexture {};
struct ID3DTexture3D : ID3DBaseTexture {};
#include "dx12DDS.h"
#include "validate_upload.inc"

struct UploadDevice
{
	ComPtr<ID3D12Device> warp;
	ID3DTexture2D texture;

	HRESULT CreateTexture3D(const D3D11_TEXTURE3D_DESC*, const D3D11_SUBRESOURCE_DATA*, ID3DTexture3D**)
	{
		return E_NOTIMPL;
	}

	HRESULT CreateTexture2D(const D3D11_TEXTURE2D_DESC* desc, const D3D11_SUBRESOURCE_DATA* data, ID3DTexture2D** out)
	{
		D3D12_RESOURCE_DESC gpu = {};
		gpu.Dimension = D3D12_RESOURCE_DIMENSION_TEXTURE2D;
		gpu.Width = desc->Width;
		gpu.Height = desc->Height;
		gpu.DepthOrArraySize = UINT16(desc->ArraySize);
		gpu.MipLevels = UINT16(desc->MipLevels);
		gpu.Format = desc->Format;
		gpu.SampleDesc = desc->SampleDesc;
		D3D12_HEAP_PROPERTIES heap = {};
		heap.Type = D3D12_HEAP_TYPE_DEFAULT;
		ComPtr<ID3D12Resource> resource;
		const HRESULT hr = warp->CreateCommittedResource(&heap, D3D12_HEAP_FLAG_NONE, &gpu,
			D3D12_RESOURCE_STATE_COMMON, nullptr, IID_PPV_ARGS(&resource));
		if (FAILED(hr))
			return hr;

		assert(gpu.Width == 64 && gpu.Height == 51 && gpu.Format == DXGI_FORMAT_R8G8B8A8_UNORM);
		assert(data->SysMemPitch == 64 * 4 && data->SysMemSlicePitch == 64 * 51 * 4);
		D3D12_PLACED_SUBRESOURCE_FOOTPRINT footprint;
		UINT rows;
		UINT64 row_bytes;
		warp->GetCopyableFootprints(&gpu, 0, 1, 0, &footprint, &rows, &row_bytes, nullptr);
		assert(FitsInitialTextureData(*data, row_bytes, rows, footprint.Footprint.Depth));
		const u8* pixels = static_cast<const u8*>(data->pSysMem);
		u32 transparent = 0, visible = 0, colored = 0;
		for (u32 i = 0; i < 64 * 51; ++i)
		{
			const u8* pixel = pixels + 4 * i;
			transparent += pixel[3] == 0;
			visible += pixel[3] != 0;
			colored += pixel[3] && (pixel[0] | pixel[1] | pixel[2]);
		}
		assert(transparent && visible && colored);
		printf("64x51 RGBA8: %u transparent, %u visible, %u colored pixels\n", transparent, visible, colored);
		*out = &texture;
		return S_OK;
	}
};

struct { UploadDevice* pDevice; } HW;
#include "dds_load.inc"

int wmain(int argc, wchar_t** argv)
{
	if (argc == 1)
	{
		int value = 0;
		assert(FitsInitialTextureData({ &value, 64, 1 }, 64, 4, 1));
		assert(!FitsInitialTextureData({ &value, 63, 512 }, 64, 4, 1));
		assert(!FitsInitialTextureData({ &value, 64, 255 }, 64, 4, 2));
		assert(FitsInitialTextureData({ &value, 64, 256 }, 64, 4, 2));
		return 0;
	}

	UploadDevice device;
	ComPtr<IDXGIFactory4> factory;
	ComPtr<IDXGIAdapter> adapter;
	assert(SUCCEEDED(CreateDXGIFactory1(IID_PPV_ARGS(&factory))));
	assert(SUCCEEDED(factory->EnumWarpAdapter(IID_PPV_ARGS(&adapter))));
	assert(SUCCEEDED(D3D12CreateDevice(adapter.Get(), D3D_FEATURE_LEVEL_11_0, IID_PPV_ARGS(&device.warp))));
	HW.pDevice = &device;
	for (int i = 1; i < argc; ++i)
	{
		std::ifstream file(argv[i], std::ios::binary);
		const std::vector<u8> dds((std::istreambuf_iterator<char>(file)), {});
		assert(!dds.empty());
		u32 mips = 0;
		int skipped = -1;
		assert(dds12::load(dds.data(), dds.size(), 8, false, mips, skipped) == &device.texture);
		assert(mips == 1 && skipped == 0);
		assert(!dds12::load(dds.data(), dds.size() - 1, 0, false, mips, skipped));
	}
}
