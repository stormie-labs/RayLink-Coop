"""Console crash dumps can query renderer status during renderer discovery."""
import subprocess

from native_slice import ROOT, build, definition, scratch


def test_renderer_status_during_discovery():
    engine = ROOT / "engine/src/xrEngine"
    renderer = definition(engine / "xr_ioc_cmd.cpp", "class CCC_r2 :")
    base = definition(engine / "xr_ioc_cmd.h", "class ENGINE_API CCC_Token :")
    info = definition(base, "virtual void Info(")
    with scratch("renderer_status") as work:
        unit = work / "status.cpp"
        unit.write_text(STUB + info + "\n};\n" + renderer + MAIN, encoding="utf-8")
        exe = build(work, "cl /nologo /EHsc /std:c++17", [unit], work / "status.exe")
        subprocess.run([exe], cwd=work, check=True, timeout=15)


STUB = r"""
#include <cstring>
using LPCSTR = const char*;
using TStatus = char[64];
using TInfo = char[64];
struct xr_token { LPCSTR name; int id; };
xr_token* vid_quality_token;
unsigned renderer_value;
bool r2_sun_static, r2_advanced_pp;
enum { rsR2, rsR3, rsR4 };
struct { void set(int, bool) {} } psDeviceFlags;
enum class ECoreParams { r2 };
struct { struct { bool test(ECoreParams) { return false; } } ParamsData; } Core;
struct IWriter {};
struct { struct { void CreateRendererList() { throw 1; } } External; } Engine;
void xr_strcpy(TStatus& out, LPCSTR s) { strcpy_s(out, s); }
void xr_strcat(TInfo& out, LPCSTR s) { strcat_s(out, s); }
struct CCC_Token {
    unsigned* value;
    xr_token* tokens;
    CCC_Token(LPCSTR, unsigned* v, xr_token* t) : value(v), tokens(t) {}
    void Execute(LPCSTR) {}
    void Save(IWriter*) {}
    xr_token* GetToken() { return tokens; }
"""

MAIN = r""";
int main() {
    CCC_r2 cmd("renderer");
    TStatus status = "stale";
    try { cmd.Status(status); }
    catch (int) { return 1; } // Status re-entered discovery.
    if (strcmp(status, "?")) return 2;
    TInfo info = "stale";
    cmd.Info(info);
    if (*info) return 7;
    xr_token modes[] = {{"first", 0}, {"second", 7}, {nullptr, 0}};
    vid_quality_token = modes;
    renderer_value = 7;
    cmd.Status(status);
    if (strcmp(status, "second") || cmd.tokens != nullptr) return 3;
    cmd.Info(info);
    if (strcmp(info, "first/second")) return 4;
    cmd.GetToken();
    renderer_value = 99;
    cmd.Status(status);
    if (strcmp(status, "?") || cmd.tokens != modes) return 5;
    vid_quality_token = nullptr;
    cmd.Status(status);
    if (strcmp(status, "?")) return 6;
    strcpy_s(info, "stale");
    cmd.Info(info);
    if (*info) return 8;
}
"""
