"""Independent command recorders may share a queue, never a mutable Frames object."""
import subprocess

import pytest

from native_slice import ROOT, build

pytestmark = pytest.mark.native


def test_two_recorders_reuse_slots_on_one_direct_queue(work):
    native = ROOT / "engine/src/Layers/xrRenderDX12/Native"
    source = work / "slots.cpp"
    source.write_text(PROGRAM, encoding="utf-8")
    exe = build(work, "cl /nologo /EHsc /std:c++17 /W4 /WX", [source, native / "Frames.cpp"],
                work / "slots.exe", [native], libs=["d3d12.lib", "dxgi.lib"])
    result = subprocess.run([exe], cwd=work, capture_output=True, text=True, timeout=60)
    print(result.stdout)
    assert result.returncode == 0, (result.stdout, result.stderr)
    assert "verified=512" in result.stdout


PROGRAM = r"""
#include "Frames.h"
#include <d3d12sdklayers.h>
#include <dxgi1_4.h>
#include <wrl/client.h>
#include <atomic>
#include <cstdio>
#include <cstdlib>
#include <thread>
#include <vector>

using Microsoft::WRL::ComPtr;
using dx12::native::Frames;
#define CHECK(x) do { if (!(x)) { std::printf("line %d %s\n", __LINE__, #x); std::exit(1); } } while(false)
#define OK(x) CHECK(SUCCEEDED(x))

static ComPtr<ID3D12Resource> buffer(ID3D12Device* device, bool upload, UINT count)
{
    D3D12_HEAP_PROPERTIES heap{};
    heap.Type = upload ? D3D12_HEAP_TYPE_UPLOAD : D3D12_HEAP_TYPE_READBACK;
    D3D12_RESOURCE_DESC desc{};
    desc.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
    desc.Width = count * sizeof(UINT);
    desc.Height = desc.DepthOrArraySize = desc.MipLevels = 1;
    desc.SampleDesc.Count = 1;
    desc.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
    ComPtr<ID3D12Resource> resource;
    OK(device->CreateCommittedResource(&heap, D3D12_HEAP_FLAG_NONE, &desc,
        upload ? D3D12_RESOURCE_STATE_GENERIC_READ : D3D12_RESOURCE_STATE_COPY_DEST,
        nullptr, IID_PPV_ARGS(&resource)));
    return resource;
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
    D3D12_COMMAND_QUEUE_DESC desc{};
    desc.Type = D3D12_COMMAND_LIST_TYPE_DIRECT;
    OK(device->CreateCommandQueue(&desc, IID_PPV_ARGS(&queue)));
    std::atomic<int> ready{0};
    constexpr UINT count = 256;
    auto record = [&](UINT base) {
        auto src = buffer(device.Get(), true, 2);
        auto dst = buffer(device.Get(), false, count);
        Frames frames;
        OK(frames.Initialize(device.Get(), queue.Get(), 2));
        D3D12_RANGE empty{};
        void* address = nullptr;
        OK(src->Map(0, &empty, &address));
        UINT64 tickets[2]{};
        for (UINT i = 0; i < count; ++i)
        {
            UINT slot = i % 2;
            OK(frames.Begin(slot));
            CHECK(frames.CompletedSubmission() >= tickets[slot]);
            if (i == 0)
            {
                // Both lists must be open before the first submission.
                ++ready;
                while (ready.load() != 2) std::this_thread::yield();
            }
            static_cast<UINT*>(address)[slot] = base + i;
            frames.List()->CopyBufferRegion(dst.Get(), i * sizeof(UINT), src.Get(), slot * sizeof(UINT), sizeof(UINT));
            OK(frames.Submit());
            tickets[slot] = frames.LastSubmission();
            CHECK(tickets[slot] > 0);
        }
        OK(frames.WaitIdle());
        src->Unmap(0, nullptr);
        OK(dst->Map(0, nullptr, &address));
        for (UINT i = 0; i < count; ++i) CHECK(static_cast<const UINT*>(address)[i] == base + i);
        dst->Unmap(0, &empty);
    };
    std::thread first(record, 1000u);
    std::thread second(record, 2000u);
    first.join();
    second.join();
    OK(device->GetDeviceRemovedReason());
    if (debug)
    {
        ComPtr<ID3D12InfoQueue> info;
        OK(device.As(&info));
        for (UINT64 i = 0; i < info->GetNumStoredMessages(); ++i)
        {
            SIZE_T size = 0;
            OK(info->GetMessage(i, nullptr, &size));
            std::vector<unsigned char> bytes(size);
            auto* msg = reinterpret_cast<D3D12_MESSAGE*>(bytes.data());
            OK(info->GetMessage(i, msg, &size));
            if (msg->Severity <= D3D12_MESSAGE_SEVERITY_ERROR)
            {
                std::printf("%s\n", msg->pDescription);
                return 1;
            }
        }
    }
    std::printf("verified=%u debug=%d\n", count * 2, debug ? 1 : 0);
}
"""
