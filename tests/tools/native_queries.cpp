#include "Queries.h"
#include "Recorder.h"
#include <dxgi1_4.h>
#include <d3dcompiler.h>
#include <cstdio>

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
    D3D12_COMMAND_QUEUE_DESC desc{};
    OK(device->CreateCommandQueue(&desc, IID_PPV_ARGS(&queue)));
    Recorder rec;
    OK(rec.Initialize(device.Get(), queue.Get(), 2));
    Queries api(rec);
    auto create = [&](D3D11_QUERY type, Query** out) {
        const D3D11_QUERY_DESC query{type, 0};
        return api.CreateQuery(&query, out);
    };
    ComPtr<Query> count, predicate, event, time, interval;
    OK(create(D3D11_QUERY_OCCLUSION, &count));
    OK(create(D3D11_QUERY_OCCLUSION_PREDICATE, &predicate));
    OK(create(D3D11_QUERY_EVENT, &event));
    OK(create(D3D11_QUERY_TIMESTAMP, &time));
    OK(create(D3D11_QUERY_TIMESTAMP_DISJOINT, &interval));
    const UINT poll = D3D11_ASYNC_GETDATA_DONOTFLUSH;
    CHECK(FAILED(api.Begin(event.Get())));
    CHECK(FAILED(api.End(count.Get())));
    OK(api.Begin(count.Get()));
    CHECK(FAILED(api.Begin(count.Get())));
    OK(api.End(event.Get()));
    CHECK(rec.Submit(false) == E_PENDING && rec.List());
    CHECK(api.GetData(event.Get(), nullptr, 0, 0) == S_FALSE && rec.List());
    OK(api.End(count.Get()));
    UINT64 fragments = 77;
    CHECK(api.GetData(count.Get(), &fragments, sizeof fragments, poll) == S_FALSE);
    CHECK(fragments == 77 && rec.List() && !rec.Frames().LastSubmission());
    CHECK(FAILED(api.GetData(count.Get(), &fragments, sizeof(BOOL), poll)));
    CHECK(SUCCEEDED(api.GetData(count.Get(), nullptr, 0, 0)) && !rec.List());
    OK(rec.Submit(true));
    OK(api.GetData(count.Get(), &fragments, sizeof fragments, poll));
    CHECK(!fragments);
    BOOL done = FALSE;
    OK(api.GetData(event.Get(), &done, sizeof done, poll));
    CHECK(done);

    OK(api.Begin(count.Get()));
    OK(api.End(time.Get()));
    OK(rec.Discard());
    CHECK(api.GetData(count.Get(), nullptr, 0, 0) == E_ABORT);
    CHECK(api.GetData(time.Get(), nullptr, 0, poll) == E_ABORT);
    OK(rec.Begin());
    OK(rec.Submit(true));
    CHECK(api.GetData(time.Get(), nullptr, 0, poll) == E_ABORT);

    const char code[] = "float4 main(uint i:SV_VertexID):SV_Position {"
        "return float4(i==1?3:-1,i==2?3:-1,0,1);}";
    ComPtr<ID3DBlob> vs, ps, bytes;
    OK(D3DCompile(code, sizeof(code)-1, nullptr, nullptr, nullptr, "main", "vs_5_0", 0, 0, &vs, nullptr));
    const char color[] = "float4 main():SV_Target {return 1;}";
    OK(D3DCompile(color, sizeof(color)-1, nullptr, nullptr, nullptr, "main", "ps_5_0", 0, 0, &ps, nullptr));
    const D3D12_RESOURCE_DESC image{D3D12_RESOURCE_DIMENSION_TEXTURE2D, 0, 4, 4, 1, 1,
        DXGI_FORMAT_R8G8B8A8_UNORM, {1,0}, D3D12_TEXTURE_LAYOUT_UNKNOWN, D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET};
    D3D12_HEAP_PROPERTIES props{};
    props.Type = D3D12_HEAP_TYPE_DEFAULT;
    ComPtr<ID3D12Resource> target;
    OK(device->CreateCommittedResource(&props, D3D12_HEAP_FLAG_NONE, &image, D3D12_RESOURCE_STATE_RENDER_TARGET,
        nullptr, IID_PPV_ARGS(&target)));
    const D3D12_DESCRIPTOR_HEAP_DESC views{D3D12_DESCRIPTOR_HEAP_TYPE_RTV, 1, D3D12_DESCRIPTOR_HEAP_FLAG_NONE, 0};
    ComPtr<ID3D12DescriptorHeap> heap;
    OK(device->CreateDescriptorHeap(&views, IID_PPV_ARGS(&heap)));
    const auto rtv = heap->GetCPUDescriptorHandleForHeapStart();
    device->CreateRenderTargetView(target.Get(), nullptr, rtv);
    D3D12_ROOT_SIGNATURE_DESC signature{};
    OK(D3D12SerializeRootSignature(&signature, D3D_ROOT_SIGNATURE_VERSION_1, &bytes, nullptr));
    ComPtr<ID3D12RootSignature> root;
    OK(device->CreateRootSignature(0, bytes->GetBufferPointer(), bytes->GetBufferSize(), IID_PPV_ARGS(&root)));
    D3D12_GRAPHICS_PIPELINE_STATE_DESC draw{};
    draw.pRootSignature = root.Get();
    draw.VS = {vs->GetBufferPointer(), vs->GetBufferSize()};
    draw.PS = {ps->GetBufferPointer(), ps->GetBufferSize()};
    draw.NumRenderTargets = 1;
    draw.RTVFormats[0] = image.Format;
    draw.BlendState.RenderTarget[0].RenderTargetWriteMask = D3D12_COLOR_WRITE_ENABLE_ALL;
    draw.RasterizerState.FillMode = D3D12_FILL_MODE_SOLID;
    draw.RasterizerState.CullMode = D3D12_CULL_MODE_NONE;
    draw.SampleMask = UINT_MAX;
    draw.SampleDesc.Count = 1;
    draw.PrimitiveTopologyType = D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;
    ComPtr<ID3D12PipelineState> pso;
    OK(device->CreateGraphicsPipelineState(&draw, IID_PPV_ARGS(&pso)));
    OK(api.Begin(interval.Get()));
    OK(api.Begin(count.Get()));
    OK(api.Begin(predicate.Get()));
    auto* list = rec.List();
    list->OMSetRenderTargets(1, &rtv, FALSE, nullptr);
    list->SetGraphicsRootSignature(root.Get());
    list->SetPipelineState(pso.Get());
    const D3D12_VIEWPORT vp{0,0,4,4,0,1};
    const RECT rect{0,0,4,4};
    list->RSSetViewports(1, &vp);
    list->RSSetScissorRects(1, &rect);
    list->IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
    list->DrawInstanced(3, 1, 0, 0);
    OK(api.End(predicate.Get()));
    OK(api.End(count.Get()));
    OK(api.End(time.Get()));
    OK(api.End(interval.Get()));
    OK(rec.Submit(true));
    OK(api.GetData(count.Get(), &fragments, sizeof fragments, poll));
    CHECK(fragments == 16);
    BOOL visible = FALSE;
    OK(api.GetData(predicate.Get(), &visible, sizeof visible, poll));
    CHECK(visible);
    UINT64 ticks{};
    OK(api.GetData(time.Get(), &ticks, sizeof ticks, poll));
    D3D11_QUERY_DATA_TIMESTAMP_DISJOINT frequency{};
    OK(api.GetData(interval.Get(), &frequency, sizeof frequency, poll));
    CHECK(ticks && frequency.Frequency && !frequency.Disjoint);

    // Exercise the renderer's complete logical query pool across physical heap boundaries.
    std::vector<ComPtr<Query>> lights(1536);
    for (auto& light : lights)
    {
        OK(create(D3D11_QUERY_OCCLUSION, &light));
        OK(api.Begin(light.Get()));
        OK(api.End(light.Get()));
    }
    OK(rec.Submit(true));
    for (const auto& light : lights)
    {
        OK(api.GetData(light.Get(), &fragments, sizeof fragments, poll));
        CHECK(!fragments);
    }
    lights.clear();

    // Queue two writes to the same slot before the first can finish.
    ComPtr<ID3D12Fence> gate;
    OK(device->CreateFence(0, D3D12_FENCE_FLAG_NONE, IID_PPV_ARGS(&gate)));
    OK(queue->Wait(gate.Get(), 1));
    auto blocked = [&]() {
        for (unsigned i = 0; i < 2; ++i)
        {
            Queries shortLived(rec);
            const D3D11_QUERY_DESC stamp{D3D11_QUERY_TIMESTAMP, 0};
            ComPtr<Query> transient;
            OK(shortLived.CreateQuery(&stamp, &transient));
            CHECK(FAILED(api.End(transient.Get())));
            OK(shortLived.End(transient.Get()));
            OK(api.Begin(count.Get()));
            OK(api.End(count.Get()));
            OK(api.End(time.Get()));
            OK(rec.Submit(false));
            CHECK(api.GetData(count.Get(), nullptr, 0, poll) == S_FALSE);
        }
        time.Reset();
        return 0;
    };
    const int result = blocked();
    OK(gate->Signal(1));
    CHECK(result == 0);
    OK(rec.Submit(true));
    OK(api.GetData(count.Get(), &fragments, sizeof fragments, poll));
    CHECK(!fragments);
    {
        Recorder temporary;
        OK(temporary.Initialize(device.Get(), queue.Get(), 1));
        Queries local(temporary);
        const D3D11_QUERY_DESC query{D3D11_QUERY_OCCLUSION, 0};
        ComPtr<Query> active;
        OK(local.CreateQuery(&query, &active));
        OK(local.Begin(active.Get()));
        active.Reset();
        // Destruction cancels even a query whose last caller has gone away.
    }
    OK(device->GetDeviceRemovedReason());
    std::puts("WARP query coverage, cancellation, nonblocking polls and in-flight reuse passed");
}
