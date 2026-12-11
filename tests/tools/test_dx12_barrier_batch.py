"""The transitions of one draw or one copy reach the command list in a single ResourceBarrier call.

Kenzu's DX12 wrapper collects the transitions a draw, copy or clear needs and issues them together. Ours issued each
transition as its own call, so a draw that moved several targets and views, or one view over several mips, issued
several calls. Native::Frames now holds barriers while a Batch is open and records them in one call when the outermost
Batch ends; a transition that undoes the previous one of the same subresource cancels it. Prepare opens a Batch for
the whole draw, copies and resolves for their pair, and a texture or view for its subresources.

The program runs Frames and Texture on WARP with the debug layer when it is installed: the counts prove the grouping
and the debug layer proves the lists are valid. The source checks keep the batches where nothing touches a resource."""
import os
import subprocess

from native_slice import ROOT, TOKENS, build, definition

DX12 = ROOT / "engine/src/Layers/xrRenderDX12"
NATIVE = DX12 / "Native"
SCENE = DX12 / "Scene"


def code(where, signature):
    return TOKENS.sub(lambda m: " " if m.group().startswith(("//", "/*")) else m.group(), definition(where, signature))


def test_barriers_of_a_batch_reach_the_list_in_one_call(work):
    unit = work / "batch.cpp"
    unit.write_text(PROGRAM, encoding="utf-8")
    exe = build(work, "cl /nologo /EHsc /std:c++17 /W4 /WX", [unit, NATIVE / "Frames.cpp", NATIVE / "Texture.cpp"],
                work / "batch.exe", [NATIVE], libs=["d3d12.lib", "dxgi.lib"])
    done = subprocess.run([exe], cwd=work, capture_output=True, text=True, timeout=120, env=dict(os.environ))
    assert done.returncode == 0, done.stdout + done.stderr
    values = dict(line.split("=", 1) for line in done.stdout.splitlines() if "=" in line)
    out = done.stdout
    # outside a batch each transition is its own call, as before
    assert values["single_calls"] == "2" and values["single_barriers"] == "2", out
    # two textures in one batch: nothing reaches the list until the batch ends, then one call
    assert values["held_calls"] == "0" and values["pair_calls"] == "1" and values["pair_barriers"] == "2", out
    # a nested batch closes into the outer one
    assert values["nested_calls_inside"] == "0" and values["nested_calls"] == "1", out
    # a transition there and back inside one batch issues nothing; a chain merges into one barrier
    assert values["undone_calls"] == "0" and values["chain_barriers"] == "1", out
    # the mips of one texture in different states: one call with a barrier per mip
    assert values["mips_calls"] == "1" and values["mips_barriers"] == "3", out
    # a discarded list drops held barriers and restores the tracked states
    assert values["discard_calls"] == "0" and values["discard_restored"] == "1", out
    assert values["debug_errors"] == "0", out


def test_the_batches_cover_only_commands_that_touch_no_resource():
    prepare = code(SCENE / "Material.cpp", "HRESULT Context::State::Prepare(bool compute, bool indexed)")
    assert prepare.index("rec.Begin()") < prepare.index("native::Frames::Batch") < prepare.index("Graphics(*material")
    for forbidden in ("Draw", "Copy", "Clear", "Dispatch", "Resolve", "BeginQuery", "EndQuery"):
        assert f"->{forbidden}" not in prepare, f"Prepare records {forbidden} while its batch is open"
    transfers = (SCENE / "Transfers.cpp").read_text(encoding="utf-8")
    assert transfers.count("native::Frames::Batch pair(recording.Frames());") == 3
    for name in ("HRESULT Resources::CopyResource(", "HRESULT Resources::ResolveSubresource("):
        body = code(SCENE / "Transfers.cpp", name)
        batch = body.index("native::Frames::Batch")
        scope_end = body.index("}", batch)
        assert "List()" not in body[batch:scope_end], f"{name} records a command inside the batch"
    frames = code(NATIVE / "Frames.cpp", "HRESULT Frames::Submit()")
    assert frames.index("FlushBarriers()") < frames.index("Close()"), "Submit closes the list with barriers held"
    discard = code(NATIVE / "Frames.cpp", "HRESULT Frames::Discard()")
    assert "barriers.clear()" in discard


