#include "Views.h"
#include "Images.h"
#include "Encode.h"
#include <dxgi1_4.h>
#include <cstdio>
#include <future>
#include <d3dcompiler.h>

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

// Verify actual GPU decoding, including the shortened BC7 anchor index.
int CheckPixel(Recorder& rec, Image& image, UINT expected)
{
    auto* device = rec.Device();
    Views views(rec);
    ComPtr<ShaderResourceView> srv;
    OK(views.CreateShaderResourceView(&image, nullptr, &srv));
    OK(srv->Transition(rec, D3D12_RESOURCE_STATE_NON_PIXEL_SHADER_RESOURCE));
    D3D12_CPU_DESCRIPTOR_HANDLE cpu{};
    D3D12_GPU_DESCRIPTOR_HANDLE gpu{};
    OK(srv->Handle(rec, &cpu));
    OK(rec.Bindings().Table(D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV, &cpu, 1, &gpu));
    OK(rec.Bindings().Bind(rec.List()));
    D3D12_DESCRIPTOR_RANGE range{D3D12_DESCRIPTOR_RANGE_TYPE_SRV, 1, 0, 0, 0};
    D3D12_ROOT_PARAMETER params[2]{};
    params[0].ParameterType = D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;
    params[0].DescriptorTable = {1, &range};
    params[1].ParameterType = D3D12_ROOT_PARAMETER_TYPE_UAV;
    D3D12_ROOT_SIGNATURE_DESC desc{2, params, 0, nullptr, D3D12_ROOT_SIGNATURE_FLAG_NONE};
    ComPtr<ID3DBlob> root, code;
    OK(D3D12SerializeRootSignature(&desc, D3D_ROOT_SIGNATURE_VERSION_1, &root, nullptr));
    ComPtr<ID3D12RootSignature> signature;
    OK(device->CreateRootSignature(0, root->GetBufferPointer(), root->GetBufferSize(), IID_PPV_ARGS(&signature)));
    constexpr char shader[] = "Texture2D<float4> tex; RWByteAddressBuffer dst; "
                              "[numthreads(1,1,1)] void main(){dst.Store4(0,uint4(round(tex.Load(int3(0,0,0))*255)));}";
    OK(D3DCompile(shader, sizeof(shader) - 1, nullptr, nullptr, nullptr, "main", "cs_5_0", 0, 0, &code, nullptr));
    D3D12_COMPUTE_PIPELINE_STATE_DESC pipeline{};
    pipeline.pRootSignature = signature.Get();
    pipeline.CS = {code->GetBufferPointer(), code->GetBufferSize()};
    ComPtr<ID3D12PipelineState> state;
    OK(device->CreateComputePipelineState(&pipeline, IID_PPV_ARGS(&state)));
    D3D12_HEAP_PROPERTIES heap{};
    heap.Type = D3D12_HEAP_TYPE_DEFAULT;
    heap.CreationNodeMask = heap.VisibleNodeMask = 1;
    D3D12_RESOURCE_DESC buffer{D3D12_RESOURCE_DIMENSION_BUFFER,
                               0,
                               16,
                               1,
                               1,
                               1,
                               DXGI_FORMAT_UNKNOWN,
                               {1, 0},
                               D3D12_TEXTURE_LAYOUT_ROW_MAJOR,
                               D3D12_RESOURCE_FLAG_ALLOW_UNORDERED_ACCESS};
    ComPtr<ID3D12Resource> result, read;
    OK(device->CreateCommittedResource(&heap, D3D12_HEAP_FLAG_NONE, &buffer, D3D12_RESOURCE_STATE_UNORDERED_ACCESS,
                                       nullptr, IID_PPV_ARGS(&result)));
    heap.Type = D3D12_HEAP_TYPE_READBACK;
    buffer.Flags = D3D12_RESOURCE_FLAG_NONE;
    OK(device->CreateCommittedResource(&heap, D3D12_HEAP_FLAG_NONE, &buffer, D3D12_RESOURCE_STATE_COPY_DEST, nullptr,
                                       IID_PPV_ARGS(&read)));
    auto* list = rec.List();
    list->SetPipelineState(state.Get());
    list->SetComputeRootSignature(signature.Get());
    list->SetComputeRootDescriptorTable(0, gpu);
    list->SetComputeRootUnorderedAccessView(1, result->GetGPUVirtualAddress());
    list->Dispatch(1, 1, 1);
    D3D12_RESOURCE_BARRIER barrier{};
    barrier.Type = D3D12_RESOURCE_BARRIER_TYPE_TRANSITION;
    barrier.Transition = {result.Get(), 0, D3D12_RESOURCE_STATE_UNORDERED_ACCESS, D3D12_RESOURCE_STATE_COPY_SOURCE};
    list->ResourceBarrier(1, &barrier);
    list->CopyResource(read.Get(), result.Get());
    OK(rec.Submit(true));
    void* mapped{};
    OK(read->Map(0, nullptr, &mapped));
    const UINT shifts[]{16, 8, 0, 24};
    for (UINT i = 0; i < 4; ++i)
        CHECK(std::abs(int(static_cast<UINT*>(mapped)[i]) - int((expected >> shifts[i]) & 255)) <= 8);
    read->Unmap(0, nullptr);
    return 0;
}

