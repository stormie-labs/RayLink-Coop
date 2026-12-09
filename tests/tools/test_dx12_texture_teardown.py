"""Device teardown must drain both queued work and prefetched pins before dropping the registry."""
import subprocess

from native_slice import ROOT, build, definition, scratch


def test_device_recreation_drains_pending_images():
    src = ROOT / "engine/src"
    layers = src / "Layers"
    dx = layers / "xrRenderDX12"
    resource = layers / "xrRenderDX10/dx10ResourceManager_Resources.cpp"
    device = layers / "xrRender/dxRenderDeviceRender.cpp"
    refs = (src / "xrCore/xr_resource.h").read_text(encoding="utf-8-sig")
    refs = refs[refs.index("template <class T>\nclass resptr_base"):refs.index("// res_ptr == res_ptr")]
    code = PROBE.replace("@REFS@", refs)
    code = code.replace("@CREATE@", definition(resource, "ref_texture CResourceManager::_CreateTexture("))
    image = dx / "TextureImages.cpp"
    code = code.replace("@LOAD@", definition(image, "void CTexture::Load()"))
    code = code.replace("@ENSURE@", definition(image, "bool EnsureTextureLoaded("))
    registry = dx / "TextureRegistry.cpp"
    methods = ("ref_texture dx12::TextureRegistry::AcquireLocked(", "void dx12::TextureRegistry::QueueLocked(",
               "void dx12::TextureRegistry::Queue(", "void dx12::TextureRegistry::Prefetch(", "void dx12::TextureRegistry::Collect(",
               "void dx12::TextureRegistry::Drain(", "template<>\nvoid resptr_base<CTexture>::_dec()")
    code = code.replace("@REGISTRY@", "\n".join(definition(registry, method) for method in methods))
    calls = ("OnDeviceDestroy", "DestroyHW", "ResourcesPrefetchCreateTexture")
    code = code.replace("@DEVICE@", "\n".join(definition(device, "void dxRenderDeviceRender::" + name + "(")
                                               for name in calls))
    with scratch("texture_teardown") as work:
        unit = work / "teardown.cpp"
        unit.write_text(code, encoding="utf-8")
        exe = build(work, "cl /nologo /EHsc /std:c++17", [unit], work / "teardown.exe", [dx])
        subprocess.run([exe], cwd=work, check=True, timeout=20)


