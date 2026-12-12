#include "Pipelines.h"
#include "../OpaqueWork.h"
#include "../PipelineTimings.h"

#include <dxgi1_4.h>
#include <d3dcompiler.h>
#include <wrl/client.h>
#include <cstddef>
#include <cstdio>
#include <cstdarg>
#include <cstdlib>
#include <cstring>
#include <vector>

using Microsoft::WRL::ComPtr;
#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "failed line %d: %s\n", __LINE__, #x); std::exit(1); } } while (false)
#define OK(x) CHECK(SUCCEEDED(x))

static std::vector<BYTE> Shader(const char* source, const char* profile)
{
    ComPtr<ID3DBlob> code;
    OK(D3DCompile(source, std::strlen(source), nullptr, nullptr, nullptr, "main", profile, 0, 0, &code, nullptr));
    const auto* bytes = static_cast<const BYTE*>(code->GetBufferPointer());
    return { bytes, bytes + code->GetBufferSize() };
}

static ComPtr<ID3D12RootSignature> Root(ID3D12Device* device, D3D12_ROOT_SIGNATURE_FLAGS flags)
{
    D3D12_ROOT_SIGNATURE_DESC desc{};
    desc.Flags = flags;
    ComPtr<ID3DBlob> blob;
    OK(D3D12SerializeRootSignature(&desc, D3D_ROOT_SIGNATURE_VERSION_1, &blob, nullptr));
    ComPtr<ID3D12RootSignature> root;
    OK(device->CreateRootSignature(0, blob->GetBufferPointer(), blob->GetBufferSize(), IID_PPV_ARGS(&root)));
    return root;
}

static char report[1024];
static void Log(const char* fmt, ...)
{
    va_list args;
    va_start(args, fmt);
    const int size = std::vsnprintf(report, sizeof(report), fmt, args);
    va_end(args);
    CHECK(size > 0 && size_t(size) < sizeof(report));
}

