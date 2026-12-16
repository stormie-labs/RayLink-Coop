"""Pipelines created in earlier runs are created again on a background thread before the frame asks for them.

The owner's complaint: DX12 frame times spike when the camera turns. Pipelines.cpp created every pipeline inside the
frame that first drew it and kept them only in memory. Now each pipeline the frame creates goes to a per-machine store
(the root signature, the shader containers, the description in the key format and the driver's cached blob); the next
run's store worker creates them again at device creation and the frame takes them on first use.

These tests read the key back into a description, run the store through the real Pipelines on WARP across three
lifetimes (a damaged, truncated or foreign file falls back to a normal create and is written anew), and read the code
for the frame path: an existing pipeline is found without a lock, and nothing in the frame waits for the worker."""
import os
import re
import subprocess

from native_slice import ROOT, build, code, definition

DX12 = ROOT / "engine/src/Layers/xrRenderDX12"
NATIVE = DX12 / "Native"
PIPELINES = NATIVE / "Pipelines.cpp"
LIBS = ["d3d12.lib", "dxgi.lib", "d3dcompiler.lib"]


def run(work, name, source, sources=(), flags="", env=None):
    unit = work / f"{name}.cpp"
    unit.write_text(source, encoding="utf-8")
    exe = build(work, "cl /nologo /EHsc /std:c++17 /W4 /WX " + flags, [unit, *sources], work / f"{name}.exe",
                [NATIVE, DX12], libs=LIBS)
    done = subprocess.run([exe], cwd=work, capture_output=True, text=True, timeout=180,
                          env=dict(os.environ, **(env or {})))
    assert done.returncode == 0, done.stdout + done.stderr
    return dict(line.split("=", 1) for line in done.stdout.splitlines() if "=" in line), done.stdout


def test_a_key_reads_back_into_the_same_description(work):
    helpers = definition(NATIVE, "namespace\n    {\n        using Bytes")
    values, out = run(work, "keys", ROUND_TRIP.replace("@helpers@", helpers))
    assert values["graphics_equal"] == "1" and values["compute_equal"] == "1", out
    assert values["shape_matches"] == "1" and values["stages_point_into_key"] == "1", out
    # every shorter prefix is refused, and no flipped byte crashes the reader
    assert values["prefixes_refused"] == values["prefixes"], out
    assert int(values["flips"]) > 1000, out


def test_the_store_warms_the_next_run_and_survives_damage(work):
    values, out = run(work, "store", STORE, [PIPELINES], env={"RAYLINK_DX12_SHADER_TIMINGS": "1"})
    # first run: the frame creates both pipelines; the worker writes them when the cache ends
    assert values["first_created"] == "2" and values["first_records"] == "2", out
    # second run: both created ahead, with the driver's cached blobs, and found by the frame without creating
    assert values["second_warm_created"] == "2" and values["second_failed"] == "0", out
    assert values["second_frame_creates"] == "0" and values["second_store_hits"] == "2", out
    assert values["readonly_hits"] == "2" and values["readonly_unchanged"] == "1", out
    # a damaged record ends the readable prefix; the store is written anew and the frame still gets its pipelines
    assert values["damaged_ok"] == "1" and values["damaged_rewritten_whole"] == "1", out
    # a refused cached blob falls back to a plain create and the store is rewritten with this run's blobs
    assert int(values["stale_refused_blobs"]) >= 1 and values["stale_warm_created"] == "2", out
    assert values["stale_rewritten_whole"] == "1", out
    # a truncated tail and a foreign file fall back to creating in the frame
    assert values["truncated_ok"] == "1" and values["foreign_ok"] == "1" and values["foreign_rewritten_whole"] == "1", out
    if values["blobs_supported"] == "1":
        assert values["second_cached_blobs"] == "2", out


def test_headless_devices_leave_the_display_cache_alone():
    hardware = code(DX12, "HRESULT Create(IDXGIAdapter1* adapter,")
    server = code(DX12, "HRESULT CreateHeadless(scene::Context** device,")
    opening = code(DX12, "HRESULT open(IUnknown* adapter,")
    assert hardware.index("PipelineStore(") < hardware.index("return open(adapter, flags, store,")
    assert "PipelineStore(" not in server and "PipelineStore(" not in opening
    assert server.index("EnumWarpAdapter(") < server.index("return open(adapter.Get(), 0, nullptr,")
    assert re.search(r"recorder\.Initialize\(native\.Get\(\), queue\.Get\(\), [^,]+, store\)", opening)


