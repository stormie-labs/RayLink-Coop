"""A compact sort key may collide. Replay the production binding loop with stale state."""
import subprocess

from native_slice import ROOT, build, definition, scratch


def test_packet_identity_and_first_empty_stage():
    render = ROOT / "engine/src/Layers/xrRender"
    draw = definition(render / "QueuePass.h", "template<class Draw>")
    with scratch("packet") as work:
        cpp = work / "packet.cpp"
        cpp.write_text(PROGRAM.replace("// DRAW", draw), encoding="utf-8")
        for backend, flags in (("legacy", ""), ("dx12", " /DRAYLINK_DX12")):
            exe = build(work, "cl /nologo /EHsc /std:c++17 /DUSE_DX11" + flags,
                        [cpp], work / f"{backend}.exe", [render])
            subprocess.run([exe], check=True, timeout=15)


PROGRAM = r"""
#include <array>
#include <cassert>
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
    using RenderQueueArray = std::array<std::array<RenderQueue, 1>, 1>;
}
template<class It> void xr_parallel_sort(It, It) {}
inline bool operator<(const Packet& a, const Packet& b) { return a.sortKey.high < b.sortKey.high; }
Cache RCache{}, RImplementation{};
#ifdef RAYLINK_DX12
#include "QueueDraw.h"
#include "ScenePackets.h"
bool expectClear, recorded;
namespace dx12 {
struct QueueSort {
    struct Recording {
        R_dsgraph::RenderQueue& queue;
        ~Recording() { assert(queue.empty() == expectClear); recorded=true; }
    };
    static Recording Record(QueueSort* pending, R_dsgraph::RenderQueue& queue, unsigned pass, bool stat) {
        assert(!pending && !pass && stat);
        R_dsgraph::SortPackets(queue);
        return {queue};
    }
};
struct TreePass {
    TreePass(bool stat, bool clear, R_dsgraph::ShadowMode shadow) {
        assert(stat && clear == expectClear && shadow == R_dsgraph::ShadowMode::None);
    }
    bool Draw(Packet*& packet, Packet* end) const {
        assert(RCache.state == packet->pState);
        if (packet->sortKey.high != 6) return false;
        assert(end - packet >= 2 && packet[1].sortKey.high == 6);
        ++packet; // Successful batch leaves the cursor on its last packet.
        return true;
    }
};
}
namespace R_dsgraph {
// DRAW
}
#else
#include "QueuePass.h"
#endif
int main() {
    int a=1,b=2;
    R_dsgraph::RenderQueue queue{
        {{7},&a,nullptr,nullptr,nullptr,&a,nullptr,nullptr,&a},
        {{7},&b,&a,&a,&a,&b,&a,&a,&b}
    };
    for (bool clear : {false,true}) {
        RCache={&b,&b,&b,&b,&b,&b,&b,&b};
#ifdef RAYLINK_DX12
        expectClear=clear;
        recorded=false;
        if (clear) {
            auto tree=queue.front();
            tree.sortKey.high=6;
            queue.insert(queue.end(), 2, tree);
        }
#else
        // The legacy backend skips equal high keys and does not clear null stages on entry.
        queue[1].sortKey.high = 8;
        RCache.gs = RCache.hs = RCache.ds = RCache.ps = RCache.constants = nullptr;
#endif
        unsigned draws=0;
        R_dsgraph::DrawPass(queue, 0, true, clear, R_dsgraph::ShadowMode::None, nullptr, [&](Packet& packet) {
            assert(packet.sortKey.high != 6);
            assert(RCache.state == packet.pState && RCache.gs == packet.pGS &&
                RCache.hs == packet.pHS && RCache.ds == packet.pDS &&
                RCache.ps == packet.pPS && RCache.vs == packet.pVS &&
                RCache.constants == packet.pCS && RCache.textures == packet.pTextures);
            ++draws;
        });
        assert(draws == 2 && queue.empty() == clear);
#ifdef RAYLINK_DX12
        assert(recorded);
#endif
    }
}
"""