int main()
{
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
    Images images;
    // Material files named .dds may contain a single PNG image. Ignore the DDS
    // LOD request and preserve channel bytes, including RGB under zero alpha.
    {
        const std::vector<UINT> expected{0xff123456, 0xff009dff, 0xfff01005, 0xff111111, 0xff000000, 0xffffffff};
        std::vector<unsigned char> disguised;
        OK(EncodeBitmap(expected.data(), 3, 2, Bitmap::Png, disguised));
        StagedImage staged;
        OK(staged.Assign(disguised.data(), disguised.size(), 3));
        CHECK(staged.desc.Width == 3 && staged.desc.Height == 2 && staged.desc.MipLevels == 1);
        CHECK(staged.desc.Format == DXGI_FORMAT_R8G8B8A8_UNORM && staged.skip == 0 && staged.bytes == 24);
        CHECK(FAILED(staged.Assign(disguised.data(), disguised.size() - 1, 0)));
        CHECK(FAILED(staged.Assign(disguised.data(), 8, 0)));
        ComPtr<Image> material;
        UINT64 bytes{};
        OK(images.LoadImmediate(resources, disguised.data(), disguised.size(), 3, bytes, &material));
        CHECK(bytes == staged.bytes);
        disguised.clear();
        std::vector<UINT> immediate;
        OK(ReadColor(rec, *material.Get(), true, 400, immediate));
        CHECK(immediate == expected);
        OK(images.Load(resources, staged, &material));
        std::vector<UINT> actual;
        OK(ReadColor(rec, *material.Get(), true, 400, actual));
        CHECK(actual == expected);

        constexpr unsigned char rgba[]{
            137,80,78,71,13,10,26,10,0,0,0,13,73,72,68,82,0,0,0,2,0,0,0,1,8,6,0,0,0,244,34,127,138,
            0,0,0,17,73,68,65,84,120,156,99,96,100,98,102,248,208,224,80,15,0,6,112,2,54,73,237,210,203,
            0,0,0,0,73,69,78,68,174,66,96,130};
        auto worker = std::async(std::launch::async, [&] { return staged.Assign(rgba, sizeof(rgba), 1); });
        OK(worker.get());
        OK(images.Load(resources, staged, &material));
        OK(ReadColor(rec, *material.Get(), true, 400, actual));
        CHECK(actual.size() == 2 && actual[0] == 0x00010203 && actual[1] == 0x7ff08040);
    }
    UINT pixels[64];
    for (auto& p : pixels)
        p = 0xffef2040;
    std::vector<unsigned char> file;
    OK(EncodeBitmap(pixels, 8, 8, Bitmap::Png, file));
    CHECK(file.size() > 8 && file[0] == 137 && file[1] == 'P');
    OK(EncodeBitmap(pixels, 8, 8, Bitmap::Jpeg, file));
    CHECK(file.size() > 2 && file[0] == 255 && file[1] == 216);
    OK(EncodeBitmap(pixels, 8, 8, Bitmap::Tga, file));
    CHECK(file.size() == 18 + 3 * 64 && file[18] == 64 && file[20] == 239);
    OK(rec.Begin());

    ComPtr<Image> image;
    for (auto format :
         {DXGI_FORMAT_BC1_UNORM, DXGI_FORMAT_BC3_UNORM, DXGI_FORMAT_BC7_UNORM, DXGI_FORMAT_R8G8B8A8_UNORM})
    {
        OK(rec.Begin());
        auto* list = rec.List();
        OK(EncodeDds(pixels, 8, 8, format, file));
        StagedImage staged;
        CHECK(FAILED(staged.Assign(file.data(), file.size() - 1, 0)));
        OK(staged.Assign(file.data(), file.size(), 1));
        CHECK(staged.desc.Format == format);
        ComPtr<Image> direct;
        UINT64 bytes{};
        CHECK(FAILED(images.LoadImmediate(resources, file.data(), file.size() - 1, 1, bytes, &direct)));
        CHECK(!direct);
        OK(images.LoadImmediate(resources, file.data(), file.size(), 1, bytes, &direct));
        CHECK(bytes == staged.bytes && direct->Native()->GetDesc().Width == staged.desc.Width);
        for (auto& byte : file) byte = 0;
        file.clear();
        auto worker = std::async(std::launch::async,
                                 [&] { return images.Load(resources, staged, image.ReleaseAndGetAddressOf()); });
        OK(worker.get());
        CHECK(rec.List() == list);
        CHECK(!CheckPixel(rec, *image.Get(), pixels[0]));
        OK(rec.Begin());
        CHECK(!CheckPixel(rec, *direct.Get(), pixels[0]));
        CHECK(image->Native()->GetDesc().Width == (format == DXGI_FORMAT_R8G8B8A8_UNORM ? 4u : 8u));
    }
    std::vector<UINT> result;
    OK(rec.Begin());
    OK(ReadColor(rec, *image.Get(), true, 400, result));
    CHECK(rec.List());
    CHECK(result.size() == 16 && result.front() == pixels[0]);
    pixels[9] = 0x44332211;
    D3D11_TEXTURE2D_DESC td{
        8, 8, 1, 1, DXGI_FORMAT_R8G8B8A8_UNORM, {1, 0}, D3D11_USAGE_DEFAULT, D3D11_BIND_SHADER_RESOURCE, 0, 0};
    OK(images.Rgba(resources, 8, 8, pixels, sizeof(pixels), &image));
    OK(ReadColor(rec, *image.Get(), true, 400, result));
    CHECK(result[9] == 0x44112233);
    td.MipLevels = 0;
    OK(PointMips(resources, td, pixels, 32, &image));
    ComPtr<ID3D12Resource> read;
    OK(rec.Begin());
    OK(image->Surface().Readback(rec.Frames(), 1, &read));
    OK(rec.Submit(true));
    UINT reduced[16]{};
    OK(dx12::native::Texture::ReadPixels(read.Get(), image->Native()->GetDesc(), 1, reduced, sizeof(reduced), 16, 0));
    CHECK(reduced[0] == pixels[9]);
    OK(device->GetDeviceRemovedReason());
    std::puts("Native image staging, worker uploads, capture formats and point mip chain passed");
}
