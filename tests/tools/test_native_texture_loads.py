"""Check texture ownership, wakeups, cancellation and blocked thread CPU with real intrusive references."""
import subprocess
from native_slice import ROOT, build, scratch


def test_texture_load_lifetime():
    src = ROOT / "engine/src"
    refs = (src / "xrCore/xr_resource.h").read_text(encoding="utf-8-sig")
    refs = refs[refs.index("template <class T>\nclass resptr_base"):refs.index("// res_ptr == res_ptr")]
    with scratch("texture-loads") as work:
        case = work / "lifetime.cpp"
        case.write_text(r'''
#include "TextureLoads.h"
#include <cassert>
#include <cstdio>
#include <functional>
#include <future>
#include <ppl.h>
#include <thread>
#include <chrono>
#include <atomic>
#define ICF inline
template<class T> void xr_delete(T*& p) {delete p; p=nullptr;}
''' + refs + r'''
using namespace std::chrono_literals;
int live=0, calls=0;
struct Texture {
    std::atomic<unsigned> dwReference{0};
    dx12::scene::TextureLoadState load;
    int payload{};
    bool fail{};
    Texture(){++live;}
    ~Texture(){--live;}
    void LoadTask(){
        assert(live==1);
        load.Wait(); // Reentrant metadata lookup by the loader itself.
        ++calls;
        char why[128]{};
        if(!coop::guard::call([](void* p){
            auto& texture=*static_cast<Texture*>(p);
            if(texture.fail) throw 1;
            texture.payload=73;
        },this,why,sizeof(why))) payload=-1;
    }
};
using Ref=resptr_core<Texture,resptr_base<Texture>>;
struct Tasks {
    std::function<void()> work;
    std::function<void()> beforeReject;
    bool immediate{}, reject{};
    template<class F> void run(const F& f){
        if(reject){if(beforeReject) beforeReject();throw 1;}
        if(immediate) f(); else work=f;
    }
    void wait(){if(work) work();work={};}
};
unsigned long long cpu(){
    FILETIME start,end,kernel,user;
    assert(GetThreadTimes(GetCurrentThread(),&start,&end,&kernel,&user));
    auto ticks=[](FILETIME t){return (static_cast<unsigned long long>(t.dwHighDateTime)<<32)|t.dwLowDateTime;};
    return ticks(kernel)+ticks(user);
}
int main(){
    dx12::scene::TextureLoads<Ref> loads;
    Tasks tasks;
    char why[128]{};
    auto queue=[&](const Ref& owner){return loads.Queue(tasks,owner,why,sizeof(why));};
    for(bool fast:{false,true}){
        tasks.immediate=fast;
        auto create=[&](){
            Ref owner(new Texture);
            assert(queue(owner));
            assert(queue(owner));
            return owner;
        };
        Ref caller=create();
        loads.Collect();
        assert(live==1);
        caller._set(nullptr);
        if(!fast) assert(live==1);
        tasks.wait();
        loads.Collect();
        assert(live==0);
    }
    assert(calls==2);
    Ref owner(new Texture);
    tasks.immediate=false;
    tasks.reject=true;
    std::future<void> rejected;
    tasks.beforeReject=[&]{
        rejected=std::async(std::launch::async,[owner]{owner->load.Wait();});
        assert(rejected.wait_for(50ms)==std::future_status::timeout);
    };
    assert(!queue(owner));
    rejected.get();
    assert(!owner->load.Pending() && !owner->load.Ready());
    tasks.reject=false;
    assert(queue(owner));
    auto canceled=std::async(std::launch::async,[owner]{owner->load.Wait();});
    assert(canceled.wait_for(50ms)==std::future_status::timeout);
    tasks.work={}; // Scheduler drops the last queued callable without running it.
    canceled.get();
    assert(!owner->load.Pending() && !owner->load.Ready());
    unsigned long long total=0;
    for(bool fail:{false,true}){
        owner->fail=fail;
        assert(queue(owner));
        assert(owner->load.Pending());
        std::future<unsigned long long> readers[4];
        for(auto& reader:readers){
            std::promise<void> started;
            auto ready=started.get_future();
            reader=std::async(std::launch::async,[owner,fail,started=std::move(started)]() mutable {
                const auto begin=cpu();
                started.set_value();
                owner->load.Wait();
                assert(owner->load.Ready() && owner->payload==(fail?-1:73));
                return cpu()-begin;
            });
            ready.wait();
        }
        std::this_thread::sleep_for(200ms);
        for(auto& reader:readers) assert(reader.wait_for(0ms)==std::future_status::timeout);
        tasks.wait();
        for(auto& reader:readers) total+=reader.get();
        owner->load.Wait(); // Late arrival after publication.
        owner->load.Reset();
        assert(!owner->load.Ready());
    }
    std::printf("state=%zu bytes, eight 200ms waits used %.3f ms thread CPU\n",sizeof(owner->load),double(total)/10000);
    assert(total<2000000); // Under 200 ms of CPU across 1600 ms of blocked time.
    {
        concurrency::task_group group;
        group.cancel();
        assert(loads.Queue(group,owner,why,sizeof(why)));
        // The renderer drains the group only at teardown. A canceled request
        // must release a reader before that drain.
        auto reader=std::async(std::launch::async,[owner]{owner->load.Wait();});
        const auto woke=reader.wait_for(2s);
        assert(group.wait()==concurrency::canceled);
        reader.get();
        assert(woke==std::future_status::ready);
        assert(!owner->load.Pending() && !owner->load.Ready());
        owner->fail=false;
        assert(loads.Queue(group,owner,why,sizeof(why)));
        owner->load.Wait();
        assert(owner->load.Ready() && owner->payload==73);
        assert(group.wait()==concurrency::completed);
    }
    loads.Collect();
    owner._set(nullptr);
    assert(!live);
}
''', encoding="utf-8")
        exe = build(work, "cl /nologo /std:c++17 /EHsc /W4 /WX", [case], work / "load.exe",
                    [src / "Layers/xrRenderDX12/Scene"])
        subprocess.run([exe], cwd=work, check=True, timeout=20)


if __name__ == "__main__":
    test_texture_load_lifetime()