def test_read_only_warmup_drops_file_and_extra_pso_references_before_waiting():
    worker = code(NATIVE, "void Pipelines::Cache::Run()")
    assert worker.index("RunStore();") < worker.index("Linger();")
    warm = code(NATIVE, "void Pipelines::Cache::RunStore()")
    assert "Bytes file;" in warm and "std::vector<Warmed> again;" in warm and "Linger(" not in warm


def test_an_existing_pipeline_is_found_without_a_lock_and_the_frame_never_waits():
    lookup = code(NATIVE, "HRESULT Lookup(Table& table")
    hit = lookup.index("return found->second.state.CopyTo(out);")
    assert not re.search(r"lock|mutex", lookup[:hit]), "the lookup of an existing pipeline takes a lock"
    waiting = lookup.index("if (ready.load(std::memory_order_acquire))")
    created = lookup.index("create(&state)")
    assert hit < waiting < lookup.index("Claim(") < created, "the inbox is not checked cheaply before creating"
    assert "lock" not in lookup.replace("Claim(", ""), "the frame path locks outside the inbox claim"
    claim = code(NATIVE, "Table::node_type Claim(")
    assert "readyLock" in claim and "fetch_sub" in claim
    for signature in ("HRESULT Lookup(Table& table", "HRESULT Pipelines::Graphics(", "HRESULT Pipelines::Compute(",
                      "void Queue(Use&& use)", "Table::node_type Claim("):
        body = code(NATIVE, signature)
        assert not re.search(r"\.wait\(|\.join\(|Sleep\(|WaitFor", body), f"{signature} waits for the worker"
    queue = code(NATIVE, "void Queue(Use&& use)")
    assert "kMaxQueued" in queue, "the frame queues without a bound"
    # the worker runs below normal priority and the frame creates the same pipeline itself if the worker is late
    run_body = code(NATIVE, "void Pipelines::Cache::Run()")
    assert "THREAD_PRIORITY_BELOW_NORMAL" in run_body
    assert "CreateGraphicsPipelineState" not in run_body


