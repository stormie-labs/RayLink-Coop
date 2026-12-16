"""The swap chain's size goes through choose_video_mode, and the saved vid_mode is never written there
(engine/src/Layers/xrRenderDX10/dx10HW.cpp CHW::selectResolution and the shared renderer device helpers).

A fullscreen vid_mode the output does not have takes the output's desktop for the session and says so in one line; the
player's vid_mode stays as the player set it (stock executed `vid_mode <first listed>` and saved 800x600 over it). The native
tests (tests/test_video_mode_rules.cpp) prove the rule; this reads the two functions (comments cut out) and proves the wiring.
"""
import re
import subprocess

from native_slice import ROOT, TOKENS, build, definition, scratch

RENDER = ROOT / "engine/src/Layers/xrRenderDX10"
DEVICE = RENDER.parent / "xrRender/coop/device_output.h"


def body(signature: str, source=RENDER) -> str:
    text = definition(source, signature)
    return TOKENS.sub(lambda m: " " if m.group().startswith(("//", "/*")) else m.group(), text)


def saved_size_writes(source: str):
    code = TOKENS.sub(lambda m: m.group() if m.group() in ("{", "}") else " ", source)
    return re.findall(r"\bpsCurrentVidMode\s*\[\s*[01]\s*\]\s*=(?!=)", code)


def test_select_resolution_takes_the_size_from_the_rule_and_writes_no_setting():
    select = body("void CHW::selectResolution(")
    assert "Console->Execute" not in select, "selectResolution must not run a console command (it saved over vid_mode)"
    assert "screen_video_mode(m_pOutput, g_screenmode, psCurrentVidMode, vid_mode_token)" in select
    writes = saved_size_writes(select)
    assert writes == [], f"selectResolution assigns psCurrentVidMode: {writes}"


def test_windowed_reset_measures_the_new_client_area_in_the_same_reset():
    reset = body("void CHW::Reset(HWND hwnd)")
    switch = reset.index("m_pSwapChain->SetFullscreenState(")
    measure = reset.index("selectResolution(cd.Width, cd.Height, bWindowed)")
    allocate = reset.index("coop_render::resize_output(*this)")
    assert switch < measure < allocate
    assert re.search(r"if\s*\(g_screenmode == 0\)\s*updateWindowProps\(hwnd\);", reset[switch:measure])
    assert re.search(r"if\s*\(g_screenmode != 0\)\s*updateWindowProps\(hwnd\);", reset[allocate:])
    assert reset.count("updateWindowProps(hwnd)") == 2


def test_saved_size_write_detection():
    for index in ("[0]", "[ 1 ]", " [\n 0\t]"):
        assert saved_size_writes(f"psCurrentVidMode{index} = width;")
        assert not saved_size_writes(f"psCurrentVidMode{index} == width")
    assert not saved_size_writes("// psCurrentVidMode[ 0 ] = width;")
    assert not saved_size_writes('"psCurrentVidMode[1] = width;"')


def test_screen_video_mode_asks_the_rule_and_says_the_fallback_once():
    screen = body("static coop::device::video_mode screen_video_mode(", DEVICE)
    assert re.search(r"coop::device::choose_video_mode\(\s*static_cast<int>\(screen_mode\)", screen)
    assert "DesktopCoordinates" in screen, "the desktop is the output's own"
    assert "const u32* saved_size" in screen
    assert "psCurrentVidMode" not in screen
    assert '"! [render] vid_mode %ux%u not supported, using the desktop mode %ux%u"' in screen
    assert screen.count("Msg(") == 1


def test_device_note_lifetime_and_focus_resize():
    create = body("void CHW::CreateDevice(")
    destroy = body("void CHW::DestroyDevice(")
    assert create.index("QueryInterface(&pDevice)") < create.index("install_device_lost_note(pDevice)")
    assert destroy.index("remove_device_lost_note()") < destroy.index("_RELEASE(HW.pDevice)")
    for event in ("OnAppActivate", "OnAppDeactivate"):
        focus = body(f"void CHW::{event}(")
        assert focus.index("BeforeResize(true)") < focus.index("SetFullscreenState") < focus.index("resize_focus_images(")
    resize = body("static void resize_focus_images(", DEVICE)
    assert "R_CHK(chain->ResizeBuffers(cd.BufferCount, cd.Width, cd.Height, cd.Format, cd.Flags))" in resize


