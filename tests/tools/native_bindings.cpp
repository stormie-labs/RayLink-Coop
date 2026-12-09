#include "Bindings.h"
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
    ComPtr<ID3D12CommandAllocator> allocator;
    ComPtr<ID3D12GraphicsCommandList> list;
    OK(device->CreateCommandAllocator(D3D12_COMMAND_LIST_TYPE_DIRECT, IID_PPV_ARGS(&allocator)));
    OK(device->CreateCommandList(0, D3D12_COMMAND_LIST_TYPE_DIRECT, allocator.Get(), nullptr, IID_PPV_ARGS(&list)));

    dx12::native::Bindings frame;
    CHECK(FAILED(frame.Bind(list.Get())));
    OK(frame.Initialize(device.Get()));
    OK(frame.Bind(list.Get()));
    const UINT value = 42;
    D3D12_GPU_VIRTUAL_ADDRESS first{}, cb{}, other{};
    OK(frame.Upload(&value, sizeof(value), 4, &first));
    OK(frame.Upload(&value, sizeof(value), 256, &cb));
    CHECK(first && cb >= first + sizeof(value) && cb % 256 == 0);
    CHECK(FAILED(frame.Upload(&value, sizeof(value), 3, &other)));
    CHECK(FAILED(frame.Upload(&value, SIZE_MAX, 256, &other)));
    std::vector<unsigned char> large(2 * 1024 * 1024, 7);
    OK(frame.Upload(large.data(), large.size(), 16, &other));
    CHECK(other && other != first && other != cb);
    const auto oversized = other;
    // The oversized page has 15 spare bytes. Prefer its hot tail, then fall
    // back to the first page when a full aligned constant no longer fits.
    D3D12_GPU_VIRTUAL_ADDRESS tail{}, fallback{}, end{};
    OK(frame.Upload(large.data(), 15, 1, &tail));
    CHECK(tail == other + large.size());
    OK(frame.Upload(&value, sizeof(value), 256, &fallback));
    CHECK(fallback == cb + 256);
    OK(frame.Upload(large.data(), 1024 * 1024 - 768, 1, &end));
    CHECK(end == fallback + 256);
    OK(frame.Upload(&value, sizeof(value), 256, &end));
    CHECK(end % 256 == 0 && (end < first || end >= first + 1024 * 1024));
    ComPtr<ID3D12DescriptorHeap> samplers, resources;
    D3D12_DESCRIPTOR_HEAP_DESC desc{};
    desc.Type = D3D12_DESCRIPTOR_HEAP_TYPE_SAMPLER;
    desc.NumDescriptors = 1;
    OK(device->CreateDescriptorHeap(&desc, IID_PPV_ARGS(&samplers)));
    const auto sampler = samplers->GetCPUDescriptorHandleForHeapStart();
    D3D12_SAMPLER_DESC settings{};
    settings.AddressU = settings.AddressV = settings.AddressW = D3D12_TEXTURE_ADDRESS_MODE_CLAMP;
    settings.ComparisonFunc = D3D12_COMPARISON_FUNC_ALWAYS;
    settings.MaxAnisotropy = 1;
    device->CreateSampler(&settings, sampler);
    desc.Type = D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV;
    OK(device->CreateDescriptorHeap(&desc, IID_PPV_ARGS(&resources)));
    const auto resource = resources->GetCPUDescriptorHandleForHeapStart();
    const D3D12_CONSTANT_BUFFER_VIEW_DESC view{cb, 256};
    device->CreateConstantBufferView(&view, resource);
    const D3D12_CPU_DESCRIPTOR_HANDLE pair[] = {resource, resource};
    D3D12_GPU_DESCRIPTOR_HANDLE a{}, b{}, s{}, reused{};
    OK(frame.Table(desc.Type, pair, 2, &a));
    // Reject a missing single source without reserving the next slot.
    const D3D12_CPU_DESCRIPTOR_HANDLE missing{};
    b = a;
    CHECK(frame.Table(desc.Type, &missing, 1, &b) == E_INVALIDARG && !b.ptr);
    OK(frame.Table(desc.Type, pair, 1, &b));
    CHECK(a.ptr && b.ptr == a.ptr + 2ull * device->GetDescriptorHandleIncrementSize(desc.Type));
    constexpr auto type = D3D12_DESCRIPTOR_HEAP_TYPE_SAMPLER;
    std::array<D3D12_CPU_DESCRIPTOR_HANDLE, 2048> full;
    full.fill(sampler);
    OK(frame.Table(type, full.data(), static_cast<UINT>(full.size()), &s));
    CHECK(frame.Table(type, &sampler, 1, &reused) == HRESULT_FROM_WIN32(ERROR_INSUFFICIENT_BUFFER));
    CHECK(FAILED(frame.Table(D3D12_DESCRIPTOR_HEAP_TYPE_RTV, pair, 1, &reused)));
    OK(frame.Table(desc.Type, pair, 1, &reused));
    const UINT stride = device->GetDescriptorHandleIncrementSize(desc.Type);
    const D3D12_CONSTANT_BUFFER_VIEW_DESC constants[] = {view, {}, {fallback, 256}};
    D3D12_GPU_DESCRIPTOR_HANDLE direct{};
    CHECK(frame.ConstantTable(constants, 3, nullptr) == E_POINTER);
    CHECK(frame.ConstantTable(nullptr, 3, &direct) == E_INVALIDARG);
    CHECK(frame.ConstantTable(constants, 0, &direct) == E_INVALIDARG);
    OK(frame.ConstantTable(constants, 3, &direct));
    CHECK(direct.ptr == reused.ptr + stride);
    OK(frame.Table(desc.Type, pair, 1, &reused));
    CHECK(reused.ptr == direct.ptr + 3ull * stride);
    std::vector<D3D12_CPU_DESCRIPTOR_HANDLE> rest(65536 - 9, resource);
    OK(frame.Table(desc.Type, rest.data(), static_cast<UINT>(rest.size()), &reused));
    CHECK(frame.ConstantTable(constants, 2, &direct) == HRESULT_FROM_WIN32(ERROR_INSUFFICIENT_BUFFER));
    CHECK(!direct.ptr && frame.HasResourceSlot());
    OK(frame.ConstantTable(constants, 1, &direct));
    CHECK(!frame.HasResourceSlot());
    CHECK(frame.Table(desc.Type, pair, 1, &reused) == HRESULT_FROM_WIN32(ERROR_INSUFFICIENT_BUFFER));
    OK(list->Close());
    // No commands were submitted. Both heaps and the upload pages can be reused immediately.
    frame.Reset();
    OK(frame.Upload(&value, sizeof(value), 4, &other));
    CHECK(other == first);
    OK(frame.Upload(large.data(), large.size(), 16, &tail));
    CHECK(tail == oversized);
    OK(frame.Table(type, &sampler, 1, &reused));
    CHECK(s.ptr && reused.ptr == s.ptr);
    OK(frame.Table(desc.Type, pair, 1, &reused));
    CHECK(reused.ptr == a.ptr);
    OK(frame.ConstantTable(constants, 3, &direct));
    CHECK(direct.ptr == a.ptr + stride);
    OK(device->GetDeviceRemovedReason());
    std::puts("WARP upload pages, descriptor tables, exhaustion and reuse passed");
}
