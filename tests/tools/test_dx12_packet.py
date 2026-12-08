"""A compact sort key may collide. Replay the production binding loop with stale state."""
import subprocess

from native_slice import ROOT, build, scratch


def test_packet_identity_and_first_empty_stage():
    render = ROOT / "engine/src/Layers/xrRender"
    source = (render / "r__dsgraph_render.cpp").read_text(encoding="utf-8-sig")
    assert source.index("PacketBindings bindings;") < source.index("bindings.Apply(RCache, RImplementation, packet)")
    with scratch("packet") as work:
        cpp = work / "packet.cpp"
        cpp.write_text(PROGRAM, encoding="utf-8")
        for backend, flags in (("legacy", ""), ("dx12", " /DRAYLINK_DX12")):
            exe = build(work, "cl /nologo /EHsc /std:c++17 /DUSE_DX11" + flags,
                        [cpp], work / f"{backend}.exe", [render])
            subprocess.run([exe], check=True, timeout=15)


PROGRAM = r"""
#include <array>
#include <vector>
using u32 = unsigned;
using u64 = unsigned long long;
using vs_type = int*;
using gs_type = int*;
using ps_type = int*;
using hs_type = int*;
using ds_type = int*;
using R_constant_table = int;
using ID3DState = int;
using STextureList = int;
struct Packet {
    struct { u64 high; } sortKey;
    int *pState, *pGS, *pHS, *pDS, *pVS, *pPS, *pCS, *pTextures;
};
struct Cache {
    int *state, *gs, *hs, *ds, *ps, *vs, *constants, *textures;
    void set_States(int* p) { state=p; }
    void set_GS(int* p) { gs=p; }
    void set_HS(int* p) { hs=p; }
    void set_DS(int* p) { ds=p; }
    void set_PS(int* p) { ps=p; }
    void set_VS(int* p) { vs=p; }
    void set_Constants(int* p) { constants=p; }
    void set_Textures(int* p) { textures=p; }
    void apply_lmaterial() {}
};
namespace R_dsgraph {
    using RenderPacket = Packet;
    using RenderQueue = std::vector<Packet>;
}
template<class It> void xr_parallel_sort(It, It) {}
inline bool operator<(const Packet& a, const Packet& b) { return a.sortKey.high < b.sortKey.high; }
#include "ScenePackets.h"
int main() {
    int a=1,b=2;
    Cache RCache{&b,&b,&b,&b,&b,&b,&b,&b}, RImplementation{};
    std::array<Packet,2> queue{{
        {{7},&a,nullptr,nullptr,nullptr,&a,nullptr,nullptr,&a},
        {{7},&b,&a,&a,&a,&b,&a,&a,&b}
    }};
#ifndef RAYLINK_DX12
    // The legacy backend skips equal high keys and does not clear null stages on entry.
    queue[1].sortKey.high = 8;
    RCache.gs = RCache.hs = RCache.ds = RCache.ps = RCache.constants = nullptr;
#endif
    R_dsgraph::PacketBindings bindings;
    for (auto& packet : queue) {
        bindings.Apply(RCache, RImplementation, packet);
        if (RCache.state != packet.pState || RCache.gs != packet.pGS ||
            RCache.hs != packet.pHS || RCache.ds != packet.pDS ||
            RCache.ps != packet.pPS || RCache.vs != packet.pVS ||
            RCache.constants != packet.pCS || RCache.textures != packet.pTextures) return &packet == &queue.front() ? 1 : 2;
    }
}
"""
