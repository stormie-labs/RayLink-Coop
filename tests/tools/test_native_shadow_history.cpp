#include <cstdio>
#include <limits>
struct Fvector { float x,y,z; };
struct Fmatrix { float m[4][4]; };
#include "FarSunView.h"
#ifdef TEST_DEPTH
#include "FarSun.h"
#endif

#define CHECK(x) do { if (!(x)) { std::printf("line %d: %s\n",__LINE__,#x); return 1; } } while(false)
#define OK(x) CHECK(SUCCEEDED(x))

static Fmatrix identity()
{
    Fmatrix result{};
    for (int i=0;i<4;++i) result.m[i][i]=1;
    return result;
}

static sun::FarSunView first()
{
    sun::FarSunView v{};
    v.enabled=true;
    v.frame=50;
    v.ms=1000;
    v.direction={0,0,1};
    v.up={0,1,0};
    v.sun={0,-1,0};
    v.projection=identity();
    v.fov=67;
    v.nearSize=20;
    v.middleSize=60;
    v.farSize=160;
    v.resolution=32;
    v.quality=2;
    v.shafts=true;
    v.minmax=true;
    return v;
}

static int decisions()
{
    const auto a=first();
    auto b=a;
    ++b.frame;
    b.ms+=16;
    b.position.x=.08f;
    b.direction.x=.001f;
    b.sun.x=.0001f;
    CHECK(b.follows(a));
    CHECK(!a.follows(a));
    auto v=b; v.enabled=false; CHECK(!v.follows(a));
    v=b; ++v.frame; CHECK(!v.follows(a));
    v=b; v.ms+=100; CHECK(!v.follows(a));
    v=b; v.ms=1; CHECK(!v.follows(a));
    v=b; v.position.y=2; CHECK(!v.follows(a));
    v=b; v.direction.x=.02f; CHECK(!v.follows(a));
    v=b; v.up.x=.02f; CHECK(!v.follows(a));
    v=b; v.sun.z=.01f; CHECK(!v.follows(a));
    v=b; v.fov+=1; CHECK(!v.follows(a));
    v=b; v.projection.m[2][2]+=.01f; CHECK(!v.follows(a));
    v=b; ++v.resolution; CHECK(!v.follows(a));
    v=b; ++v.quality; CHECK(!v.follows(a));
    v=b; v.shafts=false; CHECK(!v.follows(a));
    v=b; v.minmax=false; CHECK(!v.follows(a));
    v=b; ++v.middleSize; CHECK(!v.follows(a));
    v=b; ++v.farSize; CHECK(!v.follows(a));
    v=b; v.position.z=std::numeric_limits<float>::quiet_NaN(); CHECK(!v.follows(a));
    CHECK(!sun::validFarTransform(Fmatrix{}));
    auto bad=identity(); bad.m[3][1]=std::numeric_limits<float>::infinity();
    CHECK(!sun::validFarTransform(bad));

    // Do not pay for a copy on every miss during a long pan or low cadence.
    sun::FarSunCadence cadence;
    v=a;
    CHECK(!cadence.observe(v));
    for (int i=0;i<20;++i)
    {
        ++v.frame; v.ms+=16; v.position.x+=1;
        CHECK(!cadence.observe(v));
    }
    ++v.frame; v.ms+=16; CHECK(cadence.observe(v));
    for (int i=0;i<20;++i)
    {
        ++v.frame; v.ms+=51;
        CHECK(!cadence.observe(v));
    }
    ++v.frame; v.ms+=16; CHECK(cadence.observe(v));
    ++v.frame; v.ms+=16; v.enabled=false; CHECK(!cadence.observe(v));
    ++v.frame; v.ms+=16; v.enabled=true; CHECK(!cadence.observe(v));
    ++v.frame; v.ms+=16; CHECK(cadence.observe(v));
    return 0;
}

