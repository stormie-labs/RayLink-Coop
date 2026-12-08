"""Skipping ordinary shader lines must preserve every include lookup and byte in the CRC stream."""
import os
import subprocess

from native_slice import ROOT, build, definition, scratch


def test_shader_crc_keeps_nested_override_order():
    core = ROOT / "engine/src/xrCore"
    source = (core / "ShaderSourceCRC.cpp").read_text(encoding="utf-8-sig")
    trims = core / "xr_trims.cpp"
    trim = "\n".join(definition(trims, "LPSTR " + name + "(LPSTR str)")
                     for name in ("_TrimLeft", "_TrimRight", "_Trim"))
    with scratch("shader_lines") as work:
        unit = work / "scan.cpp"
        unit.write_text(PROBE.replace("@TRIM@", trim).replace("@SCAN@", source.replace('#include "stdafx.h"', "")),
                        encoding="utf-8")
        exe = build(work, "cl /nologo /EHsc /std:c++17 /O2", [unit], work / "scan.exe", [core])
        for slow in ("0", "1"):
            env = dict(os.environ, RAYLINK_DX12_NO_CRC_FAST=slow)
            subprocess.run([exe, slow], cwd=work, check=True, timeout=15, env=env)


PROBE = r"""
#include <windows.h>
#include <cassert>
#include <cstring>
#include <map>
#include <string>
#include <vector>
using u8 = unsigned char;
using u32 = unsigned;
using LPSTR = char*;
using LPCSTR = const char*;
using string_path = char[512];
using string4096 = char[4096];
#define XRCORE_API
using u64 = unsigned long long;
#undef CopyMemory
int copies;
#define CopyMemory(dst, src, n) (++copies, memcpy(dst, src, n))
#define xr_strlen strlen
#define xr_strcpy strcpy_s
#define xr_strlwr _strlwr_s
#define Msg(...) ((void)0)
@TRIM@
void strconcat(size_t n, char* out, LPCSTR a, LPCSTR b) {
    strcpy_s(out, n, a);
    strcat_s(out, n, b);
}
bool _GetItem(LPCSTR line, int, string_path& name, char quote) {
    const auto a = strchr(line, quote);
    const auto b = a ? strchr(a + 1, quote) : nullptr;
    if (!b) return false;
    strncpy_s(name, a + 1, b - a - 1);
    return true;
}
using Trace = std::vector<std::string>;
Trace paths, bytes;
struct IReader {
    std::string text;
    LPCSTR pointer() { return text.data(); }
    u32 length() { return u32(text.size()); }
};
struct {
    std::map<std::string, IReader> files;
    int live = 0;
    IReader* r_open(LPCSTR root, LPCSTR path) {
        assert(!strcmp(root, "$game_shaders$"));
        paths.push_back(path);
        auto it = files.find(path);
        if (it == files.end()) return nullptr;
        ++live;
        return &it->second;
    }
    void r_close(IReader*&) { --live; }
} FS;
u32 crc32(const void* data, u32 size, u32 previous) {
    assert(previous == bytes.size());
    bytes.emplace_back(static_cast<LPCSTR>(data), size);
    return u32(bytes.size());
}
@SCAN@
int main(int, char** argv) {
    const bool fast = argv[1][0] != '1';
    FS.files["r3/a"].text = " \t#include \"B\"\r\nfloat nested;";
    FS.files["a"].text = "wrong priority";
    FS.files["b"].text = "fallback";
    std::string source = "  #include \"A\"\r\n//#include \"bad\"\n#define X #x\r";
    for (int i = 0; i < 2000; ++i) source += "float4 color = tex.Sample(s, uv);\n";
    source += std::string(4096, ' ') + "#include \"long\"\n";
    source += std::string("x\0", 2) + "#include \"hidden\"\r#include \"missing\"\n";
    source += std::string(4095 - strlen("#include \"a\""), ' ') + "#include \"a\"";
    const Trace expectedPaths{"r3/a", "r3/b", "b", "r3/missing", "missing", "r3/a", "r3/b", "b"};
    for (const char* body : {"fallback", "edited"}) {
        FS.files["b"].text = body;
        const auto nested = FS.files["r3/a"].text, leaf = FS.files["b"].text;
        paths.clear();
        bytes.clear();
        copies = 0;
        const auto before = shaderSourceCrcStats();
        assert(getShaderSourceCrc32(source.data(), u32(source.size()), "r3/") == 5);
        const auto after = shaderSourceCrcStats();
        assert(after.fast == fast && after.calls == before.calls + 1 && after.us >= before.us);
        assert(paths == expectedPaths && FS.live == 0);
        assert((bytes == Trace{source, nested, leaf, nested, leaf}));
        assert(fast ? copies < 12 : copies >= 2000);
    }
}
"""
