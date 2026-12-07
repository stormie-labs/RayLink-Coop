"""Run the renderer's intrusive release and deferred traversals against a controlled registry."""
import subprocess

from native_slice import ROOT, build, definition, scratch


def test_texture_registry_lifetime():
    src = ROOT / "engine/src"
    render = src / "Layers/xrRender"
    manager = (render / "ResourceManager.cpp").read_text(encoding="utf-8-sig")
    registry = (src / "Layers/xrRenderDX10/dx10ResourceManager_Resources.cpp").read_text(encoding="utf-8-sig")
    texture = (render / "SH_Texture.h").read_text(encoding="utf-8-sig")
    refs = (src / "xrCore/xr_resource.h").read_text(encoding="utf-8-sig")
    refs = refs[refs.index("template <class T>\nclass resptr_base"):refs.index("// res_ptr == res_ptr")]
    declaration = texture[texture.rindex("};", 0, texture.index("struct resptrcode_texture"))+2:
                          texture.index("struct resptrcode_texture")]
    release = definition(registry, "template<>\nvoid resptr_base<CTexture>::_dec()")
    snapshot = definition(manager, "xr_vector<ref_texture> CResourceManager::TextureSnapshot()")
    upload = definition(manager, "void CResourceManager::DeferredUpload()")
    unload = definition(manager, "void CResourceManager::DeferredUnload()")
    with scratch("texture_registry") as work:
        unit = work / "registry.cpp"
        unit.write_text(r'''
#include <windows.h>
#include <atomic>
#include <cassert>
#include <future>
#include <map>
#include <mutex>
#include <string>
#include <thread>
#include <vector>
#define ICF inline
#define RAYLINK_DX12
#define PROF_THREAD(x)
#define Msg(...) ((void)0)
#define R_ASSERT(x) assert(x)
#define VERIFY(x) assert(x)
using u32 = unsigned;
template<class T> using xr_vector = std::vector<T>;
template<class T> void xr_delete(T*& ptr) { delete ptr; ptr = nullptr; }
''' + refs + r'''
thread_local unsigned depth{};
thread_local std::promise<void>* entering{};
struct xrCriticalSectionGuard {
    std::recursive_mutex& lock;
    explicit xrCriticalSectionGuard(std::recursive_mutex& value) : lock(value) {
        if (entering) { entering->set_value(); entering = nullptr; }
        lock.lock();
        ++depth;
    }
    ~xrCriticalSectionGuard() { --depth; lock.unlock(); }
};
struct xr_resource_flagged { enum { RF_REGISTERED = 1 }; };
struct CTexture : xr_resource_flagged {
    std::atomic<u32> dwReference{0};
    u32 dwFlags = RF_REGISTERED;
    std::string cName = "same";
    void Load();
    void Unload();
    ~CTexture();
};
''' + declaration + r'''
struct resptrcode_texture : resptr_base<CTexture> {};
using ref_texture = resptr_core<CTexture, resptrcode_texture>;
struct CResourceManager {
    std::recursive_mutex creationGuard;
    std::map<std::string, CTexture*> m_textures;
    xr_vector<ref_texture> TextureSnapshot();
    void DeferredUpload();
    void DeferredUnload();
} manager;
#define DEV (&::manager)
struct { bool b_is_Ready = true; } RDEVICE;
struct CTimer { void Start() {} };
template<class It, class Fn> void xr_parallel_foreach(It begin, It end, Fn call) {
    for (; begin != end; ++begin) call(*begin);
}
''' + release + "\n" + snapshot + "\n" + upload + "\n" + unload + r'''
unsigned destroyed{}, loaded{}, unloaded{};
bool detached = true;
std::atomic<bool> destroying{};
ref_texture found, next;
CTexture::~CTexture() {
    destroying = true;
    detached &= !depth && !(dwFlags & RF_REGISTERED);
    xrCriticalSectionGuard guard(manager.creationGuard);
    detached &= !manager.m_textures.count(cName);
    ++destroyed;
}
void CTexture::Load() {
    assert(!depth && dwReference.load() >= 2);
    found._set(nullptr);
    assert(dwReference.load() == 1);
    xrCriticalSectionGuard guard(manager.creationGuard);
    next._set(new CTexture);
    next->cName = "later";
    manager.m_textures.emplace(next->cName, next._get());
    ++loaded;
}
void CTexture::Unload() {
    assert(!depth && dwReference.load() >= 2);
    next._set(nullptr);
    assert(dwReference.load() == 1);
    ++unloaded;
}
int main() {
    ref_texture owner(new CTexture);
    manager.m_textures.emplace("same", owner._get());
    std::promise<void> attempted;
    auto waiting = attempted.get_future();
    std::thread last;
    bool alive{};
    {
        xrCriticalSectionGuard guard(manager.creationGuard);
        last = std::thread([&] {
            entering = &attempted;
            owner._set(nullptr);
        });
        waiting.wait();
        auto* candidate = manager.m_textures.at("same");
        alive = !destroying && candidate->dwReference.load() == 1;
        if (alive) found._set(candidate);
    }
    last.join();
    if (!alive) return 11;
    assert(!destroyed && found->dwReference.load() == 1);
    manager.DeferredUpload();
    assert(loaded == 1 && destroyed == 1 && next->dwReference.load() == 1);
    manager.DeferredUnload();
    assert(unloaded == 1 && destroyed == 2 && detached && manager.m_textures.empty());
}
''', encoding="utf-8")
        exe = build(work, "cl /nologo /std:c++17 /EHsc", [unit], work / "registry.exe")
        subprocess.run([exe], cwd=work, check=True, timeout=15)


if __name__ == "__main__":
    test_texture_registry_lifetime()
