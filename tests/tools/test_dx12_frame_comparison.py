"""One-process renderer comparison, driven by successful real frame boundaries."""
import subprocess

from native_slice import ROOT, build, scratch


def test_comparison():
    with scratch("frame-compare") as work:
        unit = work / "compare.cpp"
        unit.write_text(PROBE, encoding="utf-8")
        exe = build(work, "cl /nologo /EHsc /std:c++17 /O2 /W4 /WX", [unit], work / "compare.exe",
                    [ROOT / "engine/src/Layers/xrRenderDX12"])
        subprocess.run([exe], cwd=work, check=True, timeout=30)


PROBE = r"""
#include "FrameComparison.h"
#include <cassert>
#include <cmath>
#include <thread>
using namespace dx12::compare;
int main() {
    assert(!Disabled(Draw));
    assert(Request(Draw));
    assert(!Request(Images));
    assert(!Disabled(Draw));
    assert(Start() && Disabled(Draw) && !Disabled(Images));
    std::thread stop([] { Cancel(); });
    stop.join();
    assert(Cancelled());
    Reset();
    assert(!Busy() && !Disabled(Draw));
    assert(Request(Images) && Start());
    static_assert(Run::phases == 12);
    double time=0;
    for(unsigned i=0;i<Run::phases;++i) {
        const bool normal=(i%4==1 || i%4==2);
        assert(Disabled(Images)!=normal);
        const double step=normal ? 0.008 : 0.010;
        auto event=run->Sample(time);
        assert(event==Event::Continue);
        do {
            time+=step;
            event=run->Sample(time);
        } while(event==Event::Continue);
        assert(event==(i+1==Run::phases ? Event::Complete : Event::Switch));
        auto r=run->results[i];
        assert(r.normal==normal && r.frames>=990);
        assert(std::abs(r.fps-1./step)<0.001 && std::abs(r.low-r.fps)<0.001);
        const auto& full=run->whole[i];
        assert(full.frames>r.frames && std::abs(full.fps-r.fps)<0.001);
        assert(full.normal==normal);
        for(double ms:r.ms) assert(std::abs(ms-step*1000.)<0.001);
        for(unsigned n:r.over) assert(n==0);
        time+=0.7; // phase change and reporting must not enter the next sample
    }
    assert(std::abs(run->Delta(false).median-25.)<0.001);
    assert(std::abs(run->Delta(true).median-25.)<0.001);
    const double fps[]={-3,1,7,1000,0,9}, low[]={20,-5,2,4,0,8};
    for(unsigned i=0;i<Run::phases;++i) {
        auto& row=run->results[i];
        row.fps=90.+(row.normal ? fps[i/2] : 0.);
        row.low=60.+(row.normal ? low[i/2] : 0.);
    }
    const auto d=run->Delta(false);
    assert(d.median==4. && d.least==-3 && d.greatest==1000 && d.improved==4);
    assert(run->Delta(true).median==3.);
    Reset();
    assert(Request(Noise) && Start());
    assert(disabled.load()==0);
    run->measuring=run->anchor=true;
    run->last=9.9;
    run->count=999;
    for(unsigned i=0;i<999;++i) run->seconds[i]=(i+1)/10000.;
    assert(run->Sample(10.1)==Event::Switch);
    const auto& h=run->results[0];
    assert(std::abs(h.ms[0]-50.)<1e-6 && std::abs(h.ms[1]-95.)<1e-6);
    assert(std::abs(h.ms[2]-99.)<1e-6 && std::abs(h.ms[3]-99.9)<1e-6);
    assert(h.over[0]==833 && h.over[1]==750 && h.over[2]==667 && h.over[3]==500);
    assert(disabled.load()==0);
    Reset();
    assert(!Disabled(Images));
    assert(Request(Draw) && Start());
    assert(run->Sample(1.)==Event::Continue);
    assert(run->Sample(1.)==Event::Invalid);
    Reset();
    assert(Request(Draw) && Start());
    assert(run->Sample(1.)==Event::Continue);
    assert(run->Sample(3.1)==Event::Invalid);
    Reset();
    assert(Request(Draw) && Start());
    for(unsigned i=0;i<300;++i) assert(run->Sample(i*0.01)==Event::Continue);
    auto e=run->Sample(3.2);
    for(double t=3.21;e==Event::Continue;t+=0.01) e=run->Sample(t);
    assert(e==Event::Switch && run->results[0].low<40 && run->results[0].fps>95);
    Reset();
    assert(Request(Noise) && Start());
    assert(run->Sample(0.)==Event::Continue);
    assert(run->Sample(1.)==Event::Continue);
    assert(run->Sample(2.)==Event::Continue);
    for(unsigned i=1;i<=1000;++i) run->Sample(2.+i/100.);
    assert(run->phase==1);
    assert(run->results[0].frames==1000 && run->results[0].over[3]==0);
    assert(run->whole[0].frames==1002 && run->whole[0].over[3]==2);
    assert(run->whole[0].low<10. && run->results[0].low>99.);
    Reset();
    assert(Request(Images));
    Cancel();
    assert(!Start());
    Reset();
    assert(!Busy() && !Disabled(Images));
}
"""
