"""Exercise the actual graphics attachment loop and compare its command trace with full checks."""
import subprocess

import pytest

from native_slice import ROOT, build, definition

pytestmark = pytest.mark.native


def test_repeated_output_checks(work):
    dx = ROOT / "engine/src/Layers/xrRenderDX12"
    scene = dx / "Scene"
    material = scene / "Material.cpp"
    graphics = definition(material, "HRESULT Context::State::Graphics(")
    graphics = graphics[:graphics.index("auto* list = rec.List();")]
    transition = definition(scene / "Views.cpp", "HRESULT View::Transition(")
    # Run the pre-optimization loop with exactly the same generations and view changes.
    start = graphics.index("bool sameTargets =")
    end = graphics.index("if (!sameTargets ||", start)
    graphics = (graphics[:start] + "bool sameTargets = false; if (reference) {" + ORIGINAL
                + "} else {" + graphics[start:end].replace("bool sameTargets =", "sameTargets =", 1)
                + "} " + graphics[end:])
    code = PROBE.replace("// RECORDED", definition(dx / "Native/Texture.h", "bool RecordedIn("))
    code = code.replace("// TRANSITION", transition)
    code = code.replace("// PREPARED", definition(scene / "ContextState.h", "struct Prepared"))
    code = code.replace("// TARGETS", definition(material, "HRESULT Context::State::PrepareTargets()"))
    code = code.replace("// GRAPHICS", graphics)
    calls = ("void Context::OMSetRenderTargets(", "void Context::Draw(", "void Context::DrawIndexed(")
    code = code.replace("// CALLS", "\n".join(definition(scene / "Context.cpp", name) for name in calls))
    unit = work / "outputs.cpp"
    unit.write_text(code, encoding="utf-8")
    exe = build(work, "cl /nologo /EHsc /std:c++17 /W4 /WX", [unit], work / "outputs.exe")
    result = subprocess.run([exe], cwd=work, capture_output=True, text=True, timeout=15)
    print(result.stdout)
    assert result.returncode == 0, result.stderr
    assert "steady transitions=2 native=2" in result.stdout, result.stdout


ORIGINAL = r"""
    sameTargets = prepared.targetGeneration == rec.Generation();
    for (UINT i = 0; i < c.targetCount; ++i) {
        auto& target = c.targets[i];
        if (!target) continue;
        MATERIAL_TRY(target->Transition(rec, D3D12_RESOURCE_STATE_RENDER_TARGET));
        sameTargets = sameTargets && target->Target()->Native() == prepared.backing[i];
    }
    if (c.depth) {
        MATERIAL_TRY(c.depth->Transition(rec, D3D12_RESOURCE_STATE_DEPTH_WRITE));
        sameTargets = sameTargets && c.depth->Target()->Native() == prepared.depthBacking;
    }
"""


