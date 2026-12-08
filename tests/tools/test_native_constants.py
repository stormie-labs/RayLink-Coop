"""Check how the stock setters invalidate native snapshots and preserve the legacy dirty flag."""
import subprocess
import unittest

from native_slice import ROOT, build, definition, scratch


STUBS = r"""
#include <windows.h>
#include <cstring>
#include <cstdlib>
#include <cmath>
#include <vector>
template<class T> using xr_vector = std::vector<T>;
#define IC inline
#define VERIFY(x) do { if (!(x)) std::abort(); } while (0)
#define NODEFAULT std::abort()
#define CHECK(x) do { if (!(x)) return __LINE__; } while (0)
using u16 = unsigned short;
using u32 = unsigned;
enum { RC_float, RC_int };
enum { RC_1x1, RC_1x4, RC_1x3, RC_1x2, RC_2x4, RC_3x4, RC_4x4 };
struct R_constant_load { u16 index, cls; };
struct R_constant { int type; u32 destination{}; R_constant_load vs{}; };
struct Fvector4 {
    float v[4];
    const float& operator[](int i) const { return v[i]; }
    void set(float x,float y,float z,float w) { *this = {{x,y,z,w}}; }
    void set(const Fvector4& a) { *this = a; }
};
union Fmatrix {
    struct {
        float _11,_12,_13,_14,_21,_22,_23,_24;
        float _31,_32,_33,_34,_41,_42,_43,_44;
    };
    float m[4][4];
};
struct Buffer { unsigned updates{}; void ConstantChanged() { ++updates; } };
struct dx10ConstantBuffer {
    static const u32 lineSize = sizeof(Fvector4);
    u32 m_uiBufferSize;
    void* m_pBufferData;
    bool m_bChanged;
    Buffer* m_pBuffer;
    void Flush();
"""

BODY = r"""
};
#include "dx10ConstantBuffer_impl.h"
int main() {
    float data[64]{};
    Buffer buffer{};
    dx10ConstantBuffer b{sizeof data, data, true, &buffer};
#ifdef RAYLINK_DX12
    b.m_memberRanges = {{64, 96}, {16, 8}, {24, 4}, {0, 4}};
#endif
    auto flush = [&]() {
#ifdef RAYLINK_DX12
        b.Flush();
        return !b.m_bChanged;
#else
        b.m_bChanged = false;
        return true;
#endif
    };
    R_constant f{RC_float}, i{RC_int};
    R_constant_load scalar{0, RC_1x1}, vec{16, RC_1x3}, matrix{64, RC_3x4};
    Fmatrix m{};
    m._41 = 7;
    b.set(&f, matrix, m);
    b.seta(&f, matrix, 1, m);
    b.set(&f, vec, Fvector4{{1,2,3,4}});
    CHECK(data[7] == 0 && data[19] == 7 && data[31] == 7);
    CHECK(flush());
    b.set(&f, vec, Fvector4{{1,2,3,9}});
    b.set(&i, scalar, 0);
#ifdef RAYLINK_DX12
    CHECK(!b.m_bChanged && flush());
#else
    CHECK(b.m_bChanged);
    return 0;
#endif
    CHECK(buffer.updates == 1);
    b.set(&f, scalar, -0.0f);
    b.set(&f, scalar, -0.0f);
    CHECK(b.m_bChanged && flush() && buffer.updates == 2);
    CHECK(std::signbit(data[0]));
    m._43 = 12;
    b.seta(&f, matrix, 1, m);
    CHECK(b.m_bChanged && data[39] == 12 && flush());
    b.seta(&f, vec, 1, Fvector4{{1,2,3,4}});
    CHECK(b.m_bChanged && data[11] == 4 && flush());
    b.seta(&f, vec, 1, Fvector4{{1,2,3,4}});
    CHECK(!b.m_bChanged);
    b.seta(&f, vec, 1, Fvector4{{1,2,3,5}});
    CHECK(b.m_bChanged && data[11] == 5 && flush());
    vec.cls = RC_1x2;
    b.set(&f, vec, Fvector4{{1,2,0,0}});
    CHECK(!b.m_bChanged && data[6] == 3);
    b.set(&f, vec, Fvector4{{1,9,0,0}});
    CHECK(b.m_bChanged && data[5] == 9 && flush());
#ifdef RAYLINK_DX12
    CHECK(!b.AccessDirect(vec, 9)); // The next byte belongs to another variable.
    CHECK(!b.AccessDirect(vec, ~0u));
    CHECK(!b.AccessDirect(vec, 0));
    R_constant_load interior{20, RC_1x1}, invalid{65535, RC_1x1};
    CHECK(!b.AccessDirect(interior, 4) && !b.AccessDirect(invalid, 4));
    CHECK(!b.m_bChanged && !b.m_directAccess);
    Fvector4 bank[4]{};
    float before[64];
    memcpy(before,data,sizeof(data));
    // Reject both writes if either bank would overrun the reflected member.
    b.SetVectorBanks(matrix, 4, 3, bank, bank);
    b.SetVectorBanks(matrix, ~0u, 1, bank, bank);
    b.SetVectorBanks(matrix, 1, ~0u, bank, bank);
    b.SetVectorBanks(matrix, 2, 3, bank, bank);
    b.SetVectorBanks(matrix, 4, 0, bank, bank);
    b.SetVectorBanks(matrix, 4, 1, nullptr, bank);
    b.SetVectorBanks(matrix, 4, 1, bank, nullptr);
    b.SetVectorBanks(interior, 1, 1, bank, bank);
    CHECK(!b.m_bChanged && !b.m_directAccess && !memcmp(before,data,sizeof(data)));
    CHECK(b.AccessDirect(vec, 8) == data + 4);
#endif
    auto* external = static_cast<float*>(b.AccessDirect(vec, 4));
    CHECK(external == data + 4 && b.m_bChanged && flush());
    *external = 42;
    b.set(&f, scalar, -0.0f);
    CHECK(b.m_bChanged);
}
"""


class ConstantWrites(unittest.TestCase):
    def test_shadow_updates(self):
        layers = ROOT / "engine/src/Layers"
        dx = layers / "xrRenderDX10"
        header = (dx / "dx10ConstantBuffer.h").read_text(encoding="utf-8")
        methods = header[header.index("void set("):header.index("shared_str m_strBufferName")]
        state = header.split("bool m_bChanged;", 1)[1].split("static const u32 lineSize", 1)[0]
        with scratch("constant_writes") as work:
            source = work / "writes.cpp"
            flush = definition(dx / "dx10ConstantBuffer.cpp", "void dx10ConstantBuffer::Flush()")
            source.write_text(STUBS + state + methods + BODY + "\n#ifdef RAYLINK_DX12\n" + flush +
                              "\n#endif\n", encoding="utf-8")
            for mode in ("", "/DRAYLINK_DX12"):
                with self.subTest(mode=mode):
                    exe = work / ("writes_dx12.exe" if mode else "writes.exe")
                    build(work, "cl /nologo /EHsc /std:c++17 /O2 " + mode,
                          [source], exe, [dx, layers / "xrRenderDX12"])
                    subprocess.run([exe], check=True, timeout=30)


if __name__ == "__main__":
    unittest.main()
