#include "Draw.h"
#include "Bindings.h"
#include "Frames.h"
#include "Pipelines.h"
#include "Texture.h"
#include <dxgi1_4.h>
#include <d3dcompiler.h>
#include <cstdio>
#include <cstring>
#include <cstdlib>

using Microsoft::WRL::ComPtr;
using namespace dx12::native;
#define CHECK(x) do { if (!(x)) { std::printf("Failed line %d: %s\n", __LINE__, #x); return 1; } } while (false)
#define OK(x) do { const HRESULT result = (x); if (FAILED(result)) { std::printf("Failed line %d: %s (0x%08lX)\n", __LINE__, #x, static_cast<unsigned long>(result)); return 1; } } while (false)

static HRESULT Compile(const char* entry, const char* profile, ID3DBlob** blob)
{
    static const char shader[] = R"(
        Texture2D<float4> tex : register(t0);
        cbuffer Position : register(b0) { float z; }
        cbuffer Tint : register(b1) { float4 tint; }
        float4 vs(float2 p : POSITION) : SV_Position { return float4(p, z, 1); }
        float4 ps(float4 p : SV_Position) : SV_Target {
            float3 c = tex.Load(int3(int(p.x) / 2, 0, 0)).rgb;
            return float4(c * tint.rgb + float3(0, 0, tint.b), tint.a);
        }
    )";
    ComPtr<ID3DBlob> errors;
    HRESULT hr = D3DCompile(shader, sizeof(shader) - 1, nullptr, nullptr, nullptr,
        entry, profile, 0, 0, blob, &errors);
    if (errors) std::puts(static_cast<const char*>(errors->GetBufferPointer()));
    return hr;
}

