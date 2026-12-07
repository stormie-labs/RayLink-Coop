"""A compact sort key may collide. Replay the production binding loop with stale state."""
import subprocess

from native_slice import ROOT, build, scratch


def test_packet_identity_and_first_empty_stage():
    path = ROOT / "engine/src/Layers/xrRender/r__dsgraph_render.cpp"
    source = path.read_text(encoding="latin1")
    start = source.index("vs_type pVS = nullptr;", source.index("render_graph(RenderQueueArray&"))
    loop = source[start:source.index("auto& item = packet.item;", start)]
    with scratch("packet") as work:
        cpp = work / "packet.cpp"
        cpp.write_text(PROGRAM.replace("// LOOP", loop), encoding="utf-8")
        exe = build(work, "cl /nologo /EHsc /std:c++17 /DRAYLINK_DX12 /DUSE_DX11",
                    [cpp], work / "packet.exe")
        subprocess.run([exe], check=True, timeout=15)


PROGRAM = r"""
#include <array>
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
int main() {
    int a=1,b=2;
    Cache RCache{&b,&b,&b,&b,&b,&b,&b,&b}, RImplementation{};
    std::array<Packet,2> queue{{
        {{7},&a,nullptr,nullptr,nullptr,&a,nullptr,nullptr,&a},
        {{7},&b,&a,&a,&a,&b,&a,&a,&b}
    }};
    // LOOP
        if (RCache.state != packet.pState || RCache.gs != packet.pGS ||
            RCache.hs != packet.pHS || RCache.ds != packet.pDS ||
            RCache.ps != packet.pPS || RCache.vs != packet.pVS ||
            RCache.constants != packet.pCS || RCache.textures != packet.pTextures) return &packet == &queue.front() ? 1 : 2;
    }
}
"""
