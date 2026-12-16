"""Run the graphics failure branch against SDK descriptors without a GPU.

A driver's refusal (E_INVALIDARG) keeps the key with no pipeline, reports it once with its shader bytes in the logs folder
and lets the frame go on (its draws are skipped); any other failure still ends the frame through Trace."""
import subprocess

from native_slice import ROOT, build, definition

DX12 = ROOT / "engine/src/Layers/xrRenderDX12"


def test_graphics_failure_preserves_trace_and_reports_only_on_failure(work):
    branch = definition(DX12 / "Scene", "if (const HRESULT hr = rec.Pipelines().Graphics(")
    unit = work / "failure.cpp"
    unit.write_text(UNIT.replace("@branch@", branch), encoding="utf-8")
    flags = "cl /nologo /EHsc /std:c++17 /W4 /WX /DRAYLINK_DX12"
    for standalone in (False, True):
        mode = flags + (" /DRAYLINK_DX12_STANDALONE" if standalone else "")
        exe = build(work, mode, [unit], work / f"failure{int(standalone)}.exe", [DX12], libs=["d3dcompiler.lib"])
        done = subprocess.run([exe], cwd=work, capture_output=True, text=True, timeout=15, check=True)
        if standalone:
            assert done.stdout == ""
            continue
        blob = (work / "vertex.bin").read_bytes()
        assert blob[:4] == b"DXBC" and f"stage=VS dxbc={blob[4:20].hex()}" in done.stdout
        lines = done.stdout.splitlines()
        assert "private" not in done.stdout and "float4" not in done.stdout
        assert all(len(line) < 512 for line in lines)
        assert "hr=0x00000000" not in done.stdout
        # the description's first line and the refusal's own line
        assert sum("hr=0x80070057" in line for line in lines) == 2
        assert "[DX12-pso-failure] type=graphics stage=refused, its draws are skipped hr=0x80070057" in done.stdout
        # the refused stages' bytes once each: a valid container only, an existing file is not written again
        dumps = [line for line in lines if line.startswith("dump ")]
        assert sorted(dumps) == sorted([f"dump dx12_pso_vs_{blob[4:20].hex()}.dxbc {len(blob)}",
                                        "dump dx12_pso_ps_000102030405060708090a0b0c0d0e0f.dxbc 32"]), dumps
        for fields in (
            "topology=4 type=3", "samples=4 quality=2 mask=0x12345678", "targets=2",
            "dsv=45 depth=1 write=1 func=4", "stencil=1 read_mask=0x12 write_mask=0x34",
            "rt=0 format=28 mask=0x07", "rt=1 format=10 mask=0x0f",
            "input=0 semantic=TEXCOORD index=2 format=6 slot=1 offset=16 class=1 step=2",
            "input=1 semantic=invalid", "stage=HS dxbc=none", "stage=DS dxbc=invalid",
            "stage=GS dxbc=invalid", "stage=PS dxbc=000102030405060708090a0b0c0d0e0f",
            "hr=0x80004005", "layout=invalid", "rt=1 format=10 mask=0x07",
        ):
            assert fields in done.stdout, done.stdout


