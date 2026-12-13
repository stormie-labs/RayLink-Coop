#include "Resources.h"
#include <dxgi1_4.h>
#include <d3d12sdklayers.h>
#include <cstdio>
#include <cstring>
#include <chrono>
#include <future>

using Microsoft::WRL::ComPtr;
using namespace dx12::scene;
#define CHECK(x) do { if (!(x)) { std::printf("Failed line %d: %s\n", __LINE__, #x); return 1; } } while (false)
#define OK(x) CHECK(SUCCEEDED(x))

static int BufferBarriers()
{
    using namespace dx12::scene;
    detail::BufferAccess access{};
    constexpr auto vertex = D3D12_RESOURCE_STATE_VERTEX_AND_CONSTANT_BUFFER;
    constexpr auto index = D3D12_RESOURCE_STATE_INDEX_BUFFER;
    constexpr auto copy = D3D12_RESOURCE_STATE_COPY_DEST;
    CHECK(!access.Change(vertex));
    CHECK(!access.Change(index));
    CHECK(!access.Change(vertex));
    CHECK(access.current == (vertex | index));
    CHECK(access.Change(copy));
    CHECK(access.current == copy);
    CHECK(!access.Change(copy));
    CHECK(access.Change(vertex));
    CHECK(access.Change(index)); // Explicit read states cannot accumulate by promotion.
    CHECK(!access.Change(index));
    access.Begin(true);
    CHECK(access.current == D3D12_RESOURCE_STATE_GENERIC_READ && !access.promotable);
    CHECK(!access.Change(vertex) && !access.Change(index));
    CHECK(access.current == D3D12_RESOURCE_STATE_GENERIC_READ);
    access.Begin(false); // New execution or discarded list for a default heap.
    CHECK(access.current == D3D12_RESOURCE_STATE_COMMON && access.promotable);
    CHECK(!access.Change(D3D12_RESOURCE_STATE_COPY_SOURCE));
    CHECK(access.Change(D3D12_RESOURCE_STATE_UNORDERED_ACCESS));
    CHECK(access.Change(D3D12_RESOURCE_STATE_COMMON));
    CHECK(!access.Change(index));
    return 0;
}

