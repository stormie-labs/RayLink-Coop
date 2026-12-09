"""Run public screenshot calls with real packing, encoding and TGA output over padded fake GPU rows."""
import re
import subprocess

from native_slice import ROOT, build, definition, scratch

SRC = ROOT / "engine/src"
RENDER = SRC / "Layers/xrRender"
DX12 = SRC / "Layers/xrRenderDX12"
SHOT = RENDER / "r__screenshot.cpp"


def resampler(work):
    # Compile the real filter against its small set of core dependencies.
    colors = SRC / "xrCore/_color.h"
    functions = "\n".join(definition(colors, "ICF u32 color_" + name + "(")
                          for name in ("argb", "rgba", "get_R", "get_G", "get_B", "get_A"))
    (work / "stdafx.h").write_text("""
#include <windows.h>
#include <cmath>
#include <cstdlib>
using u32 = unsigned;
#define ENGINE_API
#define ICF inline
#define R_ASSERT(x) do { if (!(x)) abort(); } while (false)
#define imf_Process actual_resample
#define xr_malloc malloc
#define xr_free free
#define _sin std::sin
int iFloor(float x) { return int(std::floor(x)); }
void Msg(const char*) { abort(); }
""" + functions, encoding="utf-8")
    unit = work / "filter.cpp"
    unit.write_bytes((SRC / "xrEngine/xrImage_Resampler.cpp").read_bytes())
    return unit


def test_capture_paths():
    source = SHOT.read_text(encoding="utf-8-sig")
    assert '#include "../xrRenderDX12/Screenshot.h"' in source
    render = SRC / "xrEngine/Render.h"
    images = DX12 / "Scene/Images.cpp"
    read = definition(images, "HRESULT ReadColor(")
    tail = images.read_text(encoding="utf-8-sig").split(read, 1)[1]
    fixture = (ROOT / "tests/tools/dx12_screenshot.cpp").read_text(encoding="utf-8")
    sizes = [re.search(rf"^#define\s+{name}\s+\d+", source, re.M)[0]
             for name in ("GAMESAVE_SIZE", "SM_FOR_SEND_WIDTH", "SM_FOR_SEND_HEIGHT")]
    unit = (fixture.replace("// SIZES", "\n".join(sizes))
            .replace("// MODES", definition(render, "enum ScreenshotMode") + ";\n" +
                     definition(render, "enum DxEncoding") + ";")
            .replace("// TGA", definition(RENDER / "tga.cpp", "void TGAdesc::maketga("))
            .replace("// READ", read + "\n" + definition(tail, "catch (const std::bad_alloc&)"))
            .replace("// PUBLIC", "\n".join(definition(source, signature) for signature in (
                "void CRender::ScreenshotImpl(", "void CRender::Screenshot(ScreenshotMode mode, CMemoryWriter&",
                "void CRender::ScreenshotAsyncEnd(", "void CRender::TakeScreenshot("))))
    with scratch("dx12-screenshot") as work:
        probe = work / "probe.cpp"
        probe.write_text(unit, encoding="utf-8")
        exe = build(work, "cl /nologo /EHsc /std:c++17 /O2 /W4 /WX /wd4244",
                    [probe, resampler(work), DX12 / "Scene/Encode.cpp"], work / "capture.exe",
                    [DX12, SRC / "xrEngine"],
                    ["windowscodecs.lib", "ole32.lib"])
        subprocess.run([exe], cwd=work, check=True, timeout=60)
