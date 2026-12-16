"""The pipeline store stays bounded and consistent over many runs.

A full store is written again from the pipelines the run used, so old records (shaders of earlier mod versions) leave
it. The writer keeps digests, not copies of the blobs. Pipelines created ahead that no frame claims are released some
time after the last claim. The counter changes with the inbox under its lock, and a frame that created a pipeline
itself drops the copy created ahead. An unfinished warm-up never rewrites the file. The linkage scan refuses an index
range declaration shorter than its operand.
These tests run the real Pipelines on WARP with a small limit and a short lifetime, and read the code for the order."""
import os
import subprocess

from native_slice import ROOT, build, code

DX12 = ROOT / "engine/src/Layers/xrRenderDX12"
NATIVE = DX12 / "Native"
PIPELINES = NATIVE / "Pipelines.cpp"
LIBS = ["d3d12.lib", "dxgi.lib", "d3dcompiler.lib"]


def compile_program(work, name, source, sources=(), flags=""):
    unit = work / f"{name}.cpp"
    unit.write_text(source, encoding="utf-8")
    return build(work, "cl /nologo /EHsc /std:c++17 /W4 /WX " + flags, [unit, *sources], work / f"{name}.exe",
                 [NATIVE, DX12], libs=LIBS)


def execute(work, exe, *args):
    done = subprocess.run([exe, *args], cwd=work, capture_output=True, text=True, timeout=300,
                          env=dict(os.environ, RAYLINK_DX12_SHADER_TIMINGS="1"))
    assert done.returncode == 0, done.stdout + done.stderr
    return dict(line.split("=", 1) for line in done.stdout.splitlines() if "=" in line), done.stdout


def big_table(seed):
    # Adjacent literals of a few hundred characters: MSVC limits a single string literal piece.
    items = [f"float4({seed + i}, {i * 3 + 1}, {i * 7 + 2}, {i * 11 + 3}), " for i in range(1024)]
    return "\n".join('"' + "".join(items[at:at + 16]) + '"' for at in range(0, len(items), 16))


def store_program():
    return STORE.replace("@TABLE_B@", big_table(5)).replace("@TABLE_C@", big_table(9))


def test_failed_store_io_preserves_valid_pipeline_bytes(work):
    # Inject one worker I/O failure at a time. Use the real store and WARP for both lifetimes.
    unit = work / "failed_seek.cpp"
    unit.write_text(r"""
#include <windows.h>
extern int fault, injected;
static BOOL ReadStore(HANDLE file, LPVOID data, DWORD size, LPDWORD count, LPOVERLAPPED overlap)
{
    if (fault != 1)
        return ReadFile(file, data, size, count, overlap);
    ++injected;
    SetLastError(ERROR_READ_FAULT);
    return FALSE;
}
static BOOL ShortWrite(HANDLE file, LPCVOID data, DWORD size, LPDWORD count, LPOVERLAPPED overlap)
{
    if (fault == 3)
    {
        ++injected;
        size /= 2;
    }
    return WriteFile(file, data, size, count, overlap);
}
static BOOL Seek(HANDLE file, LARGE_INTEGER offset, PLARGE_INTEGER end, DWORD origin)
{
    if (fault != 2 || origin != FILE_END)
        return SetFilePointerEx(file, offset, end, origin);
    ++injected;
    SetLastError(ERROR_SEEK);
    return FALSE;
}
#define WriteFile ShortWrite
#define ReadFile ReadStore
#define SetFilePointerEx Seek
#include "Pipelines.cpp"
""", encoding="utf-8")
    exe = compile_program(work, "seek", store_program(), [unit])
    results = {mode: execute(work, exe, mode)[0]["append_unchanged"] for mode in ("seek", "read", "partial")}
    assert results == {"seek": "1", "read": "1", "partial": "1"}


