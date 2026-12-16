"""Run the renderer's frame and shutdown callbacks with counted owners and no real graphics device."""
import subprocess

from native_slice import ROOT, build, definition


def test_pending_lights_released_without_another_frame(module_work):
    layers = ROOT / "engine/src/Layers"
    r4 = layers / "xrRenderPC_R4"
    source = layers / "xrRender"
    fixture = r"""
#include <algorithm>
#include <cstdlib>
#include <list>
#define PROF_EVENT(name) ((void)0)
template<class T> using xr_list = std::list<T>;
template<class T> void xr_delete(T*& p) { delete p; p = nullptr; }
template<class T> void xr_delete(T* const& p) { delete p; }
int live = 0;
bool target_alive = true;
struct light {
    light* child = nullptr;
    light() { ++live; }
    ~light() {
        if (!target_alive) std::abort();
        xr_delete(child);
        --live;
    }
    void set_active(bool) {}
    void destroy(bool);
};
struct Backend {
    void Destroy() {}
    void destroy() {}
    void occq_destroy() {}
    void OnDestroy() {}
    void DeleteQueue() {}
    void GrassBendersUpdateAnimations() {}
} FluidManager, *g_pGamePersistent;
struct Scene {
    ~Scene() { target_alive = false; }
};
struct {
    struct { void Remove(void*) {} } seqFrame;
    void* ModelDefferClear;
} Device;
struct CRender {
    bool m_bMakeAsyncSS = false;
    bool Details = false;
    Backend GMBase, HWOCC, PSLibrary;
    Backend* Models = new Backend;
    Scene* Target = new Scene;
    xr_list<light*> v_all_lights_dque;
    void OnFrame();
    void destroy();
} RImplementation;
"""
    light = definition(source, "void light::destroy(")
    drain = definition(source, "inline void release_queued_lights(")
    frame = definition(r4, "void CRender::OnFrame()")
    shutdown = definition(r4, "void CRender::destroy()")
    fixture += f"{light}\nnamespace coop_render {{\n{drain}\n}}\n{frame}\n{shutdown}\n"
    fixture += r"""
int main() {
    auto& renderer = RImplementation;
    auto* still_owned = new light;
    auto* first = new light;
    first->destroy(true);
    first->destroy(true);
    if (renderer.v_all_lights_dque.size() != 1) return 1;
    renderer.OnFrame();
    renderer.OnFrame();
    if (live != 1 || !renderer.v_all_lights_dque.empty()) return 2;
    still_owned->destroy(false);
    if (live != 0) return 3;
    auto* last = new light;
    last->child = new light;
    last->destroy(true);
    (new light)->destroy(true);
    if (live != 3 || renderer.v_all_lights_dque.size() != 2) return 4;
    renderer.destroy();
    if (live || !renderer.v_all_lights_dque.empty()) return 5;
    return target_alive ? 6 : 0;
}
"""
    src = module_work / "lights.cpp"
    src.write_text(fixture, encoding="utf-8")
    exe = build(module_work, "cl /nologo /EHsc /std:c++20", [src], module_work / "lights.exe")
    subprocess.run([exe], check=True, timeout=30)
