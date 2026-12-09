"""DX12 instance packing, including unaligned destinations and optional normals."""
import subprocess

from native_slice import ROOT, build, scratch


def test_instances():
    with scratch("grass-instances") as work:
        source = work / "instances.cpp"
        source.write_text(CPP, encoding="utf-8")
        exe = build(work, "cl /nologo /EHsc /O2 /W4 /WX /std:c++17", [source],
                    work / "instances.exe", [ROOT / "engine/src/Layers/xrRenderDX12"])
        subprocess.run([exe], check=True, timeout=30)


CPP = r"""
#include <cstring>
#include <random>
#include "GrassInstances.h"
struct Vec { float x,y,z,w; void set(float a,float b,float c,float d){ *this={a,b,c,d}; } };
struct Item {
    float mRotY_calculated[4][4];
    float c_sun,c_hemi,alpha;
    Vec normal;
};
struct Graph {
    int calls=0;
    bool visible=true;
    bool is_sector_visible(int sector) { ++calls; return sector==5 && visible; }
};
struct Light { Graph GMLight; };
struct Array {
    Vec* data;
    unsigned* maps;
    unsigned BatchSize(unsigned limit, const Array&) const { return limit; }
    Vec* Map(unsigned n) const { ++*maps; return n<=8 ? data : nullptr; }
};
int main() {
    Graph graph;
    Light light;
    light.GMLight.visible=false;
    if (!dx12::GrassVisible(graph,5,false,&light) || light.GMLight.calls) return 1;
    if (!dx12::GrassVisible(graph,5,true,static_cast<Light*>(nullptr))) return 2;
    if (dx12::GrassVisible(graph,5,true,&light) || light.GMLight.calls!=1) return 3;
    graph.visible=false;
    if (dx12::GrassVisible(graph,5,true,&light) || light.GMLight.calls!=1) return 4;
    graph.visible=light.GMLight.visible=true;
    if (!dx12::GrassVisible(graph,5,true,&light)) return 5;
    std::mt19937 rng(12);
    std::uniform_real_distribution<float> rand(-512.f,512.f);
    struct alignas(16) Rows { float pad; Vec v[6]; float tail[3]; };
    struct alignas(16) Input { float pad; Item item; } input{};
    auto& item=input.item;
    auto& m=item.mRotY_calculated;
    for(int n=0;n<8192;++n) {
        for(auto& row:m) for(float& x:row) x=rand(rng);
        if(n%2) m[3][2]=-0.f;
        item.c_sun=rand(rng); item.c_hemi=rand(rng); item.alpha=rand(rng);
        item.normal={rand(rng),rand(rng),rand(rng),42.f};
        float k=rand(rng);
        Rows a{},b{};
        for(int i=0;i<3;++i)
            b.v[i].set(m[0][i]*k,m[1][i]*k,m[2][i]*k,m[3][i]);
        b.v[3].set(item.c_sun,item.c_sun,item.c_sun,item.c_hemi);
        if(n%2) b.v[4].set(item.normal.x,item.normal.y,item.normal.z,item.alpha);
        dx12::PackGrass(item,k,a.v,n%2 ? a.v+4 : nullptr);
        if(std::memcmp(a.v,b.v,sizeof(a.v))) return 6;
    }
    Vec rows[8]{},extra[2]{};
    unsigned maps=0;
    dx12::GrassBatch<Array,Vec> batch({rows,&maps},{extra,&maps},2);
    if(maps || batch.limit!=2) return 7;
    if(!batch.Write(0,item,1.f) || !batch.Write(1,item,1.f) || maps!=2) return 8;
    if(extra[1].w!=item.alpha || rows[7].w!=item.c_hemi) return 9;
    if(!batch.Write(0,item,1.f) || maps!=4) return 10;
    dx12::GrassBatch<Array,Vec> optional({rows,&maps},{nullptr,&maps},2);
    if(!optional.Write(0,item,1.f) || !optional.Write(1,item,1.f)) return 11;
    dx12::GrassBatch<Array,Vec> missing({nullptr,&maps},{extra,&maps},2);
    if(missing.Write(0,item,1.f)) return 12;
}
"""
