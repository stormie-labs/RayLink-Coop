"""Only identical static tree geometry within one depth material can share a draw."""
import subprocess

from native_slice import ROOT, build, definition, scratch


def test_depth_only_material():
    source = ROOT / "engine/src/Layers/xrRenderDX10/StateManager/dx10State.cpp"
    method = definition(source, "bool dx10State::WritesOnlyDepth() const")
    with scratch("tree-depth") as work:
        unit = work / "depth.cpp"
        unit.write_text(DEPTH.replace("@METHOD@", method), encoding="utf-8")
        exe = build(work, "cl /nologo /EHsc /std:c++17 /W4 /WX", [unit], work / "depth.exe", [])
        subprocess.run([exe], cwd=work, check=True, timeout=15)


DEPTH = r"""
#include <d3d11.h>
#include <initializer_list>
template<class T> struct State {
    T desc{};
    void GetDesc(T* dst) const { *dst = desc; }
};
struct dx10State {
    State<D3D11_DEPTH_STENCIL_DESC>* m_pDepthStencilState;
    State<D3D11_BLEND_DESC>* m_pBlendState;
    bool WritesOnlyDepth() const;
};
@METHOD@
int main() {
    State<D3D11_DEPTH_STENCIL_DESC> depth;
    State<D3D11_BLEND_DESC> blend;
    dx10State material{&depth, &blend};
    auto& d = depth.desc;
    d.DepthEnable = TRUE;
    d.DepthWriteMask = D3D11_DEPTH_WRITE_MASK_ALL;
    d.DepthFunc = D3D11_COMPARISON_LESS_EQUAL;
    d.StencilEnable = TRUE;
    d.StencilWriteMask = 0xff;
    d.FrontFace = d.BackFace = {D3D11_STENCIL_OP_KEEP, D3D11_STENCIL_OP_KEEP,
                               D3D11_STENCIL_OP_KEEP, D3D11_COMPARISON_ALWAYS};
    if (!material.WritesOnlyDepth()) return 1;
    for (auto* face : {&d.FrontFace, &d.BackFace}) {
        for (auto* op : {&face->StencilFailOp, &face->StencilDepthFailOp, &face->StencilPassOp}) {
            *op = D3D11_STENCIL_OP_REPLACE;
            if (material.WritesOnlyDepth()) return 2;
            d.StencilWriteMask = 0;
            if (!material.WritesOnlyDepth()) return 3;
            d.StencilWriteMask = 0xff;
            d.StencilEnable = FALSE;
            if (!material.WritesOnlyDepth()) return 4;
            d.StencilEnable = TRUE;
            *op = D3D11_STENCIL_OP_KEEP;
        }
    }
    blend.desc.RenderTarget[0].RenderTargetWriteMask = 1;
    if (material.WritesOnlyDepth()) return 5;
    blend.desc.RenderTarget[0].RenderTargetWriteMask = 0;
    d.DepthWriteMask = D3D11_DEPTH_WRITE_MASK_ZERO;
    if (material.WritesOnlyDepth()) return 6;
    d.DepthWriteMask = D3D11_DEPTH_WRITE_MASK_ALL;
    d.DepthFunc = D3D11_COMPARISON_ALWAYS;
    if (material.WritesOnlyDepth()) return 7;
}
"""


def test_shadow_groups():
    with scratch("tree-shadows") as work:
        unit = work / "trees.cpp"
        unit.write_text(PROBE, encoding="utf-8")
        exe = build(work, "cl /nologo /EHsc /std:c++17 /W4 /WX", [unit], work / "trees.exe",
                    [ROOT / "engine/src/Layers/xrRenderDX12"])
        subprocess.run([exe], cwd=work, check=True, timeout=15)


PROBE = r"""
#include "TreeShadowBatch.h"
#include <cassert>
#include <vector>
#ifdef NDEBUG
#error Assertions required
#endif
struct Packet {
    int pState{}, pVS{}, pGS{}, pHS{}, pDS{}, pPS{}, pCS{}, pTextures{};
    int mesh{}, id{};
    bool tree = true;
};
struct Row {
    float x,y,z,w;
    void set(float a,float b,float c,float d) { x=a; y=b; z=c; w=d; }
};
struct Matrix { float _11,_12,_13,_21,_22,_23,_31,_32,_33,_41,_42,_43; };
int main() {
    Row r[3]{};
    dx12::TreeRows(r, Matrix{1,2,3,4,5,6,7,8,9,10,11,12});
    assert(r[0].x==1 && r[0].y==4 && r[0].z==7 && r[0].w==10);
    assert(r[1].x==2 && r[1].y==5 && r[1].z==8 && r[1].w==11);
    assert(r[2].x==3 && r[2].y==6 && r[2].z==9 && r[2].w==12);
    // At the end of the queue or before a different binding there is no
    // second mesh to compare. Consume exactly the first tree without a key.
    for (int length : {1,2}) {
        Packet pair[2]{};
        pair[1].pTextures=1;
        unsigned draws=0,keys=0;
        auto* next=dx12::GroupTreeShadows(pair,pair+length,
            [](const Packet& p){return p.tree;},
            [&](const Packet& p){++keys;return p.mesh;},
            [&](Packet* batch,unsigned count){assert(batch==pair && count==1);++draws;});
        assert(next==pair+1 && draws==1 && !keys && pair[1].pTextures==1);
    }
    for (auto field : {&Packet::pState,&Packet::pVS,&Packet::pGS,&Packet::pHS,
                       &Packet::pDS,&Packet::pPS,&Packet::pCS,&Packet::pTextures}) {
        for (bool split : {false,true}) {
            Packet q[41]{};
            for (int i=0;i<41;++i) { q[i].mesh=i%2; q[i].id=i; }
            if (split) q[39].*field=1; else q[39].tree=false;
            bool seen[41]{};
            unsigned calls=0;
            auto* end=dx12::GroupTreeShadows(q,q+41,
                [](const Packet& p){return p.tree;},
                [](const Packet& p){return p.mesh;},
                [&](Packet* batch,unsigned count) {
                    assert(count && count<=16);
                    ++calls;
                    for(unsigned i=0;i<count;++i) {
                        auto& p=batch[i];
                        assert(p.tree && p.*field==0 && p.mesh==batch->mesh && !seen[p.id]);
                        seen[p.id]=true;
                    }
                });
            assert(end==q+39 && calls==4 && q[39].id==39 && q[40].id==40);
            for (int i=0;i<41;++i) assert(seen[i]==(i<39));
        }
    }
}
"""