PROBE = r"""
#define RAYLINK_DX12
#include "Scene/TextureLoads.h"
#include "ShaderLoadTimings.h"
#include <cassert>
#include <future>
#include <map>
#include <mutex>
#include <ppl.h>
#include <string>
using namespace std::chrono_literals;
using u32=unsigned;
using string_path=char[512];
#define ICF inline
#define PROF_EVENT(x) ((void)0)
#define Msg(...) assert(false)
#define R_ASSERT assert
#define xr_strcmp strcmp
#define xr_strcpy strcpy_s
#define stricmp _stricmp
#define mk_pair std::make_pair
void fix_texture_name(char*) {}
template<class T> void xr_delete(T*& p) { delete p; p=nullptr; }
template<class T> T* xr_new() { return new T; }
@REFS@
thread_local unsigned depth{};
struct xrCriticalSectionGuard {
    std::recursive_mutex& lock;
    explicit xrCriticalSectionGuard(std::recursive_mutex& m):lock(m) { lock.lock(); ++depth; }
    ~xrCriticalSectionGuard() { --depth; lock.unlock(); }
};
std::promise<void> started, waiting, releaseWorker;
std::shared_future<void> resume;
unsigned loaded{}, destroyed{}, managers{}, devices{}, resets{};
struct {
    concurrency::task_group tasks;
    bool discard{};
    unsigned discarded{};
    template<class F> void run(F work) {
        if (discard) { ++discarded; return; }
        tasks.run(work);
    }
    void wait() {
        assert(!depth);
        waiting.set_value();
        assert(tasks.wait()==concurrency::completed);
    }
} textures_load_tasks;
struct { bool b_is_Ready=true; } Device;
struct xr_resource_flagged { enum { RF_REGISTERED=1 }; };
struct CTexture : xr_resource_flagged {
    std::atomic<u32> dwReference{};
    u32 dwFlags{};
    std::string cName;
    dx12::scene::TextureLoadState load;
    const char* set_name(const char* name) { cName=name; return cName.c_str(); }
    void Preload() { assert(depth); }
    void wait_for_loading() const { load.Wait(); }
    void Load();
    void LoadTask() {
        if (textures_load_tasks.discard) { assert(!depth); ++loaded; return; }
        started.set_value();
        resume.wait();
        ++loaded;
    }
    ~CTexture();
};
template<> void resptr_base<CTexture>::_dec();
struct resptrcode_texture : resptr_base<CTexture> {};
using ref_texture=resptr_core<CTexture,resptrcode_texture>;
template<class T> using xr_vector=std::vector<T>;
#include "TextureRegistry.h"
class CResourceManager {
public:
    std::recursive_mutex creationGuard;
    std::map<std::string,CTexture*> m_textures;
    dx12::TextureRegistry textureRegistry{*this};
    ref_texture _CreateTexture(LPCSTR);
    void CollectCompleted() { textureRegistry.Collect(); }
    void OnDeviceDestroy(BOOL) { assert(m_textures.empty() && destroyed==loaded); ++resets; }
    ~CResourceManager() { assert(m_textures.empty() && destroyed==loaded); ++managers; }
};
struct dxRenderDeviceRender {
    CResourceManager* Resources{};
    struct { void destroy() {} } m_WireShader,m_SelectionShader;
    void OnDeviceDestroy(BOOL);
    void DestroyHW();
    void ResourcesPrefetchCreateTexture(LPCSTR);
} renderer;
#define DEV renderer.Resources
struct { void OnDeviceDestroy() { assert(resets==devices+1); } } RCache;
struct { void DestroyDevice() { assert(!DEV && managers==devices+1); ++devices; } } HW;
CTexture::~CTexture() {
    assert(!depth && load.Ready() && !(dwFlags & RF_REGISTERED));
    assert(DEV && !DEV->m_textures.count(cName));
    ++destroyed;
}
@REGISTRY@
#ifdef RAYLINK_DX12
@CREATE@
@DEVICE@
@LOAD@
namespace dx12 {
@ENSURE@
}
void retryDroppedSubmission(unsigned round) {
    // A material registered before the device becomes ready queues on first bind.
    // Drop that callable without running it. The waiting caller must recover once.
    Device.b_is_Ready=false;
    auto owner=DEV->_CreateTexture("retry");
    Device.b_is_Ready=true;
    textures_load_tasks.discard=true;
    const auto before=loaded;
    assert(dx12::EnsureTextureLoaded(*owner._get()));
    assert(dx12::EnsureTextureLoaded(*owner._get()));
    assert(owner->load.Ready() && loaded==before+1 && textures_load_tasks.discarded==round+1);
    textures_load_tasks.discard=false;
}
int main() {
    for (unsigned round=0;round<2;++round) {
        renderer.Resources=new CResourceManager;
        for (bool final:{false,true}) {
            if (final) retryDroppedSubmission(round);
            started={}; waiting={}; releaseWorker={};
            resume=releaseWorker.get_future().share();
            renderer.ResourcesPrefetchCreateTexture("material");
            started.get_future().wait();
            // Periodic collection must retire the canceled queue pin, leave
            // pending work live and release final references outside the lock.
            DEV->CollectCompleted();
            assert(DEV->m_textures.size()==1 && DEV->m_textures.count("material"));
            auto teardown=std::async(std::launch::async,[final]{
                if (final) renderer.DestroyHW();
                else renderer.OnDeviceDestroy(FALSE);
            });
            waiting.get_future().wait();
            assert(teardown.wait_for(10ms)==std::future_status::timeout);
            assert(DEV && DEV->m_textures.count("material")==1);
            releaseWorker.set_value();
            teardown.get();
        }
    }
    assert(devices==2 && managers==2 && resets==2 && loaded==6 && destroyed==6);
}
"""