static int Prefetch(Recorder& rec, Resources& r)
{
    const D3D11_BUFFER_DESC vb{16, D3D11_USAGE_DEFAULT, D3D11_BIND_VERTEX_BUFFER, 0, 0, 0};
    const D3D11_TEXTURE2D_DESC td{2, 2, 1, 1, DXGI_FORMAT_R32_UINT, {1,0},
        D3D11_USAGE_IMMUTABLE, D3D11_BIND_SHADER_RESOURCE, 0, 0};
    struct Model { ComPtr<Buffer> vertices; ComPtr<Image> image; };
    Model models[24];
    auto create = [&](UINT i) -> HRESULT
    {
        const UINT values[]{i + 1, i + 2, i + 3, i + 4};
        const D3D11_SUBRESOURCE_DATA data{values, 8, 16};
        HRESULT hr = r.CreateBuffer(&vb, &data, &models[i].vertices);
        return FAILED(hr) ? hr : r.CreateTexture2D(&td, &data, &models[i].image);
    };
    // A stalled GPU must not block publication of these first two uploads.
    // Release the gate even on a timeout so a regression cannot hang teardown.
    ComPtr<ID3D12Fence> gate;
    OK(rec.Device()->CreateFence(0, D3D12_FENCE_FLAG_NONE, IID_PPV_ARGS(&gate)));
    OK(rec.Queue()->Wait(gate.Get(), 1));
    auto initial = std::async(std::launch::async, create, 0u);
    const auto ready = initial.wait_for(std::chrono::seconds(5));
    OK(gate->Signal(1));
    CHECK(ready == std::future_status::ready);
    OK(initial.get());
    CHECK(!rec.List() && !rec.Generation());

    // Failure after one recorded mip must discard the upload and free the slot.
    auto broken = td;
    broken.MipLevels = 2;
    const UINT values[4]{};
    const D3D11_SUBRESOURCE_DATA levels[]{{values,8,16},{}};
    ComPtr<Image> rejected;
    CHECK(FAILED(r.CreateTexture2D(&broken, levels, &rejected)) && !rejected);
    CHECK(!rec.List() && !rec.Generation());

    // Keep rendering and abandoning scene lists while two model workers wrap
    // the upload slots. Publication must survive even a discarded scene batch.
    ComPtr<Image> target;
    auto render = td;
    render.Usage = D3D11_USAGE_DEFAULT;
    render.BindFlags = D3D11_BIND_RENDER_TARGET;
    OK(r.CreateTexture2D(&render, nullptr, &target));
    D3D12_DESCRIPTOR_HEAP_DESC hd{D3D12_DESCRIPTOR_HEAP_TYPE_RTV, 1, D3D12_DESCRIPTOR_HEAP_FLAG_NONE, 0};
    ComPtr<ID3D12DescriptorHeap> heap;
    OK(rec.Device()->CreateDescriptorHeap(&hd, IID_PPV_ARGS(&heap)));
    const auto handle = heap->GetCPUDescriptorHandleForHeapStart();
    rec.Device()->CreateRenderTargetView(target->Native(), nullptr, handle);
    auto worker = [&](UINT first) -> HRESULT
    {
        for (UINT i = first; i < ARRAYSIZE(models); i += 2)
        {
            const HRESULT hr = create(i);
            if (FAILED(hr)) return hr;
        }
        return S_OK;
    };
    OK(rec.Begin());
    auto a = std::async(std::launch::async, worker, 1u);
    auto b = std::async(std::launch::async, worker, 2u);
    for (UINT i = 0; i < 24; ++i)
    {
        OK(rec.Begin());
        OK(target->Surface().Transition(rec.Frames(), D3D12_RESOURCE_STATE_RENDER_TARGET));
        const float color[]{float(i), 0, 0, 0};
        rec.List()->ClearRenderTargetView(handle, color, 0, nullptr);
        OK((i & 1) ? rec.Discard() : rec.Submit(false));
    }
    OK(a.get());
    OK(b.get());
    ComPtr<Buffer> read;
    const D3D11_BUFFER_DESC staging{16, D3D11_USAGE_STAGING, 0, D3D11_CPU_ACCESS_READ, 0, 0};
    OK(r.CreateBuffer(&staging, nullptr, &read));
    for (UINT i = 0; i < ARRAYSIZE(models); ++i)
    {
        const UINT expected[]{i + 1, i + 2, i + 3, i + 4};
        OK(r.CopyResource(read.Get(), models[i].vertices.Get()));
        ComPtr<ID3D12Resource> pixels;
        auto& image = models[i].image->Surface();
        const auto desc = image.Get()->GetDesc();
        OK(image.Readback(rec.Frames(), 0, &pixels));
        models[i] = {};
        D3D11_MAPPED_SUBRESOURCE mapped{};
        OK(r.Map(read.Get(), 0, D3D11_MAP_READ, 0, &mapped));
        CHECK(!std::memcmp(mapped.pData, expected, sizeof(expected)));
        OK(r.Unmap(read.Get(), 0));
        UINT actual[4]{};
        OK(dx12::native::Texture::ReadPixels(pixels.Get(), desc, 0, actual, sizeof(actual), 8, 16));
        CHECK(!std::memcmp(actual, expected, sizeof(expected)));
    }
    return 0;
}

