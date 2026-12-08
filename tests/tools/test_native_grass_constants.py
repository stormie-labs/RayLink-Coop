"""Exercise reflected DX12 grass ranges without a device or a game installation."""
import subprocess
import unittest

from native_constants_support import STUBS
from native_slice import ROOT, build, definition, scratch


REFLECTION = r"""
#include <d3dcompiler.h>
#include <d3d11shader.h>
#include <set>
#include <string>
using ID3DShaderReflection = ID3D11ShaderReflection;
using ID3DShaderReflectionVariable = ID3D11ShaderReflectionVariable;
using ID3DShaderReflectionType = ID3D11ShaderReflectionType;
using D3D_SHADER_VARIABLE_DESC = D3D11_SHADER_VARIABLE_DESC;
#define CHK_DX(x) VERIFY(SUCCEEDED(x))
// Match shared_str pointer identity for equal reflected names.
struct Name {
    const char* value{};
    void operator=(const char* name) {
        static std::set<std::string> names;
        value=names.emplace(name).first->c_str();
    }
    const char* _get() const { return value; }
    const char* c_str() const { return value; }
};
"""


CHECKS = r"""
public:
    Name m_strBufferName;
    D3D_CBUFFER_TYPE m_eBufferType{};
    std::vector<D3D11_SHADER_TYPE_DESC> m_MembersList;
    std::vector<Name> m_MembersNames;
    bool Similar(dx10ConstantBuffer&);
    ID3DShaderReflection* Reflect(const char* shader);
};
#include "dx10ConstantBuffer_impl.h"
// SIMILAR
struct Vec { float x,y,z; };
struct IGame_Persistent {
    struct grass_data {
        Vec pos[16], dir[16];
        float radius_curr[16], str[16];
        Fvector4 prev_pos[16], prev_dir[16];
    };
};
enum { RC_dest_vertex=1, RC_dest_vertex_cb_index_mask=240, RC_dest_vertex_cb_index_shift=4 };
struct CBackend {
    static constexpr unsigned MaxCBuffers = 14;
    struct Ref { dx10ConstantBuffer* p; dx10ConstantBuffer* _get() { return p; } };
    Ref m_aVertexConstants[MaxCBuffers]{};
} RCache;
#include "GrassConstants.h"

ID3DShaderReflection* dx10ConstantBuffer::Reflect(const char* shader) {
    ID3DBlob* code = nullptr;
    CHK_DX(D3DCompile(shader, strlen(shader), nullptr, nullptr, nullptr, "main", "vs_5_0",
                      0, 0, &code, nullptr));
    ID3DShaderReflection* reflection = nullptr;
    CHK_DX(D3DReflect(code->GetBufferPointer(),code->GetBufferSize(),
                     __uuidof(ID3DShaderReflection),reinterpret_cast<void**>(&reflection)));
    auto* pTable = reflection->GetConstantBufferByIndex(0);
    D3D11_SHADER_BUFFER_DESC Desc{};
    CHK_DX(pTable->GetDesc(&Desc));
    m_strBufferName=Desc.Name;
    m_eBufferType=Desc.Type;
    m_uiBufferSize=Desc.Size;
    // REFLECT
    code->Release();
    return reflection;
}

int main() {
    // A fixed trailing member keeps the total size unchanged when first moves.
    auto layout=[](int slot) {
        return "cbuffer Grass { float4 first[2] : packoffset(c" + std::to_string(slot) +
            "); float4 last : packoffset(c4); };"
            "float4 main(uint i:SV_VertexID):SV_POSITION {return first[i]+last;}";
    };
    dx10ConstantBuffer original{}, identical{}, shifted{};
    auto* a=original.Reflect(layout(0).c_str());
    auto* bSame=identical.Reflect(layout(0).c_str());
    auto* c=shifted.Reflect(layout(1).c_str());
    CHECK(original.m_uiBufferSize==80 && shifted.m_uiBufferSize==80);
    CHECK(original.MemberSize(0)==32 && shifted.MemberSize(16)==32);
    // Padding between Offset and the pointer is not part of the HLSL layout.
    auto& type=identical.m_MembersList.front();
    for (size_t i=offsetof(D3D11_SHADER_TYPE_DESC,Offset)+sizeof(type.Offset);
         i<offsetof(D3D11_SHADER_TYPE_DESC,Name); ++i)
        reinterpret_cast<unsigned char*>(&type)[i]^=0xff;
    CHECK(original.Similar(identical));
    CHECK(!original.Similar(shifted) && !shifted.Similar(original));
    // Prove that only the range comparison distinguishes the shifted layout.
    shifted.m_memberRanges=original.m_memberRanges;
    CHECK(original.Similar(shifted));
    --shifted.m_memberRanges.front().second;
    CHECK(!original.Similar(shifted));
    type.Type=D3D_SVT_INT;
    CHECK(!original.Similar(identical));
    type.Type=D3D_SVT_FLOAT;
    identical.m_MembersNames.front()="renamed";
    CHECK(!original.Similar(identical));
    a->Release();
    bSame->Release();
    c->Release();

    constexpr char shader[] =
        "cbuffer Grass { float4 before; float4 current[32]; float4 previous[32];"
        " float4 shortened[19]; float4 after[32]; row_major float4x4 matrixRows[8]; };"
        "float4 main(uint i:SV_VertexID):SV_POSITION {"
        "return before+current[i]+previous[i]+shortened[i]+after[i]+matrixRows[i][0]; }";
    Fvector4 data[148]{};
    Buffer gpu{};
    dx10ConstantBuffer b{sizeof(data), data, false, &gpu};
    auto* reflection=b.Reflect(shader);
    CHECK(b.m_uiBufferSize == sizeof(data));
    CHECK(b.m_MembersList.back().Class==D3D_SVC_MATRIX_ROWS);
    CHECK(b.m_MembersList.back().Rows==4 && b.m_MembersList.back().Columns==4);
    CHECK(b.m_MembersList.back().Elements==8 && b.MemberSize(1856)==512);
    reflection->Release();
    RCache.m_aVertexConstants[2].p = &b;
    R_constant cur{RC_float,33,{16,RC_1x4}}, prev{RC_float,33,{528,RC_1x4}};
    R_constant shortVar{RC_float,33,{1040,RC_1x4}};
    CHECK(!b.AccessDirect(shortVar.vs, 320));
    CHECK(!b.m_bChanged && !b.m_directAccess);
    IGame_Persistent::grass_data g{};
    Fvector4 player{{1,2,3,-1}};
    for (int i=0;i<16;++i) {
        g.pos[i]={float(i),2,3}; g.dir[i]={4,5,float(i)};
        g.radius_curr[i]=6; g.str[i]=7;
        g.prev_pos[i].set(8,9,10,float(i)); g.prev_dir[i].set(11,12,13,float(i));
    }
    for (int n=1;n<=16;++n) {
        for (auto& v:data) v.set(-1,-1,-1,-1);
        Fvector4 expected[148];
        memcpy(expected,data,sizeof(data));
        expected[1]=player; expected[17].set(0,-99,0,1);
        for (int i=0;i<n;++i) {
            if (i) {
                expected[1+i].set(float(i),2,3,6);
                expected[17+i].set(4,5,float(i),7);
            }
            expected[33+i]=g.prev_pos[i]; expected[49+i]=g.prev_dir[i];
        }
        dx12::SetGrassBenders(&cur,&prev,n,player,g);
        CHECK(!memcmp(data,expected,sizeof(data)) && b.m_bChanged && !b.m_directAccess);
        b.m_bChanged=false;
        dx12::SetGrassBenders(&cur,&prev,n,player,g);
        CHECK(!b.m_bChanged);
        // A change confined to the last direction must survive an identical first bank.
        g.prev_dir[n-1].v[0]=-0.0f;
        dx12::SetGrassBenders(&cur,&prev,n,player,g);
        expected[48+n].v[0]=-0.0f;
        CHECK(b.m_bChanged && !memcmp(data,expected,sizeof(data)));
        b.m_bChanged=false;
        g.prev_dir[n-1].v[0]=0.0f;
        dx12::SetGrassBenders(&cur,&prev,n,player,g);
        CHECK(b.m_bChanged && !std::signbit(data[48+n][0]));
        g.prev_dir[n-1].v[0]=11;
        b.m_bChanged=false;
        dx12::SetGrassBenders(&shortVar,nullptr,n,player,g);
        CHECK(b.m_bChanged == (n<=3));
        CHECK(data[84][0]==-1);
        b.m_bChanged=false;
    }
    R_constant wrong = cur;
    for (unsigned destination:{0u,1u,241u}) {
        wrong.destination=destination;
        dx12::SetGrassBenders(&wrong,nullptr,1,player,g);
    }
    wrong=cur; wrong.vs.cls=RC_1x3;
    dx12::SetGrassBenders(&wrong,nullptr,1,player,g);
    wrong=cur; wrong.type=RC_int;
    dx12::SetGrassBenders(&wrong,nullptr,1,player,g);
    for (int n:{-1,0,17}) dx12::SetGrassBenders(&cur,&prev,n,player,g);
    CHECK(!b.m_bChanged);
    player.v[0]=101;
    dx12::SetGrassBenders(&cur,&shortVar,16,player,g);
    CHECK(b.m_bChanged && data[1][0]==101);
    R_constant matrix{RC_float,33,{1856,RC_4x4}};
    b.m_bChanged=false;
    dx12::SetGrassBenders(&matrix,&matrix,16,player,g);
    CHECK(!b.m_bChanged && data[116][0]==-1);
    dx12::GrassArray matrices(&cur,dx12::GrassArray::InstanceRows), extras(&shortVar), absent(nullptr);
    dx12::GrassArray rows(&matrix,dx12::GrassArray::InstanceRows), invalidExtra(&matrix);
    CHECK(rows.BatchSize(61,extras)==8 && rows.Map(32)==data+116 && !rows.Map(33));
    // A prior writable mapping disables equality suppression across flushes.
    dx12::SetGrassBenders(&cur,&prev,9,player,g);
    b.m_bChanged=false;
    dx12::SetGrassBenders(&cur,&prev,9,player,g);
    CHECK(b.m_directAccess && b.m_bChanged);
    CHECK(!invalidExtra.Map(1));
    matrix.vs.cls=RC_3x4;
    CHECK(!dx12::GrassArray(&matrix,dx12::GrassArray::InstanceRows).Map(4));
    CHECK(matrices.BatchSize(10,extras)==8 && matrices.BatchSize(3,absent)==3);
    CHECK(extras.BatchSize(10,absent)==4 && absent.BatchSize(10,extras)==0);
    CHECK(matrices.Map(32)==data+1 && !matrices.Map(33) && !absent.Map(1));
    CHECK(!matrices.Map(0x10000001u));
    return 0;
}
"""