def test_a_full_store_restarts_with_the_pipelines_this_run_used_and_unclaimed_ones_expire(work):
    source = store_program()
    sources = [PIPELINES]
    first = compile_program(work, "store_measure", source, sources, "/DRAYLINK_DX12_STORE_READY_SECONDS=1")
    sizes, out = execute(work, first, "measure")
    one, three = int(sizes["one"]), int(sizes["three"])
    assert three > one + 16000, out
    # unclaimed pipelines created ahead are released after the lifetime, and the frame then creates its own
    values, out = execute(work, first, "expire")
    assert values["expire_claimed"] == "1" and values["expire_released"] == "1", out
    assert values["expire_later_creates"] == "1" and values["expire_later_hits"] == "0", out
    # a removed device during warm-up leaves the stored file exactly as it was
    values, out = execute(work, first, "removed")
    if values["removed_supported"] == "1":
        assert values["removed_unchanged"] == "1" and values["removed_done"] == "1", out

    limit = (one + three) // 2
    second = compile_program(work, "store_compact", source, sources,
                             f"/DRAYLINK_DX12_STORE_READY_SECONDS=1 /DRAYLINK_DX12_STORE_LIMIT={limit}")
    values, out = execute(work, second, "compact")
    assert int(values["compact_first_size"]) <= limit, out
    # the append past the limit rewrote the file from this run's uses: A claimed and C created, not the unused B
    assert values["compact_rewrites"] == "1", out
    assert values["compact_records"] == "2" and int(values["compact_size"]) <= limit, out
    assert values["compact_has_a"] == "1" and values["compact_has_c"] == "1" and values["compact_has_b"] == "0", out
    # the next run warms both and the frame creates nothing
    assert values["next_warm_created"] == "2" and values["next_store_hits"] == "2", out
    assert values["next_frame_creates"] == "0", out


def test_the_writer_keeps_digests_and_still_deduplicates(work):
    exe = compile_program(work, "writer", WRITER)
    values, out = execute(work, exe)
    assert values["seeded_same"] == "1" and values["new_blob_next"] == "1" and values["same_size_other"] == "1", out
    assert values["read_back"] == "1", out
    disk = (NATIVE / "PipelineDisk.h").read_text(encoding="utf-8")
    writer = disk[disk.index("class Writer"):]
    assert "std::vector<std::vector<BYTE>>" not in writer, "the writer keeps copies of the blobs"


def test_the_inbox_count_moves_with_its_tables_and_a_duplicate_is_dropped():
    warm = code(NATIVE, "Pipelines::Cache::Warmup Pipelines::Cache::Warm(")
    guard = warm.index("std::lock_guard<std::mutex> guard(readyLock);")
    segment = warm[guard:warm.index("++warm.created", guard)]
    close = segment.rindex("}")
    assert ".emplace(" in segment[:close] and "ready.fetch_add" in segment[:close], \
        "the count is published apart from the entry"
    lookup = code(NATIVE, "HRESULT Lookup(Table& table")
    created = lookup.index("create(&state)")
    after = lookup[created:]
    assert after.index("ready.load(") < after.index("Claim(") < after.index("table.emplace("), \
        "a pipeline the frame created leaves the copy created ahead waiting"
    claim = code(NATIVE, "Table::node_type Claim(")
    assert claim.index("readyLock") < claim.index("fetch_sub") < claim.index("extract")


def test_an_unfinished_warm_up_never_rewrites_the_store():
    warm = code(NATIVE, "Pipelines::Cache::Warmup Pipelines::Cache::Warm(")
    assert warm.count("return { stale, false };") >= 3, "a stop or a lost device reports a finished warm-up"
    run = code(NATIVE, "void Pipelines::Cache::RunStore()")
    assert run.index("if (!warmed.finished)") < run.index("CreateFileA("), "an unfinished warm-up opens the file"
    assert "warmed.stale" in run[run.index("if (!warmed.finished)"):]


def test_a_short_index_range_is_refused(work):
    exe = compile_program(work, "linkage_bounds", LINKAGE)
    values, out = execute(work, exe)
    assert values["short_identity"] == "0" and values["short_moved"] == "0", out
    assert values["whole_identity"] == "1", out