int main()
{
    ComPtr<IDXGIFactory4> factory;
    ComPtr<IDXGIAdapter> warp;
    ComPtr<ID3D12Device> device;
    OK(CreateDXGIFactory1(IID_PPV_ARGS(&factory)));
    OK(factory->EnumWarpAdapter(IID_PPV_ARGS(&warp)));
    OK(D3D12CreateDevice(warp.Get(), D3D_FEATURE_LEVEL_11_0, IID_PPV_ARGS(&device)));

    dx12::native::Pipelines cache;
    ComPtr<ID3D12PipelineState> first, other;
    CHECK(FAILED(cache.Initialize(nullptr)));
    CHECK(FAILED(cache.Compute({}, &other)));
    OK(cache.Initialize(device.Get()));
    CHECK(FAILED(cache.Graphics({}, nullptr)));
    auto root = Root(device.Get(), D3D12_ROOT_SIGNATURE_FLAG_ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT);
    auto secondRoot = Root(device.Get(), D3D12_ROOT_SIGNATURE_FLAG_NONE);
    auto cs = Shader("[numthreads(1,1,1)] void main() {}", "cs_5_0");
    auto variant = Shader("[numthreads(2,1,1)] void main() {}", "cs_5_0");
    CHECK(variant.size() == cs.size());
    auto copy = cs;
    D3D12_COMPUTE_PIPELINE_STATE_DESC compute{};
    compute.pRootSignature = root.Get();
    compute.CS = { cs.data(), cs.size() };
    OK(cache.Compute(compute, &first));
    std::memcpy(cs.data(), variant.data(), cs.size());
    OK(cache.Compute(compute, other.ReleaseAndGetAddressOf()));
    CHECK(other.Get() != first.Get());
    compute.CS = { copy.data(), copy.size() };
    OK(cache.Compute(compute, other.ReleaseAndGetAddressOf()));
    CHECK(other.Get() == first.Get());
    compute.pRootSignature = secondRoot.Get();
    OK(cache.Compute(compute, other.ReleaseAndGetAddressOf()));
    CHECK(other.Get() != first.Get());

    auto vs = Shader("float4 main(float4 p:POSITION):SV_Position {return p;}", "vs_5_0");
    auto ps = Shader("float4 main():SV_Target {return 1;}", "ps_5_0");
    D3D12_INPUT_ELEMENT_DESC element{ "POSITION", 0, DXGI_FORMAT_R32G32B32A32_FLOAT, 0, 0,
        D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA, 0 };
    D3D12_GRAPHICS_PIPELINE_STATE_DESC draw{};
    draw.pRootSignature = root.Get();
    draw.VS = { vs.data(), vs.size() };
    draw.PS = { ps.data(), ps.size() };
    draw.InputLayout = { &element, 1 };
    for (auto& blend : draw.BlendState.RenderTarget)
    {
        blend.SrcBlend = blend.SrcBlendAlpha = D3D12_BLEND_ONE;
        blend.DestBlend = blend.DestBlendAlpha = D3D12_BLEND_ZERO;
        blend.BlendOp = blend.BlendOpAlpha = D3D12_BLEND_OP_ADD;
        blend.LogicOp = D3D12_LOGIC_OP_NOOP;
        blend.RenderTargetWriteMask = D3D12_COLOR_WRITE_ENABLE_ALL;
    }
    draw.DepthStencilState.DepthFunc = D3D12_COMPARISON_FUNC_ALWAYS;
    draw.DepthStencilState.FrontFace = { D3D12_STENCIL_OP_KEEP, D3D12_STENCIL_OP_KEEP,
        D3D12_STENCIL_OP_KEEP, D3D12_COMPARISON_FUNC_ALWAYS };
    draw.DepthStencilState.BackFace = draw.DepthStencilState.FrontFace;
    draw.RasterizerState.FillMode = D3D12_FILL_MODE_SOLID;
    draw.RasterizerState.CullMode = D3D12_CULL_MODE_NONE;
    draw.SampleMask = UINT_MAX;
    draw.PrimitiveTopologyType = D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;
    draw.NumRenderTargets = 1;
    draw.RTVFormats[0] = DXGI_FORMAT_R8G8B8A8_UNORM;
    draw.SampleDesc.Count = 1;
    dx12::opaque::Begin();
    OK(cache.Graphics(draw, first.ReleaseAndGetAddressOf()));

    char semantic[] = "POSITION";
    auto duplicate = element;
    duplicate.SemanticName = semantic;
    draw.InputLayout.pInputElementDescs = &duplicate;
    // Change only trailing padding in the target descriptor.
    auto& target = draw.BlendState.RenderTarget[0];
    constexpr size_t padding = offsetof(D3D12_RENDER_TARGET_BLEND_DESC, RenderTargetWriteMask) + sizeof(UINT8);
    std::memset(reinterpret_cast<BYTE*>(&target) + padding, 0xab, sizeof(target) - padding);
    OK(cache.Graphics(draw, other.ReleaseAndGetAddressOf()));
    CHECK(other.Get() == first.Get());

    const auto work = dx12::opaque::End();
    CHECK(work.creates == 1 && work.createNs == work.maxCreateNs);
    dx12::opaque::Begin();
    CHECK(dx12::opaque::End().creates == 0);

    const auto distinct = [&](const D3D12_GRAPHICS_PIPELINE_STATE_DESC& desc)
    {
        OK(cache.Graphics(desc, other.ReleaseAndGetAddressOf()));
        CHECK(other.Get() != first.Get());
    };
    duplicate.AlignedByteOffset = 16;
    distinct(draw);
    duplicate.AlignedByteOffset = 0;
    auto changed = draw;
    changed.RTVFormats[0] = DXGI_FORMAT_R16G16B16A16_FLOAT;
    distinct(changed);
    changed = draw;
    changed.SampleDesc.Count = 4;
    distinct(changed);
    changed = draw;
    changed.RasterizerState.CullMode = D3D12_CULL_MODE_BACK;
    distinct(changed);
    changed = draw;
    changed.BlendState.RenderTarget[0].RenderTargetWriteMask = D3D12_COLOR_WRITE_ENABLE_RED;
    distinct(changed);
    changed = draw;
    changed.DepthStencilState.DepthEnable = TRUE;
    changed.DepthStencilState.DepthFunc = D3D12_COMPARISON_FUNC_LESS;
    changed.DSVFormat = DXGI_FORMAT_D32_FLOAT;
    distinct(changed);

    changed = draw;
    changed.InputLayout.pInputElementDescs = nullptr;
    ID3D12PipelineState* invalid = first.Get();
    CHECK(FAILED(cache.Graphics(changed, &invalid)) && !invalid);
    changed = draw;
    semantic[0] = 'X';
    CHECK(FAILED(cache.Graphics(draw, &invalid)) && !invalid);
    semantic[0] = 'P';
    changed.VS = {};
    CHECK(FAILED(cache.Graphics(changed, &invalid)) && !invalid);
    OK(cache.Graphics(draw, other.ReleaseAndGetAddressOf()));
    CHECK(other.Get() == first.Get());
    const auto& stats = dx12::pipeline_time::stats;
    char timingFlag[2]{};
    const bool timing = GetEnvironmentVariableA("RAYLINK_DX12_SHADER_TIMINGS", timingFlag, 2) == 1 && timingFlag[0] == '1';
    CHECK(dx12::pipeline_time::enabled == timing);
    CHECK(stats.computeHits == unsigned(timing));
    CHECK(stats.compute.calls == (timing ? 3u : 0u));
    CHECK(stats.graphicsHits == (timing ? 2u : 0u));
    CHECK(stats.invalid == unsigned(timing));
    CHECK(stats.lookup.calls == (timing ? 16u : 0u));
    CHECK(stats.driverFailures == (timing ? 2u : 0u));
    CHECK(!timing || (stats.graphics.ms > 0 && FAILED(stats.lastFailure)));
    dx12::pipeline_time::Report(Log, 100);
    if (timing)
    {
        CHECK(std::strstr(report, "graphics_hits=2"));
        CHECK(std::strstr(report, "compute_hits=1 compute_create=3"));
        CHECK(std::strstr(report, "invalid_key=1 driver_failed=2"));
        CHECK(!stats.driverFailures && !stats.compute.calls);
    }
    else CHECK(!*report);
    *report = 0;
    dx12::pipeline_time::Report(Log, 103);
    CHECK(!*report);
    OK(cache.Initialize(device.Get()));
    distinct(draw);
    dx12::pipeline_time::Report(Log, 211);
    CHECK(bool(std::strstr(report, "frame=211 span=2")) == timing);
    ComPtr<ID3D12Device> owner;
    OK(first->GetDevice(IID_PPV_ARGS(&owner)));
    CHECK(owner.Get() == device.Get());
    std::puts("WARP graphics and compute pipeline cache passed");
}