PROBE = r"""
#include <array>
#include <cassert>
#include <cstdio>
#include <vector>
using INT = int;
using UINT = unsigned;
using UINT64 = unsigned long long;
using HRESULT = int;
using D3D12_RESOURCE_STATES = unsigned;
using D3D11_RESOURCE_DIMENSION = unsigned;
constexpr int S_OK=0, E_INVALIDARG=-1, DXGI_FORMAT_R8G8B8A8_UNORM=1;
constexpr unsigned D3D11_RESOURCE_DIMENSION_BUFFER=1, D3D12_RESOURCE_STATE_RENDER_TARGET=4,
    D3D12_RESOURCE_STATE_DEPTH_WRITE=16, D3D12_RESOURCE_STATE_DEPTH_READ=32,
    D3D12_RESOURCE_DIMENSION_TEXTURE3D=4;
#define MATERIAL_TRY(expr) do { if (const int hr=(expr)) return hr; } while(false)
struct ID3D12Resource { unsigned id; };
struct ID3D12PipelineState {};
struct D3D12_CPU_DESCRIPTOR_HANDLE { unsigned ptr; };
struct D3D11_RENDER_TARGET_VIEW_DESC { int Format; unsigned Flags; };
using D3D11_DEPTH_STENCIL_VIEW_DESC = D3D11_RENDER_TARGET_VIEW_DESC;
namespace native {
struct Layout {};
struct Frames { struct Batch { template <class Owner> explicit Batch(Owner&) {} ~Batch() {} }; };
}
#define FAILED(x) ((x)<0)
namespace pipeline_time { bool enabled=false; int Start() { return 0; } }
namespace opaque { bool active=true; struct { unsigned targetPrepares,drawCommands; } current; }
static unsigned transitions, lookups;
static std::vector<std::array<unsigned,4>> commands;
struct Frames { int KeepAlive(void*) { return 0; } };
struct Recorder {
    UINT64 generation=1;
    ::Frames frames;
    ::Frames* owner=&frames;
    ::Frames& Frames() { return *owner; }
    int Begin() { return S_OK; }
    Recorder* List() { return this; }
    Recorder& Pipelines() { return *this; }
    void RecordDraw(ID3D12PipelineState*,int) {}
    void DrawInstanced(UINT n,UINT instances,UINT first,UINT start) {
        assert(start==0);
        commands.push_back({3,n,first,instances});
    }
    void DrawIndexedInstanced(UINT n,UINT instances,UINT first,INT base,UINT start) {
        assert(base==-2 && start==0);
        commands.push_back({4,n,first,instances});
    }
    int Device() { return 1; }
    UINT64 Generation() { return generation; }
};
struct Samples { unsigned Count=1; };
struct DescriptionData { Samples SampleDesc; unsigned Dimension=3, DepthOrArraySize=2, MipLevels=3; };
struct Texture {
    struct Tracking { Frames* owner{}; bool uniform{}; std::array<unsigned,12> current{}; } data;
    Tracking* tracked = &data;
    ID3D12Resource* backing{};
    DescriptionData Description() { return {}; }
    ID3D12Resource* Get() const { return backing; }
    int Transition(Frames& frames, unsigned state, unsigned sub=~0u) {
        commands.push_back({1,Get()->id,sub,state});
        data.owner=&frames;
        if (sub==~0u) data.current.fill(state);
        else data.current.at(sub)=state;
        data.uniform=true;
        for (auto value : data.current) data.uniform &= value==data.current.front();
        return S_OK;
    }
    // RECORDED
};
struct Resource {
    void GetType(unsigned* out) { *out=2; }
    virtual ID3D12Resource* Native() const=0;
};
struct Image final : Resource {
    Texture texture;
    Texture& Surface() { return texture; }
    ID3D12Resource* Native() const override { ++lookups; return texture.Get(); }
};
struct Buffer : Resource { int Transition(Recorder&, unsigned) { return -1; } };
struct View {
    Image image;
    Image* resource=&image;
    bool valid=true;
    bool failHandle=false;
    struct {
        unsigned readOnly{}, plane{}, planes=2, slice{}, slices=2, mip{}, levels=3;
        bool whole=true;
    } range;
    Resource* Target() { return resource; }
    bool Owns(int) { ++transitions; return valid; }
    unsigned SharedPlanes(const View&) { return 0; }
    void GetDesc(D3D11_RENDER_TARGET_VIEW_DESC* out) { *out={1,range.readOnly}; }
    int Handle(Recorder&, D3D12_CPU_DESCRIPTOR_HANDLE* out) {
        commands.push_back({5,image.texture.Get()->id,unsigned(failHandle),0});
        if (failHandle) return -2;
        out->ptr=image.texture.Get()->id;
        return 0;
    }
    int Transition(Recorder&,unsigned,const View* = nullptr);
};
using RenderTargetView=View;
using DepthStencilView=View;
// TRANSITION
struct Slot {
    View* p{};
    View* Get() const { return p; }
    View* operator->() const { return p; }
    explicit operator bool() const { return p!=nullptr; }
    void operator=(View* next) { p=next; }
};
struct Material { native::Layout layout; };
struct Context { struct State {
    Recorder rec;
    struct {
        // PREPARED
        prepared;
        struct { Samples samples; int formats[8],depth; } targetFormats;
        unsigned targetCount=1;
        std::array<Slot,8> targets{};
        Slot depth;
    } current;
    struct { void* Get() { return nullptr; } } emptyTargets;
    D3D12_CPU_DESCRIPTOR_HANDLE emptyTarget[2]{};
    ID3D12PipelineState pipeline;
    int PrepareTargets();
    int PreparePipeline(Material& material) {
        current.prepared.pipeline=&pipeline;
        current.prepared.material=&material.layout;
        return 0;
    }
    int Graphics(Material&,bool);
    bool reference=false;
    Material selected;
    int status=0;
    void Unbind(View*) {}
    void Fail(int hr) { status=hr; }
    static constexpr int kSkipDraw = 1; // S_FALSE: a refused pipeline's draw
    int Trace(int hr, const char*) { return hr; }
    int Prepare(bool compute,bool indexed) { assert(!compute); return Graphics(selected,indexed); }
} *state;
    int Status() { return state->status; }
    void OMSetRenderTargets(UINT,View* const*,View*);
    void Draw(UINT,UINT);
    void DrawIndexed(UINT,UINT,INT,UINT);
};
// CALLS
// TARGETS
// GRAPHICS
    commands.push_back({2,prepared.targets[0].ptr,prepared.depth.ptr,unsigned(indexed)});
    return S_OK;
}

static auto run(bool reference) {
    commands.clear();
    transitions=lookups=opaque::current.targetPrepares=0;
    Context::State s;
    s.reference=reference;
    Context context{&s};
    View color,depth,readonly[2],foreign;
    ID3D12Resource a{1},b{2},c{3};
    color.image.texture.backing=&a;
    depth.image.texture.backing=&b;
    auto& bindings=s.current;
    View* target=&color;
    context.OMSetRenderTargets(1,&target,&depth);
    unsigned serial=0;
    auto draw=[&](bool indexed=true) {
        ++serial;
        if (indexed) context.DrawIndexed(12,serial,-2,3);
        else context.Draw(6,serial);
        return context.Status();
    };
    for (unsigned i=0;i<2050;++i) assert(draw(i%2==0)==S_OK);
    if (!reference) {
        assert(opaque::current.targetPrepares==1);
        std::printf("steady transitions=%u native=%u\n",transitions,lookups);
    }
    const auto steady=transitions;
    color.image.texture.data.current[0]=99;
    assert(draw()==S_OK && transitions>steady);
    depth.image.texture.data.uniform=false;
    assert(draw()==S_OK);
    Frames other;
    s.rec.owner=&other;
    assert(draw()==S_OK);
    assert(color.image.texture.data.owner==&other && depth.image.texture.data.owner==&other);
    color.image.texture.backing=&c;
    assert(draw()==S_OK && bindings.prepared.targets[0].ptr==3);
    depth.image.texture.backing=&a;
    // Retry Graphics directly to inspect partial preparation before Context latches the failure.
    depth.failHandle=true;
    assert(s.Graphics(s.selected,true)==-2);
    assert(!bindings.prepared.targetGeneration && !bindings.prepared.pipeline);
    depth.failHandle=false;
    const auto retry=transitions;
    assert(draw()==S_OK && bindings.prepared.depth.ptr==1);
    assert(transitions==retry+2 && bindings.prepared.targetGeneration==s.rec.generation);
    const auto before=transitions;
    ++s.rec.generation;
    assert(draw()==S_OK && transitions==before+2);
    for (unsigned flags : {1u,2u}) {
        auto& view=readonly[flags-1];
        view.image.texture.backing=&a;
        view.image.texture.data=depth.image.texture.data;
        view.range={flags,0,2,1,1,1,1,false};
        context.OMSetRenderTargets(1,&target,&view);
        for (unsigned repeat=0;repeat<2;++repeat) {
            const auto first=commands.size();
            assert(draw()==S_OK);
            // Mip 1 of layer 1 is subresource 4. Plane 1 adds 3 mips * 2 layers.
            for (unsigned plane=0;plane<2;++plane) {
                unsigned access=(flags & (1u<<plane)) ? D3D12_RESOURCE_STATE_DEPTH_READ
                                                     : D3D12_RESOURCE_STATE_DEPTH_WRITE;
                const std::array<unsigned,4> expected{1,1,4+6*plane,access};
                assert(commands.at(first+plane)==expected);
            }
        }
    }
    foreign.valid=false;
    target=&foreign;
    context.OMSetRenderTargets(1,&target,&readonly[1]);
    assert(draw()==E_INVALIDARG);
    context.OMSetRenderTargets(0,nullptr,nullptr);
    assert(draw()==S_OK);
    return commands;
}
int main() {
    const auto optimized=run(false);
    const auto reference=run(true);
    assert(optimized==reference);
    unsigned long long hash=0;
    for (const auto& command : optimized)
        for (auto value : command) hash=hash*131+value;
    std::printf("commands=%zu hash=%llu\n",optimized.size(),hash);
}
"""