STORE = r"""
#include "Pipelines.h"
#include "PipelineDisk.h"
#include "PipelineTimings.h"
#include <dxgi1_4.h>
#include <d3d12.h>
#include <d3dcompiler.h>
#include <wrl/client.h>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iterator>
#include <string>
#include <thread>
#include <vector>

using Microsoft::WRL::ComPtr;
#define CHECK(x) do { if (!(x)) { std::printf("failed line %d: %s\n", __LINE__, #x); std::exit(1); } } while (false)
int fault = 0, injected = 0;
static const char* store = "limits.bin";
static const char* kTableB =
@TABLE_B@;
static const char* kTableC =
@TABLE_C@;

static std::vector<BYTE> Compile(const std::string& source, const char* profile)
{
    ComPtr<ID3DBlob> code, errors;
    const HRESULT hr = D3DCompile(source.data(), source.size(), nullptr, nullptr, nullptr, "main", profile, 0, 0,
        &code, &errors);
    if (FAILED(hr)) std::printf("compile: %s\n", errors ? static_cast<const char*>(errors->GetBufferPointer()) : "");
    CHECK(SUCCEEDED(hr));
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

static void Settle()
{
    for (int i = 0; i < 3000 && !dx12::pipeline_time::warm.done; ++i)
        std::this_thread::sleep_for(std::chrono::milliseconds(10));
    CHECK(dx12::pipeline_time::warm.done);
}

static ComPtr<ID3D12Device> Warp()
{
    ComPtr<IDXGIFactory4> factory;
    ComPtr<IDXGIAdapter> adapter;
    ComPtr<ID3D12Device> device;
    CHECK(SUCCEEDED(CreateDXGIFactory1(IID_PPV_ARGS(&factory))));
    CHECK(SUCCEEDED(factory->EnumWarpAdapter(IID_PPV_ARGS(&adapter))));
    CHECK(SUCCEEDED(D3D12CreateDevice(adapter.Get(), D3D_FEATURE_LEVEL_11_0, IID_PPV_ARGS(&device))));
    return device;
}

struct Shaders
{
    std::vector<BYTE> vs, psB, psC, cs;
    ComPtr<ID3DBlob> root, computeRoot;
    D3D12_INPUT_ELEMENT_DESC position{"POSITION", 0, DXGI_FORMAT_R32G32B32A32_FLOAT, 0, 0,
        D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA, 0};

    Shaders()
    {
        vs = Compile("float4 main(float4 p:POSITION) : SV_Position { return p; }", "vs_5_0");
        psB = Compile(std::string("static const float4 t[1024] = { ") + kTableB + "};\n"
            "float4 main(float4 p:SV_Position) : SV_Target { return t[uint(p.x) & 1023] * 0.25; }", "ps_5_0");
        psC = Compile(std::string("static const float4 t[1024] = { ") + kTableC + "};\n"
            "float4 main(float4 p:SV_Position) : SV_Target { return t[uint(p.y) & 1023] * 0.75; }", "ps_5_0");
        cs = Compile("RWBuffer<uint> o : register(u0); [numthreads(4,1,1)] void main(uint i:SV_DispatchThreadID) { o[i] = i; }",
            "cs_5_0");
        D3D12_ROOT_SIGNATURE_DESC rootDesc{0, nullptr, 0, nullptr, D3D12_ROOT_SIGNATURE_FLAG_ALLOW_INPUT_ASSEMBLER_INPUT_LAYOUT};
        CHECK(SUCCEEDED(D3D12SerializeRootSignature(&rootDesc, D3D_ROOT_SIGNATURE_VERSION_1, &root, nullptr)));
        D3D12_DESCRIPTOR_RANGE uav{D3D12_DESCRIPTOR_RANGE_TYPE_UAV, 1, 0, 0, 0};
        D3D12_ROOT_PARAMETER table{};
        table.ParameterType = D3D12_ROOT_PARAMETER_TYPE_DESCRIPTOR_TABLE;
        table.DescriptorTable = {1, &uav};
        D3D12_ROOT_SIGNATURE_DESC computeDesc{1, &table, 0, nullptr, D3D12_ROOT_SIGNATURE_FLAG_NONE};
        CHECK(SUCCEEDED(D3D12SerializeRootSignature(&computeDesc, D3D_ROOT_SIGNATURE_VERSION_1, &computeRoot, nullptr)));
    }
};

// A: the compute pipeline. B and C: graphics pipelines with large, different pixel shaders.
static bool Use(dx12::native::Pipelines& cache, const Shaders& s, bool a, bool b, bool c)
{
    ComPtr<ID3D12RootSignature> root, computeRoot;
    CHECK(SUCCEEDED(cache.Root(s.root->GetBufferPointer(), s.root->GetBufferSize(), &root)));
    CHECK(SUCCEEDED(cache.Root(s.computeRoot->GetBufferPointer(), s.computeRoot->GetBufferSize(), &computeRoot)));
    bool ok = true;
    if (a)
    {
        D3D12_COMPUTE_PIPELINE_STATE_DESC d{};
        d.pRootSignature = computeRoot.Get();
        d.CS = {s.cs.data(), s.cs.size()};
        ComPtr<ID3D12PipelineState> state;
        ok = ok && SUCCEEDED(cache.Compute(d, &state)) && state;
    }
    for (int which = 0; which < 2; ++which)
    {
        if (!(which ? c : b)) continue;
        const auto& ps = which ? s.psC : s.psB;
        D3D12_GRAPHICS_PIPELINE_STATE_DESC d{};
        d.pRootSignature = root.Get();
        d.VS = {s.vs.data(), s.vs.size()};
        d.PS = {ps.data(), ps.size()};
        d.InputLayout = {&s.position, 1};
        d.PrimitiveTopologyType = D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;
        d.NumRenderTargets = 1;
        d.RTVFormats[0] = DXGI_FORMAT_R8G8B8A8_UNORM;
        d.SampleDesc = {1, 0};
        d.SampleMask = ~0u;
        d.RasterizerState.FillMode = D3D12_FILL_MODE_SOLID;
        d.RasterizerState.CullMode = D3D12_CULL_MODE_BACK;
        auto& target = d.BlendState.RenderTarget[0];
        target.SrcBlend = target.SrcBlendAlpha = D3D12_BLEND_ONE;
        target.DestBlend = target.DestBlendAlpha = D3D12_BLEND_ZERO;
        target.BlendOp = target.BlendOpAlpha = D3D12_BLEND_OP_ADD;
        target.LogicOp = D3D12_LOGIC_OP_NOOP;
        target.RenderTargetWriteMask = D3D12_COLOR_WRITE_ENABLE_ALL;
        ComPtr<ID3D12PipelineState> state;
        ok = ok && SUCCEEDED(cache.Graphics(d, &state)) && state;
    }
    return ok;
}

static bool HasBlob(const dx12::native::disk::Image& image, const std::vector<BYTE>& bytes)
{
    for (const auto& p : image.pipelines)
        for (UINT i = 0; i < p.stageCount; ++i)
        {
            if (p.stages[i] == dx12::native::disk::kNoBlob) continue;
            const auto& blob = image.blobs[p.stages[i]];
            if (blob.size == bytes.size() && std::memcmp(blob.data, bytes.data(), bytes.size()) == 0)
                return true;
        }
    return false;
}

static void Lifetime(ID3D12Device* device, const Shaders& s, bool a, bool b, bool c)
{
    dx12::native::Pipelines cache;
    CHECK(SUCCEEDED(cache.Initialize(device, store)));
    Settle();
    CHECK(Use(cache, s, a, b, c));
}

int main(int argc, char** argv)
{
    CHECK(argc > 1 && dx12::pipeline_time::enabled);
    const std::string mode = argv[1];
    auto& stats = dx12::pipeline_time::stats;
    auto& warm = dx12::pipeline_time::warm;
    const auto device = Warp();
    const Shaders s;
    std::remove(store);
    if (mode == "measure")
    {
        Lifetime(device.Get(), s, true, true, false);
        std::printf("one=%zu\n", Load().size());
        Lifetime(device.Get(), s, true, true, true);
        std::printf("three=%zu\n", Load().size());
    }
    else if (mode == "seek" || mode == "read" || mode == "partial")
    {
        Lifetime(device.Get(), s, true, true, false);
        const auto initial = Load();
        CHECK(!initial.empty());
        fault = mode == "read" ? 1 : mode == "seek" ? 2 : 3;
        Lifetime(device.Get(), s, true, true, true);
        CHECK(injected > 0);
        std::printf("append_unchanged=%d\n", int(Load() == initial));
    }
    else if (mode == "expire")
    {
        Lifetime(device.Get(), s, true, true, false);
        dx12::native::Pipelines cache;
        CHECK(SUCCEEDED(cache.Initialize(device.Get(), store)));
        Settle();
        stats = {};
        CHECK(Use(cache, s, true, false, false));
        std::printf("expire_claimed=%u\n", stats.storeHits);
        for (int i = 0; i < 100 && !warm.expired; ++i)
            std::this_thread::sleep_for(std::chrono::milliseconds(100));
        std::printf("expire_released=%u\n", unsigned(warm.expired));
        stats = {};
        CHECK(Use(cache, s, false, true, false));
        std::printf("expire_later_creates=%u\nexpire_later_hits=%u\n", stats.graphics.calls, stats.storeHits);
    }
    else if (mode == "removed")
    {
        Lifetime(device.Get(), s, true, true, false);
        // Stored cached blobs altered, with valid record checks: as from another driver.
        auto stale = Load();
        const auto image = dx12::native::disk::Read(stale.data(), stale.size());
        for (const auto& p : image.pipelines)
            if (p.cached.size) stale[size_t(p.cached.data - stale.data()) + p.cached.size / 2] ^= 0x5a;
        for (size_t at = dx12::native::disk::kHeader; at + dx12::native::disk::kRecordHeader <= stale.size();)
        {
            UINT kind, size;
            std::memcpy(&kind, &stale[at], 4);
            std::memcpy(&size, &stale[at + 4], 4);
            const UINT64 check = dx12::native::disk::Check(kind, size, &stale[at + 16]);
            std::memcpy(&stale[at + 8], &check, 8);
            at += 16 + size;
        }
        Keep(stale);
        const auto lost = Warp();
        ComPtr<ID3D12Device5> removable;
        const bool supported = SUCCEEDED(lost.As(&removable));
        std::printf("removed_supported=%d\n", int(supported));
        if (supported)
        {
            removable->RemoveDevice();
            {
                dx12::native::Pipelines cache;
                CHECK(SUCCEEDED(cache.Initialize(lost.Get(), store)));
                Settle();
                std::printf("removed_done=%d\n", int(warm.done.load()));
            }
            std::printf("removed_unchanged=%d\n", int(Load() == stale));
        }
    }
    else if (mode == "compact")
    {
        Lifetime(device.Get(), s, true, true, false);
        std::printf("compact_first_size=%zu\n", Load().size());
        warm.Reset();
        Lifetime(device.Get(), s, true, false, true);
        std::printf("compact_rewrites=%u\n", unsigned(warm.compacted));
        const auto bytes = Load();
        const auto image = dx12::native::disk::Read(bytes.data(), bytes.size());
        CHECK(image.header && image.valid == bytes.size());
        std::printf("compact_records=%zu\ncompact_size=%zu\n", image.pipelines.size(), bytes.size());
        std::printf("compact_has_a=%d\ncompact_has_b=%d\ncompact_has_c=%d\n", int(HasBlob(image, s.cs)),
            int(HasBlob(image, s.psB)), int(HasBlob(image, s.psC)));
        dx12::native::Pipelines cache;
        CHECK(SUCCEEDED(cache.Initialize(device.Get(), store)));
        Settle();
        std::printf("next_warm_created=%u\n", unsigned(warm.created));
        stats = {};
        CHECK(Use(cache, s, true, false, true));
        std::printf("next_store_hits=%u\nnext_frame_creates=%u\n", stats.storeHits, stats.graphics.calls + stats.compute.calls);
    }
    else
        CHECK(false);
}
"""

