"""A fresh material may read its bump name before image completion. Retry still refreshes it."""
import os
import subprocess

import pytest

from native_slice import ROOT, build, definition, scratch
from travel_render_loads import render_loads


@pytest.mark.native
def test_material_metadata_and_image_publication():
    layers = ROOT / "engine/src/Layers"
    texture = layers / "xrRenderDX10/dx10SH_Texture.cpp"
    code = PROBE.replace("@PRELOAD@", definition(texture, "void CTexture::Preload()"))
    code = code.replace("@BUMP@", definition(layers / "xrRenderDX12/TextureImages.cpp", "shared_str CTexture::BumpName()"))
    resources = layers / "xrRenderDX10/dx10ResourceManager_Resources.cpp"
    registry = layers / "xrRenderDX12/TextureRegistry.cpp"
    code = code.replace("@REQUEUE@", definition(registry, "void dx12::TextureRegistry::Queue("))
    code = code.replace("@ACQUIRE@", definition(registry, "ref_texture dx12::TextureRegistry::AcquireLocked("))
    code = code.replace("@COLLECT@", definition(registry, "void dx12::TextureRegistry::Collect("))
    code = code.replace("@QUEUE@", definition(registry, "void dx12::TextureRegistry::QueueLocked("))
    code = code.replace("@PREFETCH@", definition(registry, "void dx12::TextureRegistry::Prefetch("))
    code = code.replace("@DRAIN@", definition(registry, "void dx12::TextureRegistry::Drain("))
    code = code.replace("@CREATE@", definition(resources, "ref_texture CResourceManager::_CreateTexture("))
    report = definition(layers / "xrRenderDX12/LevelLoadTimings.h", "class LevelLoadTimings")
    # Inject a throwing allocation into this slice only, after one successful slot.
    insert = "emplace(shader, textures)"
    assert report.count(insert) == 1
    code = code.replace("@REPORT@", report.replace(insert, "emplace(probeShader(shader), textures)"))
    with scratch("material_metadata") as work:
        unit = work / "metadata.cpp"
        unit.write_text(code, encoding="utf-8")
        exe = build(work, "cl /nologo /std:c++17 /EHsc /O2 /W4 /WX", [unit], work / "metadata.exe",
                    [layers / "xrRenderDX12"])
        for early, timings in (("0", "1"), ("1", "1"), ("1", "0")):
            env = dict(os.environ, RAYLINK_DX12_EARLY_BUMP=early, RAYLINK_DX12_SHADER_TIMINGS=timings)
            result = subprocess.run([exe, early, timings], env=env, cwd=work, check=True, timeout=20,
                                    stdout=subprocess.PIPE, text=True)
            full, skipped = render_loads(result.stdout.splitlines())
            if timings == "1":
                assert full["shader_profile"]["missing"] == skipped["shader_profile"]["missing"] == []
                assert full["shader_profile"]["stages"]["compile_calls"] == 1
                assert full["shader_profile"]["cache"]["generated_hits"] == 1
                assert skipped["shader_profile"]["load"]["slowest_slot"] == 1
                pairs = full["shader_profile"]["material_pairs"]
                assert (pairs["unique_pairs"], pairs["repeated_pairs"]) == (3, 1)
                fresh = skipped["shader_profile"]["material_pairs"]
                assert (fresh["unique_pairs"], fresh["repeated_pairs"], fresh["repeated_ms"]) == (1, 0, 0)
            else:
                assert "shader_profile" not in full and "shader_profile" not in skipped


