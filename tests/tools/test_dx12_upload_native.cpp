// Exercise native CBV snapshots with a real queue and GPU readback.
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
    CHECK(FAILED(shadow->ConstantView(rec, view)));
    OK(rec.Begin());
    OK(shadow->ConstantView(rec, view));
    OK(rec.Discard());

    const char shader[] = R"(
        cbuffer Values : register(b0) { uint4 value[32]; };
        RWByteAddressBuffer output : register(u0);
        [numthreads(1,1,1)] void main() {
            output.Store3(0, uint3(value[0].x, value[16].w, value[31].w));
        }
    )";
    ComPtr<ID3DBlob> cs, blob;
    OK(D3DCompile(shader, sizeof(shader)-1, nullptr, nullptr, nullptr, "main", "cs_5_0", 0, 0, &cs, nullptr));
    D3D12_ROOT_PARAMETER params[2]{};
    params[0].ParameterType = D3D12_ROOT_PARAMETER_TYPE_CBV;
    params[1].ParameterType = D3D12_ROOT_PARAMETER_TYPE_UAV;
    D3D12_ROOT_SIGNATURE_DESC signature{};
    signature.NumParameters = 2;
    signature.pParameters = params;
    OK(D3D12SerializeRootSignature(&signature, D3D_ROOT_SIGNATURE_VERSION_1, &blob, nullptr));
    ComPtr<ID3D12RootSignature> root;
    OK(device->CreateRootSignature(0, blob->GetBufferPointer(), blob->GetBufferSize(), IID_PPV_ARGS(&root)));
    D3D12_COMPUTE_PIPELINE_STATE_DESC pipeline{};
    pipeline.pRootSignature = root.Get();
    pipeline.CS = {cs->GetBufferPointer(), cs->GetBufferSize()};
    ComPtr<ID3D12PipelineState> pso;
    OK(rec.Pipelines().Compute(pipeline, &pso));

    constexpr UINT frames = 6, stride = 16, count = frames * 2, bytes = count * stride;
    D3D12_RESOURCE_DESC desc{D3D12_RESOURCE_DIMENSION_BUFFER, 0, bytes, 1, 1, 1, DXGI_FORMAT_UNKNOWN,
        {1,0}, D3D12_TEXTURE_LAYOUT_ROW_MAJOR, D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS};
    D3D12_HEAP_PROPERTIES heap{};
    heap.Type = D3D12_HEAP_TYPE_DEFAULT;
    ComPtr<ID3D12Resource> output, readback;
    OK(device->CreateCommittedResource(&heap, D3D12_HEAP_FLAG_NONE, &desc, D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
        nullptr, IID_PPV_ARGS(&output)));
    heap.Type = D3D12_HEAP_TYPE_READBACK;
    desc.Flags = D3D12_RESOURCE_FLAG_NONE;
    OK(device->CreateCommittedResource(&heap, D3D12_HEAP_FLAG_NONE, &desc, D3D12_RESOURCE_STATE_COPY_DEST,
        nullptr, IID_PPV_ARGS(&readback)));

    for (UINT frame = 0; frame < frames; ++frame)
    {
        OK(rec.Begin());
        auto* list = rec.List();
        list->SetPipelineState(pso.Get());
        list->SetComputeRootSignature(root.Get());
        UINT64 previous{};
        for (UINT change = 0; change < 2; ++change)
        {
            if (change)
            {
                const UINT next = frame + 1;
                std::memcpy(shadow->ConstantData(), &next, sizeof next);
                std::memcpy(shadow->ConstantData() + 268, &next, sizeof next);
                shadow->ConstantChanged();
            }
            OK(shadow->ConstantView(rec, view));
            CHECK(view.SizeInBytes == 512 && view.BufferLocation % 256 == 0 && view.BufferLocation != previous);
            previous = view.BufferLocation;
            OK(shadow->ConstantView(rec, view));
            CHECK(view.BufferLocation == previous);
            list->SetComputeRootConstantBufferView(0, previous);
            list->SetComputeRootUnorderedAccessView(1, output->GetGPUVirtualAddress() + (frame*2+change)*stride);
            list->Dispatch(1,1,1);
        }
        OK(rec.Submit(false));
    }
    shadow.Reset();
    OK(rec.Begin());
    D3D12_RESOURCE_BARRIER barrier{};
    barrier.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    barrier.Transition = {output.Get(), 0, D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_COPY_SOURCE};
    rec.List()->ResourceBarrier(1, &barrier);
    rec.List()->CopyResource(readback.Get(), output.Get());
    OK(rec.Submit(true));
    void* mapped = nullptr;
    const D3D12_RANGE read{0,bytes}, written{};
    OK(readback->Map(0, &read, &mapped));
    const auto* values = static_cast<const UINT*>(mapped);
    for (UINT i = 0; i < count; ++i)
    {
        const UINT expected = (i+1)/2;
        CHECK(values[4*i] == expected && values[4*i+1] == expected && values[4*i+2] == 0);
    }
    readback->Unmap(0, &written);
    OK(device->GetDeviceRemovedReason());
    std::puts("Native CBV reuse, immutable updates, page retirement and zero padding passed");
}