WRITER = r"""
#include "PipelineDisk.h"
#include <cstdio>
#include <vector>
using namespace dx12::native;

int main()
{
    std::vector<BYTE> a(300, 7), b(300, 9), c(120, 1);
    disk::Writer first;
    std::vector<BYTE> file;
    disk::Header(file);
    const UINT ia = first.Blob(a.data(), a.size());
    const UINT ib = first.Blob(b.data(), b.size());
    const UINT stages[1] = {ib};
    first.Add(disk::Kind::Compute, ia, stages, 1, {c.data(), c.size()}, {});
    const auto records = first.Take();
    file.insert(file.end(), records.begin(), records.end());
    const auto image = disk::Read(file.data(), file.size());
    std::printf("read_back=%d\n", int(image.header && image.valid == file.size() && image.blobs.size() == 2 &&
        image.pipelines.size() == 1));
    disk::Writer next;
    next.Seed(image);
    std::printf("seeded_same=%d\n", int(next.Blob(b.data(), b.size()) == ib && next.Blob(a.data(), a.size()) == ia));
    std::vector<BYTE> other(300, 8);
    std::printf("same_size_other=%d\n", int(next.Blob(other.data(), other.size()) == 2));
    std::printf("new_blob_next=%d\n", int(next.Blob(c.data(), c.size()) == 3 && next.Blob(other.data(), other.size()) == 2));
}
"""

