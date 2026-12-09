#include "Context.h"
#include "../PipelineTimings.h"
#include "../OpaqueWork.h"
#include "../ComparisonSwitch.h"
#include "Layout.h"
#include <d3dcompiler.h>
#include <dxgi1_4.h>
#include <chrono>
#include <cstdio>
#include <cstring>
using namespace dx12::scene;
using Microsoft::WRL::ComPtr;
#define CHECK(x) do { if (!(x)) { std::printf("failed %d: %s\n", __LINE__, #x); return 1; } } while (false)
#define OK(x) do { const HRESULT result = (x); if (FAILED(result)) { std::printf("0x%08lx ", static_cast<unsigned long>(result)); CHECK(false); } } while (false)
#include "native_scene_position.inl"
int main(int argc, char** argv)
{
    ComPtr<IDXGIFactory4> factory;
    ComPtr<IDXGIAdapter> adapter;
    ComPtr<ID3D12Device> device;
    ComPtr<ID3D12CommandQueue> queue;
    OK(CreateDXGIFactory1(IID_PPV_ARGS(&factory)));
    if (argc == 2 && !std::strcmp(argv[1], "--hardware")) OK(factory->EnumAdapters(0, &adapter));
    else OK(factory->EnumWarpAdapter(IID_PPV_ARGS(&adapter)));
    OK(D3D12CreateDevice(adapter.Get(), D3D_FEATURE_LEVEL_11_0, IID_PPV_ARGS(&device)));
    D3D12_COMMAND_QUEUE_DESC q{};
    OK(device->CreateCommandQueue(&q, IID_PPV_ARGS(&queue)));
    Recorder recorder;
    OK(recorder.Initialize(device.Get(), queue.Get(), 2));
    Context scene(recorder);
    OK(scene.Initialize());
    static constexpr char source[] = R"(
        cbuffer Transform : register(b0) { float4 shift; };
        cbuffer Tint : register(b3) { float4 tint; };
        cbuffer Accent : register(b12) { float4 accent; };
        Texture2D<float4> image : register(t7);
        SamplerState sampleColor : register(s2);
        float4 vs(float2 p : POSITION) : SV_Position { return float4(p,0.5,1) + shift; }
        float4 ps() : SV_Target { return image.Sample(sampleColor, float2(0.5,0.5)) * tint + accent; }
        float4 fixedVS(float2 p : POSITION) : SV_Position { return float4(p,0.5,1); }
        float4 loadOnly() : SV_Target { return image.Load(int3(0,0,0)); }
        float4 loadSwapped() : SV_Target { return image.Load(int3(0,0,0)).grba; }
        float4 tintOnly() : SV_Target { return tint; }
        float4 swappedTint() : SV_Target { return tint.grba; }
        float4 swapped() : SV_Target { return (image.Sample(sampleColor, float2(0.5,0.5)) * tint + accent).grba; }
        Texture2D<float4> otherImage : register(t8);
        float4 otherSlot() : SV_Target { return otherImage.Sample(sampleColor, float2(0.5,0.5)) * tint + accent; }
        float4 motion() : SV_Target2 { return image.Sample(sampleColor, float2(0.5,0.5)) * tint; }
        float4 solid() : SV_Target { return float4(1,0,0,1); }
        struct Varying { float4 position : SV_Position; float3 color : COLOR; };
        Varying instances(float2 p : POSITION, uint id : SV_InstanceID) {
            Varying output;
            output.position = float4(p,0.5,1);
            output.color = id == 0 ? float3(1,0,0) : float3(0,1,0);
            return output;
        }
        float4 halves(Varying input) : SV_Target {
            if ((input.position.x < 4) != (input.color.r > 0.5)) discard;
            return float4(input.color,1);
        }
        Varying streams(uint i : SV_VertexID, float a : TEXCOORD0, float b : TEXCOORD1, float c : TEXCOORD2) {
            Varying output;
            output.position = float4(i == 2 ? 3 : -1, i == 1 ? 3 : -1, 0, 1);
            output.color = float3(a,b,c);
            return output;
        }
        float4 channels(Varying input) : SV_Target { return float4(input.color,1); }
        Buffer<float4> streamColor : register(t6);
        float4 fromBuffer() : SV_Target { return streamColor[0] * tint; }
        RWTexture2D<float4> result : register(u0);
        [numthreads(1,1,1)] void cs(uint3 p : SV_DispatchThreadID) { result[p.xy] = tint; }
    )";
    auto compile = [](const char* entry, const char* profile, ID3DBlob** blob) {
        return D3DCompile(source, sizeof(source)-1, nullptr, nullptr, nullptr, entry, profile, 0, 0, blob, nullptr);
    };
    ComPtr<ID3DBlob> vs, ps, cs;
    OK(compile("vs","vs_5_0",&vs));
    OK(compile("ps","ps_5_0",&ps));
    OK(compile("cs","cs_5_0",&cs));
    ComPtr<VertexShader> vertex;
    ComPtr<PixelShader> pixel, swapped;
    ComPtr<ID3DBlob> swappedCode;
    OK(compile("swapped","ps_5_0",&swappedCode));
    OK(scene.CreatePixelShader(swappedCode->GetBufferPointer(),swappedCode->GetBufferSize(),nullptr,&swapped));
    ComPtr<ID3DBlob> sparse;
    ComPtr<PixelShader> motion;
    OK(compile("motion","ps_5_0",&sparse));
    OK(scene.CreatePixelShader(sparse->GetBufferPointer(),sparse->GetBufferSize(),nullptr,&motion));
    ComPtr<ComputeShader> compute;
    OK(scene.CreateVertexShader(vs->GetBufferPointer(),vs->GetBufferSize(),nullptr,&vertex));
    OK(scene.CreatePixelShader(ps->GetBufferPointer(),ps->GetBufferSize(),nullptr,&pixel));
    OK(scene.CreateComputeShader(cs->GetBufferPointer(),cs->GetBufferSize(),nullptr,&compute));
    D3D11_INPUT_ELEMENT_DESC element{"POSITION",0,DXGI_FORMAT_R32G32_FLOAT,0,0,D3D11_INPUT_PER_VERTEX_DATA,0};
    ComPtr<InputLayout> layout;
    OK(scene.CreateInputLayout(&element,1,vs->GetBufferPointer(),vs->GetBufferSize(),&layout));
    D3D11_TEXTURE2D_DESC image{};
    image.Width = image.Height = 8;
    image.MipLevels = image.ArraySize = image.SampleDesc.Count = 1;
    image.Format = DXGI_FORMAT_R8G8B8A8_UNORM;
    image.BindFlags = D3D11_BIND_RENDER_TARGET | D3D11_BIND_SHADER_RESOURCE | D3D11_BIND_UNORDERED_ACCESS;
    ComPtr<Image> input, target;
    OK(scene.CreateTexture2D(&image,nullptr,&input));
    OK(scene.CreateTexture2D(&image,nullptr,&target));
    ComPtr<RenderTargetView> rtv;
    ComPtr<ShaderResourceView> srv;
    ComPtr<UnorderedAccessView> uav;
    OK(scene.CreateRenderTargetView(target.Get(),nullptr,&rtv));
    OK(scene.CreateShaderResourceView(input.Get(),nullptr,&srv));
    OK(scene.CreateUnorderedAccessView(input.Get(),nullptr,&uav));
    const float vertices[] = {-1,-1, -1,3, 3,-1};
    const unsigned short indices[] = {0,1,2};
    auto buffer = [&](const void* data, UINT size, UINT flags, Buffer** out) {
        D3D11_BUFFER_DESC d{};
        d.ByteWidth=size;
        d.BindFlags=flags;
        D3D11_SUBRESOURCE_DATA initial{data,0,0};
        return scene.CreateBuffer(&d,&initial,out);
    };
    const float white[] = {1,1,1,1}, red[] = {1,0,0,1}, green[] = {0,1,0,1}, zero[4]{};
    ComPtr<Buffer> vb, ib, offset, tint, first, second;
    OK(buffer(vertices,sizeof(vertices),D3D11_BIND_VERTEX_BUFFER,&vb));
    OK(buffer(indices,sizeof(indices),D3D11_BIND_INDEX_BUFFER,&ib));
    OK(buffer(zero,sizeof(zero),D3D11_BIND_CONSTANT_BUFFER,&offset));
    OK(buffer(white,sizeof(white),D3D11_BIND_CONSTANT_BUFFER,&tint));
    OK(buffer(red,sizeof(red),D3D11_BIND_CONSTANT_BUFFER,&first));
    OK(buffer(green,sizeof(green),D3D11_BIND_CONSTANT_BUFFER,&second));
    const UINT stride=8, start=0;
    scene.IASetVertexBuffers(0,1,vb.GetAddressOf(),&stride,&start);
    scene.IASetIndexBuffer(ib.Get(),DXGI_FORMAT_R16_UINT,0);
    scene.IASetInputLayout(layout.Get());
    scene.IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
    scene.VSSetShader(vertex.Get(),nullptr,0);
    scene.PSSetShader(pixel.Get(),nullptr,0);
    scene.CSSetShader(compute.Get(),nullptr,0);
    scene.VSSetConstantBuffers(0,1,offset.GetAddressOf());
    scene.PSSetConstantBuffers(3,1,tint.GetAddressOf());
    D3D11_VIEWPORT viewport{0,0,8,8,0,1};
    scene.RSSetViewports(1,&viewport);
    scene.OMSetRenderTargets(1,rtv.GetAddressOf(),nullptr);
    dx12::pipeline_time::stats = {};
    for (UINT i=0;i<6;++i)
    {
        ShaderResourceView* noInput{};
        scene.PSSetShaderResources(7,1,&noInput);
        scene.CSSetUnorderedAccessViews(0,1,uav.GetAddressOf(),nullptr);
        scene.CSSetConstantBuffers(3,1,(i%2 ? second : first).GetAddressOf());
        scene.Dispatch(8,8,1);
        UnorderedAccessView* noOutput{};
        scene.CSSetUnorderedAccessViews(0,1,&noOutput,nullptr);
        scene.PSSetShaderResources(7,1,srv.GetAddressOf());
        // Sky can write motion alone. Slot 2 must stay at SV_Target2.
        RenderTargetView* outputs[] = {nullptr, nullptr, rtv.Get()};
        if (i == 2) {
            scene.OMSetRenderTargets(3,outputs,nullptr);
            scene.PSSetShader(motion.Get(),nullptr,0);
        }
        if (i == 4) {
            scene.OMSetRenderTargets(1,rtv.GetAddressOf(),nullptr);
            scene.PSSetShader(pixel.Get(),nullptr,0);
        }
        scene.ClearRenderTargetView(rtv.Get(),zero);
        if (!i)
        {
            dx12::opaque::Begin();
            scene.Draw(0,0);
            CHECK(dx12::opaque::End().drawCommands == 1);
            CHECK(!dx12::pipeline_time::stats.firstDraw.calls);
        }
        if (i%2) scene.DrawIndexed(3,0,0);
        else scene.Draw(3,0);
        OK(scene.Status());
        ComPtr<ID3D12Resource> read;
        OK(target->Surface().Readback(recorder.Frames(),0,&read));
        OK(recorder.Submit(true));
        unsigned pixels[64]{};
        OK(dx12::native::Texture::ReadPixels(read.Get(),target->Native()->GetDesc(),0,pixels,sizeof(pixels),32,0));
        for (unsigned p : pixels) CHECK(p == (i%2 ? 0xff00ff00u : 0xff0000ffu));
    }
    {
        const auto& s = dx12::pipeline_time::stats;
        char timingFlag[2]{};
        const bool timing = GetEnvironmentVariableA("RAYLINK_DX12_SHADER_TIMINGS", timingFlag, 2) == 1 && timingFlag[0] == '1';
        CHECK(dx12::pipeline_time::enabled == timing);
        CHECK(s.firstDraw.calls == (timing ? 2u : 0u));
        CHECK(s.draws == (timing ? 6u : 0u));
        CHECK(s.graphics.calls == (timing ? 2u : 0u));
        CHECK(s.compute.calls == unsigned(timing));
        // The shader objects already own their binding metadata. Neither
        // compute nor either graphics material should reflect bytecode again.
        CHECK(s.reflect.calls == 0);
        CHECK(!timing || (s.firstDraw.ms > 0 && s.roots.calls >= 3 && s.roots.ms > 0 && s.reflect.ms == 0));
        ComPtr<ID3DBlob> instVS, instPS;
        ComPtr<VertexShader> instVertex;
        ComPtr<PixelShader> instPixel;
        ComPtr<InputLayout> instLayout;
        OK(compile("instances","vs_5_0",&instVS));
        OK(compile("halves","ps_5_0",&instPS));
        OK(scene.CreateVertexShader(instVS->GetBufferPointer(),instVS->GetBufferSize(),nullptr,&instVertex));
        OK(scene.CreatePixelShader(instPS->GetBufferPointer(),instPS->GetBufferSize(),nullptr,&instPixel));
        OK(scene.CreateInputLayout(&element,1,instVS->GetBufferPointer(),instVS->GetBufferSize(),&instLayout));
        scene.IASetInputLayout(instLayout.Get());
        scene.VSSetShader(instVertex.Get(),nullptr,0);
        scene.PSSetShader(instPixel.Get(),nullptr,0);
        for (UINT count : {2u, 1u})
        {
            scene.ClearRenderTargetView(rtv.Get(),zero);
            if (count == 2) scene.DrawIndexed(3,0,0,2);
            else scene.DrawIndexed(3,0,0);
            OK(scene.Status());
            ComPtr<ID3D12Resource> read;
            OK(target->Surface().Readback(recorder.Frames(),0,&read));
            OK(recorder.Submit(true));
            UINT pixels[64]{};
            OK(dx12::native::Texture::ReadPixels(read.Get(),target->Native()->GetDesc(),0,pixels,sizeof(pixels),32,0));
            for (UINT i = 0; i < 64; ++i)
                CHECK(pixels[i] == (i % 8 < 4 ? 0xff0000ffu : count == 2 ? 0xff00ff00u : 0u));
        }
        scene.IASetInputLayout(layout.Get());
        scene.VSSetShader(vertex.Get(),nullptr,0);
        scene.PSSetShader(pixel.Get(),nullptr,0);
    }
    // Bracket each draw with one descriptor. The distance between handles
    // counts actual resource descriptors written to the visible heap.
    {
        constexpr auto heap = D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV;
        const UINT step = device->GetDescriptorHandleIncrementSize(heap);
        ComPtr<Buffer> shadow;
        OK(scene.CreateConstantShadow(sizeof(white), &shadow));
        ComPtr<RenderTargetView> inputRtv;
        OK(scene.CreateRenderTargetView(input.Get(), nullptr, &inputRtv));
        scene.PSSetConstantBuffers(3, 1, shadow.GetAddressOf());
        scene.ClearRenderTargetView(rtv.Get(), red);
        D3D12_CPU_DESCRIPTOR_HANDLE marker{};
        OK(srv->Handle(recorder, &marker));
        D3D12_GPU_DESCRIPTOR_HANDLE before{};
        OK(recorder.Bindings().Table(heap, &marker, 1, &before));
        const auto generation = recorder.BindingGeneration();
        // One VS constant, two packed PS constants (registers 3 and 12), one image.
        char directFlag[2]{};
        const bool direct = GetEnvironmentVariableA("RAYLINK_DX12_DIRECT_CBV", directFlag, 2) == 1 && directFlag[0]=='1';
        // In the direct layout the single VS buffer consumes no heap entry.
        const UINT descriptors[] = {direct ? 3u : 4u, 2, 2, 2, 3, 3, 0, 0};
        const UINT expected[] = {0xff00ff00u, 0xff0000ffu, 0, 0xff00ff00u, 0xff0000ffu, 0xff00ff00u, 0xff00ff00u, 0xff00ff00u};
        UINT64 measured[8]{};
        for (UINT i = 0; i < 8; ++i)
        {
            const D3D11_VIEWPORT strip{float(i),0,1,8,0,1};
            scene.RSSetViewports(1, &strip);
            // A descriptor hit must still restore the image state after a write.
            if (i == 1 || i == 3) scene.ClearRenderTargetView(inputRtv.Get(), i == 1 ? red : green);
            if (i < 2 || i == 3)
            {
                std::memcpy(shadow->ConstantData(), i == 1 ? red : white, sizeof(white));
                shadow->ConstantChanged();
            }
            Buffer* cb = i == 2 ? nullptr : shadow.Get();
            ShaderResourceView* imageView = i == 4 ? nullptr : srv.Get();
            Buffer* accent = i == 4 ? first.Get() : nullptr;
            scene.PSSetConstantBuffers(12, 1, &accent);
            scene.PSSetConstantBuffers(3, 1, &cb);
            scene.PSSetShaderResources(7, 1, &imageView);
            scene.Draw(3, 0);
            OK(scene.Status());
            CHECK(recorder.BindingGeneration() == generation);
            D3D12_GPU_DESCRIPTOR_HANDLE after{};
            OK(recorder.Bindings().Table(heap, &marker, 1, &after));
            measured[i] = (after.ptr - before.ptr) / step - 1;
            before = after;
        }
        ComPtr<ID3D12Resource> read;
        OK(target->Surface().Readback(recorder.Frames(), 0, &read));
        OK(recorder.Submit(true));
        UINT pixels[64]{};
        OK(dx12::native::Texture::ReadPixels(read.Get(), target->Native()->GetDesc(), 0, pixels, sizeof(pixels), 32, 0));
        for (UINT i = 0; i < 64; ++i) CHECK(pixels[i] == expected[i % 8]);
        std::printf("Mixed stage descriptors: CBV change %llu, CBV and SRV change %llu, unchanged %llu\n",
            measured[1], measured[4], measured[6]);
        for (UINT i = 0; i < 8; ++i) CHECK(measured[i] == descriptors[i]);
        scene.PSSetConstantBuffers(3, 1, tint.GetAddressOf());
        scene.RSSetViewports(1, &viewport);
    }
    // Remove the output before drawing. A conflicting input must stay null
    // until explicitly rebound, whichever binding arrived first.
    auto drawColor = [&](UINT expected, const float* clear = nullptr) -> int
    {
        scene.ClearRenderTargetView(rtv.Get(), clear ? clear : red);
        scene.Draw(3,0);
        OK(scene.Status());
        ComPtr<ID3D12Resource> read;
        OK(target->Surface().Readback(recorder.Frames(),0,&read));
        OK(recorder.Submit(true));
        UINT pixels[64]{};
        OK(dx12::native::Texture::ReadPixels(read.Get(),target->Native()->GetDesc(),0,pixels,sizeof(pixels),32,0));
        for (UINT p : pixels) CHECK(p == expected);
        return 0;
    };
    // Keep the same SRV and list across a write and then a backing change.
    // Both textures are readable before the swap, so state alone cannot
    // identify the descriptor that belongs in the table.
    {
        ComPtr<Image> alternate;
        ComPtr<RenderTargetView> clearInput, clearAlternate;
        OK(scene.CreateTexture2D(&image,nullptr,&alternate));
        OK(scene.CreateRenderTargetView(input.Get(),nullptr,&clearInput));
        OK(scene.CreateRenderTargetView(alternate.Get(),nullptr,&clearAlternate));
        scene.Draw(3,0);
        OK(scene.Status());
        const auto firstTables = recorder.GraphicsForDraw();
        dx12::compare::observed = false;
        dx12::compare::watching = dx12::compare::Images;
        // A temporary unbind and an unused register leave the reflected inputs
        // unchanged. A write still needs its barrier even on a table hit.
        ShaderResourceView* empty{};
        scene.PSSetShaderResources(7,1,&empty);
        scene.PSSetShaderResources(7,1,srv.GetAddressOf());
        scene.PSSetShaderResources(6,1,srv.GetAddressOf());
        scene.ClearRenderTargetView(clearInput.Get(),red);
        scene.Draw(3,0);
        OK(scene.Status());
        char flag[2]{};
        const bool disabled = GetEnvironmentVariableA("RAYLINK_DX12_NO_SRV_PATCH",flag,2) == 1 && flag[0] == '1';
        const auto& rebound = recorder.GraphicsForDraw();
        CHECK(firstTables.validTables && firstTables.validTables == rebound.validTables);
        const bool same = !std::memcmp(firstTables.tables,rebound.tables,sizeof(firstTables.tables));
        CHECK(same == !disabled);
        CHECK(dx12::compare::observed.load() == !disabled);
        dx12::compare::watching = 0;
        scene.PSSetShaderResources(6,1,&empty);
        constexpr auto readable = D3D12_RESOURCE_STATE_ALL_SHADER_RESOURCE;
        CHECK(input->Surface().RecordedIn(recorder.Frames(),readable));
        scene.ClearRenderTargetView(clearAlternate.Get(),green);
        OK(alternate->Surface().Transition(recorder.Frames(),readable));
        std::swap(input->Surface(),alternate->Surface());
        CHECK(!drawColor(0xff00ff00u));

        // Swap back on a new list while switching to a compatible pixel shader.
        scene.Draw(3,0);
        OK(scene.Status());
        OK(alternate->Surface().Transition(recorder.Frames(),readable));
        std::swap(input->Surface(),alternate->Surface());
        scene.PSSetShader(swapped.Get(),nullptr,0);
        CHECK(!drawColor(0xff00ff00u));
        scene.PSSetShader(pixel.Get(),nullptr,0);
        scene.ClearRenderTargetView(clearInput.Get(),green);
    }
    // A copy in the same list ends the previous read state. Keep every
    // binding unchanged so the second draw has to notice the writes.
    {
        const float collapsed[6]{};
        const unsigned short degenerate[3]{};
        ComPtr<Buffer> positions, order, color;
        OK(buffer(collapsed,sizeof(collapsed),D3D11_BIND_VERTEX_BUFFER,&positions));
        OK(buffer(degenerate,sizeof(degenerate),D3D11_BIND_INDEX_BUFFER,&order));
        OK(buffer(red,sizeof(red),D3D11_BIND_CONSTANT_BUFFER,&color));
        scene.IASetVertexBuffers(0,1,positions.GetAddressOf(),&stride,&start);
        scene.IASetIndexBuffer(order.Get(),DXGI_FORMAT_R16_UINT,0);
        scene.PSSetConstantBuffers(3,1,color.GetAddressOf());
        scene.ClearRenderTargetView(rtv.Get(),red);
        scene.DrawIndexed(3,0,0);
        OK(scene.Status());
        OK(scene.CopyResource(positions.Get(),vb.Get()));
        OK(scene.CopyResource(order.Get(),ib.Get()));
        OK(scene.CopyResource(color.Get(),tint.Get()));
        scene.DrawIndexed(3,0,0);
        OK(scene.Status());
        ComPtr<ID3D12Resource> read;
        OK(target->Surface().Readback(recorder.Frames(),0,&read));
        OK(recorder.Submit(true));
        UINT pixels[64]{};
        OK(dx12::native::Texture::ReadPixels(read.Get(),target->Native()->GetDesc(),0,pixels,sizeof(pixels),32,0));
        for (auto p : pixels) CHECK(p == 0xff00ff00u);
        scene.IASetVertexBuffers(0,1,vb.GetAddressOf(),&stride,&start);
        scene.IASetIndexBuffer(ib.Get(),DXGI_FORMAT_R16_UINT,0);
        scene.PSSetConstantBuffers(3,1,tint.GetAddressOf());
    }
    // Reuse a material while changing only the sample mask, target identity
    // (same format), or dynamic index allocation. Read both targets after
    // dropping the temporary bindings, while their commands are still pending.
    {
        ComPtr<Image> alternate;
        ComPtr<RenderTargetView> otherTarget;
        OK(scene.CreateTexture2D(&image,nullptr,&alternate));
        OK(scene.CreateRenderTargetView(alternate.Get(),nullptr,&otherTarget));
        D3D11_BUFFER_DESC dynamic{sizeof(indices),D3D11_USAGE_DYNAMIC,D3D11_BIND_INDEX_BUFFER,
            D3D11_CPU_ACCESS_WRITE,0,0};
        ComPtr<Buffer> renamed;
        OK(scene.CreateBuffer(&dynamic,nullptr,&renamed));
        scene.IASetIndexBuffer(renamed.Get(),DXGI_FORMAT_R16_UINT,0);
        scene.ClearRenderTargetView(rtv.Get(),red);
        scene.ClearRenderTargetView(otherTarget.Get(),red);
        for (UINT i=0;i<4;++i)
        {
            D3D11_MAPPED_SUBRESOURCE mapped{};
            OK(scene.Map(renamed.Get(),0,D3D11_MAP_WRITE_DISCARD,0,&mapped));
            if (i==0) std::memset(mapped.pData,0,sizeof(indices));
            else std::memcpy(mapped.pData,indices,sizeof(indices));
            OK(scene.Unmap(renamed.Get(),0));
            if (i==2) scene.OMSetRenderTargets(1,otherTarget.GetAddressOf(),nullptr);
            if (i==3) scene.OMSetBlendState(nullptr,nullptr,0);
            const D3D11_VIEWPORT strip{float(2*i),0,2,8,0,1};
            scene.RSSetViewports(1,&strip);
            scene.DrawIndexed(3,0,0);
            OK(scene.Status());
        }
        scene.OMSetBlendState(nullptr,nullptr,UINT_MAX);
        scene.OMSetRenderTargets(1,rtv.GetAddressOf(),nullptr);
        scene.RSSetViewports(1,&viewport);
        scene.IASetIndexBuffer(ib.Get(),DXGI_FORMAT_R16_UINT,0);
        ComPtr<ID3D12Resource> read[2];
        OK(target->Surface().Readback(recorder.Frames(),0,&read[0]));
        OK(alternate->Surface().Readback(recorder.Frames(),0,&read[1]));
        renamed.Reset();
        otherTarget.Reset();
        alternate.Reset();
        OK(recorder.Submit(true));
        for (UINT i=0;i<2;++i)
        {
            UINT pixels[64]{};
            OK(dx12::native::Texture::ReadPixels(read[i].Get(),target->Native()->GetDesc(),0,pixels,sizeof(pixels),32,0));
            for (UINT j=0;j<64;++j)
                CHECK(pixels[j] == ((j%8)/2 == i+1 ? 0xff00ff00u : 0xff0000ffu));
        }
    }
    // Consecutive draws can share fixed command arguments. Dynamic changes
    // must reach the list even when the PSO and attachments stay unchanged.
    {
        char flag[2]{};
        const bool disabled = GetEnvironmentVariableA("RAYLINK_DX12_NO_DRAW_REUSE",flag,2) == 1 && flag[0] == '1';
        if (GetEnvironmentVariableA("RAYLINK_DX12_BENCH_DRAW", nullptr, 0))
        {
            // Time CPU recording only. Keep submission, fences and warmup outside the interval.
            using Clock = std::chrono::steady_clock;
            constexpr UINT draws = 4096, passes = 12;
            double elapsed = 0;
            for (UINT pass = 0; pass <= passes; ++pass)
            {
                scene.DrawIndexed(3,0,0);
                const auto begin = Clock::now();
                for (UINT i = 0; i < draws; ++i) scene.DrawIndexed(3,0,0);
                const auto end = Clock::now();
                if (pass) elapsed += std::chrono::duration<double, std::nano>(end - begin).count();
                OK(scene.Status());
                OK(recorder.Submit(true));
            }
            std::printf("Indexed recording reuse=%d ns/draw=%.2f\n", !disabled, elapsed / (passes * draws));
        }
        auto& bound = recorder.GraphicsForDraw();
        scene.DrawIndexed(3,0,0);
        OK(scene.Status());
        const auto firstState = bound.fixedState;
        dx12::opaque::Begin();
        scene.DrawIndexed(3,0,0);
        OK(scene.Status());
        const auto repeat = dx12::opaque::End();
        CHECK(repeat.drawCommands == 1 && !repeat.targetPrepares && !repeat.targetBinds);
        CHECK(!repeat.psoSelects && !repeat.psoBinds);
        CHECK(firstState && (firstState == bound.fixedState) == !disabled);
        dx12::opaque::Begin();
        scene.IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLESTRIP);
        scene.Draw(3,0);
        OK(scene.Status());
        const auto strip = dx12::opaque::End();
        CHECK(bound.topology.values[0] == D3D_PRIMITIVE_TOPOLOGY_TRIANGLESTRIP);
        CHECK(strip.drawCommands == 1 && !strip.psoSelects && !strip.psoBinds);
        dx12::opaque::Begin();
        scene.IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_LINELIST);
        scene.Draw(2,0);
        OK(scene.Status());
        const auto line = dx12::opaque::End();
        CHECK(bound.topology.values[0] == D3D_PRIMITIVE_TOPOLOGY_LINELIST);
        CHECK(line.drawCommands == 1 && line.psoSelects == 1 && line.psoBinds == 1);
        CHECK(!line.targetPrepares && !line.targetBinds);
        scene.IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
        D3D11_RASTERIZER_DESC desc{};
        desc.FillMode = D3D11_FILL_SOLID;
        desc.CullMode = D3D11_CULL_NONE;
        desc.DepthClipEnable = desc.ScissorEnable = TRUE;
        ComPtr<RasterizerState> raster;
        OK(scene.CreateRasterizerState(&desc,&raster));
        const RECT clip{1,1,4,4};
        scene.RSSetScissorRects(1,&clip);
        scene.Draw(3,0);
        OK(scene.Status());
        CHECK(bound.scissors.values[0].right == LONG_MAX);
        scene.RSSetState(raster.Get());
        scene.Draw(3,0);
        OK(scene.Status());
        CHECK(!std::memcmp(bound.scissors.values,&clip,sizeof(clip)));
        scene.RSSetState(nullptr);
        scene.Draw(3,0);
        OK(scene.Status());
        CHECK(bound.scissors.values[0].right == LONG_MAX);
        scene.RSSetScissorRects(0,nullptr);
        scene.Draw(3,0);
        OK(scene.Status());
        const auto beforeStencil = bound.fixedState;
        scene.OMSetDepthStencilState(nullptr, 17);
        scene.Draw(3,0);
        OK(scene.Status());
        CHECK(beforeStencil != bound.fixedState && bound.stencil.values[0] == 17);
        const auto beforeBlend = bound.fixedState;
        scene.OMSetBlendState(nullptr, red, UINT_MAX);
        scene.Draw(3,0);
        OK(scene.Status());
        CHECK(beforeBlend != bound.fixedState && !std::memcmp(bound.blend.values, red, sizeof(red)));
        const auto unchanged = bound.fixedState;
        scene.OMSetBlendState(nullptr, red, UINT_MAX);
        scene.Draw(3,0);
        OK(scene.Status());
        CHECK((unchanged == bound.fixedState) == !disabled);
        scene.OMSetDepthStencilState(nullptr, 0);
        scene.OMSetBlendState(nullptr, nullptr, UINT_MAX);
        // Change just the pixel shader while the previous material is cached.
        ComPtr<ID3DBlob> code;
        ComPtr<PixelShader> solid;
        OK(compile("solid","ps_5_0",&code));
        OK(scene.CreatePixelShader(code->GetBufferPointer(),code->GetBufferSize(),nullptr,&solid));
        scene.PSSetShader(solid.Get(),nullptr,0);
        CHECK(!drawColor(0xff0000ffu, green));
        scene.PSSetShader(pixel.Get(),nullptr,0);
        CHECK(!drawColor(0xff00ff00u));
    }
    // A view can outlive a change of its backing image within one recording.
    {
        ComPtr<Image> alternate;
        ComPtr<RenderTargetView> clearAlternate;
        OK(scene.CreateTexture2D(&image,nullptr,&alternate));
        OK(scene.CreateRenderTargetView(alternate.Get(),nullptr,&clearAlternate));
        scene.ClearRenderTargetView(rtv.Get(),red);
        scene.ClearRenderTargetView(clearAlternate.Get(),red);
        scene.Draw(3,0);
        OK(scene.Status());
        dx12::opaque::Begin();
        std::swap(target->Surface(),alternate->Surface());
        scene.Draw(3,0);
        OK(scene.Status());
        const auto changed = dx12::opaque::End();
        CHECK(changed.drawCommands == 1 && changed.targetPrepares == 1 && changed.targetBinds == 1);
        CHECK(changed.psoSelects == 1 && changed.psoBinds == 0);
        ComPtr<ID3D12Resource> reads[2];
        OK(target->Surface().Readback(recorder.Frames(),0,&reads[0]));
        OK(alternate->Surface().Readback(recorder.Frames(),0,&reads[1]));
        OK(recorder.Submit(true));
        std::swap(target->Surface(),alternate->Surface());
        for (auto& read : reads)
        {
            UINT pixels[64]{};
            OK(dx12::native::Texture::ReadPixels(read.Get(),target->Native()->GetDesc(),0,pixels,sizeof(pixels),32,0));
            for (auto p : pixels) CHECK(p == 0xff00ff00u);
        }
    }
    // Distinct shaders can consume exactly the same packed tables. Changing
    // the root signature still requires binding those handles at the new root.
    {
        ComPtr<ID3DBlob> fixedCode, otherCode;
        ComPtr<VertexShader> fixedVertex;
        OK(compile("fixedVS","vs_5_0",&fixedCode));
        OK(scene.CreateVertexShader(fixedCode->GetBufferPointer(),fixedCode->GetBufferSize(),nullptr,&fixedVertex));
        ComPtr<PixelShader> other;
        OK(compile("otherSlot","ps_5_0",&otherCode));
        OK(scene.CreatePixelShader(otherCode->GetBufferPointer(),otherCode->GetBufferSize(),nullptr,&other));
        scene.Draw(3,0);
        OK(scene.Status());
        const auto oldRoot = recorder.GraphicsForDraw().root;
        const auto oldFixed = recorder.GraphicsForDraw().fixedState;
        constexpr auto heap = D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV;
        D3D12_CPU_DESCRIPTOR_HANDLE marker{};
        D3D12_GPU_DESCRIPTOR_HANDLE before{}, after{};
        OK(srv->Handle(recorder,&marker));
        OK(recorder.Bindings().Table(heap,&marker,1,&before));
        // Removing the vertex constant moves the pixel tables to new root indices.
        dx12::opaque::Begin();
        scene.VSSetShader(fixedVertex.Get(),nullptr,0);
        scene.PSSetShader(swapped.Get(),nullptr,0);
        scene.Draw(3,0);
        OK(scene.Status());
        const auto switched = dx12::opaque::End();
        CHECK(switched.drawCommands == 1 && !switched.targetPrepares && !switched.targetBinds);
        CHECK(switched.psoSelects == 1 && switched.psoBinds == 1);
        CHECK(recorder.GraphicsForDraw().root != oldRoot);
        OK(recorder.Bindings().Table(heap,&marker,1,&after));
        char flag[2]{};
        const bool disabled = GetEnvironmentVariableA("RAYLINK_DX12_NO_DRAW_REUSE",flag,2) == 1 && flag[0] == '1';
        CHECK(oldFixed && (recorder.GraphicsForDraw().fixedState == oldFixed) == !disabled);
        const bool shared = GetEnvironmentVariableA("RAYLINK_DX12_SHARED_TABLES",flag,2) == 1 && flag[0] == '1';
        const auto step = device->GetDescriptorHandleIncrementSize(heap);
        CHECK((after.ptr == before.ptr + step) == (shared && !disabled));
        CHECK(!drawColor(0xff0000ffu,green));

        // Removing the only SRV requires a fresh table even if its layout matches.
        ComPtr<ID3DBlob> loadCode, swapCode;
        ComPtr<PixelShader> load, swap;
        OK(compile("loadOnly","ps_5_0",&loadCode));
        OK(compile("loadSwapped","ps_5_0",&swapCode));
        OK(scene.CreatePixelShader(loadCode->GetBufferPointer(),loadCode->GetBufferSize(),nullptr,&load));
        OK(scene.CreatePixelShader(swapCode->GetBufferPointer(),swapCode->GetBufferSize(),nullptr,&swap));
        scene.PSSetShader(load.Get(),nullptr,0);
        scene.Draw(3,0);
        OK(scene.Status());
        dx12::compare::observed = false;
        dx12::compare::watching = dx12::compare::Draw;
        ShaderResourceView* missing{};
        scene.PSSetShaderResources(7,1,&missing);
        scene.PSSetShader(swap.Get(),nullptr,0);
        scene.Draw(3,0);
        OK(scene.Status());
        CHECK(!dx12::compare::observed.load());
        dx12::compare::disabled = dx12::compare::Draw;
        OK(recorder.Bindings().Table(heap,&marker,1,&before));
        scene.PSSetShader(load.Get(),nullptr,0);
        scene.Draw(3,0);
        OK(scene.Status());
        OK(recorder.Bindings().Table(heap,&marker,1,&after));
        CHECK(after.ptr == before.ptr + 2 * step && !dx12::compare::observed.load());
        dx12::compare::disabled = 0;
        scene.PSSetShader(swap.Get(),nullptr,0);
        scene.Draw(3,0);
        OK(scene.Status());
        CHECK(dx12::compare::observed.load() == (shared && !disabled));
        dx12::compare::watching = 0;
        if (shared && !disabled)
        {
            // Reinitialization can turn sharing off while both materials still
            // own their layouts. Neither may inherit a prior shared handle.
            CHECK(SetEnvironmentVariableA("RAYLINK_DX12_SHARED_TABLES","0"));
            OK(scene.Initialize());
            scene.PSSetShader(load.Get(),nullptr,0);
            scene.Draw(3,0);
            OK(scene.Status());
            OK(recorder.Bindings().Table(heap,&marker,1,&before));
            scene.PSSetShader(swap.Get(),nullptr,0);
            scene.Draw(3,0);
            OK(scene.Status());
            OK(recorder.Bindings().Table(heap,&marker,1,&after));
            CHECK(after.ptr == before.ptr + 2 * step);
            CHECK(SetEnvironmentVariableA("RAYLINK_DX12_SHARED_TABLES","1"));
            OK(scene.Initialize());
        }
        scene.PSSetShaderResources(7,1,srv.GetAddressOf());

        // Matching a register is insufficient evidence for the comparison.
        // Only a reused descriptor table counts, and only on the enabled path.
        ComPtr<ID3DBlob> tintCode, reverseCode;
        ComPtr<PixelShader> plain, reverse;
        OK(compile("tintOnly","ps_5_0",&tintCode));
        OK(compile("swappedTint","ps_5_0",&reverseCode));
        OK(scene.CreatePixelShader(tintCode->GetBufferPointer(),tintCode->GetBufferSize(),nullptr,&plain));
        OK(scene.CreatePixelShader(reverseCode->GetBufferPointer(),reverseCode->GetBufferSize(),nullptr,&reverse));
        scene.PSSetShader(plain.Get(),nullptr,0);
        scene.Draw(3,0);
        dx12::compare::observed = false;
        dx12::compare::watching = dx12::compare::Draw;
        scene.PSSetConstantBuffers(3,1,first.GetAddressOf());
        scene.PSSetShader(reverse.Get(),nullptr,0);
        scene.Draw(3,0);
        OK(scene.Status());
        CHECK(!dx12::compare::observed.load());
        dx12::compare::disabled = dx12::compare::Draw;
        scene.PSSetShader(plain.Get(),nullptr,0);
        scene.Draw(3,0);
        OK(scene.Status());
        CHECK(!dx12::compare::observed.load());
        dx12::compare::disabled = 0;
        scene.PSSetShader(reverse.Get(),nullptr,0);
        scene.Draw(3,0);
        OK(scene.Status());
        const bool direct = GetEnvironmentVariableA("RAYLINK_DX12_DIRECT_CBV",flag,2) == 1 && flag[0] == '1';
        CHECK(dx12::compare::observed.load() == (shared && !disabled && !direct));
        dx12::compare::watching = 0;
        scene.PSSetConstantBuffers(3,1,tint.GetAddressOf());
        scene.PSSetShader(swapped.Get(),nullptr,0);
        scene.VSSetShader(vertex.Get(),nullptr,0);

        // Identical register descriptions still need fresh addresses and
        // descriptors when the caller changes the buffer or the image.
        scene.Draw(3,0);
        scene.PSSetShader(pixel.Get(),nullptr,0);
        scene.PSSetConstantBuffers(3,1,first.GetAddressOf());
        CHECK(!drawColor(0xff000000u));
        scene.PSSetConstantBuffers(3,1,tint.GetAddressOf());
        scene.Draw(3,0);
        scene.PSSetShader(swapped.Get(),nullptr,0);
        ShaderResourceView* empty{};
        scene.PSSetShaderResources(7,1,&empty);
        CHECK(!drawColor(0u));
        scene.PSSetShaderResources(7,1,srv.GetAddressOf());

        // A new heap and a discarded list each invalidate the stored handles.
        scene.Draw(3,0);
        OK(scene.Status());
        OK(recorder.RotateBindings());
        scene.PSSetShader(pixel.Get(),nullptr,0);
        CHECK(!drawColor(0xff00ff00u));
        scene.Draw(3,0);
        OK(scene.Status());
        OK(recorder.Discard());
        scene.PSSetShader(swapped.Get(),nullptr,0);
        CHECK(!drawColor(0xff0000ffu,green));

        // A table with the same width but a different register reads a null texture.
        scene.Draw(3,0);
        scene.PSSetShader(other.Get(),nullptr,0);
        CHECK(!drawColor(0u));
        scene.PSSetShader(pixel.Get(),nullptr,0);
    }
    // A short or missing constant must switch the entire material back to
    // bounded tables. Restoring a complete buffer must restore its colours.
    {
        constexpr char shader[] = "cbuffer Data:register(b3){float4 first;float4 second;};"
                                  "float4 main():SV_Target{return first+second;}";
        ComPtr<ID3DBlob> code;
        OK(D3DCompile(shader,sizeof(shader)-1,nullptr,nullptr,nullptr,"main","ps_5_0",0,0,&code,nullptr));
        ComPtr<PixelShader> pair;
        OK(scene.CreatePixelShader(code->GetBufferPointer(),code->GetBufferSize(),nullptr,&pair));
        scene.PSSetShader(pair.Get(),nullptr,0);
        ComPtr<Buffer> complete, shortBuffer;
        OK(scene.CreateConstantShadow(32,&complete));
        OK(scene.CreateConstantShadow(16,&shortBuffer));
        std::memcpy(complete->ConstantData()+16,green,16);
        std::memcpy(shortBuffer->ConstantData(),red,16);
        Buffer* values[] = {complete.Get(), shortBuffer.Get(), nullptr, complete.Get()};
        const UINT expected[] = {0xff00ff00u,0xff0000ffu,0u,0xff00ff00u};
        for (UINT i=0;i<ARRAYSIZE(values);++i)
        {
            const D3D11_VIEWPORT strip{float(2*i),0,2,8,0,1};
            scene.RSSetViewports(1,&strip);
            scene.PSSetConstantBuffers(3,1,&values[i]);
            scene.Draw(3,0);
            OK(scene.Status());
        }
        scene.RSSetViewports(1,&viewport);
        ComPtr<ID3D12Resource> read;
        OK(target->Surface().Readback(recorder.Frames(),0,&read));
        OK(recorder.Submit(true));
        UINT pixels[64]{};
        OK(dx12::native::Texture::ReadPixels(read.Get(),target->Native()->GetDesc(),0,pixels,sizeof(pixels),32,0));
        for (UINT i=0;i<64;++i) CHECK(pixels[i] == expected[(i%8)/2]);
        scene.PSSetConstantBuffers(3,1,tint.GetAddressOf());
        scene.PSSetShader(pixel.Get(),nullptr,0);
    }
    // Both contexts share one command list. The second changes the viewport
    // and owns a separate root signature. The first must restore a full draw.
    {
        Context other(recorder);
        OK(other.Initialize());
        other.IASetVertexBuffers(0,1,vb.GetAddressOf(),&stride,&start);
        other.IASetInputLayout(layout.Get());
        other.IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
        other.VSSetShader(vertex.Get(),nullptr,0);
        other.PSSetShader(pixel.Get(),nullptr,0);
        other.VSSetConstantBuffers(0,1,offset.GetAddressOf());
        other.PSSetConstantBuffers(3,1,tint.GetAddressOf());
        other.PSSetShaderResources(7,1,srv.GetAddressOf());
        other.OMSetRenderTargets(1,rtv.GetAddressOf(),nullptr);
        D3D11_VIEWPORT corner{0,0,2,2,0,1};
        other.RSSetViewports(1,&corner);
        scene.Draw(3,0);
        other.Draw(3,0);
        OK(other.Status());
        CHECK(!drawColor(0xff00ff00u));
    }
    scene.Draw(3,0);
    OK(scene.Status());
    OK(recorder.Discard());
    CHECK(!drawColor(0xff00ff00u));

    // Dispatch replaces the shared PSO even when both graphics draws are identical.
    scene.Draw(3,0);
    ShaderResourceView* detached{};
    scene.PSSetShaderResources(7,1,&detached);
    scene.CSSetUnorderedAccessViews(0,1,uav.GetAddressOf(),nullptr);
    scene.Dispatch(8,8,1);
    UnorderedAccessView* finished{};
    scene.CSSetUnorderedAccessViews(0,1,&finished,nullptr);
    scene.PSSetShaderResources(7,1,srv.GetAddressOf());
    CHECK(!drawColor(0xff00ff00u));

    // WRITE_DISCARD changes the GPU address behind an unchanged vertex binding.
    {
        D3D11_BUFFER_DESC dynamic{};
        dynamic.ByteWidth = sizeof(vertices);
        dynamic.Usage = D3D11_USAGE_DYNAMIC;
        dynamic.BindFlags = D3D11_BIND_VERTEX_BUFFER;
        dynamic.CPUAccessFlags = D3D11_CPU_ACCESS_WRITE;
        ComPtr<Buffer> renamed;
        OK(scene.CreateBuffer(&dynamic,nullptr,&renamed));
        scene.IASetVertexBuffers(0,1,renamed.GetAddressOf(),&stride,&start);
        D3D11_MAPPED_SUBRESOURCE mapped{};
        OK(scene.Map(renamed.Get(),0,D3D11_MAP_WRITE_DISCARD,0,&mapped));
        std::memset(mapped.pData,0,sizeof(vertices));
        OK(scene.Unmap(renamed.Get(),0));
        scene.Draw(3,0);
        OK(scene.Map(renamed.Get(),0,D3D11_MAP_WRITE_DISCARD,0,&mapped));
        std::memcpy(mapped.pData,vertices,sizeof(vertices));
        OK(scene.Unmap(renamed.Get(),0));
        CHECK(!drawColor(0xff00ff00u));
        scene.IASetVertexBuffers(0,1,vb.GetAddressOf(),&stride,&start);
    }

    // Two draws share the same SRV object. DISCARD changes its backing
    // allocation while the first draw still needs the earlier descriptor.
    {
        ComPtr<ID3DBlob> code;
        ComPtr<PixelShader> shader;
        OK(compile("fromBuffer","ps_5_0",&code));
        OK(scene.CreatePixelShader(code->GetBufferPointer(),code->GetBufferSize(),nullptr,&shader));
        scene.PSSetShader(shader.Get(),nullptr,0);
        D3D11_BUFFER_DESC dynamic{16,D3D11_USAGE_DYNAMIC,D3D11_BIND_SHADER_RESOURCE,D3D11_CPU_ACCESS_WRITE,0,0};
        ComPtr<Buffer> stream;
        OK(scene.CreateBuffer(&dynamic,nullptr,&stream));
        D3D11_SHADER_RESOURCE_VIEW_DESC typed{};
        typed.Format = DXGI_FORMAT_R32G32B32A32_FLOAT;
        typed.ViewDimension = D3D11_SRV_DIMENSION_BUFFER;
        typed.Buffer.NumElements = 1;
        ComPtr<ShaderResourceView> view;
        OK(scene.CreateShaderResourceView(stream.Get(),&typed,&view));
        scene.PSSetShaderResources(6,1,view.GetAddressOf());
        ComPtr<ID3D12Resource> read[2];
        for (UINT i=0;i<2;++i)
        {
            D3D11_MAPPED_SUBRESOURCE mapped{};
            OK(scene.Map(stream.Get(),0,D3D11_MAP_WRITE_DISCARD,0,&mapped));
            const float value[]{float(1-i),float(i),0,1};
            std::memcpy(mapped.pData,value,sizeof(value));
            OK(scene.Unmap(stream.Get(),0));
            scene.Draw(3,0);
            OK(scene.Status());
            OK(target->Surface().Readback(recorder.Frames(),0,&read[i]));
        }
        OK(recorder.Submit(true));
        for (UINT i=0;i<2;++i)
        {
            UINT pixels[64]{};
            OK(dx12::native::Texture::ReadPixels(read[i].Get(),target->Native()->GetDesc(),0,pixels,sizeof(pixels),32,0));
            for (UINT p : pixels) CHECK(p == (i ? 0xff00ff00u : 0xff0000ffu));
        }
        // Both shaders pack their only SRV at scratch slot zero. Prime it
        // with a null buffer, then request null texture, buffer and texture
        // on one list. Real views leave scratch untouched. Removing the
        // real buffer also exercises table refresh when patching is enabled.
        struct Step { PixelShader* program; UINT slot; ShaderResourceView* resource; UINT color; };
        const Step steps[] = {
            {shader.Get(), 6, nullptr, 0},
            {pixel.Get(), 7, nullptr, 0},
            {shader.Get(), 6, view.Get(), 0xff00ff00u},
            {shader.Get(), 6, nullptr, 0},
            {pixel.Get(), 7, nullptr, 0},
            {pixel.Get(), 7, srv.Get(), 0xff00ff00u},
        };
        scene.ClearRenderTargetView(rtv.Get(),red);
        for (UINT i=0;i<ARRAYSIZE(steps);++i)
        {
            const auto& step = steps[i];
            const D3D11_VIEWPORT strip{float(i),0,1,8,0,1};
            scene.RSSetViewports(1,&strip);
            scene.PSSetShader(step.program,nullptr,0);
            scene.PSSetShaderResources(step.slot,1,&step.resource);
            scene.Draw(3,0);
            OK(scene.Status());
        }
        scene.RSSetViewports(1,&viewport);
        ComPtr<ID3D12Resource> strips;
        OK(target->Surface().Readback(recorder.Frames(),0,&strips));
        OK(recorder.Submit(true));
        UINT pixels[64]{};
        OK(dx12::native::Texture::ReadPixels(strips.Get(),target->Native()->GetDesc(),0,pixels,sizeof(pixels),32,0));
        for (UINT i=0;i<64;++i)
            CHECK(pixels[i] == (i%8 < ARRAYSIZE(steps) ? steps[i%8].color : 0xff0000ffu));
    }

    // A raw writer can call into the scene, change state and call back again.
    scene.Draw(3,0);
    {
        Recorder::ExternalGraphics external(recorder);
        for (int i=0;i<2;++i)
        {
            recorder.List()->SetDescriptorHeaps(0,nullptr);
            recorder.List()->RSSetViewports(0,nullptr);
            recorder.List()->OMSetRenderTargets(0,nullptr,FALSE,nullptr);
            scene.ClearRenderTargetView(rtv.Get(),red);
            scene.Draw(3,0);
            OK(scene.Status());
        }
        ComPtr<ID3D12Resource> read;
        OK(target->Surface().Readback(recorder.Frames(),0,&read));
        OK(recorder.Submit(true));
        UINT pixels[64]{};
        OK(dx12::native::Texture::ReadPixels(read.Get(),target->Native()->GetDesc(),0,pixels,sizeof(pixels),32,0));
        for (UINT p : pixels) CHECK(p == 0xff00ff00u);
        scene.Draw(3,0);
        recorder.List()->OMSetRenderTargets(0,nullptr,FALSE,nullptr);
    }
    CHECK(!drawColor(0xff00ff00u));

    // Slots 0, 1 and 31 feed RGB. Shrink the active prefix across contexts
    // on one list, then let a raw writer populate an otherwise unused high slot.
    {
        ComPtr<ID3DBlob> streamCode, colorCode;
        OK(compile("streams","vs_5_0",&streamCode));
        OK(compile("channels","ps_5_0",&colorCode));
        ComPtr<VertexShader> streamVS;
        ComPtr<PixelShader> colorPS;
        OK(scene.CreateVertexShader(streamCode->GetBufferPointer(),streamCode->GetBufferSize(),nullptr,&streamVS));
        OK(scene.CreatePixelShader(colorCode->GetBufferPointer(),colorCode->GetBufferSize(),nullptr,&colorPS));
        const D3D11_INPUT_ELEMENT_DESC fields[] = {
            {"TEXCOORD",0,DXGI_FORMAT_R32_FLOAT,0,0,D3D11_INPUT_PER_VERTEX_DATA,0},
            {"TEXCOORD",1,DXGI_FORMAT_R32_FLOAT,1,0,D3D11_INPUT_PER_VERTEX_DATA,0},
            {"TEXCOORD",2,DXGI_FORMAT_R32_FLOAT,31,0,D3D11_INPUT_PER_VERTEX_DATA,0}};
        ComPtr<InputLayout> streamLayout;
        OK(scene.CreateInputLayout(fields,3,streamCode->GetBufferPointer(),streamCode->GetBufferSize(),&streamLayout));
        Context a(recorder), b(recorder);
        for (Context* ctx : {&a,&b})
        {
            OK(ctx->Initialize());
            ctx->IASetInputLayout(streamLayout.Get());
            ctx->IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
            ctx->VSSetShader(streamVS.Get(),nullptr,0);
            ctx->PSSetShader(colorPS.Get(),nullptr,0);
            ctx->RSSetViewports(1,&viewport);
            ctx->OMSetRenderTargets(1,rtv.GetAddressOf(),nullptr);
        }
        ComPtr<Buffer> ones;
        OK(buffer(white,sizeof(white),D3D11_BIND_VERTEX_BUFFER,&ones));
        Buffer* slots[] = {ones.Get(),ones.Get()};
        const UINT steps[] = {4,4};
        a.IASetVertexBuffers(0,2,slots,steps,nullptr);
        a.IASetVertexBuffers(31,1,slots,steps,nullptr);
        b.IASetVertexBuffers(0,1,slots,steps,nullptr);
        ComPtr<ID3D12Resource> reads[4];
        for (UINT i=0;i<4;++i)
        {
            if (i==2)
            {
                Buffer* empty[2]{};
                a.IASetVertexBuffers(0,2,empty,nullptr,nullptr);
                a.IASetVertexBuffers(31,1,empty,nullptr,nullptr);
            }
            if (i==3)
            {
                Recorder::ExternalGraphics external(recorder);
                const D3D12_VERTEX_BUFFER_VIEW high{ones->Native()->GetGPUVirtualAddress(),sizeof(white),4};
                recorder.List()->IASetVertexBuffers(31,1,&high);
            }
            auto& ctx = i==1 ? b : a;
            ctx.ClearRenderTargetView(rtv.Get(),zero);
            ctx.Draw(3,0);
            if (FAILED(ctx.Status())) std::printf("stream draw %u: %s\n",i,ctx.FailedOperation());
            OK(ctx.Status());
            OK(target->Surface().Readback(recorder.Frames(),0,&reads[i]));
        }
        OK(recorder.Submit(true));
        const UINT expected[] = {0xffffffffu,0xff0000ffu,0xff000000u,0xff000000u};
        bool matched = true;
        for (UINT i=0;i<4;++i)
        {
            UINT pixels[64]{};
            OK(dx12::native::Texture::ReadPixels(reads[i].Get(),target->Native()->GetDesc(),0,pixels,sizeof(pixels),32,0));
            for (UINT p : pixels)
                if (p != expected[i])
                {
                    std::printf("stream draw %u: got %08x, expected %08x\n",i,p,expected[i]);
                    matched = false;
                    break;
                }
        }
        CHECK(matched);
    }

    ComPtr<RenderTargetView> inputTarget;
    OK(scene.CreateRenderTargetView(input.Get(),nullptr,&inputTarget));
    for (bool outputFirst : {true,false})
    {
        if (!outputFirst) scene.PSSetShaderResources(7,1,srv.GetAddressOf());
        scene.OMSetRenderTargets(1,inputTarget.GetAddressOf(),nullptr);
        if (outputFirst) scene.PSSetShaderResources(7,1,srv.GetAddressOf());
        scene.OMSetRenderTargets(1,rtv.GetAddressOf(),nullptr);
        CHECK(!drawColor(0));

        if (!outputFirst) scene.PSSetShaderResources(7,1,srv.GetAddressOf());
        scene.CSSetUnorderedAccessViews(63,1,uav.GetAddressOf(),nullptr);
        if (outputFirst) scene.PSSetShaderResources(7,1,srv.GetAddressOf());
        UnorderedAccessView* clear{};
        scene.CSSetUnorderedAccessViews(63,1,&clear,nullptr);
        CHECK(!drawColor(0));
        scene.PSSetShaderResources(7,1,srv.GetAddressOf());
        CHECK(!drawColor(0xff00ff00));
    }

    auto arrayShader = [&](const char* text, PixelShader** out) -> HRESULT
    {
        ComPtr<ID3DBlob> code;
        HRESULT hr = D3DCompile(text,std::strlen(text),nullptr,nullptr,nullptr,"main","ps_5_0",0,0,&code,nullptr);
        if (FAILED(hr)) return hr;
        return scene.CreatePixelShader(code->GetBufferPointer(),code->GetBufferSize(),nullptr,out);
    };
    ComPtr<PixelShader> nullBuffers;
    OK(arrayShader("StructuredBuffer<float4> structured:register(t0);"
        "ByteAddressBuffer raw:register(t1); Buffer<int> typed:register(t2); Texture2D<int> tex:register(t3);"
        "float4 main():SV_Target{return structured[0]+float(raw.Load(0))+typed[0]+tex.Load(int3(0,0,0));}",
        &nullBuffers));
    dx12::native::Layout reflected;
    const auto bytes = nullBuffers->Bytes();
    OK(reflected.Create(device.Get(),&bytes,1));
    CHECK(reflected.Tables().size() == 1 && reflected.Tables()[0].slots.size() == 4);
    for (const auto& slot : reflected.Tables()[0].slots)
    {
        if (slot.index == 0) CHECK(slot.input == D3D_SIT_STRUCTURED && slot.structureStride == 16);
        else if (slot.index == 1) CHECK(slot.input == D3D_SIT_BYTEADDRESS);
        else CHECK(slot.returnType == D3D_RETURN_TYPE_SINT);
    }
    scene.PSSetShader(nullBuffers.Get(),nullptr,0);
    CHECK(!drawColor(0));

    ComPtr<PixelShader> slice, stencil;
    OK(arrayShader("Texture2DArray<float4> t:register(t127);"
        "float4 main():SV_Target{return t.Load(int4(0,0,0,0));}", &slice));
    OK(arrayShader("Texture2DArray<uint2> t:register(t127);"
        "float4 main():SV_Target{return float(t.Load(int4(0,0,0,0)).y)/255.0;}", &stencil));
    scene.PSSetShader(slice.Get(),nullptr,0);
    image.MipLevels = image.ArraySize = 2;
    ComPtr<Image> array;
    OK(scene.CreateTexture2D(&image,nullptr,&array));
    D3D11_RENDER_TARGET_VIEW_DESC out{};
    out.ViewDimension = D3D11_RTV_DIMENSION_TEXTURE2DARRAY;
    out.Texture2DArray = {0,0,1};
    OK(scene.CreateRenderTargetView(array.Get(),&out,&inputTarget));
    scene.ClearRenderTargetView(inputTarget.Get(),green);
    D3D11_SHADER_RESOURCE_VIEW_DESC in{};
    in.ViewDimension = D3D11_SRV_DIMENSION_TEXTURE2DARRAY;
    in.Texture2DArray = {0,1,0,1};
    OK(scene.CreateShaderResourceView(array.Get(),&in,&srv));
    // Two views of one allocation must still select different mips. Keep t7
    // fixed, leave t113 null on the first two draws and rotate heaps before
    // the last draw. Release the second mip view before executing the list.
    {
        ComPtr<PixelShader> mixed;
        OK(arrayShader("Texture2D<float4> fixedImage:register(t7), extra:register(t113);"
            "Texture2DArray<float4> selected:register(t127);"
            "float4 main():SV_Target{return float4(selected.Load(int4(0,0,0,0)).r,"
            "fixedImage.Load(int3(0,0,0)).g,extra.Load(int3(0,0,0)).g,1);}", &mixed));
        scene.PSSetShader(mixed.Get(),nullptr,0);
        auto mipOutput = out;
        mipOutput.Texture2DArray.MipSlice = 1;
        ComPtr<RenderTargetView> clearMip;
        OK(scene.CreateRenderTargetView(array.Get(),&mipOutput,&clearMip));
        scene.ClearRenderTargetView(clearMip.Get(),red);
        auto mipInput = in;
        mipInput.Texture2DArray.MostDetailedMip = 1;
        ComPtr<ShaderResourceView> mip, extra;
        OK(scene.CreateShaderResourceView(array.Get(),&mipInput,&mip));
        OK(scene.CreateShaderResourceView(input.Get(),nullptr,&extra));
        scene.PSSetShaderResources(7,1,extra.GetAddressOf());
        ShaderResourceView* empty{};
        scene.PSSetShaderResources(113,1,&empty);
        const auto generation = recorder.BindingGeneration();
        for (UINT i=0;i<4;++i)
        {
            if (i==2) scene.PSSetShaderResources(113,1,extra.GetAddressOf());
            if (i==3)
            {
                // Exhaust the heap so replacing just t127 has to retry on a new one.
                CHECK(recorder.BindingGeneration() == generation);
                D3D12_CPU_DESCRIPTOR_HANDLE sourceHandle{}, fill[256];
                OK(extra->Handle(recorder,&sourceHandle));
                for (auto& handle : fill) handle = sourceHandle;
                for (UINT count : {UINT(ARRAYSIZE(fill)),1u})
                {
                    D3D12_GPU_DESCRIPTOR_HANDLE unused{};
                    HRESULT hr;
                    do hr = recorder.Bindings().Table(D3D12_DESCRIPTOR_HEAP_TYPE_CBV_SRV_UAV,fill,count,&unused);
                    while (SUCCEEDED(hr));
                    CHECK(hr == HRESULT_FROM_WIN32(ERROR_INSUFFICIENT_BUFFER));
                }
            }
            scene.PSSetShaderResources(127,1,(i==1 || i==2 ? mip : srv).GetAddressOf());
            const D3D11_VIEWPORT strip{float(2*i),0,2,8,0,1};
            scene.RSSetViewports(1,&strip);
            scene.Draw(3,0);
            OK(scene.Status());
        }
        CHECK(recorder.BindingGeneration() != generation);
        mip.Reset();
        scene.PSSetShaderResources(113,1,&empty);
        scene.PSSetShader(slice.Get(),nullptr,0);
        scene.RSSetViewports(1,&viewport);
        ComPtr<ID3D12Resource> read;
        OK(target->Surface().Readback(recorder.Frames(),0,&read));
        OK(recorder.Submit(true));
        UINT pixels[64]{};
        OK(dx12::native::Texture::ReadPixels(read.Get(),target->Native()->GetDesc(),0,pixels,sizeof(pixels),32,0));
        const UINT expected[] = {0xff00ff00u,0xff00ffffu,0xffffffffu,0xffffff00u};
        for (UINT i=0;i<64;++i) CHECK(pixels[i] == expected[(i%8)/2]);
    }
    for (UINT index : {1u,2u,0u})
    {
        out.Texture2DArray = {index%2,index/2,1};
        OK(scene.CreateRenderTargetView(array.Get(),&out,&inputTarget));
        for (bool outputFirst : {false,true})
        {
            if (!outputFirst) scene.PSSetShaderResources(127,1,srv.GetAddressOf());
            scene.OMSetRenderTargets(1,inputTarget.GetAddressOf(),nullptr);
            if (outputFirst) scene.PSSetShaderResources(127,1,srv.GetAddressOf());
            scene.OMSetRenderTargets(1,rtv.GetAddressOf(),nullptr);
            CHECK(!drawColor(index ? 0xff00ff00 : 0));
        }
    }

    // The SRV spans two levels. Only mip zero shares a depth/stencil attachment.
    image.Format = DXGI_FORMAT_R24G8_TYPELESS;
    image.BindFlags = D3D11_BIND_DEPTH_STENCIL | D3D11_BIND_SHADER_RESOURCE;
    ComPtr<Image> depth;
    OK(scene.CreateTexture2D(&image,nullptr,&depth));
    D3D11_DEPTH_STENCIL_VIEW_DESC ds{};
    ds.ViewDimension = D3D11_DSV_DIMENSION_TEXTURE2DARRAY;
    ds.Texture2DArray = {0,1,1};
    ComPtr<DepthStencilView> dsv;
    OK(scene.CreateDepthStencilView(depth.Get(),&ds,&dsv));
    scene.ClearDepthStencilView(dsv.Get(),D3D11_CLEAR_DEPTH | D3D11_CLEAR_STENCIL,1.f,255);
    D3D11_DEPTH_STENCIL_DESC disabled{};
    ComPtr<DepthStencilState> noTests;
    OK(scene.CreateDepthStencilState(&disabled,&noTests));
    scene.OMSetDepthStencilState(noTests.Get(),0);
    for (bool useStencil : {false,true})
    {
        scene.PSSetShader(useStencil ? stencil.Get() : slice.Get(),nullptr,0);
        in.Format = useStencil ? DXGI_FORMAT_X24_TYPELESS_G8_UINT : DXGI_FORMAT_R24_UNORM_X8_TYPELESS;
        in.Texture2DArray = {0,2,1,1};
        OK(scene.CreateShaderResourceView(depth.Get(),&in,&srv));
        const UINT readFlag = useStencil ? D3D11_DSV_READ_ONLY_STENCIL : D3D11_DSV_READ_ONLY_DEPTH;
        ds.Flags = 0;
        ds.Texture2DArray.FirstArraySlice = 0;
        OK(scene.CreateDepthStencilView(depth.Get(),&ds,&dsv));
        scene.OMSetRenderTargets(1,rtv.GetAddressOf(),dsv.Get());
        scene.PSSetShaderResources(127,1,srv.GetAddressOf());
        CHECK(!drawColor(useStencil ? 0xffffffffu : 0xff0000ffu));

        ds.Texture2DArray.FirstArraySlice = 1;
        for (UINT flags : {0u,1u,2u,3u})
        {
            ds.Flags = flags;
            OK(scene.CreateDepthStencilView(depth.Get(),&ds,&dsv));
            for (bool outputFirst : {false,true})
            {
                scene.OMSetRenderTargets(1,rtv.GetAddressOf(),nullptr);
                if (!outputFirst) scene.PSSetShaderResources(127,1,srv.GetAddressOf());
                scene.OMSetRenderTargets(1,rtv.GetAddressOf(),dsv.Get());
                if (outputFirst) scene.PSSetShaderResources(127,1,srv.GetAddressOf());
                // Hit the same table again after Graphics restores the DSV planes.
                scene.Draw(3,0);
                OK(scene.Status());
                CHECK(!drawColor(flags & readFlag ? (useStencil ? 0xffffffffu : 0xff0000ffu) : 0));
                if (flags & readFlag)
                {
                    const UINT sub = useStencil ? 6 : 2;
                    CHECK(depth->Surface().IsInState(sub,D3D12_RESOURCE_STATE_ALL_SHADER_RESOURCE |
                        D3D12_RESOURCE_STATE_DEPTH_READ));
                    CHECK(depth->Surface().IsInState(sub+1,D3D12_RESOURCE_STATE_ALL_SHADER_RESOURCE));
                }
            }
        }
    }
    if (argc == 2 && !std::strcmp(argv[1], "--hardware"))
    {
        // Replacing an already validated SRV with a view from a different
        // device must take the ordinary validation path and fail before draw.
        ComPtr<IDXGIAdapter> warp;
        ComPtr<ID3D12Device> foreign;
        ComPtr<ID3D12CommandQueue> direct;
        OK(factory->EnumWarpAdapter(IID_PPV_ARGS(&warp)));
        OK(D3D12CreateDevice(warp.Get(),D3D_FEATURE_LEVEL_11_0,IID_PPV_ARGS(&foreign)));
        OK(foreign->CreateCommandQueue(&q,IID_PPV_ARGS(&direct)));
        Recorder other;
        OK(other.Initialize(foreign.Get(),direct.Get()));
        Context context(other);
        OK(context.Initialize());
        ComPtr<Image> texture;
        ComPtr<ShaderResourceView> foreignView;
        OK(context.CreateTexture2D(&image,nullptr,&texture));
        OK(context.CreateShaderResourceView(texture.Get(),&in,&foreignView));
        scene.Draw(3,0);
        OK(scene.Status());
        scene.PSSetShaderResources(127,1,foreignView.GetAddressOf());
        scene.Draw(3,0);
        CHECK(scene.Status() == E_INVALIDARG);
        OK(recorder.Discard());
    }
    CHECK(!GetModuleHandleW(L"d3d11on12.dll") && !GetModuleHandleW(L"d3d11.dll"));
    CHECK(PositionOnlyMesh(device.Get(),queue.Get()) == 0);
    std::puts("Native scene compute, material sampling, indexed and linear draws passed");
}
