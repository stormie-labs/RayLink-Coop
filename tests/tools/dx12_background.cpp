// Standalone peer workload. Compile with cl /O2 /EHsc /std:c++17 dx12_background.cpp d3d12.lib.
// Run dx12_background.exe <seconds> [1080p] alongside the client and once without it.
// The 60 Hz deadline includes waking up and copying 256 KiB or one 1080p RGBA frame.
// This measures scheduling contention, not desktop presentation or input lag.
// Compare matching UTC windows on the same adapter. Misses include skipped slots.
#define NOMINMAX
#include <windows.h>
#include <d3d12.h>
#include <wrl/client.h>
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <stdexcept>
#include <vector>

using Microsoft::WRL::ComPtr;
using Clock = std::chrono::steady_clock;
using namespace std::chrono;

void check(HRESULT result) {
    if (FAILED(result)) {
        std::fprintf(stderr, "D3D12 HRESULT 0x%08lx\n", static_cast<unsigned long>(result));
        throw std::runtime_error("D3D12 operation failed");
    }
}

struct Handle {
    HANDLE value;
    explicit Handle(HANDLE handle) : value(handle) {
        if (!value) throw std::runtime_error("could not create wait handle");
    }
    ~Handle() { CloseHandle(value); }
};

ComPtr<ID3D12Resource> buffer(ID3D12Device* device, D3D12_HEAP_TYPE type,
                            D3D12_RESOURCE_STATES state, UINT64 copyBytes) {
    D3D12_HEAP_PROPERTIES heap{};
    heap.Type = type;
    heap.CreationNodeMask = heap.VisibleNodeMask = 1;
    D3D12_RESOURCE_DESC desc{};
    desc.Dimension = D3D12_RESOURCE_DIMENSION_BUFFER;
    desc.Width = copyBytes;
    desc.Height = desc.DepthOrArraySize = desc.MipLevels = 1;
    desc.SampleDesc.Count = 1;
    desc.Layout = D3D12_TEXTURE_LAYOUT_ROW_MAJOR;
    ComPtr<ID3D12Resource> result;
    check(device->CreateCommittedResource(&heap, D3D12_HEAP_FLAG_NONE, &desc, state,
                                          nullptr, IID_PPV_ARGS(&result)));
    return result;
}

double ms(Clock::duration elapsed) {
    return duration<double, std::milli>(elapsed).count();
}

double percentile(std::vector<double>& values, double fraction) {
    if (values.empty()) return -1;
    std::sort(values.begin(), values.end());
    return values[static_cast<size_t>(std::ceil(values.size() * fraction)) - 1];
}

long long utcMillis() {
    FILETIME now{};
    GetSystemTimePreciseAsFileTime(&now);
    ULARGE_INTEGER ticks{};
    ticks.LowPart = now.dwLowDateTime;
    ticks.HighPart = now.dwHighDateTime;
    return static_cast<long long>((ticks.QuadPart - 116444736000000000ULL) / 10000);
}