UNIT = r"""
#include <d3d12.h>
#include <d3dcompiler.h>
#include <cstdio>
#include <cstdarg>
#include <cstring>
#include <map>
#include <set>
#include <string>
#include "PipelineTimings.h"

#ifndef RAYLINK_DX12_STANDALONE
using u32 = unsigned;
using string_path = char[520];
#define xr_sprintf sprintf_s
// The logs folder: a name written once is there for exist(); each write prints its name and size.
struct IWriter
{
    std::string name;
    void w(const void*, u32 bytes) { printf("dump %s %u\n", name.c_str(), bytes); }
};
struct
{
    std::set<std::string> files;
    const void* exist(const char* path, const char* name) { return strcmp(path, "$logs$") ? nullptr : files.count(name) ? this : nullptr; }
    IWriter* w_open(const char* path, const char* name) { return strcmp(path, "$logs$") ? nullptr : new IWriter{name}; }
    void w_close(IWriter*& w) { files.insert(w->name); delete w; w = nullptr; }
    const char* update_path(string_path& dest, const char* root, const char* name) { sprintf_s(dest, "%s\\%s", root, name); return dest; }
} FS;
bool failLog;
void Msg(const char* format, ...)
{
    if (failLog) throw 1;
    va_list ap;
    va_start(ap, format);
    vprintf(format, ap);
    va_end(ap);
    puts("");
}
struct { unsigned dwFrame{}; } Device;
#include "PipelineLog.h"
#endif

struct Recorder {
    HRESULT result = S_OK;
    int calls{};
    Recorder& Pipelines() { return *this; }
    HRESULT Graphics(const D3D12_GRAPHICS_PIPELINE_STATE_DESC&, int*) { ++calls; return result; }
} rec;
struct { D3D_PRIMITIVE_TOPOLOGY topology = D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST; } c;
// A pipeline as the material keeps it: made, or refused (no pipeline).
struct Kept
{
    bool made;
    Kept(int) : made(true) {}
    Kept(std::nullptr_t) : made(false) {}
};
struct { std::map<int, Kept> graphics; } material;
const int key = 7;
std::pair<const int, Kept>* cached;
const char* operation;
HRESULT Trace(HRESULT hr, const char* expression) { operation = expression; return hr; }
namespace dx12::scene {
HRESULT submit(const D3D12_GRAPHICS_PIPELINE_STATE_DESC& desc)
{
    material.graphics.clear();
    cached = nullptr;
    int pso{};
    @branch@
    return S_OK;
}
}

int main()
{
    using dx12::scene::submit;
    const char source[] = "float4 main(float4 v:POSITION):SV_Position { return v; }";
    ID3DBlob* vertex{};
    if (FAILED(D3DCompile(source, sizeof(source)-1, nullptr, nullptr, nullptr, "main", "vs_5_0", 0, 0,
        &vertex, nullptr))) return 1;
    FILE* file{};
    if (fopen_s(&file, "vertex.bin", "wb")) return 2;
    fwrite(vertex->GetBufferPointer(), 1, vertex->GetBufferSize(), file);
    fclose(file);
    unsigned char ps[32] = {'D','X','B','C'};
    for (unsigned char i=0; i<16; ++i) ps[4+i]=i;
    D3D12_GRAPHICS_PIPELINE_STATE_DESC d{};
    d.VS = {vertex->GetBufferPointer(), vertex->GetBufferSize()};
    d.PS = {ps, sizeof(ps)};
    d.DS = {ps, 4};
    d.GS = {source, sizeof(source)};
    d.PrimitiveTopologyType = D3D12_PRIMITIVE_TOPOLOGY_TYPE_TRIANGLE;
    d.SampleDesc = {4,2};
    d.SampleMask = 0x12345678;
    d.NumRenderTargets = 2;
    d.RTVFormats[0] = DXGI_FORMAT_R8G8B8A8_UNORM;
    d.RTVFormats[1] = DXGI_FORMAT_R16G16B16A16_FLOAT;
    d.BlendState.IndependentBlendEnable = TRUE;
    d.BlendState.RenderTarget[0].RenderTargetWriteMask = 7;
    d.BlendState.RenderTarget[1].RenderTargetWriteMask = 15;
    d.DSVFormat = DXGI_FORMAT_D24_UNORM_S8_UINT;
    auto& z = d.DepthStencilState;
    z.DepthEnable = z.StencilEnable = TRUE;
    z.DepthWriteMask = D3D12_DEPTH_WRITE_MASK_ALL;
    z.DepthFunc = D3D12_COMPARISON_FUNC_LESS_EQUAL;
    z.StencilReadMask = 0x12;
    z.StencilWriteMask = 0x34;
    D3D12_INPUT_ELEMENT_DESC elements[] = {
        {"TEXCOORD",2,DXGI_FORMAT_R32G32B32_FLOAT,1,16,D3D12_INPUT_CLASSIFICATION_PER_INSTANCE_DATA,2},
        {"private/folder",0,DXGI_FORMAT_UNKNOWN,0,0,D3D12_INPUT_CLASSIFICATION_PER_VERTEX_DATA,0}
    };
    d.InputLayout = {elements,2};
    // the slice is the failure branch alone: a made pipeline is kept by the else after it
    if (submit(d) != S_OK || operation || rec.calls != 1 || cached) return 3;
    rec.result = E_INVALIDARG;
    if (submit(d) != S_OK || rec.calls != 2 || operation || !cached || cached->second.made) return 4;
    vertex->Release();
#ifndef RAYLINK_DX12_STANDALONE
    d.VS = {};
    d.InputLayout = {nullptr,1};
    d.BlendState.IndependentBlendEnable = FALSE;
    rec.result = E_FAIL;
    if (submit(d) != E_FAIL || rec.calls != 3 || !operation ||
        strcmp(operation, "rec.Pipelines().Graphics(desc, &pso)") || cached) return 5;
    failLog = true;
    rec.result = E_OUTOFMEMORY;
    if (submit({}) != E_OUTOFMEMORY || rec.calls != 4) return 6;
#endif
}
"""