class GrassConstants(unittest.TestCase):
    def test_reflected_ranges(self):
        layers = ROOT / "engine/src/Layers"
        dx = layers / "xrRenderDX10"
        header = (dx / "dx10ConstantBuffer.h").read_text(encoding="utf-8")
        methods = header[header.index("void set("):header.index("shared_str m_strBufferName")]
        state = header.split("bool m_bChanged;", 1)[1].split("static const u32 lineSize", 1)[0]
        cpp = (dx / "dx10ConstantBuffer.cpp").read_text(encoding="utf-8")
        loop = "for (u32 i = 0; i < Desc.Variables; ++i)"
        reflect = cpp[cpp.index("m_MembersList.resize"):cpp.index(loop)] + definition(cpp, loop)
        similar = definition(cpp, "bool dx10ConstantBuffer::Similar(")
        with scratch("grass_constants") as work:
            source = work / "grass.cpp"
            checks = CHECKS.replace("// REFLECT", reflect).replace("// SIMILAR", similar)
            source.write_text(REFLECTION + STUBS + state + methods + checks, encoding="utf-8")
            exe = work / "grass.exe"
            build(work, "cl /nologo /EHsc /std:c++17 /DRAYLINK_DX12",
                  [source], exe, [dx], ["d3dcompiler.lib"])
            subprocess.run([exe], check=True, timeout=30)


if __name__ == "__main__":
    unittest.main()
