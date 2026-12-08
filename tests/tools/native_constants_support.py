"""Shared C++ declarations for the native constant buffer slices."""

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
