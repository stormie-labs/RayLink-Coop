"""Exercise both level loader entry points with an in-memory reader and the actual worker."""
from native_slice import definition


def load_probe(src):
    model = src / "xrCDB.cpp"
    header = src / "xrCDB.h"
    area = src / "xr_area.cpp"
    classes = "\n".join(definition(header, "class XRCDB_API " + name) + ";"
                         for name in ("TRI", "MODEL"))
    methods = "\n".join(definition(model, sig) for sig in (
        "MODEL::MODEL()", "MODEL::~MODEL()", "void MODEL::build_arrays(", "void MODEL::build_tree(",
        "void MODEL::BuildTree(", "void MODEL::WaitForTree("))
    loads = "\n".join(definition(area, sig) for sig in (
        "void CObjectSpace::Load(LPCSTR path", "void CObjectSpace::Load(IReader* F, CDB::build_callback build_callback)",
        "void CObjectSpace::Load(IReader* F, CDB::build_callback build_callback, u64 openStart)"))
    return PROBE.replace("@CLASSES@", classes).replace("@METHODS@", methods).replace("@LOAD@", loads)


PROBE = r"""
#define XRCDB_API
#define IC inline
#define PROF_EVENT(...)
#define PROF_THREAD(...)
using xr_task_group=concurrency::task_group;
using xr_atomic_u32=std::atomic<u32>;
using Fvector=Point;
namespace CDB {
class TRI;
using build_callback=void __stdcall(Fvector*,int,TRI*,int,void*);
@CLASSES@
}
using namespace CDB;
#include "CollisionLevelLoader.h"
// Taking the address without a cast also catches ambiguous overloads.
static_assert(std::is_same_v<decltype(&MODEL::build_arrays),
    void (MODEL::*)(Fvector*,int,TRI*,int,build_callback*,void*)>);
static_assert(std::is_same_v<decltype(&MODEL::build_tree),void (MODEL::*)()>);
static_assert(std::is_same_v<decltype(&MODEL::syncronize),void (MODEL::*)()>);
static_assert(std::is_same_v<decltype(&OPCODE_Model::Build),bool (OPCODE_Model::*)(const OPCODECREATE&)>);
struct LegacyLayout {
    OPCODE_Model* tree;
    xr_atomic_u32 status;
    TRI* tris;
    int tris_count;
    Fvector* verts;
    int verts_count;
    xr_task_group tasks;
};
static_assert(sizeof(MODEL)==sizeof(LegacyLayout) && alignof(MODEL)==alignof(LegacyLayout));
@METHODS@
constexpr int CFORM_CURRENT_VERSION=1;
struct hdrCFORM { u32 version=1,vertcount=4,facecount=2,aabb=77; };
struct IReader {
    struct Geometry {
        Point v[4]={{0,0,0},{1,0,0},{0,1,0},{1,1,0}};
        TRI t[2]{};
    } data;
    bool closed{};
    IReader() {
        data.t[0].verts[1]=1; data.t[0].verts[2]=2;
        data.t[1].verts[0]=1; data.t[1].verts[1]=3; data.t[1].verts[2]=2;
    }
    void r(hdrCFORM* header,size_t size) { assert(size==sizeof(*header)); *header=hdrCFORM{}; }
    void* pointer() { return &data; }
};
struct {
    IReader* reader{};
    IReader* r_open(LPCSTR,LPCSTR) { return reader; }
    void r_close(IReader*& r) { assert(!r->closed); r->closed=true; memset(&r->data,0,sizeof(r->data)); r=nullptr; }
} FS;
struct Bounds { void set(u32 value) { assert(value==77); } };
struct Space { void initialize(Bounds&) {} } space;
Space *g_SpatialSpace=&space,*g_SpatialSpacePhysic=&space,*g_SpatialSpaceLights=&space;
struct CObjectSpace {
    CDB::MODEL Static;
    Bounds m_BoundingVolume;
    void Load(LPCSTR,LPCSTR,build_callback);
    void Load(IReader*,build_callback);
    void Load(IReader*,build_callback,u64);
};
@LOAD@
// No crash or report in this probe. Only the consumer may enter the terminal path.
static std::atomic<DWORD> expectedConsumer{};
[[noreturn]] void worker_failure::Stop(unsigned code,const char* description) {
    assert(code==(!strcmp(failStage,"indices") ? 0xE0524301u : 0xE0524302u));
    assert(attemptedIndices);
    for (const auto& line:messages) fprintf(stderr,"%s\n",line.c_str());
    fprintf(stderr,"%s\n",description);
    fflush(stderr);
    ExitProcess(!temporaryIndices && expectedConsumer==GetCurrentThreadId() ? 94 : 93);
}
int failureProbe(const char* stage,const char* mode) {
    IReader reader;
    failStage=stage;
    {
        MODEL model;
        if (!strcmp(mode,"plain")) {
            expectedConsumer=GetCurrentThreadId();
            model.build_arrays(reader.data.v,4,reader.data.t,2);
            model.build_tree();
            return 91;
        }
        LevelLoader loader{{0,collision_load::Start()}};
        loader.Copy(model,reader.data.v,4,reader.data.t,2,nullptr);
        loader.Queue(model);
        auto consume=[&] {
            expectedConsumer=GetCurrentThreadId();
            model.syncronize();
            return 92;
        };
        if (!strcmp(mode,"worker")) return std::async(std::launch::async,consume).get();
        if (!strcmp(mode,"query")) return consume();
        // An abandoned level must still log the failure and join its task.
    }
    assert(attemptedIndices && !temporaryIndices);
    for (const auto& line:messages) fprintf(stderr,"%s\n",line.c_str());
    return 0;
}
unsigned remaps{};
void __stdcall remap(Point* v,int nv,TRI* t,int nt,void*) {
    assert(nv==4 && nt==2 && !FS.reader->closed);
    v[3].z=9;
    t[0].material=73;
    ++remaps;
}
void __stdcall nested(Point* v,int nv,TRI* t,int nt,void* context) {
    auto& child=*static_cast<MODEL*>(context);
    child.build_arrays(v,nv,t,nt);
    child.build_tree();
    child.syncronize();
    assert(child.get_verts()!=v && child.get_tris()!=t);
    child.get_tris()[0].material=42;
}
void plainBuild() {
    MODEL outer,inner;
    IReader reader;
    auto offset=[](const void* member,const void* model) {
        return static_cast<const char*>(member)-static_cast<const char*>(model);
    };
    LegacyLayout old{};
    assert(offset(&outer.async_cform_load,&outer)==offset(&old.tasks,&old));
    outer.build_arrays(reader.data.v,4,reader.data.t,2,nested,&inner);
    outer.build_tree();
    outer.syncronize();
    assert(inner.get_tris()[0].material==42 && outer.get_tris()[0].material==0);
    // Verify the exact offsets used by already compiled inline array getters.
    Fvector* verts;
    TRI* tris;
    int nv,nt;
    auto bytes=reinterpret_cast<const char*>(&outer);
    memcpy(&verts,bytes+offset(&old.verts,&old),sizeof(verts));
    memcpy(&tris,bytes+offset(&old.tris,&old),sizeof(tris));
    memcpy(&nv,bytes+offset(&old.verts_count,&old),sizeof(nv));
    memcpy(&nt,bytes+offset(&old.tris_count,&old),sizeof(nt));
    assert(verts==outer.get_verts() && tris==outer.get_tris() && nv==4 && nt==2);
}
void __stdcall nestedLevel(Point*,int,TRI*,int,void* context) {
    assert(!context);
    plainBuild();
}
void overlappingLevels(bool stats) {
    messages.clear();
    MODEL a,b;
    u64 first,second;
    {
        IReader ra,rb;
        rb.data.v[3].z=37;
        LevelLoader left{{0,collision_load::Start()}},right{{0,collision_load::Start()}};
        left.Copy(a,ra.data.v,4,ra.data.t,2,nestedLevel);
        right.Copy(b,rb.data.v,4,rb.data.t,2,nullptr);
        left.Queue(a);
        first=left.times.queued;
        right.Queue(b);
        second=right.times.queued;
    }
    // Both reader and loader lifetimes have ended. Consume in reverse order.
    b.syncronize();
    a.syncronize();
    assert(a.get_verts()[3].z==0 && b.get_verts()[3].z==37);
    if (!stats) { assert(messages.empty()); return; }
    assert(messages.size()==4 && first && second);
    for (auto id:{first,second}) {
        int built=0,consumed=0;
        for (const auto& line:messages) {
            if (line.find("id="+std::to_string(id)+" ")==std::string::npos) continue;
            built+=line.find("[CDB-load]")!=std::string::npos && line.find("ready=1")!=std::string::npos;
            consumed+=line.find("[CDB-first]")!=std::string::npos && line.find("consumer=query")!=std::string::npos;
        }
        assert(built==1 && consumed==1);
    }
}
int loadProbe(bool stats) {
    auto other=std::async(std::launch::async,plainBuild);
    plainBuild();
    other.get();
    assert(messages.empty());
    for (bool supplied:{false,true}) {
        messages.clear();
        IReader reader;
        FS.reader=&reader;
        {
            CObjectSpace level;
            if (supplied) level.Load(&reader,remap);
            else level.Load("level","fixture",remap);
            assert(reader.closed && level.Static.get_tris()[0].material==73 && level.Static.get_verts()[3].z==9);
            level.Static.async_cform_load.wait();
            if (!supplied) { level.Static.syncronize(); level.Static.syncronize(); }
        }
        if (!stats) { assert(messages.empty()); continue; }
        assert(messages.size()==2);
        const auto& build=messages[0];
        const auto& first=messages[1];
        assert(build.find("[CDB-load]")!=std::string::npos && build.find("ready=1")!=std::string::npos);
        assert(build.find("centers=used bytes=24")!=std::string::npos);
        assert((build.find("open_ms=-1.000")!=std::string::npos)==supplied);
        for (auto field:{"copy_ms","callback_ms","indices_ms","check_ms","centers_ms","split_ms","pack_ms"})
            assert(build.find(std::string(field)+"=")!=std::string::npos &&
                   build.find(std::string(field)+"=-")==std::string::npos);
        auto id=[](const std::string& line) { return std::stoull(line.substr(line.find("id=")+3)); };
        assert(id(first)==id(build) && first.find(supplied ? "consumer=teardown" : "consumer=query")!=std::string::npos);
    }
    assert(remaps==2);
    overlappingLevels(stats);
    return 0;
}
"""