PROGRAM = r"""
#include "Frames.h"
#include "Texture.h"
#include <d3d12sdklayers.h>
#include <dxgi1_4.h>
#include <wrl/client.h>
#include <cstdio>
#include <cstdlib>
using Microsoft::WRL::ComPtr;
using dx12::native::Frames;
using dx12::native::Texture;
#define CHECK(x) do { if (!(x)) { std::printf("failed line %d: %s\n", __LINE__, #x); std::exit(1); } } while (false)
#define OK(x) CHECK(SUCCEEDED(x))

static Frames::BarrierCounts since;
static Frames::BarrierCounts Delta(const Frames& frames)
{
    const auto now = frames.Barriers();
    const Frames::BarrierCounts delta{now.calls - since.calls, now.barriers - since.barriers};
    since = now;
    return delta;
}

int main()
{
    ComPtr<ID3D12Debug> debug;
    const bool layer = SUCCEEDED(D3D12GetDebugInterface(IID_PPV_ARGS(&debug)));
    if (layer) debug->EnableDebugLayer();
    ComPtr<IDXGIFactory4> factory;
    ComPtr<IDXGIAdapter> adapter;
    ComPtr<ID3D12Device> device;
    OK(CreateDXGIFactory1(IID_PPV_ARGS(&factory)));
    OK(factory->EnumWarpAdapter(IID_PPV_ARGS(&adapter)));
    OK(D3D12CreateDevice(adapter.Get(), D3D_FEATURE_LEVEL_11_0, IID_PPV_ARGS(&device)));
    ComPtr<ID3D12CommandQueue> queue;
    D3D12_COMMAND_QUEUE_DESC q{};
    OK(device->CreateCommandQueue(&q, IID_PPV_ARGS(&queue)));
    Frames frames;
    OK(frames.Initialize(device.Get(), queue.Get(), 2));
    D3D12_RESOURCE_DESC desc{D3D12_RESOURCE_DIMENSION_TEXTURE2D, 0, 16, 16, 1, 3, DXGI_FORMAT_R8G8B8A8_UNORM, {1, 0},
        D3D12_TEXTURE_LAYOUT_UNKNOWN, D3D12_RESOURCE_FLAG_NONE};
    Texture a, b;
    OK(a.Create(device.Get(), desc, D3D12_RESOURCE_STATE_COMMON));
    OK(b.Create(device.Get(), desc, D3D12_RESOURCE_STATE_COMMON));

    OK(frames.Begin(0));
    Delta(frames);
    OK(a.Transition(frames, D3D12_RESOURCE_STATE_COPY_DEST));
    OK(b.Transition(frames, D3D12_RESOURCE_STATE_COPY_DEST));
    auto d = Delta(frames);
    std::printf("single_calls=%llu\nsingle_barriers=%llu\n", d.calls, d.barriers);
    {
        Frames::Batch batch(frames);
        OK(a.Transition(frames, D3D12_RESOURCE_STATE_COPY_SOURCE));
        OK(b.Transition(frames, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE));
        std::printf("held_calls=%llu\n", frames.Barriers().calls - since.calls);
    }
    d = Delta(frames);
    std::printf("pair_calls=%llu\npair_barriers=%llu\n", d.calls, d.barriers);
    {
        Frames::Batch outer(frames);
        {
            Frames::Batch inner(frames);
            OK(a.Transition(frames, D3D12_RESOURCE_STATE_COPY_DEST));
        }
        std::printf("nested_calls_inside=%llu\n", frames.Barriers().calls - since.calls);
        OK(b.Transition(frames, D3D12_RESOURCE_STATE_COPY_DEST));
    }
    d = Delta(frames);
    std::printf("nested_calls=%llu\n", d.calls);
    {
        Frames::Batch batch(frames);
        OK(a.Transition(frames, D3D12_RESOURCE_STATE_COPY_SOURCE));
        OK(a.Transition(frames, D3D12_RESOURCE_STATE_COPY_DEST));
    }
    d = Delta(frames);
    std::printf("undone_calls=%llu\n", d.calls);
    CHECK(a.IsInState(0, D3D12_RESOURCE_STATE_COPY_DEST));
    {
        Frames::Batch batch(frames);
        OK(b.Transition(frames, D3D12_RESOURCE_STATE_COPY_SOURCE));
        OK(b.Transition(frames, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE));
    }
    d = Delta(frames);
    std::printf("chain_barriers=%llu\n", d.barriers);
    // Mips in three different states, then all of them to one state.
    OK(a.Transition(frames, D3D12_RESOURCE_STATE_COPY_SOURCE, 1));
    OK(a.Transition(frames, D3D12_RESOURCE_STATE_PIXEL_SHADER_RESOURCE, 2));
    Delta(frames);
    OK(a.Transition(frames, D3D12_RESOURCE_STATE_COMMON));
    d = Delta(frames);
    std::printf("mips_calls=%llu\nmips_barriers=%llu\n", d.calls, d.barriers);
    OK(b.Transition(frames, D3D12_RESOURCE_STATE_COMMON));
    OK(frames.Submit());
    OK(frames.WaitIdle());

    OK(frames.Begin(1));
    Delta(frames);
    {
        Frames::Batch batch(frames);
        OK(a.Transition(frames, D3D12_RESOURCE_STATE_COPY_DEST));
        OK(frames.Discard());
    }
    d = Delta(frames);
    std::printf("discard_calls=%llu\ndiscard_restored=%d\n", d.calls, int(a.IsInState(0, D3D12_RESOURCE_STATE_COMMON)));
    OK(frames.WaitIdle());

    UINT64 errors = 0;
    if (layer)
    {
        ComPtr<ID3D12InfoQueue> info;
        OK(device.As(&info));
        D3D12_MESSAGE_SEVERITY severities[]{D3D12_MESSAGE_SEVERITY_ERROR, D3D12_MESSAGE_SEVERITY_CORRUPTION};
        D3D12_INFO_QUEUE_FILTER filter{};
        filter.AllowList.NumSeverities = 2;
        filter.AllowList.pSeverityList = severities;
        OK(info->PushRetrievalFilter(&filter));
        errors = info->GetNumStoredMessagesAllowedByRetrievalFilter();
        for (UINT64 i = 0; i < errors; ++i)
        {
            SIZE_T size = 0;
            info->GetMessage(i, nullptr, &size);
            auto* message = static_cast<D3D12_MESSAGE*>(std::malloc(size));
            if (message && SUCCEEDED(info->GetMessage(i, message, &size))) std::printf("debug: %s\n", message->pDescription);
            std::free(message);
        }
    }
    std::printf("debug_layer=%d\ndebug_errors=%llu\n", int(layer), errors);
}
"""
