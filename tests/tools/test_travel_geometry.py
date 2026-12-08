"""Run the actual geometry branch, stopping before unrelated visual loading."""
import subprocess

from native_slice import ROOT, build, definition, scratch


def test_geometry_mark_requires_both_closed_files_and_the_same_level():
    layers = ROOT / "engine/src/Layers"
    load = definition(layers / "xrRenderPC_R4/r4_loader.cpp", "void CRender::level_Load(")
    init = load[load.index("#ifdef RAYLINK_DX12"):load.index("// Begin")]
    branch = load[load.index("if (!g_dedicated_server)"):load.index("// Visuals")] + "}"
    header = (layers / "xrRenderDX12/LevelLoadTimings.h").read_text(encoding="utf-8-sig")
    # Keep the real dispatch and its no-op variant. Only the unrelated timing
    # counters and the file system are stand-ins.
    suffix = header.split(definition(header, "class LevelLoadTimings") + ";", 1)[1]
    code = PROBE.replace("@END@", suffix).replace("@LOAD@", init + branch)
    with scratch("travel_geometry") as work:
        unit = work / "load.cpp"
        unit.write_text(code, encoding="utf-8")
        for dx12 in (False, True):
            flags = " /DRAYLINK_DX12" if dx12 else ""
            exe = build(work, "cl /nologo /std:c++17 /EHsc" + flags, [unit], work / "load.exe")
            subprocess.run([exe], cwd=work, check=True, timeout=15)


PROBE = r"""
#include <cassert>
#include <cstring>
#define R_ASSERT2(value,reason) assert(value)
#define TRUE true
#define FALSE false
bool g_dedicated_server,fail,replaceLevel;
unsigned closed,marks;
namespace CDB {
struct MODEL {};
void RecordGeometryFiles(MODEL&);
}
struct IGame_Level {
    struct {
        CDB::MODEL model;
        auto* GetStaticModel() { return &model; }
    } ObjectSpace;
} owner,other,*g_pGameLevel=&owner;
void CDB::RecordGeometryFiles(MODEL& model) {
    assert(closed==2 && &model==owner.ObjectSpace.GetStaticModel() && g_pGameLevel==&owner);
    ++marks;
}
#ifdef RAYLINK_DX12
namespace dx12 {
struct LevelLoadTimings {
    void BeginPhase() {}
    void EndGeometry() { assert(closed==2); }
};
@END@
struct { struct { void store(bool) {} } resetFarSun; } target,*Target=&target;
struct { void LoadTitle() {} } persistent,*g_pGamePersistent=&persistent;
struct CStreamReader { bool alternate; };
struct {
    CStreamReader files[2]{{false},{true}};
    CStreamReader* rs_open(const char*,const char* name) {
        assert(closed<2 && !strcmp(name,closed ? "level.geomx" : "level.geom"));
        return &files[closed];
    }
    void r_close(CStreamReader*) {
        if (closed && fail) throw 1;
        if (closed && replaceLevel) g_pGameLevel=&other;
        ++closed;
    }
} FS;
void LoadBuffers(CStreamReader* stream,bool alternate) { assert(stream->alternate==alternate); }
void LoadSWIs(CStreamReader* stream) { assert(!stream->alternate); }
void load() {
@LOAD@
}
int main() {
    g_dedicated_server=true;
    load();
    assert(!marks && !closed);
    g_dedicated_server=false;
    fail=true;
    try { load(); assert(false); } catch (int) {}
    assert(!marks && closed==1);
    closed=0;
    fail=false;
    replaceLevel=true;
    load();
    assert(!marks && closed==2);
    closed=0;
    replaceLevel=false;
    g_pGameLevel=&owner;
    load();
    assert(closed==2);
#ifdef RAYLINK_DX12
    assert(marks==1);
#else
    assert(!marks);
#endif
}
"""