int main()
{
    ComPtr<ID3D12Debug> debug;
    if (SUCCEEDED(D3D12GetDebugInterface(IID_PPV_ARGS(&debug)))) debug->EnableDebugLayer();
    ComPtr<IDXGIFactory4> factory;
    ComPtr<IDXGIAdapter> adapter;
    ComPtr<ID3D12Device> device;
    OK(CreateDXGIFactory1(IID_PPV_ARGS(&factory)));
    OK(factory->EnumWarpAdapter(IID_PPV_ARGS(&adapter)));
    OK(D3D12CreateDevice(adapter.Get(), D3D_FEATURE_LEVEL_11_0, IID_PPV_ARGS(&device)));
    ComPtr<ID3D12CommandQueue> queue;
    D3D12_COMMAND_QUEUE_DESC q{};
    OK(device->CreateCommandQueue(&q, IID_PPV_ARGS(&queue)));
    Recorder rec;
    OK(rec.Initialize(device.Get(), queue.Get(), 2));
    Resources r(rec);
    CHECK(!BufferBarriers());
    CHECK(!Prefetch(rec, r));

    // A promoted read followed by an update and another read in one list
    // must preserve the contents seen by each copy.
    {
        const UINT first[]{1,2,3,4}, second[]{5,6,7,8};
        const D3D11_SUBRESOURCE_DATA initial{first,0,0};
        D3D11_BUFFER_DESC bd{16, D3D11_USAGE_DEFAULT, D3D11_BIND_VERTEX_BUFFER, 0, 0, 0};
        ComPtr<Buffer> source, a, b;
        OK(r.CreateBuffer(&bd, &initial, &source));
        bd = {16, D3D11_USAGE_STAGING, 0, D3D11_CPU_ACCESS_READ, 0, 0};
        OK(r.CreateBuffer(&bd, nullptr, &a));
        OK(r.CreateBuffer(&bd, nullptr, &b));
        OK(r.CopyResource(a.Get(), source.Get()));
        OK(r.UpdateSubresource(source.Get(), 0, nullptr, second, 0, 0));
        OK(r.CopyResource(b.Get(), source.Get()));
        OK(rec.Submit(true));
        D3D11_MAPPED_SUBRESOURCE m{};
        OK(r.Map(a.Get(), 0, D3D11_MAP_READ, 0, &m));
        CHECK(!std::memcmp(m.pData, first, sizeof(first)));
        OK(r.Unmap(a.Get(), 0));
        OK(r.Map(b.Get(), 0, D3D11_MAP_READ, 0, &m));
        CHECK(!std::memcmp(m.pData, second, sizeof(second)));
        OK(r.Unmap(b.Get(), 0));
    }

    for (UINT bind : {D3D11_BIND_VERTEX_BUFFER, D3D11_BIND_INDEX_BUFFER, D3D11_BIND_CONSTANT_BUFFER})
    {
        D3D11_BUFFER_DESC bd{16, D3D11_USAGE_DYNAMIC, bind, D3D11_CPU_ACCESS_WRITE, 0, 0};
        ComPtr<Buffer> stream, a, b;
        OK(r.CreateBuffer(&bd, nullptr, &stream));
        if (bind == D3D11_BIND_CONSTANT_BUFFER) CHECK(stream->Native()->GetDesc().Width == 256);
        const auto validStream = [](const Buffer* value) {
            return value->Address() == value->Native()->GetGPUVirtualAddress() &&
                value->AllocationSize() == value->Native()->GetDesc().Width;
        };
        CHECK(validStream(stream.Get()));
        bd = {16, D3D11_USAGE_STAGING, 0, D3D11_CPU_ACCESS_READ, 0, 0};
        OK(r.CreateBuffer(&bd, nullptr, &a));
        OK(r.CreateBuffer(&bd, nullptr, &b));
        D3D11_MAPPED_SUBRESOURCE m{};
        OK(r.Map(stream.Get(), 0, D3D11_MAP_WRITE_DISCARD, 0, &m));
        *static_cast<UINT*>(m.pData) = 11;
        OK(r.Unmap(stream.Get(), 0));
        const UINT64 first = stream->Generation();
        OK(r.Map(stream.Get(), 0, D3D11_MAP_WRITE_NO_OVERWRITE, 0, &m));
        static_cast<UINT*>(m.pData)[1] = 22;
        OK(r.Unmap(stream.Get(), 0));
        CHECK(stream->Generation() == first);
        OK(r.CopyResource(a.Get(), stream.Get()));
        OK(r.Map(stream.Get(), 0, D3D11_MAP_WRITE_DISCARD, 0, &m));
        CHECK(stream->Generation() != first);
        CHECK(validStream(stream.Get()));
        *static_cast<UINT*>(m.pData) = 33;
        OK(r.Unmap(stream.Get(), 0));
        OK(r.CopyResource(b.Get(), stream.Get()));
        stream.Reset();
        OK(rec.Submit(false));
        OK(r.Map(a.Get(), 0, D3D11_MAP_READ, 0, &m));
        CHECK(static_cast<UINT*>(m.pData)[0] == 11 && static_cast<UINT*>(m.pData)[1] == 22);
        OK(r.Unmap(a.Get(), 0));
        OK(r.Map(b.Get(), 0, D3D11_MAP_READ, 0, &m));
        CHECK(*static_cast<UINT*>(m.pData) == 33);
        OK(r.Unmap(b.Get(), 0));

        // Once the first allocation retires it can be reused after a capture.
        bd = {16, D3D11_USAGE_DYNAMIC, bind, D3D11_CPU_ACCESS_WRITE, 0, 0};
        OK(r.CreateBuffer(&bd, nullptr, &stream));
        const auto reusable = stream->Address();
        OK(stream->Transition(rec, D3D12_RESOURCE_STATE_COPY_SOURCE));
        CHECK(stream->Transition(rec, D3D12_RESOURCE_STATE_COPY_DEST) == E_INVALIDARG);
        OK(r.Map(stream.Get(), 0, D3D11_MAP_WRITE_DISCARD, 0, &m));
        OK(r.Unmap(stream.Get(), 0));
        OK(rec.Submit(true));
        ComPtr<Buffer> frozen;
        OK(stream->Capture(&frozen));
        const auto saved = stream->Address();
        CHECK(validStream(frozen.Get()) && frozen->Address() == saved && saved != reusable);
        OK(r.Map(stream.Get(), 0, D3D11_MAP_WRITE_DISCARD, 0, &m));
        OK(r.Unmap(stream.Get(), 0));
        CHECK(validStream(stream.Get()) && stream->Address() == reusable);
        CHECK(validStream(frozen.Get()) && frozen->Address() == saved);
    }

    D3D11_TEXTURE2D_DESC td{4, 4, 2, 2, DXGI_FORMAT_R8G8B8A8_UNORM, {1,0},
        D3D11_USAGE_DEFAULT, D3D11_BIND_SHADER_RESOURCE, 0, 0};
    ComPtr<Image> tex, stage;
    OK(r.CreateTexture2D(&td, nullptr, &tex));
    td.Usage = D3D11_USAGE_STAGING;
    td.BindFlags = 0;
    td.CPUAccessFlags = D3D11_CPU_ACCESS_READ | D3D11_CPU_ACCESS_WRITE;
    OK(r.CreateTexture2D(&td, nullptr, &stage));
    const UINT pixels[]{1,2,0,3,4};
    OK(r.UpdateSubresource(tex.Get(), 3, nullptr, pixels, 12, 0));
    CHECK(rec.List());
    D3D11_BOX box{1,1,0,2,2,1};
    OK(r.UpdateSubresource(tex.Get(), 3, &box, pixels, 4, 0));
    CHECK(FAILED(r.CopySubresourceRegion(stage.Get(), 0, 4, 2, 0, tex.Get(), 3, &box)));
    OK(r.CopySubresourceRegion(stage.Get(), 0, 1, 1, 0, tex.Get(), 3, nullptr));
    tex.Reset();
    D3D11_MAPPED_SUBRESOURCE map{};
    OK(r.Map(stage.Get(), 0, D3D11_MAP_READ_WRITE, 0, &map));
    auto* row = static_cast<BYTE*>(map.pData) + map.RowPitch;
    CHECK(reinterpret_cast<UINT*>(row)[2] == 2);
    CHECK(reinterpret_cast<UINT*>(row + map.RowPitch)[2] == 1);
    reinterpret_cast<UINT*>(row)[2] = 77;
    OK(r.Unmap(stage.Get(), 0));
    OK(r.Map(stage.Get(), 0, D3D11_MAP_READ, 0, &map));
    CHECK(reinterpret_cast<UINT*>(static_cast<BYTE*>(map.pData) + map.RowPitch)[2] == 77);
    OK(r.Unmap(stage.Get(), 0));
    CHECK(FAILED(r.Unmap(stage.Get(), 0)));
    CHECK(FAILED(r.Map(stage.Get(), 4, D3D11_MAP_READ, 0, &map)));

    // A discarded command list must not leak its transitions or writes into the next one.
    const UINT initial[]{5,6,7,8};
    D3D11_SUBRESOURCE_DATA init{initial,0,0};
    D3D11_BUFFER_DESC bd{16,D3D11_USAGE_DEFAULT,D3D11_BIND_VERTEX_BUFFER,0,0,0};
    ComPtr<Buffer> gpu, capture;
    OK(r.CreateBuffer(&bd, &init, &gpu));
    bd = {16,D3D11_USAGE_STAGING,0,D3D11_CPU_ACCESS_READ,0,0};
    OK(r.CreateBuffer(&bd, nullptr, &capture));
    OK(rec.Submit(false));
    D3D11_BOX middle{4,0,0,12,1,1};
    OK(r.UpdateSubresource(gpu.Get(), 0, &middle, pixels, 0, 0));
    OK(rec.Discard());
    OK(r.CopySubresourceRegion(capture.Get(), 0, 0, 0, 0, gpu.Get(), 0, &middle));
    OK(r.UpdateSubresource(gpu.Get(), 0, &middle, pixels, 0, 0));
    OK(r.CopySubresourceRegion(capture.Get(), 0, 8, 0, 0, gpu.Get(), 0, &middle));
    gpu.Reset();
    // Hold the submitted readback while a different list starts. A blocking
    // retry may retire the copy but must leave the new list open.
    ComPtr<ID3D12Fence> gate;
    OK(device->CreateFence(0, D3D12_FENCE_FLAG_NONE, IID_PPV_ARGS(&gate)));
    OK(queue->Wait(gate.Get(), 1));
    std::promise<void> retry;
    auto release = std::async(std::launch::async, [gate, canRelease = retry.get_future()] {
        canRelease.wait_for(std::chrono::seconds(5));
        Sleep(50);
        return gate->Signal(1);
    });
    CHECK(r.Map(capture.Get(), 0, D3D11_MAP_READ, D3D11_MAP_FLAG_DO_NOT_WAIT, &map) == DXGI_ERROR_WAS_STILL_DRAWING);
    CHECK(!map.pData);
    OK(rec.Begin());
    auto* const active = rec.List();
    const auto submitted = rec.Frames().LastSubmission();
    retry.set_value();
    OK(r.Map(capture.Get(), 0, D3D11_MAP_READ, 0, &map));
    OK(release.get());
    CHECK(active && rec.List() == active && rec.Frames().LastSubmission() == submitted);
    const UINT expected[]{6,7,1,2};
    CHECK(!std::memcmp(map.pData, expected, sizeof(expected)));
    OK(r.Unmap(capture.Get(), 0));

    D3D11_TEXTURE1D_DESC line{4,1,1,DXGI_FORMAT_R32_UINT,D3D11_USAGE_IMMUTABLE,D3D11_BIND_SHADER_RESOURCE,0,0};
    OK(r.CreateTexture1D(&line, &init, &tex));
    D3D11_RESOURCE_DIMENSION dimension{};
    tex->GetType(&dimension);
    CHECK(dimension == D3D11_RESOURCE_DIMENSION_TEXTURE1D);
    line.Usage = D3D11_USAGE_STAGING;
    line.BindFlags = 0;
    line.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
    OK(r.CreateTexture1D(&line, nullptr, &stage));
    OK(r.CopyResource(stage.Get(), tex.Get()));
    OK(r.Map(stage.Get(), 0, D3D11_MAP_READ, 0, &map));
    CHECK(!std::memcmp(map.pData, initial, sizeof(initial)));
    OK(r.Unmap(stage.Get(), 0));

    D3D11_TEXTURE3D_DESC volume{2,2,2,1,DXGI_FORMAT_R32_UINT,D3D11_USAGE_STAGING,0,D3D11_CPU_ACCESS_READ,0};
    const UINT slices[]{1,2,0,3,4,0,0,5,6,0,7,8};
    init = {slices,12,28};
    OK(r.CreateTexture3D(&volume, &init, &stage));
    OK(r.Map(stage.Get(), 0, D3D11_MAP_READ, 0, &map));
    CHECK(map.DepthPitch == 16 && map.RowPitch == 8);
    for (UINT i = 0; i < 8; ++i) CHECK(static_cast<UINT*>(map.pData)[i] == i + 1);
    OK(r.Unmap(stage.Get(), 0));
    CHECK(FAILED(r.UpdateSubresource(stage.Get(), 0, nullptr, slices, 12, 8)));

    td = {8,8,0,1,DXGI_FORMAT_BC1_UNORM,{1,0},D3D11_USAGE_STAGING,0,D3D11_CPU_ACCESS_READ,0};
    OK(r.CreateTexture2D(&td, nullptr, &stage));
    stage->GetDesc(&td);
    CHECK(td.MipLevels == 4);
    box = {4,4,0,8,8,1};
    OK(r.UpdateSubresource(stage.Get(), 0, &box, initial, 8, 0));
    box.left = 3;
    CHECK(FAILED(r.UpdateSubresource(stage.Get(), 0, &box, initial, 8, 0)));
    OK(r.Map(stage.Get(), 0, D3D11_MAP_READ, 0, &map));
    CHECK(!std::memcmp(static_cast<BYTE*>(map.pData) + map.RowPitch + 8, initial, 8));
    OK(r.Unmap(stage.Get(), 0));
    OK(r.UpdateSubresource(stage.Get(), 3, nullptr, initial, 8, 0));
    OK(r.Map(stage.Get(), 3, D3D11_MAP_READ, 0, &map));
    CHECK(!std::memcmp(map.pData, initial, 8));
    OK(r.Unmap(stage.Get(), 3));

    td = {3,2,1,1,DXGI_FORMAT_R8G8B8A8_UNORM,{1,0},D3D11_USAGE_DYNAMIC,
        D3D11_BIND_SHADER_RESOURCE,D3D11_CPU_ACCESS_WRITE,0};
    OK(r.CreateTexture2D(&td, nullptr, &tex));
    OK(r.Map(tex.Get(), 0, D3D11_MAP_WRITE_DISCARD, 0, &map));
    CHECK(map.RowPitch == 12);
    std::memset(map.pData, 42, 24);
    OK(r.Unmap(tex.Get(), 0));
    td.Usage = D3D11_USAGE_STAGING;
    td.BindFlags = 0;
    td.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
    OK(r.CreateTexture2D(&td, nullptr, &stage));
    OK(r.CopyResource(stage.Get(), tex.Get()));
    OK(r.Map(tex.Get(), 0, D3D11_MAP_WRITE_DISCARD, 0, &map));
    std::memset(map.pData, 17, 24);
    OK(r.Unmap(tex.Get(), 0));
    OK(r.Map(stage.Get(), 0, D3D11_MAP_READ, 0, &map));
    CHECK(static_cast<BYTE*>(map.pData)[23] == 42);
    OK(r.Unmap(stage.Get(), 0));

    td.SampleDesc.Count = 4;
    td.Usage = D3D11_USAGE_DEFAULT;
    td.BindFlags = D3D11_BIND_RENDER_TARGET;
    td.CPUAccessFlags = 0;
    OK(r.CreateTexture2D(&td, nullptr, &tex));
    D3D12_DESCRIPTOR_HEAP_DESC hd{D3D12_DESCRIPTOR_HEAP_TYPE_RTV,1,D3D12_DESCRIPTOR_HEAP_FLAG_NONE,0};
    ComPtr<ID3D12DescriptorHeap> heap;
    OK(device->CreateDescriptorHeap(&hd, IID_PPV_ARGS(&heap)));
    const auto handle = heap->GetCPUDescriptorHandleForHeapStart();
    device->CreateRenderTargetView(tex->Native(), nullptr, handle);
    OK(rec.Begin());
    OK(tex->Surface().Transition(rec.Frames(), D3D12_RESOURCE_STATE_RENDER_TARGET));
    const float red[]{1,0,0,1};
    rec.List()->ClearRenderTargetView(handle, red, 0, nullptr);
    CHECK(FAILED(r.ResolveSubresource(stage.Get(), 0, tex.Get(), 0, DXGI_FORMAT_R32_FLOAT)));
    OK(r.ResolveSubresource(stage.Get(), 0, tex.Get(), 0, td.Format));
    OK(r.Map(stage.Get(), 0, D3D11_MAP_READ, 0, &map));
    CHECK(*static_cast<UINT*>(map.pData) == 0xff0000ffu);
    OK(r.Unmap(stage.Get(), 0));

    dx12::native::Dds cube;
    const D3D12_RESOURCE_DESC cubeDesc{D3D12_RESOURCE_DIMENSION_TEXTURE2D,0,4,4,6,1,td.Format,{1,0},
        D3D12_TEXTURE_LAYOUT_UNKNOWN,D3D12_RESOURCE_FLAG_NONE};
    OK(cube.texture.Create(device.Get(), cubeDesc, D3D12_RESOURCE_STATE_COMMON));
    cube.srv.ViewDimension = D3D12_SRV_DIMENSION_TEXTURECUBE;
    cube.srv.Shader4ComponentMapping = D3D12_ENCODE_SHADER_4_COMPONENT_MAPPING(2,1,0,3);
    OK(r.Import(std::move(cube), &tex));
    tex->GetDesc(&td);
    CHECK(td.ArraySize == 6 && (td.MiscFlags & D3D11_RESOURCE_MISC_TEXTURECUBE));
    CHECK(tex->ComponentMapping() == cube.srv.Shader4ComponentMapping);
    CHECK(tex->Surface().IsInState(0, D3D12_RESOURCE_STATE_COMMON));

    OK(rec.Submit(true));
    OK(device->GetDeviceRemovedReason());
    if (debug)
    {
        ComPtr<ID3D12InfoQueue> info;
        OK(device.As(&info));
        D3D12_MESSAGE_SEVERITY severities[]{D3D12_MESSAGE_SEVERITY_ERROR, D3D12_MESSAGE_SEVERITY_CORRUPTION};
        D3D12_INFO_QUEUE_FILTER filter{};
        filter.AllowList.NumSeverities = 2;
        filter.AllowList.pSeverityList = severities;
        OK(info->PushRetrievalFilter(&filter));
        CHECK(!info->GetNumStoredMessagesAllowedByRetrievalFilter());
    }
    std::printf("WARP resource transfers passed (debug layer %s)\n", debug ? "on" : "unavailable");
}
