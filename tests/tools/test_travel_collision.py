"""Read the level worker's publication without consuming or joining it."""
import os
import subprocess

from native_slice import ROOT, build, definition, scratch


def test_collision_clock_belongs_to_the_published_level():
    src = ROOT / "engine/src/xrCDB"
    header = src / "xrCDB.h"
    source = src / "xrCDB.cpp"
    classes = "\n".join(definition(header, "class XRCDB_API " + name) + ";" for name in ("TRI", "MODEL"))
    methods = "\n".join(definition(source, sig) for sig in (
        "MODEL::MODEL()", "MODEL::~MODEL()", "void MODEL::build_arrays(", "void MODEL::BuildTree("))
    with scratch("travel_collision") as work:
        unit = work / "travel_collision.cpp"
        unit.write_text(PROBE.replace("@CLASSES@", classes).replace("@METHODS@", methods), encoding="utf-8")
        reader = work / "read.cpp"
        reader.write_text('using u64=unsigned long long;\n#include "CollisionTravel.h"\n'
                          'u64 sample(const CDB::MODEL& m,u64 after) { return CDB::TravelCollisionReady(m,after); }\n'
                          'u64 capture(CDB::MODEL& m,u64 after) { CDB::RecordGeometryFiles(m); '
                          'return CDB::TravelGeometryFiles(m,after); }\n'
                          'u64 visuals(CDB::MODEL& m,u64 after) { CDB::RecordVisualsChunk(m); '
                          'return CDB::TravelVisualsChunk(m,after); }',
                          encoding="utf-8")
        exe = build(work, "cl /nologo /std:c++17 /EHsc /DNOMINMAX", [unit, reader], work / "clock.exe", [src])
        for travel in ("0", "1"):
            for stats in ("0", "1"):
                env = dict(os.environ, RAYLINK_TRAVEL_TIMINGS=travel, RAYLINK_CDB_LOAD_STATS=stats)
                subprocess.run([exe, travel], cwd=work, env=env, check=True, timeout=15)


PROBE = r"""
#include <windows.h>
#include <cassert>
#include <future>
#include <atomic>
using u64=unsigned long long;
using u32=unsigned;
using xr_atomic_u32=std::atomic<u32>;
#define XRCORE_API
#define XRCDB_API
#define IC inline
#define PROF_EVENT(...)
#define PROF_THREAD(...)
#define R_ASSERT assert
#define CNEW(t) new t
#define CDELETE(p) delete p
#define CALLOC(t,n) new t[n]{}
#define CFREE(p) delete[] p
void Msg(const char*,...) {}
void Log(const char*) {}
#include "CollisionLoadTimings.h"
#include "CollisionIndices.h"
struct xr_task_group {
    std::future<void> f;
    template<class F> void run(F work) { f=std::async(std::launch::async,work); }
    void wait() { if (f.valid()) f.get(); }
};
struct Point { float v[3]; };
using Fvector=Point;
std::promise<void> blocked,release;
unsigned builds;
namespace Opcode {
enum { SPLIT_COMPLETE=1,SPLIT_SPLATTERPOINTS=2,SPLIT_GEOMCENTER=4 };
struct OPCODECREATE { int NbTris,NbVerts,Rules; bool NoLeaf,Quantized; u32* Tris; Point* Verts; };
struct AABBOptimizedTree {};
struct OPCODE_Model {
    const AABBOptimizedTree* GetTree() const { return nullptr; }
    bool BuildWithContext(OPCODECREATE&,LevelBuild*) {
        if (++builds==1) {
            blocked.set_value();
            release.get_future().wait();
            return true;
        }
        return false;
    }
};
}
#include "CollisionModel.h"
[[noreturn]] void worker_failure::Stop(unsigned,const char*) { std::abort(); }
namespace CDB {
class TRI;
using build_callback=void __stdcall(Fvector*,int,TRI*,int,void*);
@CLASSES@
}
#include "CollisionLevelLoader.h"
#include "CollisionModelBuild.inl"
using namespace CDB;
using namespace Opcode;
@METHODS@
u64 sample(const CDB::MODEL&,u64);
u64 capture(CDB::MODEL&,u64);
u64 visuals(CDB::MODEL&,u64);
int main(int,char** argv) {
    MODEL good,failed;
    LevelLoader loader{{0,collision_load::Start()}};
    Fvector v[4]{};
    TRI t[2]{};
    const auto before=collision_load::Tick();
    while (collision_load::Tick()==before) {}
    assert(!sample(good,before));
    assert(!TravelGeometryFiles(good,before));
    loader.Copy(good,v,4,t,2,nullptr);
    const auto alreadyStarted=collision_load::Tick();
    loader.Queue(good);
    blocked.get_future().wait();
    assert(!sample(good,before));
    const bool travel=*argv[1]=='1';
    assert(BeginShaderTable(good)==travel);
    assert(!TravelShaderTable(good,before).begin);
    EndShaderTable(good);
    const auto shaders=TravelShaderTable(good,before);
    if (travel) assert(shaders.begin>=alreadyStarted && shaders.end>=shaders.begin);
    else assert(!shaders.begin && !shaders.end);
    assert(!TravelShaderTable(good,alreadyStarted).end);
    // The renderer can finish both files while the collision worker is blocked.
    assert(!TravelGeometryFiles(good,before));
    const auto files=capture(good,before);
    if (*argv[1]=='1') assert(files>=alreadyStarted && files<=collision_load::Tick());
    else assert(!files);
    assert(!TravelGeometryFiles(good,alreadyStarted) && !sample(good,before));
    assert(!TravelVisualsChunk(good,before));
    while (collision_load::Tick()==files) {}
    const auto loaded=visuals(good,before);
    if (*argv[1]=='1') assert(loaded>files && loaded<=collision_load::Tick());
    else assert(!loaded);
    assert(!TravelVisualsChunk(good,alreadyStarted) && !sample(good,before));
    release.set_value();
    good.async_cform_load.wait();
    const auto ready=sample(good,before);
    if (*argv[1]=='1') assert(ready>=alreadyStarted && ready<=collision_load::Tick());
    else assert(!ready);
    assert(!sample(good,alreadyStarted));
    good.syncronize();
    assert(sample(good,before)==ready);
    loader.Copy(failed,v,4,t,2,nullptr);
    loader.Queue(failed);
    failed.async_cform_load.wait();
    assert(!sample(failed,before) && !TravelGeometryFiles(failed,before));
    assert(TravelGeometryFiles(good,before)==files);
    assert(!TravelVisualsChunk(failed,before) && TravelVisualsChunk(good,before)==loaded);
    assert(!TravelShaderTable(failed,before).end && TravelShaderTable(good,before).end==shaders.end);
    assert(BeginShaderTable(failed)==travel);
    EndShaderTable(failed);
    EndShaderTable(failed);
    assert(!TravelShaderTable(failed,before).end);
    assert(!BeginShaderTable(good)); // Never combine two loads on one model.
    // The renderer skips End when Begin refuses the second load.
    assert(!TravelShaderTable(good,before).begin && !TravelShaderTable(good,before).end);
    assert(sample(good,before)==ready);
}
"""