PROBE = r"""
#define RAYLINK_DX12
#include "Scene/TextureLoads.h"
#include "ShaderLoadTimings.h"
#include <atomic>
#include <cassert>
#include <cstdarg>
#include <cstdio>
#include <functional>
#include <map>
#include <memory>
#include <utility>
#include <set>
#include <string>
#include <future>
#include <thread>
#include <vector>
using namespace std::chrono_literals;
using namespace dx12::shader_load;
using shared_str = int;
namespace dx12 {
struct ShaderSourceCrcStats { bool fast{}; unsigned long long calls{}, us{}; };
ShaderSourceCrcStats shaderSourceCrcStats() { return {}; }
thread_local std::string logText;
void Msg(const char* fmt, ...) {
    char text[1024];
    va_list args;
    va_start(args, fmt);
    int n = vsnprintf(text, sizeof(text), fmt, args);
    va_end(args);
    assert(n > 0 && size_t(n) < sizeof(text));
    logText += text;
    logText += "\n";
}
struct LevelLoadMarks {
    void BeginShaders() {}
    void EndShaders() {}
    void Geometry() {}
    void Visuals() {}
};
const char* probeShader(const char* shader) {
    if (std::string(shader) == "throw-on-insert") throw std::bad_alloc{};
    return shader;
}
@REPORT@;
unsigned long long reportId(const std::string& report, bool timing) {
    if (!timing) {
        assert(report.find("load_id=") == std::string::npos);
        assert(report.find("[DX12-shader-") == std::string::npos);
        return 0;
    }
    unsigned long long id = 0;
    for (const char* marker : {"[DX12-load]", "[DX12-material-pairs]", "[DX12-shader-load]", "[DX12-shader-stages]", "[DX12-shader-cache]"}) {
        const auto start = report.find(marker);
        assert(start != std::string::npos);
        const auto line = report.substr(start, report.find("* [", start) - start);
        const auto pos = line.find(" load_id=");
        assert(pos != std::string::npos && pos == line.rfind(" load_id="));
        const auto digits = line.substr(pos + 9, line.find_first_of(" \n", pos + 9) - (pos + 9));
        const auto value = std::stoull(digits);
        assert(value && digits == std::to_string(value) && (!id || id == value));
        id = value;
    }
    return id;
}
void checkReport(bool timing) {
    LevelLoadTimings level;
    std::this_thread::sleep_for(12ms);
    level.BeginShaders();
    { LevelLoadTimings::MaterialSlot slot(level, 1, "shader", "texture"); }
    { LevelLoadTimings::MaterialSlot slot(level, 2, "shader", "texture,second"); }
    { LevelLoadTimings::MaterialSlot slot(level, 4, "shader", "texture"); }
    { LevelLoadTimings::MaterialSlot slot(level, 5, "Shader", "texture"); }
    { RL_SHADER_TIME(find, sourceLookup); RL_SHADER_COUNT(requests); }
    { RL_SHADER_TIME(find, sourceLookup); RL_SHADER_COUNT(requests); }
    RL_SHADER_COUNT(misses);
    { RL_SHADER_TIME(hit, variants); RL_SHADER_TIME(file, cache); RL_SHADER_STOP(file); RL_SHADER_COUNT(generatedHits); }
    { RL_SHADER_TIME(miss, variants); RL_SHADER_TIME(compiler, compile); }
    { RL_SHADER_TIME(aborted, variants); }
    level.EndShaders();
    RL_SHADER_COUNT(requests);
    std::this_thread::sleep_for(12ms);
    level.BeginPhase();
    level.EndGeometry();
    level.Report(6);
    const auto next = logText.find("* [", logText.find("[DX12-load]"));
    assert((logText.substr(0, next).find("before_shaders_ms=") != std::string::npos) == timing);
    for (const std::string key : {"before_shaders_ms=", "shaders_to_geometry_ms="}) {
        const auto pos = logText.find(key);
        assert((pos != std::string::npos) == timing);
        if (timing) assert(std::stod(logText.substr(pos + key.size())) >= 10.0);
    }
    LevelLoadTimings skipped;
    skipped.BeginShaders();
    { LevelLoadTimings::MaterialSlot slot(skipped, 1, "shader", "texture"); }
    skipped.EndShaders();
    const auto first = reportId(logText, timing);
    const auto offset = logText.size();
    skipped.Report(2);
    const auto second = reportId(logText.substr(offset), timing);
    const auto fullReport = logText.substr(0, offset);
    const auto freshReport = logText.substr(offset);
    assert((fullReport.find("unique_pairs=3 repeated_pairs=1") != std::string::npos) == timing);
    assert((freshReport.find("unique_pairs=1 repeated_pairs=0 repeated_ms=0.000") != std::string::npos) == timing);
    const auto pairLine = fullReport.find("[DX12-material-pairs]");
    assert((pairLine != std::string::npos) == timing);

    std::fputs(logText.c_str(), stdout);
    if (timing) {
        const auto start = logText.size();
        LevelLoadTimings partial;
        partial.BeginShaders();
        { LevelLoadTimings::MaterialSlot slot(partial, 1, "shader", "texture"); }
        { LevelLoadTimings::MaterialSlot slot(partial, 2, "throw-on-insert", "texture"); }
        { LevelLoadTimings::MaterialSlot slot(partial, 3, "shader", "texture"); }
        partial.EndShaders();
        partial.Report(4);
        const auto failed = logText.substr(start);
        assert(reportId(failed, true) > second);
        assert(failed.find("pairs_unavailable=allocation") != std::string::npos);
        assert(failed.find("unique_pairs=") == std::string::npos);
        assert(failed.find("material_calls=3 ") != std::string::npos);
    }
    if (timing) {
        assert(second > first);
        std::vector<std::future<unsigned long long>> workers;
        for (int i = 0; i < 8; ++i)
            workers.push_back(std::async(std::launch::async, [&level] {
                logText.clear();
                level.Report(6);
                return reportId(logText, true);
            }));
        std::set<unsigned long long> ids{first, second};
        for (auto& worker : workers) assert(ids.insert(worker.get()).second);
    }
    assert((logText.find("shaders_to_geometry_ms=-1.000") != std::string::npos) == timing);
    assert(logText.find("shader_slots=6") != std::string::npos);
    assert((logText.find("vs_ps_hits=1 vs_ps_misses=1 variants=3") != std::string::npos) == timing);
    assert((logText.find("cache_hits=1 cache_files=1") != std::string::npos) == timing);
    assert((logText.find("vs_ps_lookup_ms=") != std::string::npos) == timing);
    assert((logText.find("compile_calls=1") != std::string::npos) == timing);
}
}
enum class ECoreParams { r4_dev };
struct { struct { bool test(ECoreParams) { return false; } } ParamsData; } Core;
struct Descriptions {
    int reads = 0, bump = 7;
    int GetBumpName(int) { ++reads; return bump; }
    int GetMaterial(int) { return 12; }
};
struct { Descriptions m_textures_description; bool b_is_Ready = true; } Device, *DEV = &Device;
struct CTexture {
    dx12::scene::TextureLoadState load;
    int cName{}, m_material{}, m_bumpmap{}, image{};
    unsigned dwFlags{};
    std::string set_name(const char* name) { return name; }
    void Load() { assert(false); }
    void Preload();
    shared_str BumpName();
    void wait_for_loading() { load.Wait(); }
    void LoadTask() { Preload(); image = 42; }
};
@PRELOAD@
@BUMP@
struct Tasks {
    std::function<void()> job;
    template<class F> void run(F f) { job = f; }
    void wait() { if (job) job(); job = {}; }
};
// Only the registry owns these test objects. TextureLoads still exercises its
// real reservations, queued callables, cancellation and completion.
struct ref_texture {
    CTexture* p;
    ref_texture(CTexture* value) : p(value) {}
    CTexture* _get() const { return p; }
    CTexture* operator->() const { return p; }
};
struct xr_resource_flagged { enum { RF_REGISTERED = 1 }; };
struct xrCriticalSectionGuard { explicit xrCriticalSectionGuard(int) {} };
template<class T> T* xr_new() { return new T; }
using LPCSTR = const char*;
using string_path = char[512];
#define PROF_EVENT(x) ((void)0)
#define Msg(...) assert(false)
#define R_ASSERT assert
#define xr_strcmp strcmp
#define xr_strcpy strcpy_s
#define stricmp _stricmp
#define mk_pair std::make_pair
void fix_texture_name(char*) {}
template<class T> using xr_vector=std::vector<T>;
#include "TextureRegistry.h"
Tasks textures_load_tasks;
class CResourceManager {
public:
    std::map<std::string,CTexture*> m_textures;
    int creationGuard{};
    dx12::TextureRegistry textureRegistry{*this};
    ref_texture _CreateTexture(LPCSTR);
    void QueueFresh(CTexture* t) { textureRegistry.QueueLocked(t,true); }
    void CollectCompleted() { textureRegistry.Collect(); }
    size_t Prefetched() { return textureRegistry.prefetched.size(); }
    ~CResourceManager() { for (auto entry : m_textures) delete entry.second; }
};
@ACQUIRE@
@REQUEUE@
@COLLECT@
@QUEUE@
@PREFETCH@
@DRAIN@
#ifdef RAYLINK_DX12
@CREATE@
struct HeldCopy {
    std::promise<void>* entered{};
    std::shared_future<void> resume;
    HeldCopy& operator=(const HeldCopy&) {
        entered->set_value();
        resume.wait();
        return *this;
    }
};
void lostReservationReleasesPin() {
    struct RacingRef {
        std::shared_ptr<CTexture> texture = std::make_shared<CTexture>();
        RacingRef() = default;
        RacingRef(const RacingRef& other) : texture(other.texture) {
            // A synchronous loader wins between Queue's initial check and Reserve.
            assert(texture->load.Reserve());
        }
        CTexture* operator->() const { return texture.get(); }
    };
    RacingRef owner;
    Tasks tasks;
    dx12::scene::TextureLoads<RacingRef> loads;
    char why[256]{};
    assert(loads.Queue(tasks, owner, why, sizeof(why), true));
    assert(!tasks.job && owner->load.Pending() && !owner->load.Preloaded());
    assert(owner.texture.use_count() == 1);
    assert(loads.Collect().empty());
    owner->load.Cancel();
}
void cancelDuringCopy() {
    dx12::scene::TextureLoadState state;
    assert(state.Reserve(true));
    std::promise<void> entered, resume, canceling;
    HeldCopy src{}, dst{&entered, resume.get_future().share()};
    auto reader = std::async(std::launch::async, [&]{ return state.CopyMetadata(src, dst); });
    entered.get_future().wait();
    auto cancel = std::async(std::launch::async, [&]{ canceling.set_value(); state.Cancel(); });
    canceling.get_future().wait();
    assert(cancel.wait_for(20ms) == std::future_status::timeout);
    resume.set_value();
    assert(reader.get() == dx12::scene::TextureLoadState::MetadataRead::early);
    cancel.get();
    assert(state.Reserve() && !state.Preloaded());
    state.Cancel();
}
int main(int, char** argv) {
    const bool early = *argv[1] == '1', timing = *argv[2] == '1';
    Session session;
    assert(!EarlyBump());
    session.Begin();
    assert(EarlyBump() == early);
    assert(std::async(std::launch::async, [] { return !EarlyBump(); }).get());
    auto& desc = Device.m_textures_description;
    CResourceManager registry;
    auto& tasks = textures_load_tasks;
    auto owner = registry._CreateTexture("base");
    assert(registry._CreateTexture("base")._get() == owner._get());
    assert(owner->load.Pending() && owner->load.Preloaded() == early);
    std::promise<void> waiting;
    auto image = std::async(std::launch::async, [&]{ waiting.set_value(); owner->load.Wait(); return owner->image; });
    waiting.get_future().wait();
    assert(image.wait_for(20ms) == std::future_status::timeout);
    if (early) assert(owner->BumpName() == 7); // No worker has started.
    std::thread worker([&]{ std::this_thread::sleep_for(40ms); tasks.job(); });
    auto start = std::chrono::steady_clock::now();
    assert(owner->BumpName() == 7);
    double ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now()-start).count();
    worker.join();
    assert(image.get() == 42 && owner->load.Ready() && !owner->load.Preloaded());
    assert(desc.reads == (early ? 1 : 2) && owner->m_material == 12);
    std::printf("synthetic 40ms image delay, early=%d bump_ms=%.3f metadata_reads=%d\n", int(early), ms, desc.reads);
    session.End();
    assert(!EarlyBump());
    assert((session.stats.earlyReads > 0) == (early && timing));
    assert(session.stats.textures.calls == (timing ? 2u : 0u));
    if (early || !timing) assert(session.stats.bumpWait.calls == 0);

    owner->load.Reset();
    owner->Preload();
    registry.QueueFresh(owner._get());
    tasks.job = {}; // Canceled without running, retry must refresh from the changed description.
    assert(!owner->load.Pending() && !owner->load.Preloaded());
    desc.bump = 81;
    registry.textureRegistry.Queue(owner._get());
    std::promise<void> retrying;
    auto retry = std::async(std::launch::async, [&]{ retrying.set_value(); return owner->BumpName(); });
    retrying.get_future().wait();
    assert(retry.wait_for(20ms) == std::future_status::timeout);
    tasks.job();
    assert(retry.get() == 81);
    tasks.job = {};
    registry.textureRegistry.Prefetch("next");
    assert(registry.Prefetched() == 1);
    auto next = registry._CreateTexture("next");
    assert(registry.Prefetched() == 0 && next->load.Pending());
    registry.textureRegistry.Prefetch("next");
    registry.CollectCompleted();
    assert(next->load.Pending() && registry.Prefetched() == 1);
    registry.textureRegistry.Drain();
    assert(next->load.Ready() && registry.Prefetched() == 0);
    cancelDuringCopy();
    lostReservationReleasesPin();
    dx12::checkReport(timing);
}
"""