int main(int argc, char** argv) try {
    char* end = nullptr;
    const bool fullHD = argc == 3 && std::strcmp(argv[2], "1080p") == 0;
    const long count = argc == 2 || fullHD ? std::strtol(argv[1], &end, 10) : 0;
    if (count < 1 || count > 3600 || !end || *end)
        throw std::runtime_error("usage: dx12_background.exe seconds (1-3600) [1080p]");
    const UINT64 copyBytes = fullHD ? 1920 * 1080 * 4 : 256 * 1024;
    std::fprintf(stderr, "bytes per copy %llu\n", copyBytes);
    ComPtr<ID3D12Device> device;
    check(D3D12CreateDevice(nullptr, D3D_FEATURE_LEVEL_11_0, IID_PPV_ARGS(&device)));
    const LUID adapter = device->GetAdapterLuid();
    std::fprintf(stderr, "DX12 adapter LUID %08lx:%08lx\n",
                 static_cast<unsigned long>(adapter.HighPart), static_cast<unsigned long>(adapter.LowPart));
    D3D12_COMMAND_QUEUE_DESC queueDesc{};
    queueDesc.Type = D3D12_COMMAND_LIST_TYPE_DIRECT;
    ComPtr<ID3D12CommandQueue> queue;
    check(device->CreateCommandQueue(&queueDesc, IID_PPV_ARGS(&queue)));
    auto source = buffer(device.Get(), D3D12_HEAP_TYPE_UPLOAD, D3D12_RESOURCE_STATE_GENERIC_READ, copyBytes);
    auto dest = buffer(device.Get(), D3D12_HEAP_TYPE_DEFAULT, D3D12_RESOURCE_STATE_COPY_DEST, copyBytes);
    ComPtr<ID3D12CommandAllocator> allocator;
    check(device->CreateCommandAllocator(queueDesc.Type, IID_PPV_ARGS(&allocator)));
    ComPtr<ID3D12GraphicsCommandList> list;
    check(device->CreateCommandList(0, queueDesc.Type, allocator.Get(), nullptr, IID_PPV_ARGS(&list)));
    list->CopyBufferRegion(dest.Get(), 0, source.Get(), 0, copyBytes);
    check(list->Close());
    ComPtr<ID3D12Fence> fence;
    check(device->CreateFence(0, D3D12_FENCE_FLAG_NONE, IID_PPV_ARGS(&fence)));
    Handle completion(CreateEventW(nullptr, FALSE, FALSE, nullptr));
    Handle timer(CreateWaitableTimerExW(nullptr, nullptr, CREATE_WAITABLE_TIMER_HIGH_RESOLUTION,
                                       TIMER_MODIFY_STATE | SYNCHRONIZE));
    ID3D12CommandList* lists[]{list.Get()};
    UINT64 serial = 0;
    auto warm = Clock::now();
    queue->ExecuteCommandLists(1, lists);
    check(queue->Signal(fence.Get(), ++serial));
    check(fence->SetEventOnCompletion(serial, completion.value));
    if (WaitForSingleObject(completion.value, 2000) != WAIT_OBJECT_0)
        throw std::runtime_error("GPU warmup timed out");
    std::fprintf(stderr, "warmup %.3f ms\n", ms(Clock::now() - warm));

    const auto start = Clock::now() + milliseconds(50);
    const auto startUtc = utcMillis() + 50;
    std::puts("utc_start_ms,second,slots,completed,misses,skipped,wake_p95_ms,wake_p99_ms,gpu_p95_ms,gpu_p99_ms,total_p95_ms,total_p99_ms");
    for (long second = 0; second < count; ++second) {
        std::vector<double> wake, gpu, total;
        wake.reserve(60);
        gpu.reserve(60);
        total.reserve(60);
        int misses = 0;
        int skipped = 0;
        for (long slot = second * 60; slot < (second + 1) * 60; ++slot) {
            const auto deadline = start + nanoseconds(slot * 1000000000LL / 60);
            const auto next = start + nanoseconds((slot + 1) * 1000000000LL / 60);
            for (auto now = Clock::now(); now < deadline; now = Clock::now()) {
                LARGE_INTEGER due{};
                due.QuadPart = -std::max(1LL, duration_cast<nanoseconds>(deadline - now).count() / 100);
                if (!SetWaitableTimer(timer.value, &due, 0, nullptr, nullptr, FALSE) ||
                    WaitForSingleObject(timer.value, 1000) != WAIT_OBJECT_0)
                    throw std::runtime_error("scheduler wait failed");
            }
            const auto submitted = Clock::now();
            if (submitted >= next || fence->GetCompletedValue() < serial) {
                ++skipped;
                ++misses;
                continue;
            }
            wake.push_back(ms(submitted - deadline));
            queue->ExecuteCommandLists(1, lists);
            check(queue->Signal(fence.Get(), ++serial));
            // Poll after a bounded wait even if a previous signal arrives late.
            check(fence->SetEventOnCompletion(serial, completion.value));
            auto result = WaitForSingleObject(completion.value, 16);
            while (result == WAIT_OBJECT_0 && fence->GetCompletedValue() < serial && Clock::now() < next)
                result = WaitForSingleObject(completion.value, 1);
            if (result == WAIT_FAILED) throw std::runtime_error("GPU fence wait failed");
            const auto finished = Clock::now();
            if (fence->GetCompletedValue() < serial) {
                ++misses;
                continue;
            }
            if (fence->GetCompletedValue() == UINT64_MAX) throw std::runtime_error("GPU device removed");
            gpu.push_back(ms(finished - submitted));
            total.push_back(ms(finished - deadline));
            if (finished >= next) ++misses;
        }
        std::printf("%lld,%ld,60,%zu,%d,%d,%.3f,%.3f,%.3f,%.3f,%.3f,%.3f\n",
                    startUtc + second * 1000, second, total.size(), misses, skipped,
                    percentile(wake, .95), percentile(wake, .99), percentile(gpu, .95),
                    percentile(gpu, .99), percentile(total, .95), percentile(total, .99));
        std::fflush(stdout);
    }
    if (fence->GetCompletedValue() < serial &&
        WaitForSingleObject(completion.value, 2000) != WAIT_OBJECT_0)
        throw std::runtime_error("outstanding GPU work did not finish");
    return 0;
} catch (const std::exception& error) {
    std::fprintf(stderr, "%s\n", error.what());
    return 1;
}