int main(int argc, char** argv)
{
    const bool hardware = argc == 2 && std::strcmp(argv[1], "--hardware") == 0;
    CHECK(argc == 1 || hardware);
    ComPtr<IDXGIFactory4> factory;
    ComPtr<IDXGIAdapter1> adapter;
    OK(CreateDXGIFactory1(IID_PPV_ARGS(&factory)));
    if (!hardware) { OK(factory->EnumWarpAdapter(IID_PPV_ARGS(&adapter))); }
    else
    {
        for (UINT i = 0; ; ++i)
        {
            OK(factory->EnumAdapters1(i, adapter.ReleaseAndGetAddressOf()));
            DXGI_ADAPTER_DESC1 info{};
            OK(adapter->GetDesc1(&info));
            if (!(info.Flags & DXGI_ADAPTER_FLAG_SOFTWARE) &&
                SUCCEEDED(D3D12CreateDevice(adapter.Get(), D3D_FEATURE_LEVEL_11_0, __uuidof(ID3D12Device), nullptr))) break;
        }
    }
    DXGI_ADAPTER_DESC1 selected{};
    OK(adapter->GetDesc1(&selected));
    std::printf("Adapter: %ls\n", selected.Description);
    ComPtr<ID3D12Device> device;
    OK(D3D12CreateDevice(adapter.Get(), D3D_FEATURE_LEVEL_11_0, IID_PPV_ARGS(&device)));
    ComPtr<ID3D12CommandQueue> queue;
    D3D12_COMMAND_QUEUE_DESC q{};
    OK(device->CreateCommandQueue(&q, IID_PPV_ARGS(&queue)));
    Bindings bindings;
    Pipelines pipelines;
    Frames frames;
    OK(bindings.Initialize(device.Get()));
    OK(pipelines.Initialize(device.Get()));
    OK(frames.Initialize(device.Get(), queue.Get(), 2));
    OK(frames.Begin(0));
    auto* list = frames.List();

    constexpr auto rgba = DXGI_FORMAT_R8G8B8A8_UNORM;
    D3D12_RESOURCE_DESC image{D3D12_RESOURCE_DIMENSION_TEXTURE2D, 0, 4, 2, 1, 1, rgba,
        {1, 0}, D3D12_TEXTURE_LAYOUT_UNKNOWN, D3D12_RESOURCE_FLAG_ALLOW_RENDER_TARGET};
    Texture color, depth, pattern;
    OK(color.Create(device.Get(), image, D3D12_RESOURCE_STATE_RENDER_TARGET));
    image.Format = DXGI_FORMAT_D32_FLOAT;
    image.Flags = D3D12_RESOURCE_FLAG_ALLOW_DEPTH_STENCIL;
    OK(depth.Create(device.Get(), image, D3D12_RESOURCE_STATE_DEPTH_WRITE));
    image.Format = rgba;
    image.Flags = D3D12_RESOURCE_FLAG_NONE;
    image.Width = 2;
    image.Height = 1;
    OK(pattern.Create(device.Get(), image, D3D12_RESOURCE_STATE_COMMON));
    const unsigned char texels[] = {255,0,0,255, 0,255,0,255};
    ComPtr<ID3D12Resource> upload, read;
    OK(pattern.Upload(frames, 0, texels, sizeof(texels), 8, 0, &upload));
    OK(frames.KeepAlive(upload.Get()));
    upload.Reset();
    OK(pattern.Transition(frames, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE));

    ComPtr<ID3D12DescriptorHeap> views[3];
    const D3D12_DESCRIPTOR_HEAP_TYPE types[] = {D3D12_DESCRIPTOR_HEAP_TYPE_RTV,
        D3D12_DESCRIPTOR_HEAP_TYPE_DSV, D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV};
    for (UINT i = 0; i < 3; ++i)
    {
        const D3D12_DESCRIPTOR_HEAP_DESC desc{types[i], 1, D3D12_DESCRIPTOR_HEAP_FLAG_NONE, 0};
        OK(device->CreateDescriptorHeap(&desc, IID_PPV_ARGS(&views[i])));
    }
    const auto rtv = views[0]->GetCPUDescriptorHandleForHeapStart();
    const auto dsv = views[1]->GetCPUDescriptorHandleForHeapStart();
    const auto srv = views[2]->GetCPUDescriptorHandleForHeapStart();
    device->CreateRenderTargetView(color.Get(), nullptr, rtv);
    device->CreateDepthStencilView(depth.Get(), nullptr, dsv);
    device->CreateShaderResourceView(pattern.Get(), nullptr, srv);
    const float black[4]{};
    list->ClearRenderTargetView(rtv, black, 0, nullptr);
    list->ClearDepthStencilView(dsv, D3D12_CLEAR_FLAG_DEPTH, 1, 0, 0, nullptr);

    D3D12_DESCRIPTOR_RANGE range{D3D12_DESCRIPTOR_RANGE_TYPE_SRV, 1, 0, 0, 0};
    D3D12_ROOT_PARAMETER params[3]{};
    params[0].ParameterType = D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;
    params[0].DescriptorTable = {1, &range};
    params[1].ParameterType = D3D12_ROOT_PARAMETER_TYPE_32BIT_CONSTANTS;
    params[1].Constants = {0, 0, 1};
    params[2].ParameterType = D3D12_ROOT_PARAMETER_TYPE_CBV;
    params[2].Descriptor = {1, 0};
    D3D12_ROOT_SIGNATURE_DESC signature{3, params, 0, nullptr,
        D3D12_ROOT_SIGNATURE_FLAG_ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT};
    ComPtr<ID3DBlob> serialized, vs, ps;
    OK(D3D12SerializeRootSignature(&signature, D3D_ROOT_SIGNATURE_VERSION_1, &serialized, nullptr));
    ComPtr<ID3D12RootSignature> root;
    OK(device->CreateRootSignature(0, serialized->GetBufferPointer(), serialized->GetBufferSize(), IID_PPV_ARGS(&root)));
    OK(Compile("vs", "vs_5_0", &vs));
    OK(Compile("ps", "ps_5_0", &ps));
    const D3D12_INPUT_ELEMENT_DESC input{"POSITION", 0, DXGI_FORMAT_R32G32_FLOAT, 0, 0,
        D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA, 0};
    D3D12_GRAPHICS_PIPELINE_STATE_DESC pso{};
    pso.pRootSignature = root.Get();
    pso.VS = {vs->GetBufferPointer(), vs->GetBufferSize()};
    pso.PS = {ps->GetBufferPointer(), ps->GetBufferSize()};
    pso.InputLayout = {&input, 1};
    pso.PrimitiveTopologyType = D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;
    pso.RasterizerState.FillMode = D3D12_FILL_MODE_SOLID;
    pso.RasterizerState.CullMode = D3D12_CULL_MODE_NONE;
    pso.RasterizerState.DepthClipEnable = TRUE;
    pso.SampleMask = UINT_MAX;
    pso.SampleDesc.Count = 1;
    pso.NumRenderTargets = 1;
    pso.RTVFormats[0] = rgba;
    pso.DSVFormat = DXGI_FORMAT_D32_FLOAT;
    pso.DepthStencilState.DepthEnable = TRUE;
    pso.DepthStencilState.DepthWriteMask = D3D12_DEPTH_WRITE_MASK_ALL;
    pso.DepthStencilState.DepthFunc = D3D12_COMPARISON_FUNC_LESS;
    const D3D12_DEPTH_STENCILOP_DESC keep{D3D12_STENCIL_OP_KEEP, D3D12_STENCIL_OP_KEEP,
        D3D12_STENCIL_OP_KEEP, D3D12_COMPARISON_FUNC_ALWAYS};
    pso.DepthStencilState.FrontFace = pso.DepthStencilState.BackFace = keep;
    auto& blend = pso.BlendState.RenderTarget[0];
    blend = {FALSE, FALSE, D3D12_BLEND_SRC_ALPHA, D3D12_BLEND_INV_SRC_ALPHA, D3D12_BLEND_OP_ADD,
        D3D12_BLEND_ONE, D3D12_BLEND_ZERO, D3D12_BLEND_OP_ADD, D3D12_LOGIC_OP_NOOP, D3D12_COLOR_WRITE_ENABLE_ALL};
    Draw world, overlay;
    OK(world.Prepare(pipelines, pso));
    blend.BlendEnable = TRUE;
    pso.DepthStencilState.DepthEnable = FALSE;
    pso.DepthStencilState.DepthWriteMask = D3D12_DEPTH_WRITE_MASK_ZERO;
    pso.DSVFormat = DXGI_FORMAT_UNKNOWN;
    OK(overlay.Prepare(pipelines, pso));

    const float vertices[] = {-1,-1, -1,1, 1,1, 1,-1};
    const unsigned short indices[] = {0,1,2, 0,2,3};
    D3D12_VERTEX_BUFFER_VIEW vb{0, sizeof(vertices), 2 * sizeof(float)};
    IndexedDraw draw{};
    OK(bindings.Upload(vertices, sizeof(vertices), 4, &vb.BufferLocation));
    draw.vertices = &vb;
    draw.vertexCount = 1;
    draw.indices = {0, sizeof(indices), DXGI_FORMAT_R16_UINT};
    OK(bindings.Upload(indices, sizeof(indices), 2, &draw.indices.BufferLocation));
    draw.indexCount = 6;
    draw.viewport = {0,0,4,2,0,1};
    draw.scissor = {0,0,4,2};
    draw.targets = &rtv;
    draw.targetCount = 1;
    draw.depth = &dsv;
    IUnknown* retained[] = {color.Get(), depth.Get(), pattern.Get()};
    draw.resources = retained;
    draw.resourceCount = 3;
    RootTable table{};
    OK(bindings.Table(types[2], &srv, 1, &table.handle));
    draw.tables = &table;
    draw.tableCount = 1;
    float z = 0.25f;
    RootConstants constants{1, 0, 1, &z};
    RootCBV tint{2, 0};
    draw.constants = &constants;
    draw.constantCount = 1;
    draw.cbvs = &tint;
    draw.cbvCount = 1;
    const float original[] = {1,1,0,1}, hidden[] = {0,0,0,1}, blue[] = {0,0,1,0.5f};
    OK(bindings.Upload(original, sizeof(original), 256, &tint.address));
    OK(world.Record(frames, bindings, draw));
    z = 0.75f;
    OK(bindings.Upload(hidden, sizeof(hidden), 256, &tint.address));
    OK(world.Record(frames, bindings, draw));
    draw.depth = nullptr;
    draw.scissor.left = 3;
    OK(bindings.Upload(blue, sizeof(blue), 256, &tint.address));
    OK(overlay.Record(frames, bindings, draw));
    pattern = Texture{};
    OK(color.Readback(frames, 0, &read));
    OK(frames.Submit());
    OK(frames.WaitIdle());
    OK(device->GetDeviceRemovedReason());
    unsigned char pixels[32]{};
    OK(Texture::ReadPixels(read.Get(), color.Get()->GetDesc(), 0, pixels, sizeof(pixels), 16, 0));
    for (UINT y = 0; y < 2; ++y)
        for (UINT x = 0; x < 4; ++x)
        {
            const auto* pixel = pixels + y * 16 + x * 4;
            CHECK(pixel[0] == (x < 2 ? 255 : 0));
            CHECK(std::abs(int(pixel[1]) - (x < 2 ? 0 : x == 2 ? 255 : 128)) <= 1);
            CHECK(std::abs(int(pixel[2]) - (x == 3 ? 128 : 0)) <= 1);
        }
    std::printf("%s indexed texture, depth rejection and scissored alpha blend passed\n", hardware ? "Hardware" : "WARP");
}