#ifdef TEST_DEPTH
static int depth(bool hardware)
{
    using namespace dx12::scene;
    using Microsoft::WRL::ComPtr;
    ComPtr<IDXGIFactory4> factory;
    ComPtr<IDXGIAdapter1> adapter;
    ComPtr<ID3D12Device> device;
    ComPtr<ID3D12CommandQueue> queue;
    OK(CreateDXGIFactory1(IID_PPV_ARGS(&factory)));
    if (hardware) OK(factory->EnumAdapters1(0,&adapter));
    else OK(factory->EnumWarpAdapter(IID_PPV_ARGS(&adapter)));
    DXGI_ADAPTER_DESC1 info{};
    OK(adapter->GetDesc1(&info));
    CHECK(!hardware || !(info.Flags & DXGI_ADAPTER_FLAG_SOFTWARE));
    std::printf("Depth adapter %ls (%04x:%04x)\n",info.Description,info.VendorId,info.DeviceId);
    OK(D3D12CreateDevice(adapter.Get(),D3D_FEATURE_LEVEL_11_0,IID_PPV_ARGS(&device)));
    D3D12_COMMAND_QUEUE_DESC q{};
    OK(device->CreateCommandQueue(&q,IID_PPV_ARGS(&queue)));
    Recorder rec;
    OK(rec.Initialize(device.Get(),queue.Get(),2));
    Context ctx(rec);
    OK(ctx.Initialize());
    D3D11_TEXTURE2D_DESC desc{};
    desc.Width=desc.Height=32;
    desc.ArraySize=desc.MipLevels=desc.SampleDesc.Count=1;
    desc.Format=DXGI_FORMAT_R32_TYPELESS;
    desc.BindFlags=D3D11_BIND_DEPTH_STENCIL|D3D11_BIND_SHADER_RESOURCE;
    ComPtr<Image> map;
    ComPtr<DepthStencilView> dsv;
    OK(ctx.CreateTexture2D(&desc,nullptr,&map));
    OK(ctx.CreateDepthStencilView(map.Get(),nullptr,&dsv));
    sun::FarSun history;
    auto a=first(), b=a; ++b.frame; b.ms+=16;
    auto matrix=identity();
    matrix.m[3][0]=.25f;
    auto warm=a; --warm.frame; warm.ms-=16;
    CHECK(!history.restore(ctx,map.Get(),warm,matrix));
    CHECK(!history.save(ctx,map.Get(),adapter.Get(),warm,matrix));
    CHECK(!history.restore(ctx,map.Get(),a,matrix));
    ctx.ClearDepthStencilView(dsv.Get(),D3D11_CLEAR_DEPTH,.25f,0);
    CHECK(history.save(ctx,map.Get(),adapter.Get(),a,matrix));
    OK(rec.Submit(false));
    ctx.ClearDepthStencilView(dsv.Get(),D3D11_CLEAR_DEPTH,.75f,0);
    matrix=identity();
    CHECK(history.restore(ctx,map.Get(),b,matrix));
    CHECK(matrix.m[3][0]==.25f);
    CHECK(!history.restore(ctx,map.Get(),b,matrix));
    ComPtr<ID3D12Resource> read;
    OK(map->Surface().Readback(rec.Frames(),0,&read));
    OK(rec.Submit(true));
    float pixels[32*32]{};
    OK(dx12::native::Texture::ReadPixels(read.Get(),map->Native()->GetDesc(),0,pixels,sizeof(pixels),128,0));
    for (float value : pixels) CHECK(value==.25f);
    a=b; ++a.frame; a.ms+=16;
    b=a; ++b.frame; b.ms+=16;
    CHECK(!history.restore(ctx,map.Get(),a,matrix));
    CHECK(history.save(ctx,map.Get(),adapter.Get(),a,matrix));
    OK(rec.Discard());
    matrix=identity();
    CHECK(!history.restore(ctx,map.Get(),b,matrix));
    CHECK(matrix.m[3][0]==0);
    CHECK(history.reused==1);
    CHECK(history.save(ctx,map.Get(),adapter.Get(),b,matrix));
    history.expire(b.frame+121);
    ++b.frame; b.ms+=16;
    CHECK(!history.restore(ctx,map.Get(),b,matrix));
    OK(rec.Discard());
    std::puts(hardware ? "Hardware depth round trip passed" : "WARP depth round trip passed");
    return 0;
}
int main(int argc,char**) { return decisions() || depth(argc>1); }
#else
int main() { return decisions(); }
#endif
