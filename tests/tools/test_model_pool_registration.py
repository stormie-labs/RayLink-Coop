"""Exercise registered models, concurrent loads and ownership of child visuals."""
import subprocess

from native_slice import ROOT, build, definition


def test_model_pool_duplicate_load(module_work):
    source = ROOT / "engine/src/Layers/xrRender"
    funcs = ["static dxRender_Visual* CloneVisual(", "dxRender_Visual* CModelPool::Instance_Register(",
             "dxRender_Visual* CModelPool::Instance_Find(", "dxRender_Visual* CModelPool::Instance_Duplicate(",
             "dxRender_Visual* CModelPool::Create(", "dxRender_Visual* CModelPool::CreateChild(",
             "void CModelPool::Discard("]
    code = r"""
#include <algorithm>
#include <atomic>
#include <barrier>
#include <cstdio>
#include <cstring>
#include <map>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

using u32 = unsigned;
using BOOL = bool;
using LPCSTR = const char*;
using string_path = char[256];
using string256 = string_path;
constexpr bool TRUE=true, FALSE=false;
#define VERIFY(x) do { if (!(x)) std::abort(); } while(0)
#define R_ASSERT VERIFY
#define xr_strlen strlen
#define xr_strcpy(a,b) strcpy_s(a,b)
#define strlwr(a) _strlwr_s(a)
#define strext(a) strrchr(a,'.')
#define mk_pair std::make_pair
struct shared_str : std::string {
    using std::string::string;
    const char* operator*() const { return c_str(); }
};
struct IReader {};
thread_local bool t_bAllowChildrenDuplicate=true, t_bForceDiscard=false;
std::atomic<int> alive{}, releases{};
struct dxRender_Visual {
    int Type=1;
    dxRender_Visual(){ ++alive; }
    ~dxRender_Visual(){ --alive; }
    void Copy(dxRender_Visual*) {}
    void Spawn() {}
    void Release(){ ++releases; }
};
void xr_delete(dxRender_Visual*& v){ delete v; v=nullptr; }
struct xrSRWLockGuard : std::lock_guard<std::mutex> {
    xrSRWLockGuard(std::mutex& m,bool=false):std::lock_guard<std::mutex>(m){}
};
struct CModelPool {
    struct ModelDef {
        shared_str name;
        dxRender_Visual* model=nullptr;
        unsigned refs=0;
        bool operator<(const dxRender_Visual* p) const {return model<p;}
    };
    std::mutex ModelsLock,PoolLock;
    struct PoolGuard : std::lock_guard<std::mutex> {
        PoolGuard(CModelPool& p,const char*):std::lock_guard<std::mutex>(p.PoolLock){}
    };
    std::vector<ModelDef> Models;
    std::map<dxRender_Visual*,shared_str> Registry;
    std::multimap<shared_str,dxRender_Visual*> Pool;
    using REGISTRY_IT=decltype(Registry)::iterator;
    using POOL_IT=decltype(Pool)::iterator;
    std::barrier<> both{2};
    dxRender_Visual* Instance_Create(int){ return new dxRender_Visual; }
    dxRender_Visual* Instance_Register(LPCSTR,dxRender_Visual*);
    dxRender_Visual* Instance_Find(LPCSTR);
    dxRender_Visual* Instance_Duplicate(dxRender_Visual*);
    dxRender_Visual* Create(LPCSTR,IReader*,bool);
    dxRender_Visual* CreateChild(LPCSTR,IReader*);
    dxRender_Visual* nested=nullptr;
    void Discard(dxRender_Visual*&,BOOL);
    dxRender_Visual* Instance_Load(LPCSTR n,BOOL reg,bool=true){
        if(!reg) return Instance_Create(1);
        if(!std::strcmp(n,"parent")){
            nested=CreateChild("actor.ogf",nullptr);
            return Instance_Register(n,Instance_Create(1));
        }
        auto* v=Instance_Create(1);
        both.arrive_and_wait(); // Both lookups missed before either registration.
        return Instance_Register(n,v);
    }
    dxRender_Visual* Instance_Load(LPCSTR n,IReader*,BOOL reg){return Instance_Load(n,reg,true);}
};
""" + "\n".join(definition(source, sig) for sig in funcs) + r"""
int main(){
    CModelPool pool;
    IReader data;
    for(int i=0;i<100;++i){
        dxRender_Visual* a=nullptr;
        std::thread loader([&]{ a=pool.Create("actor.ogf",nullptr,true); });
        auto* b=pool.Create("actor",&data,true);
        loader.join();
        VERIFY(a && b && a!=b && pool.Models.size()==1 && alive==3);
        auto* c=pool.Create("actor",nullptr,true); // warm lookup
        pool.Discard(c,TRUE);
        pool.Discard(a,TRUE);
        VERIFY(pool.Models.size()==1 && alive==2);
        pool.Discard(b,TRUE);
        if (!pool.Models.empty()) {
            std::printf("orphaned base refs=%u after all instances were discarded\n",pool.Models.front().refs);
            return 1;
        }
        VERIFY(pool.Registry.empty() && alive==0 && releases==2*(i+1));
    }

    // A skeleton loads its own LOD while a standalone base of the same name is in use.
    dxRender_Visual* actor=nullptr;
    std::thread loader([&]{ actor=pool.Create("actor",nullptr,true); });
    auto* actor2=pool.Create("actor",&data,true);
    loader.join();
    auto* cached=pool.Instance_Find("actor");
    VERIFY(cached && actor && actor2 && alive==3);
    auto* parent=pool.Create("parent",nullptr,true);
    if (pool.nested==cached) {
        std::puts("the parent would delete the registered base of another visual");
        return 2;
    }
    VERIFY(pool.nested && pool.Instance_Find("actor")==cached);
    auto* copy=pool.Instance_Duplicate(pool.nested);
    xr_delete(copy);
    pool.nested->Release();
    xr_delete(pool.nested);
    pool.Discard(parent,TRUE);
    VERIFY(pool.Instance_Find("actor")==cached && pool.Models.size()==1 && pool.Models.front().refs==2);
    pool.Discard(actor,TRUE);

    // Directly loaded level children belong to their parent, even outside Create().
    auto* embedded=pool.CreateChild("level:1",&data);
    VERIFY(embedded && pool.Instance_Find("level:1")==nullptr);
    embedded->Release();
    xr_delete(embedded);
    if(alive!=2) {
        std::printf("direct load orphaned %d child visuals\n",alive.load()-2);
        return 3;
    }
    auto* same=pool.CreateChild("actor",&data);
    VERIFY(same && same!=cached);
    same->Release();
    xr_delete(same);
    VERIFY(pool.Models.front().refs==1 && pool.Registry.size()==1 && alive==2);
    pool.Discard(actor2,TRUE);
    VERIFY(pool.Models.empty() && pool.Registry.empty() && alive==0);
}
"""
    src = module_work / "model_pool.cpp"
    src.write_text(code, encoding="utf-8")
    exe = build(module_work, "cl /nologo /EHsc /std:c++20", [src], module_work / "model_pool.exe")
    subprocess.run([exe], check=True, timeout=30)