def test_video_modes_survive_display_changes_and_repeated_shutdown():
    modes = definition(DEVICE.parent, "static xr_vector<DXGI_MODE_DESC> display_modes(")
    unique = definition(RENDER, "struct _uniq_mode")
    fill = definition(RENDER, "void fill_vid_mode_list(CHW* _hw)\n{")
    release = definition(RENDER, "void free_vid_mode_list()\n{")
    with scratch("video-modes") as work:
        source = work / "modes.cpp"
        source.write_text(r"""
#include <windows.h>
#include <dxgitype.h>
#include <algorithm>
#include <cassert>
#include <cstdio>
#include <vector>

using u32 = unsigned;
using string32 = char[32];
struct xr_token { LPCSTR name; int id; };
xr_token* vid_mode_token = nullptr;
template<class T> struct xr_vector : std::vector<T> {
    u32 size() const { return static_cast<u32>(std::vector<T>::size()); }
};
template<class T> T* xr_alloc(size_t n) { return static_cast<T*>(std::malloc(n * sizeof(T))); }
void xr_free(const void* p) { std::free(const_cast<void*>(p)); }
#define xr_sprintf std::snprintf
#define xr_strdup _strdup
#define stricmp _stricmp

struct IDXGIOutput {
    UINT calls = 0, available = 0;
    HRESULT query = S_OK, fetch = S_OK;

    HRESULT GetDisplayModeList(DXGI_FORMAT format, UINT flags, UINT* n, DXGI_MODE_DESC* out) {
        assert(format == DXGI_FORMAT_R8G8B8A8_UNORM && !flags);
        ++calls;
        if (!out) { *n = available; return query; }
        if (FAILED(fetch)) { ++*n; return fetch; }
        assert(*n == 4);
        out[0].Width = 640;
        out[1].Width = out[2].Width = 1280;
        out[1].Height = out[2].Height = 720;
        out[3].Width = 1920;
        *n = 3;
        return S_OK;
    }
};
struct CHW { IDXGIOutput* m_pOutput; };
namespace coop_render {
""" + modes + "\n}\n" + unique + ";\n" + fill + "\n" + release + r"""

void empty_list(IDXGIOutput* output) {
    CHW hw{output};
    fill_vid_mode_list(&hw);
    assert(vid_mode_token && !vid_mode_token[0].name && vid_mode_token[0].id == -1);
    free_vid_mode_list();
    assert(!vid_mode_token);
}

int main() {
    free_vid_mode_list();
    assert(coop_render::display_modes(nullptr, DXGI_FORMAT_R8G8B8A8_UNORM).empty());
    empty_list(nullptr);
    IDXGIOutput empty, failed{0, 4, E_FAIL}, changed{0, 4, S_OK, DXGI_ERROR_MORE_DATA};
    empty_list(&empty);
    empty_list(&failed);
    empty_list(&changed);
    assert(empty.calls == 1 && failed.calls == 1 && changed.calls == 2);
    IDXGIOutput valid{0, 4};
    CHW hw{&valid};
    fill_vid_mode_list(&hw);
    fill_vid_mode_list(&hw);
    assert(valid.calls == 2 && vid_mode_token[0].id == 0 && !strcmp(vid_mode_token[0].name, "1280x720"));
    assert(vid_mode_token[1].id == -1 && !vid_mode_token[1].name);
    free_vid_mode_list();
    free_vid_mode_list();
    assert(!vid_mode_token);
}
""", encoding="utf-8")
        exe = build(work, "cl /nologo /EHsc /std:c++17 /W4 /WX", [source], work / "modes.exe")
        subprocess.run([exe], cwd=work, check=True, timeout=60)