ROUND_TRIP = r"""
#include <d3d12.h>
#include <wrl/client.h>
#include <cstdio>
#include <cstring>
#include <deque>
#include <memory>
#include <string>
#include <string_view>
#include <unordered_map>
#include <vector>
#include "PipelineDisk.h"

namespace dx12::native
{
using Microsoft::WRL::ComPtr;
@helpers@
}

using namespace dx12::native;

static bool Equal(const D3D12_GRAPHICS_PIPELINE_STATE_DESC& a, const D3D12_GRAPHICS_PIPELINE_STATE_DESC& b)
{
    Save x, y;
    return Key(x, a) && Key(y, b) && x.bytes == y.bytes;
}

int main()
{
    std::vector<BYTE> vs(300), ps(200), gs(90);
    for (size_t i = 0; i < vs.size(); ++i) vs[i] = BYTE(i * 7);
    for (size_t i = 0; i < ps.size(); ++i) ps[i] = BYTE(i * 13 + 1);
    for (size_t i = 0; i < gs.size(); ++i) gs[i] = BYTE(i * 3 + 5);
    D3D12_INPUT_ELEMENT_DESC inputs[] = {
        {"POSITION", 0, DXGI_FORMAT_R32G32B32_FLOAT, 0, 0, D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA, 0},
        {"TEXCOORD", 3, DXGI_FORMAT_R16G16_FLOAT, 1, 12, D3D12_INPUT_CLASSIFICATION_PER_INSTANCE_DATA, 2}};
    D3D12_SO_DECLARATION_ENTRY outputs[] = {{0, "SV_Position", 0, 0, 4, 0}, {0, nullptr, 0, 0, 2, 0},
        {1, "COLOR", 2, 1, 3, 1}};
    UINT strides[] = {24, 12};
    D3D12_GRAPHICS_PIPELINE_STATE_DESC d{};
    d.VS = {vs.data(), vs.size()};
    d.PS = {ps.data(), ps.size()};
    d.GS = {gs.data(), gs.size()};
    d.StreamOutput = {outputs, 3, strides, 2, 1};
    d.BlendState.AlphaToCoverageEnable = TRUE;
    d.BlendState.IndependentBlendEnable = TRUE;
    for (UINT i = 0; i < 8; ++i)
    {
        auto& rt = d.BlendState.RenderTarget[i];
        rt.BlendEnable = i & 1;
        rt.SrcBlend = D3D12_BLEND(1 + i);
        rt.DestBlend = D3D12_BLEND(2 + i);
        rt.BlendOp = D3D12_BLEND_OP(1 + i % 5);
        rt.SrcBlendAlpha = D3D12_BLEND_SRC_ALPHA;
        rt.DestBlendAlpha = D3D12_BLEND_INV_SRC_ALPHA;
        rt.BlendOpAlpha = D3D12_BLEND_OP_MAX;
        rt.LogicOp = D3D12_LOGIC_OP_XOR;
        rt.RenderTargetWriteMask = UINT8(i + 3);
    }
    d.SampleMask = 0x12345678;
    auto& r = d.RasterizerState;
    r.FillMode = D3D12_FILL_MODE_WIREFRAME;
    r.CullMode = D3D12_CULL_MODE_FRONT;
    r.FrontCounterClockwise = TRUE;
    r.DepthBias = -17;
    r.DepthBiasClamp = 0.25f;
    r.SlopeScaledDepthBias = -1.5f;
    r.DepthClipEnable = TRUE;
    r.ForcedSampleCount = 4;
    r.ConservativeRaster = D3D12_CONSERVATIVE_RASTERIZATION_MODE_ON;
    auto& z = d.DepthStencilState;
    z.DepthEnable = TRUE;
    z.DepthWriteMask = D3D12_DEPTH_WRITE_MASK_ALL;
    z.DepthFunc = D3D12_COMPARISON_FUNC_GREATER_EQUAL;
    z.StencilEnable = TRUE;
    z.StencilReadMask = 0x3c;
    z.StencilWriteMask = 0xc3;
    z.FrontFace = {D3D12_STENCIL_OP_INCR, D3D12_STENCIL_OP_DECR, D3D12_STENCIL_OP_INVERT, D3D12_COMPARISON_FUNC_EQUAL};
    z.BackFace = {D3D12_STENCIL_OP_ZERO, D3D12_STENCIL_OP_REPLACE, D3D12_STENCIL_OP_INCR_SAT, D3D12_COMPARISON_FUNC_NEVER};
    d.InputLayout = {inputs, 2};
    d.IBStripCutValue = D3D12_INDEX_BUFFER_STRIP_CUT_VALUE_0xFFFFFFFF;
    d.PrimitiveTopologyType = D3D12_PRIMITIVE_TOPOLOGY_TYPE_LINE;
    d.NumRenderTargets = 3;
    d.RTVFormats[0] = DXGI_FORMAT_R8G8B8A8_UNORM;
    d.RTVFormats[1] = DXGI_FORMAT_R16G16B16A16_FLOAT;
    d.RTVFormats[2] = DXGI_FORMAT_R10G10B10A2_UNORM;
    d.DSVFormat = DXGI_FORMAT_D24_UNORM_S8_UINT;
    d.SampleDesc = {4, 1};
    d.NodeMask = 1;

    Save saved;
    if (!Key(saved, d)) return 1;
    Described back;
    const bool read = Decode(saved.bytes.data(), saved.bytes.size(), false, true, back);
    std::printf("graphics_equal=%d\n", int(read && Equal(d, back.graphics)));
    const BYTE* begin = saved.bytes.data();
    const BYTE* end = begin + saved.bytes.size();
    const bool inside = back.stages[0].data > begin && back.stages[0].data < end && back.stages[1].size == ps.size() &&
        back.stages[2].size == 0 && back.stages[4].size == gs.size() && !back.cached.size;
    std::printf("stages_point_into_key=%d\n", int(inside));
    Described shape;
    const bool shaped = Decode(begin, back.shape, false, false, shape) && shape.shape == back.shape &&
        shape.graphics.InputLayout.NumElements == 2 && !std::strcmp(shape.graphics.InputLayout.pInputElementDescs[1].SemanticName, "TEXCOORD") &&
        shape.graphics.StreamOutput.pSODeclaration[1].SemanticName == nullptr;
    std::printf("shape_matches=%d\n", int(shaped));

    D3D12_COMPUTE_PIPELINE_STATE_DESC c{};
    c.CS = {vs.data(), vs.size()};
    c.NodeMask = 2;
    Save computeKey;
    Key(computeKey, c);
    Described computed;
    Save again;
    const bool computeRead = Decode(computeKey.bytes.data(), computeKey.bytes.size(), true, true, computed) &&
        Key(again, computed.compute) && again.bytes == computeKey.bytes;
    std::printf("compute_equal=%d\n", int(computeRead));

    int prefixes = 0, refused = 0;
    for (size_t size = 0; size < saved.bytes.size(); ++size)
    {
        Described partial;
        ++prefixes;
        refused += !Decode(begin, size, false, true, partial);
    }
    std::printf("prefixes=%d\nprefixes_refused=%d\n", prefixes, refused);
    int flips = 0;
    for (size_t at = 0; at < back.shape; ++at)
        for (int bit = 0; bit < 8; bit += 3)
        {
            auto copy = saved.bytes;
            copy[at] ^= BYTE(1 << bit);
            Described any;
            Decode(copy.data(), copy.size(), false, true, any);
            ++flips;
        }
    std::printf("flips=%d\n", flips);
}
"""

