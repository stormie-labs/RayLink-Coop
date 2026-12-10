#include "Resources.h"
#include <d3dcompiler.h>
#include <dxgi1_4.h>
#include <cstdio>
#include <cstring>

using namespace dx12::scene;
using Microsoft::WRL::ComPtr;
#define CHECK(x) do { if (!(x)) { std::printf("failed %d: %s\n", __LINE__, #x); return 1; } } while (false)
#define OK(x) CHECK((x) == S_OK)

int main()
{
    ComPtr<IDXGIFactory4> factory;
    ComPtr<IDXGIAdapter> adapter;
    ComPtr<ID3D12Device> device;
    ComPtr<ID3D12CommandQueue> queue;
    OK(CreateDXGIFactory1(IID_PPV_ARGS(&factory)));
    OK(factory->EnumWarpAdapter(IID_PPV_ARGS(&adapter)));
    OK(D3D12CreateDevice(adapter.Get(), D3D_FEATURE_LEVEL_11_0, IID_PPV_ARGS(&device)));
    D3D12_COMMAND_QUEUE_DESC queueDesc{};
    OK(device->CreateCommandQueue(&queueDesc, IID_PPV_ARGS(&queue)));
    Recorder rec;
    OK(rec.Initialize(device.Get(), queue.Get(), 2));
    Resources resources(rec);
    ComPtr<Buffer> shadow;
    CHECK(FAILED(resources.CreateConstantShadow(0, &shadow)));
    CHECK(FAILED(resources.CreateConstantShadow(65552, &shadow)));
    OK(resources.CreateConstantShadow(272, &shadow));
    CHECK(!shadow->Native() && shadow->ConstantData()[271] == 0);
    D3D12_CONSTANT_BUFFER_VIEW_DESC view{};
    CHECK(!shadow->RecordedConstant(rec.List() ? rec.Generation() : 0, view));
    OK(rec.Begin());
    CHECK(!shadow->RecordedConstant(rec.List() ? rec.Generation() : 0, view));
    OK(shadow->ConstantView(rec, view));
    const auto first = view.BufferLocation;
    view = {};
    CHECK(shadow->RecordedConstant(rec.List() ? rec.Generation() : 0, view));
    CHECK(view.BufferLocation == first && view.SizeInBytes == 512);
    shadow->ConstantChanged();
    CHECK(!shadow->RecordedConstant(rec.List() ? rec.Generation() : 0, view));
    OK(shadow->ConstantView(rec, view));
    CHECK(view.BufferLocation != first);
    CHECK(shadow->RecordedConstant(rec.List() ? rec.Generation() : 0, view));
    OK(rec.Discard());
    CHECK(!shadow->RecordedConstant(rec.List() ? rec.Generation() : 0, view));
    OK(rec.Begin());
    CHECK(!shadow->RecordedConstant(rec.List() ? rec.Generation() : 0, view));
    OK(rec.Discard());
    return 0;
}
