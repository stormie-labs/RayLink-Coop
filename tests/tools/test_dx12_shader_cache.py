"""Exercise the renderer's actual disk acceptance branches, including failed shader creation."""
import os
import subprocess

from native_slice import ROOT, build, scratch


def test_shader_cache_outcomes():
    layers = ROOT / "engine/src/Layers"
    source = (layers / "xrRenderPC_R4/r4.cpp").read_bytes().decode("latin1")
    start = source.index("_result = shader_cache::Read(", source.index("u32 source_crc = 0;"))
    end = source.index("if (FAILED(_result))", start)
    with scratch("shader_cache") as work:
        unit = work / "cache.cpp"
        unit.write_text(PROBE.replace("@READ@", source[start:end]), encoding="utf-8")
        for mode in ("legacy", "dx12"):
            flags = " /DRAYLINK_DX12" if mode == "dx12" else ""
            exe = build(work, "cl /nologo /std:c++17 /EHsc /O2 /W4 /WX" + flags, [unit],
                        work / f"{mode}.exe", [layers / "xrRenderDX12"])
            for timing in ("0", "1"):
                env = dict(os.environ, RAYLINK_DX12_SHADER_TIMINGS=timing)
                subprocess.run([exe], cwd=work, env=env, check=True, timeout=20)


PROBE = r"""
#include <windows.h>
#include "ShaderLoadTimings.h"
#include <cassert>
using u32 = unsigned;
struct Reader {
    unsigned size{}, source{}, crc{}, pos{};
    int length() { return static_cast<int>(size); }
    unsigned r_u32() { return ++pos == 1 && size == 12 ? source : crc; }
    DWORD* pointer() { return nullptr; }
    unsigned elapsed() { return 4; }
    void close() {}
} reader;
using IReader = Reader;
struct {
    unsigned closed{};
    bool exist(LPCSTR) { return reader.size != 0; }
    Reader* r_open(LPCSTR) { return reader.size == 1 ? nullptr : &reader; }
    void r_close(Reader*& file) { assert(file == &reader); ++closed; file = nullptr; }
} FS;
unsigned crc32(DWORD*, unsigned) { return 7; }
void Msg(const char*, ...) {}
struct { bool disasm{}; } o;
HRESULT create_shader(int, DWORD*, unsigned, LPCSTR, HRESULT result, bool) { return result; }
#include "../xrRenderPC_R4/ShaderCache.h"
HRESULT read(bool useGeneratedShaderCache, unsigned size, unsigned source, unsigned saved, HRESULT result = S_OK) {
    reader = {size, source, saved, 0};
    const char* file_name = "cache";
    const char* name = "shader";
    const int pTarget = 0;
    const unsigned source_crc = 5;
    HRESULT _result = E_FAIL;
    @READ@
    return _result;
}
int main() {
#ifdef RAYLINK_DX12
    dx12::shader_load::Session session;
    session.Begin();
#endif
    assert(FAILED(read(true,0,0,0)));
    assert(FAILED(read(true,8,5,7)));
    assert(FAILED(read(false,4,0,7)));
    assert(FAILED(read(true,12,6,7)));
    assert(FAILED(read(true,12,5,8)));
    assert(FAILED(read(false,8,0,8)));
    assert(FAILED(read(true,12,5,7,E_INVALIDARG)));
    assert(FAILED(read(false,8,0,7,E_INVALIDARG)));
    assert(SUCCEEDED(read(true,12,5,7)));
    assert(SUCCEEDED(read(false,8,0,7)));
    if (FS.closed != 9) return 17;
    assert(FAILED(read(true,1,0,0)));
    assert(FS.closed == 9);
    assert(FAILED(read(true,~0u,0,7)));
    assert(reader.pos == 0);
    assert(FAILED(read(false,~0u,0,7)));
    assert(reader.pos == 0 && FS.closed == 11);
#ifdef RAYLINK_DX12
    session.End();
    const auto& s = session.stats;
    char flag[2]{};
    const unsigned on = GetEnvironmentVariableA("RAYLINK_DX12_SHADER_TIMINGS", flag, 2) == 1 && flag[0] == '1';
    assert(session.timing == bool(on));
    assert(s.cache.calls == 12*on && s.absent == 2*on && s.truncated == 4*on);
    assert(s.sourceMismatch == on && s.bytecodeMismatch == 2*on);
    assert(s.rejected == 2*on && s.generatedHits == on && s.packageHits == on);
#endif
}
"""