STORE = r"""
#include "Pipelines.h"
#include "PipelineDisk.h"
#include "PipelineTimings.h"
#include <dxgi1_4.h>
#include <d3dcompiler.h>
#include <wrl/client.h>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iterator>
#include <thread>
#include <vector>

using Microsoft::WRL::ComPtr;
#define CHECK(x) do { if (!(x)) { std::printf("failed line %d: %s\n", __LINE__, #x); std::exit(1); } } while (false)
static const char* store = "store.bin";

static std::vector<BYTE> Compile(const char* source, const char* profile)
{
    ComPtr<ID3DBlob> code;
    CHECK(SUCCEEDED(D3DCompile(source, std::strlen(source), nullptr, nullptr, nullptr, "main", profile, 0, 0, &code, nullptr)));
    const auto* bytes = static_cast<const BYTE*>(code->GetBufferPointer());
    return {bytes, bytes + code->GetBufferSize()};
}

static std::vector<BYTE> Load()
{
    std::ifstream file(store, std::ios::binary);
    return {std::istreambuf_iterator<char>(file), std::istreambuf_iterator<char>()};
}

static void Keep(const std::vector<BYTE>& bytes)
{
    std::ofstream file(store, std::ios::binary | std::ios::trunc);
    file.write(reinterpret_cast<const char*>(bytes.data()), std::streamsize(bytes.size()));
}

static bool Whole()
{
    const auto bytes = Load();
    const auto image = dx12::native::disk::Read(bytes.data(), bytes.size());
    return image.header && image.valid == bytes.size() && image.pipelines.size() == 2;
}

static void Settle()
{
    for (int i = 0; i < 2000 && !dx12::pipeline_time::warm.done; ++i)
        std::this_thread::sleep_for(std::chrono::milliseconds(10));
    CHECK(dx12::pipeline_time::warm.done);
}

int main()
{
    CHECK(dx12::pipeline_time::enabled);
    std::remove(store);
    ComPtr<IDXGIFactory4> factory;
    ComPtr<IDXGIAdapter> adapter;
    ComPtr<ID3D12Device> device;
    CHECK(SUCCEEDED(CreateDXGIFactory1(IID_PPV_ARGS(&factory))));
    CHECK(SUCCEEDED(factory->EnumWarpAdapter(IID_PPV_ARGS(&adapter))));
    CHECK(SUCCEEDED(D3D12CreateDevice(adapter.Get(), D3D_FEATURE_LEVEL_11_0, IID_PPV_ARGS(&device))));

    D3D12_ROOT_SIGNATURE_DESC rootDesc{0, nullptr, 0, nullptr, D3D12_ROOT_SIGNATURE_FLAG_ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT};
    ComPtr<ID3DBlob> rootBytes;
    CHECK(SUCCEEDED(D3D12SerializeRootSignature(&rootDesc, D3D_ROOT_SIGNATURE_VERSION_1, &rootBytes, nullptr)));
    const auto vs = Compile("float4 main(float4 p:POSITION) : SV_Position { return p; }", "vs_5_0");
    const auto ps = Compile("float4 main(float4 p:SV_Position) : SV_Target { return p * 0.5; }", "ps_5_0");
    const auto cs = Compile("RWBuffer<uint> o : register(u0); [numthreads(4,1,1)] void main(uint i:SV_DispatchThreadID) { o[i] = i; }", "cs_5_0");
    D3D12_INPUT_ELEMENT_DESC position{"POSITION", 0, DXGI_FORMAT_R32G32B32A32_FLOAT, 0, 0, D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA, 0};

    D3D12_DESCRIPTOR_RANGE uav{D3D12_DESCRIPTOR_RANGE_TYPE_UAV, 1, 0, 0, 0};
    D3D12_ROOT_PARAMETER table{};
    table.ParameterType = D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;
    table.DescriptorTable = {1, &uav};
    D3D12_ROOT_SIGNATURE_DESC computeRootDesc{1, &table, 0, nullptr, D3D12_ROOT_SIGNATURE_FLAG_NONE};
    ComPtr<ID3DBlob> computeRootBytes;
    CHECK(SUCCEEDED(D3D12SerializeRootSignature(&computeRootDesc, D3D_ROOT_SIGNATURE_VERSION_1, &computeRootBytes, nullptr)));

    // One run: roots through the store's interning, both pipelines asked for once.
    auto use = [&](dx12::native::Pipelines& cache, ComPtr<ID3D12RootSignature>* rootOut) {
        ComPtr<ID3D12RootSignature> root, computeRoot, again;
        CHECK(SUCCEEDED(cache.Root(rootBytes->GetBufferPointer(), rootBytes->GetBufferSize(), &root)));
        CHECK(SUCCEEDED(cache.Root(rootBytes->GetBufferPointer(), rootBytes->GetBufferSize(), &again)));
        CHECK(root.Get() == again.Get());
        CHECK(SUCCEEDED(cache.Root(computeRootBytes->GetBufferPointer(), computeRootBytes->GetBufferSize(), &computeRoot)));
        D3D12_GRAPHICS_PIPELINE_STATE_DESC d{};
        d.pRootSignature = root.Get();
        d.VS = {vs.data(), vs.size()};
        d.PS = {ps.data(), ps.size()};
        d.InputLayout = {&position, 1};
        d.PrimitiveTopologyType = D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;
        d.NumRenderTargets = 1;
        d.RTVFormats[0] = DXGI_FORMAT_R8G8B8A8_UNORM;
        d.SampleDesc = {1, 0};
        d.SampleMask = ~0u;
        d.RasterizerState.FillMode = D3D12_FILL_MODE_SOLID;
        d.RasterizerState.CullMode = D3D12_CULL_MODE_BACK;
        d.BlendState.RenderTarget[0].SrcBlend = d.BlendState.RenderTarget[0].SrcBlendAlpha = D3D12_BLEND_ONE;
        d.BlendState.RenderTarget[0].DestBlend = d.BlendState.RenderTarget[0].DestBlendAlpha = D3D12_BLEND_ZERO;
        d.BlendState.RenderTarget[0].BlendOp = d.BlendState.RenderTarget[0].BlendOpAlpha = D3D12_BLEND_OP_ADD;
        d.BlendState.RenderTarget[0].LogicOp = D3D12_LOGIC_OP_NOOP;
        d.BlendState.RenderTarget[0].RenderTargetWriteMask = D3D12_COLOR_WRITE_ENABLE_ALL;
        D3D12_COMPUTE_PIPELINE_STATE_DESC c{};
        c.pRootSignature = computeRoot.Get();
        c.CS = {cs.data(), cs.size()};
        ComPtr<ID3D12PipelineState> graphics, compute;
        const bool ok = SUCCEEDED(cache.Graphics(d, &graphics)) && SUCCEEDED(cache.Compute(c, &compute)) && graphics && compute;
        if (rootOut) *rootOut = root;
        return ok;
    };
    auto& stats = dx12::pipeline_time::stats;
    auto& warm = dx12::pipeline_time::warm;

    {
        dx12::native::Pipelines cache;
        CHECK(SUCCEEDED(cache.Initialize(device.Get(), store)));
        Settle();
        stats = {};
        CHECK(use(cache, nullptr));
        std::printf("first_created=%u\n", stats.graphics.calls + stats.compute.calls);
    }
    {
        const auto bytes = Load();
        const auto image = dx12::native::disk::Read(bytes.data(), bytes.size());
        std::printf("first_records=%u\n", unsigned(image.pipelines.size()));
        bool blobs = true;
        for (const auto& p : image.pipelines) blobs = blobs && p.cached.size;
        std::printf("blobs_supported=%d\n", int(blobs));
    }
    {
        dx12::native::Pipelines cache;
        CHECK(SUCCEEDED(cache.Initialize(device.Get(), store)));
        Settle();
        std::printf("second_warm_created=%u\nsecond_cached_blobs=%u\nsecond_failed=%u\n", unsigned(warm.created),
            unsigned(warm.cachedBlobs), unsigned(warm.failed));
        stats = {};
        ComPtr<ID3D12RootSignature> root;
        CHECK(use(cache, &root));
        std::printf("second_frame_creates=%u\nsecond_store_hits=%u\n", stats.graphics.calls + stats.compute.calls,
            stats.storeHits);
    }
    CHECK(Whole());
    const auto good = Load();
    // A second instance may use the warmed records but cannot open the writer.
    HANDLE other = CreateFileA(store, GENERIC_WRITE, FILE_SHARE_READ, nullptr, OPEN_EXISTING, 0, nullptr);
    CHECK(other != INVALID_HANDLE_VALUE);
    {
        dx12::native::Pipelines cache;
        CHECK(SUCCEEDED(cache.Initialize(device.Get(), store)));
        Settle();
        stats = {};
        CHECK(use(cache, nullptr));
        std::printf("readonly_hits=%u\n", stats.storeHits);
    }
    CHECK(CloseHandle(other));
    std::printf("readonly_unchanged=%d\n", int(Load() == good));
    {
        // A flipped byte inside the second record's payload.
        auto damaged = good;
        const auto image = dx12::native::disk::Read(good.data(), good.size());
        damaged[size_t(image.pipelines.back().shape.data - good.data())] ^= 0x40;
        Keep(damaged);
        dx12::native::Pipelines cache;
        CHECK(SUCCEEDED(cache.Initialize(device.Get(), store)));
        Settle();
        std::printf("damaged_ok=%d\n", int(use(cache, nullptr)));
    }
    std::printf("damaged_rewritten_whole=%d\n", int(Whole()));
    {
        // Every stored cached blob altered, with the record checks made valid again: as from another driver.
        auto stale = Load();
        const auto image = dx12::native::disk::Read(stale.data(), stale.size());
        for (const auto& p : image.pipelines)
        {
            if (!p.cached.size) continue;
            const size_t at = size_t(p.cached.data - stale.data());
            stale[at + p.cached.size / 2] ^= 0x5a;
        }
        size_t at = dx12::native::disk::kHeader;
        while (at + dx12::native::disk::kRecordHeader <= stale.size())
        {
            UINT kind, size;
            std::memcpy(&kind, &stale[at], 4);
            std::memcpy(&size, &stale[at + 4], 4);
            const UINT64 check = dx12::native::disk::Check(kind, size, &stale[at + 16]);
            std::memcpy(&stale[at + 8], &check, 8);
            at += 16 + size;
        }
        Keep(stale);
        dx12::native::Pipelines cache;
        CHECK(SUCCEEDED(cache.Initialize(device.Get(), store)));
        Settle();
        std::printf("stale_refused_blobs=%u\nstale_warm_created=%u\n", unsigned(warm.refusedBlobs), unsigned(warm.created));
        CHECK(use(cache, nullptr));
    }
    std::printf("stale_rewritten_whole=%d\n", int(Whole()));
    {
        auto truncated = Load();
        truncated.resize(truncated.size() - 7);
        Keep(truncated);
        dx12::native::Pipelines cache;
        CHECK(SUCCEEDED(cache.Initialize(device.Get(), store)));
        Settle();
        std::printf("truncated_ok=%d\n", int(use(cache, nullptr)));
    }
    {
        std::vector<BYTE> foreign(4096);
        for (size_t i = 0; i < foreign.size(); ++i) foreign[i] = BYTE(i * 31 + 7);
        Keep(foreign);
        dx12::native::Pipelines cache;
        CHECK(SUCCEEDED(cache.Initialize(device.Get(), store)));
        Settle();
        std::printf("foreign_ok=%d\n", int(use(cache, nullptr)));
    }
    std::printf("foreign_rewritten_whole=%d\n", int(Whole()));
}
"""