LINKAGE = r"""
#include "Linkage.h"
#include <cstdio>
#include <vector>
using namespace dx12::native::linkage::detail;

static int Remap(const std::vector<UINT>& tokens, bool identity)
{
    std::vector<UINT> padded = tokens;
    const Chunk chunk{0, reinterpret_cast<const BYTE*>(padded.data()), UINT(padded.size() * 4)};
    UINT map[kMaxRegisters];
    for (UINT i = 0; i < kMaxRegisters; ++i) map[i] = identity ? i : (i + 1) % kMaxRegisters;
    Program program(chunk, map, identity);
    BYTE declared[kMaxRegisters]{};
    return int(program.Remap(declared));
}

int main()
{
    // version, length, then a dcl_index_range that claims one token: its operand would be the next instruction.
    const std::vector<UINT> shortRange = {0x00000050u, 3u, kOpIndexRange | (1u << 24)};
    std::printf("short_identity=%d\nshort_moved=%d\n", Remap(shortRange, true), Remap(shortRange, false));
    // a whole one: operand v1 (one index, immediate), then the register count
    const std::vector<UINT> wholeRange = {0x00000050u, 6u, kOpIndexRange | (4u << 24), 0x001010f2u, 1u, 2u};
    std::printf("whole_identity=%d\n", Remap(wholeRange, true));
}
"""
