// Exercise renderer teardown without a GPU or a driver.
#include "test_util.h"
#include "../engine/src/Layers/xrRender/coop/device_note_snapshot.h"
#include <atomic>
#include <chrono>
#include <functional>
#include <future>

namespace
{
struct Ref
{
    std::atomic<unsigned> refs{1};
    unsigned AddRef() { return ++refs; }
    unsigned Release() { return --refs; }
};

struct Device : Ref
{
    std::function<void()> during_query;
    HRESULT GetDeviceRemovedReason()
    {
        if (during_query)
            during_query();
        return DXGI_ERROR_DEVICE_HUNG;
    }
};

struct Adapter : Ref
{
    HRESULT QueryVideoMemoryInfo(UINT, DXGI_MEMORY_SEGMENT_GROUP, DXGI_QUERY_VIDEO_MEMORY_INFO* info)
    {
        info->CurrentUsage = 4ull << 20;
        info->Budget = 8ull << 20;
        return S_OK;
    }
};

using Notes = coop_render::DeviceNoteSnapshot<Device, Adapter>;
}

TEST(gpu_snapshot_keeps_one_generation_until_the_last_reader)
{
    Device first, next;
    Adapter adapter;
    Notes notes;
    notes.set(&first, &adapter);
    std::promise<void> entered, resume;
    auto ready = resume.get_future();
    first.during_query = [&] { entered.set_value(); ready.wait(); };
    char text[256] = {};
    auto reader = std::async(std::launch::async, [&] { return notes.read(text, sizeof(text)); });
    const auto timeout = std::chrono::seconds(5);
    const bool started = entered.get_future().wait_for(timeout) == std::future_status::ready;
    auto writer = std::async(std::launch::async, [&] {
        notes.set(nullptr, nullptr);
        notes.set(&next, nullptr);
    });
    const bool replaced = writer.wait_for(timeout) == std::future_status::ready;
    const bool retained = first.refs == 2 && adapter.refs == 2;
    resume.set_value();
    writer.get();
    CHECK(reader.get());
    CHECK(started && replaced);
    CHECK(retained);
    char expected[256];
    xr_gpu::format_note(expected, sizeof(expected), DXGI_ERROR_DEVICE_HUNG, true, 4ull << 20, 8ull << 20);
    CHECK_EQ(std::string(text), std::string(expected));
    CHECK(first.refs == 1 && adapter.refs == 1);
    CHECK(notes.read(text, sizeof(text)));
    xr_gpu::format_note(expected, sizeof(expected), DXGI_ERROR_DEVICE_HUNG, false, 0, 0);
    CHECK_EQ(std::string(text), std::string(expected));
    notes.set(nullptr, nullptr);
    CHECK(next.refs == 1);
    CHECK(!notes.read(text, sizeof(text)));
}

TEST(gpu_snapshot_releases_both_references_after_driver_fault)
{
    Device device;
    Adapter adapter;
    Notes notes;
    device.during_query = [] { RaiseException(0xe0000001, 0, 0, nullptr); };
    notes.set(&device, &adapter);
    char text[256] = {};
    CHECK(!notes.read(text, sizeof(text)));
    notes.set(nullptr, nullptr);
    CHECK(device.refs == 1 && adapter.refs == 1);
}
