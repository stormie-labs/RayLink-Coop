"""Exercise the level shader, geometry and indexed visual loaders through chunk closure."""
import subprocess

from native_slice import ROOT, build, definition, scratch


def test_level_marks_require_closed_inputs_and_the_same_level():
    layers = ROOT / "engine/src/Layers"
    load = definition(layers / "xrRenderPC_R4/r4_loader.cpp", "void CRender::level_Load(")
    init = load[load.index("#ifdef RAYLINK_DX12"):load.index("// Begin")]
    shaders = load[load.index("// Shaders"):load.index("// Components")]
    branch = load[load.index("if (!g_dedicated_server)"):load.index("// Details")] + "}"
    visuals = definition(layers / "xrRenderPC_R4/r4_loader.cpp", "void CRender::LoadVisuals(")
    header = (layers / "xrRenderDX12/LevelLoadTimings.h").read_text(encoding="utf-8-sig")
    # Keep the real dispatch and its no-op variant. Only the unrelated timing
    # counters and the file system are stand-ins.
    suffix = header.split(definition(header, "class LevelLoadTimings") + ";", 1)[1]
    code = PROBE.replace("@END@", suffix).replace("@LOAD@", init + shaders + branch)
    code = code.replace("@VISUALS@", visuals.replace("CRender::LoadVisuals", "LoadVisuals"))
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
#include <vector>
#define R_ASSERT2(value,reason) assert(value)
#define TRUE true
#define FALSE false
bool g_dedicated_server,fail,replaceLevel;
unsigned closed,marks,visualMarks,childrenClosed;
bool failVisual,failClose,replaceDuringVisuals,visualsClosed;
bool failShaderClose,replaceDuringShaders,shaderOpen;
unsigned shaderStarts,shaderEnds;
namespace CDB {
struct MODEL {};
void RecordGeometryFiles(MODEL&);
void RecordVisualsChunk(MODEL&);
bool BeginShaderTable(MODEL&);
void EndShaderTable(MODEL&);
}
struct IGame_Level {
    struct {
        CDB::MODEL model;
        auto* GetStaticModel() { return &model; }
    } ObjectSpace;
} owner,other,*g_pGameLevel=&owner;
bool CDB::BeginShaderTable(MODEL& model) {
    assert(!shaderOpen && &model==g_pGameLevel->ObjectSpace.GetStaticModel());
    ++shaderStarts;
    return true;
}
void CDB::EndShaderTable(MODEL& model) {
    assert(!shaderOpen && shaderStarts && &model==g_pGameLevel->ObjectSpace.GetStaticModel());
    ++shaderEnds;
}
using string512=char[512];
using LPCSTR=const char*;
using LPSTR=char*;
void xr_strcpy(string512& out,LPCSTR s) { assert(strlen(s)<sizeof(out)); strcpy(out,s); }
std::vector<int> Shaders;
struct Materials {
    int Create(LPCSTR shader,LPCSTR textures) {
        assert(shaderOpen && !strcmp(shader,"base") && !strcmp(textures,"material"));
#ifdef RAYLINK_DX12
        assert(shaderStarts==1 && !shaderEnds);
#endif
        if (replaceDuringShaders) g_pGameLevel=&other;
        return 42;
    }
};
struct dxRenderDeviceRender {
    Materials materials,*Resources=&materials;
    static dxRenderDeviceRender& Instance() { static dxRenderDeviceRender device; return device; }
};
void CDB::RecordGeometryFiles(MODEL& model) {
    assert(closed==2 && &model==owner.ObjectSpace.GetStaticModel() && g_pGameLevel==&owner);
    ++marks;
}
void CDB::RecordVisualsChunk(MODEL& model) {
    assert(marks && visualsClosed && childrenClosed==2);
    assert(&model==owner.ObjectSpace.GetStaticModel() && g_pGameLevel==&owner);
    ++visualMarks;
}
#ifdef RAYLINK_DX12
namespace dx12 {
struct LevelLoadTimings {
    void BeginShaders() {}
    void EndShaders() {}
    void BeginPhase() {}
    void EndGeometry() { assert(closed==2); }
    void EndVisuals() { assert(visualsClosed); }
};
@END@
struct { struct { void RequestSunReset() {} } lighting; } target,*Target=&target;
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
using u32=unsigned;
constexpr u32 fsL_VISUALS=7,OGF_HEADER=1,fsL_SHADERS=9;
struct ogf_header { u32 type; };
struct IReader {
    unsigned depth,id;
    u32 r_u32() { assert(shaderOpen); return 2; }
    LPCSTR pointer() { return id ? "base/material" : ""; }
    void skip_stringZ() { ++id; }
    IReader* open_chunk(u32 index) {
        if (!depth && index==fsL_SHADERS) { shaderOpen=true; return this; }
        static IReader list{1,0}, child[2]{{2,0},{2,1}};
        if (!depth) { assert(index==fsL_VISUALS && closed==2); return &list; }
        return index<2 ? &child[index] : nullptr;
    }
    void r_chunk_safe(u32 key,ogf_header* h,size_t size) {
        assert(key==OGF_HEADER && size==sizeof(*h));
        h->type=id;
    }
    void close() {
        if (!depth) { shaderOpen=false; if (failShaderClose) throw 4; return; }
        if (depth==2) { ++childrenClosed; return; }
        if (failClose) throw 3;
        if (replaceDuringVisuals) g_pGameLevel=&other;
        visualsClosed=true;
    }
};
struct dxRender_Visual {
    void Load(int,IReader* child,int) {
        assert(child->id==childrenClosed && !visualsClosed);
        if (failVisual && child->id==1) throw 2;
    }
};
struct {
    dxRender_Visual* Instance_Create(u32 type) {
        static dxRender_Visual items[2];
        assert(type<2);
        return &items[type];
    }
} models,*Models=&models;
std::vector<dxRender_Visual*> Visuals;
@VISUALS@
void load() {
    IReader file{}, *fs=&file, *chunk=nullptr;
    closed=marks=visualMarks=childrenClosed=0;
    shaderStarts=shaderEnds=0;
    visualsClosed=false;
    Visuals.clear();
@LOAD@
}
int main() {
    g_dedicated_server=true;
    failShaderClose=true;
    try { load(); assert(false); } catch (int error) { assert(error==4); }
    assert(!shaderEnds);
    failShaderClose=false;
    replaceDuringShaders=true;
    load();
    assert(Shaders.size()==2 && !Shaders[0] && Shaders[1]==42);
    assert(!shaderEnds);
    replaceDuringShaders=false;
    g_pGameLevel=&owner;
    load();
#ifdef RAYLINK_DX12
    assert(shaderStarts==1 && shaderEnds==1);
#else
    assert(!shaderStarts && !shaderEnds);
#endif
    assert(!marks && !closed && !visualMarks && Visuals.empty());
    g_dedicated_server=false;
    fail=true;
    try { load(); assert(false); } catch (int) {}
    assert(!marks && closed==1 && !visualMarks);
    fail=false;
    replaceLevel=true;
    load();
    assert(!marks && closed==2 && !visualMarks);
    replaceLevel=false;
    g_pGameLevel=&owner;
    failVisual=true;
    try { load(); assert(false); } catch (int error) { assert(error==2); }
    assert(!visualMarks && Visuals.size()==1);
    failVisual=false;
    failClose=true;
    try { load(); assert(false); } catch (int error) { assert(error==3); }
    assert(!visualMarks && Visuals.size()==2);
    failClose=false;
    replaceDuringVisuals=true;
    load();
    assert(!visualMarks);
#ifdef RAYLINK_DX12
    assert(marks==1);
#endif
    replaceDuringVisuals=false;
    g_pGameLevel=&owner;
    load();
    assert(closed==2 && visualsClosed && Visuals.size()==2);
#ifdef RAYLINK_DX12
    assert(marks==1 && visualMarks==1);
#else
    assert(!marks && !visualMarks);
#endif
}
"""
