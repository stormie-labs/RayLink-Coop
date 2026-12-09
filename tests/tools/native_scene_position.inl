// The reduced shadow mesh has POSITION0 only. PSO validation includes even
// unused declared inputs, so exercise the compiled signatures on a real device.
static int PositionOnlyMesh(ID3D12Device* device, ID3D12CommandQueue* queue)
{
    Recorder recorder;
    OK(recorder.Initialize(device,queue,2));
    Context scene(recorder);
    OK(scene.Initialize());
    const Context& current = scene;
    CHECK(!current.CanUsePositionOnlyMesh());

    static constexpr char source[] = R"(
        float4 simple(float4 p : position0) : SV_Position { return p; }
        float4 vertexID(float3 p : POSITION, uint i : SV_VertexID) : SV_Position {
            return float4(p + float(i),1);
        }
        float4 ids(float3 p : POSITION, uint j : SV_InstanceID) : SV_Position {
            return float4(p + float(j),1);
        }
        float4 generated(uint i : SV_InstanceID) : SV_Position { return float4(i,0,0,1); }
        float4 other(float3 p : POSITION1) : SV_Position { return float4(p,1); }
        float4 integerPosition(int3 p : POSITION) : SV_Position { return float4(p,1); }
        float4 unused(float3 p : POSITION, float4 n : NORMAL) : SV_Position { return float4(p,1); }
        struct Varying { float4 p : SV_Position; float alpha : TEXCOORD; };
        Varying aref(float4 p : POSITION, float4 n : NORMAL, float4 t : TANGENT,
                     float4 b : BINORMAL, int2 uv : TEXCOORD) {
            Varying v;
            v.p=p;
            v.alpha=uv.x+t.w-b.w;
            return v;
        }
        void cut(Varying v) { clip(v.alpha-0.5); }
        struct Point { float4 p : SV_Position; };
        struct Factors { float edge[3] : SV_TessFactor; float inside : SV_InsideTessFactor; };
        Factors factors(InputPatch<Point,3> patch) {
            Factors f;
            f.edge[0]=f.edge[1]=f.edge[2]=f.inside=1;
            return f;
        }
        [domain("tri")][partitioning("integer")][outputtopology("triangle_cw")]
        [outputcontrolpoints(3)][patchconstantfunc("factors")]
        Point hs(InputPatch<Point,3> patch, uint i : SV_OutputControlPointID) { return patch[i]; }
        [domain("tri")]
        Point ds(Factors f, float3 uv : SV_DomainLocation, const OutputPatch<Point,3> patch) {
            Point p;
            p.p=patch[0].p*uv.x+patch[1].p*uv.y+patch[2].p*uv.z;
            return p;
        }
    )";
    ComPtr<ID3DBlob> bytes;
    auto compile = [&](const char* entry, const char* profile) {
        return D3DCompile(source,sizeof(source)-1,nullptr,nullptr,nullptr,entry,profile,0,0,
                          bytes.ReleaseAndGetAddressOf(),nullptr);
    };
    auto vertex = [&](const char* entry, VertexShader** out) -> HRESULT {
        HRESULT hr=compile(entry,"vs_5_0");
        if (FAILED(hr)) return hr;
        return scene.CreateVertexShader(bytes->GetBufferPointer(),bytes->GetBufferSize(),nullptr,out);
    };
    ComPtr<VertexShader> simple, ids, aref;
    OK(vertex("simple",&simple));
    const D3D11_INPUT_ELEMENT_DESC elements[] = {
        {"POSITION",0,DXGI_FORMAT_R32G32B32_FLOAT,0,0,D3D11_INPUT_PER_VERTEX_DATA,0},
        {"NORMAL",0,DXGI_FORMAT_R8G8B8A8_UNORM,0,12,D3D11_INPUT_PER_VERTEX_DATA,0},
        {"TANGENT",0,DXGI_FORMAT_R8G8B8A8_UNORM,0,16,D3D11_INPUT_PER_VERTEX_DATA,0},
        {"BINORMAL",0,DXGI_FORMAT_R8G8B8A8_UNORM,0,20,D3D11_INPUT_PER_VERTEX_DATA,0},
        {"TEXCOORD",0,DXGI_FORMAT_R16G16_SINT,0,24,D3D11_INPUT_PER_VERTEX_DATA,0}
    };
    ComPtr<InputLayout> full, reduced;
    OK(scene.CreateInputLayout(elements,1,bytes->GetBufferPointer(),bytes->GetBufferSize(),&reduced));
    OK(vertex("ids",&ids));
    for (const char* entry : {"vertexID","generated","other","integerPosition","unused"})
    {
        ComPtr<VertexShader> incompatible;
        OK(vertex(entry,&incompatible));
        scene.VSSetShader(simple.Get(),nullptr,0);
        CHECK(current.CanUsePositionOnlyMesh());
        scene.VSSetShader(incompatible.Get(),nullptr,0);
        CHECK(!current.CanUsePositionOnlyMesh());
    }
    scene.VSSetShader(ids.Get(),nullptr,0);
    CHECK(current.CanUsePositionOnlyMesh());
    scene.VSSetShader(nullptr,nullptr,0);
    CHECK(!current.CanUsePositionOnlyMesh());
    scene.VSSetShader(simple.Get(),nullptr,0);
    ComPtr<HullShader> hull;
    ComPtr<DomainShader> domain;
    OK(compile("hs","hs_5_0"));
    OK(scene.CreateHullShader(bytes->GetBufferPointer(),bytes->GetBufferSize(),nullptr,&hull));
    OK(compile("ds","ds_5_0"));
    OK(scene.CreateDomainShader(bytes->GetBufferPointer(),bytes->GetBufferSize(),nullptr,&domain));
    scene.HSSetShader(hull.Get(),nullptr,0);
    CHECK(!current.CanUsePositionOnlyMesh());
    scene.DSSetShader(domain.Get(),nullptr,0);
    CHECK(!current.CanUsePositionOnlyMesh());
    scene.HSSetShader(nullptr,nullptr,0);
    CHECK(!current.CanUsePositionOnlyMesh());
    scene.DSSetShader(nullptr,nullptr,0);
    CHECK(current.CanUsePositionOnlyMesh());
    scene.ClearState();
    CHECK(!current.CanUsePositionOnlyMesh());

    // Draw both paths consecutively. Only the full vertices carry the alpha
    // gradient. A correct cutout leaves the left half at the cleared depth.
    OK(vertex("aref",&aref));
    OK(scene.CreateInputLayout(elements,ARRAYSIZE(elements),bytes->GetBufferPointer(),bytes->GetBufferSize(),&full));
    ComPtr<PixelShader> cut;
    OK(compile("cut","ps_5_0"));
    OK(scene.CreatePixelShader(bytes->GetBufferPointer(),bytes->GetBufferSize(),nullptr,&cut));

    struct StaticVertex { float x,y,z; unsigned n,t,b; short u,v; };
    const StaticVertex vertices[]={{-1,-1,.5f,0,0,0,0,0},{-1,3,.5f,0,0,0,0,0},{3,-1,.5f,0,0,0,2,0}};
    const float positions[]={-1,-1,.5f,-1,3,.5f,3,-1,.5f};
    auto buffer = [&](const void* data,UINT size,Buffer** out) {
        D3D11_BUFFER_DESC desc{};
        desc.ByteWidth=size;
        desc.BindFlags=D3D11_BIND_VERTEX_BUFFER;
        D3D11_SUBRESOURCE_DATA initial{data,0,0};
        return scene.CreateBuffer(&desc,&initial,out);
    };
    ComPtr<Buffer> mesh, shadow;
    OK(buffer(vertices,sizeof(vertices),&mesh));
    OK(buffer(positions,sizeof(positions),&shadow));
    D3D11_TEXTURE2D_DESC desc{};
    desc.Width=desc.Height=8;
    desc.ArraySize=desc.MipLevels=desc.SampleDesc.Count=1;
    desc.Format=DXGI_FORMAT_D32_FLOAT;
    desc.BindFlags=D3D11_BIND_DEPTH_STENCIL;
    ComPtr<Image> depth;
    ComPtr<DepthStencilView> dsv;
    OK(scene.CreateTexture2D(&desc,nullptr,&depth));
    OK(scene.CreateDepthStencilView(depth.Get(),nullptr,&dsv));
    D3D11_VIEWPORT viewport{0,0,8,8,0,1};
    scene.RSSetViewports(1,&viewport);
    scene.OMSetRenderTargets(0,nullptr,dsv.Get());
    scene.IASetPrimitiveTopology(D3D_PRIMITIVE_TOPOLOGY_TRIANGLELIST);
    for (bool alpha : {false,true,false})
    {
        scene.VSSetShader(alpha ? aref.Get() : simple.Get(),nullptr,0);
        scene.PSSetShader(alpha ? cut.Get() : nullptr,nullptr,0);
        const bool compact=current.CanUsePositionOnlyMesh();
        CHECK(compact == !alpha);
        const UINT stride=compact ? 12 : sizeof(StaticVertex), offset=0;
        scene.IASetInputLayout(compact ? reduced.Get() : full.Get());
        scene.IASetVertexBuffers(0,1,compact ? shadow.GetAddressOf() : mesh.GetAddressOf(),&stride,&offset);
        scene.ClearDepthStencilView(dsv.Get(),D3D11_CLEAR_DEPTH,1,0);
        scene.Draw(3,0);
        OK(scene.Status());
        ComPtr<ID3D12Resource> read;
        OK(depth->Surface().Readback(recorder.Frames(),0,&read));
        OK(recorder.Submit(true));
        float pixels[64]{};
        OK(dx12::native::Texture::ReadPixels(read.Get(),depth->Native()->GetDesc(),0,pixels,sizeof(pixels),32,0));
        for (unsigned i=0;i<64;++i) CHECK(pixels[i] == (alpha && i%8<4 ? 1.f : .5f));
    }
    return 0;
}
