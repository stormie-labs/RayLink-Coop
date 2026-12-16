// The engine's types the body slice needs (fixtures/pip_lens_wallmarks.cpp), and the stdafx.h of the lens view's state it builds
// as the engine has it (xrEngine/coop/coop_lens_view.cpp).
#pragma once

#include <cmath>
#include <cstddef>
#include <cstdint>

typedef uint32_t u32;
typedef uint16_t u16;
typedef int BOOL;
#define TRUE 1
#define FALSE 0
#define ENGINE_API
#define PROF_EVENT(name)
#define ICF inline
#define IC inline

constexpr float EPS_S = 0.0000001f;
constexpr float EPS = 0.0000100f;
constexpr float flt_max = 3.402823466e+38f;

template <class T>
T _sqr(T a)
{
	return a * a;
}

inline float _sqrt(float a)
{
	return std::sqrt(a);
}

inline float clampr(float value, float lo, float hi)
{
	return value < lo ? lo : (value > hi ? hi : value);
}

inline float deg2rad(float deg)
{
	return deg * 3.14159265f / 180.f;
}

inline int iFloor(float x)
{
	return int(std::floor(x));
}

inline void clamp(int& value, int lo, int hi)
{
	value = value < lo ? lo : (value > hi ? hi : value);
}

inline void clamp(float& value, float lo, float hi)
{
	value = clampr(value, lo, hi);
}

inline u32 color_rgba(u32 r, u32 g, u32 b, u32 a)
{
	return (a << 24) | (r << 16) | (g << 8) | b;
}

struct Fvector
{
	float x = 0.f, y = 0.f, z = 0.f;
	Fvector& set(float vx, float vy, float vz)
	{
		x = vx;
		y = vy;
		z = vz;
		return *this;
	}
	float distance_to_sqr(const Fvector& v) const
	{
		return (x - v.x) * (x - v.x) + (y - v.y) * (y - v.y) + (z - v.z) * (z - v.z);
	}
	Fvector& mad(const Fvector& p, const Fvector& d, float m)
	{
		x = p.x + d.x * m;
		y = p.y + d.y * m;
		z = p.z + d.z * m;
		return *this;
	}
	Fvector& add(const Fvector& v)
	{
		x += v.x;
		y += v.y;
		z += v.z;
		return *this;
	}
	Fvector& mul(float m)
	{
		x *= m;
		y *= m;
		z *= m;
		return *this;
	}
	Fvector& invert(const Fvector& v)
	{
		x = -v.x;
		y = -v.y;
		z = -v.z;
		return *this;
	}
	Fvector& normalize()
	{
		const float m = std::sqrt(x * x + y * y + z * z);
		return m > 0.f ? mul(1.f / m) : *this;
	}
	Fvector& lerp(const Fvector& a, const Fvector& b, float t)
	{
		x = a.x + (b.x - a.x) * t;
		y = a.y + (b.y - a.y) * t;
		z = a.z + (b.z - a.z) * t;
		return *this;
	}
	bool similar(const Fvector& v, float e) const
	{
		return std::fabs(x - v.x) < e && std::fabs(y - v.y) < e && std::fabs(z - v.z) < e;
	}
};
using Fvector3 = Fvector;

struct Fvector2
{
	float x = 0.f, y = 0.f;
	void set(const Fvector2& v) { *this = v; }
};

// xrCore's matrix: rows i, j, k and the place c (a point x maps to x.x*i + x.y*j + x.z*k + c), with its products.
struct Fmatrix
{
	float _11 = 1.f, _12 = 0.f, _13 = 0.f, _14 = 0.f;
	float _21 = 0.f, _22 = 1.f, _23 = 0.f, _24 = 0.f;
	float _31 = 0.f, _32 = 0.f, _33 = 1.f, _34 = 0.f;
	float _41 = 0.f, _42 = 0.f, _43 = 0.f, _44 = 1.f;

	void place(const Fvector& c)
	{
		_41 = c.x;
		_42 = c.y;
		_43 = c.z;
	}
	Fvector c() const { return {_41, _42, _43}; }
	Fmatrix& set(const Fmatrix& m)
	{
		*this = m;
		return *this;
	}
	void transform_tiny(Fvector& dest, const Fvector& v) const
	{
		dest = {v.x * _11 + v.y * _21 + v.z * _31 + _41, v.x * _12 + v.y * _22 + v.z * _32 + _42,
			v.x * _13 + v.y * _23 + v.z * _33 + _43};
	}
	void transform_dir(Fvector& dest, const Fvector& v) const
	{
		dest = {v.x * _11 + v.y * _21 + v.z * _31, v.x * _12 + v.y * _22 + v.z * _32, v.x * _13 + v.y * _23 + v.z * _33};
	}
	// The inverse of a rotation with a place (the body's and the bones' matrices are such).
	void invert(const Fmatrix& m)
	{
		_11 = m._11;
		_12 = m._21;
		_13 = m._31;
		_21 = m._12;
		_22 = m._22;
		_23 = m._32;
		_31 = m._13;
		_32 = m._23;
		_33 = m._33;
		_14 = _24 = _34 = 0.f;
		_44 = 1.f;
		_41 = -(m._41 * _11 + m._42 * _21 + m._43 * _31);
		_42 = -(m._41 * _12 + m._42 * _22 + m._43 * _32);
		_43 = -(m._41 * _13 + m._42 * _23 + m._43 * _33);
	}
	Fmatrix& mul_43(const Fmatrix& A, const Fmatrix& B)
	{
		const Fmatrix a = A, b = B;
		_11 = a._11 * b._11 + a._21 * b._12 + a._31 * b._13;
		_12 = a._12 * b._11 + a._22 * b._12 + a._32 * b._13;
		_13 = a._13 * b._11 + a._23 * b._12 + a._33 * b._13;
		_14 = 0;
		_21 = a._11 * b._21 + a._21 * b._22 + a._31 * b._23;
		_22 = a._12 * b._21 + a._22 * b._22 + a._32 * b._23;
		_23 = a._13 * b._21 + a._23 * b._22 + a._33 * b._23;
		_24 = 0;
		_31 = a._11 * b._31 + a._21 * b._32 + a._31 * b._33;
		_32 = a._12 * b._31 + a._22 * b._32 + a._32 * b._33;
		_33 = a._13 * b._31 + a._23 * b._32 + a._33 * b._33;
		_34 = 0;
		_41 = a._11 * b._41 + a._21 * b._42 + a._31 * b._43 + a._41;
		_42 = a._12 * b._41 + a._22 * b._42 + a._32 * b._43 + a._42;
		_43 = a._13 * b._41 + a._23 * b._42 + a._33 * b._43 + a._43;
		_44 = 1;
		return *this;
	}
	Fmatrix& mul(const Fmatrix& A, const Fmatrix& B)
	{
		const float* a = &A._11;
		const float* b = &B._11;
		float r[16];
		for (int row = 0; row < 4; ++row)
			for (int col = 0; col < 4; ++col)
				r[row * 4 + col] = a[0 * 4 + col] * b[row * 4 + 0] + a[1 * 4 + col] * b[row * 4 + 1] +
					a[2 * 4 + col] * b[row * 4 + 2] + a[3 * 4 + col] * b[row * 4 + 3];
		float* t = &_11;
		for (int i = 0; i < 16; ++i)
			t[i] = r[i];
		return *this;
	}
	void mulA_43(const Fmatrix&) {}
	void rotateZ(float) {}
	void build_camera_dir(const Fvector& eye, const Fvector&, const Fvector&) { _41 = eye.x + 5.f; }
};
extern const Fmatrix Fidentity;

struct Fsphere
{
	Fvector P;
	float R = 0.f;
	void set(const Fvector& p, float r)
	{
		P = p;
		R = r;
	}
};

struct Fbox
{
	Fvector min, max;
	void xform(const Fbox& b, const Fmatrix& m)
	{
		m.transform_tiny(min, b.min);
		m.transform_tiny(max, b.max);
	}
};

struct Flags16
{
	u16 flags = 0;
	bool test(u16 mask) const { return (flags & mask) != 0; }
};
struct Flags32
{
	u32 flags = 0;
	bool test(u32 mask) const { return (flags & mask) != 0; }
};

struct Statistics
{
	struct Timer
	{
		void Begin() {}
		void End() {}
	};
	Timer RenderDUMP_WM;
	u32 RenderDUMP_WMS_Count = 0;
	u32 RenderDUMP_WMD_Count = 0;
	u32 RenderDUMP_WMT_Count = 0;
};

struct DeviceState
{
	u32 dwFrame = 1;
	float fTimeGlobal = 10.f;
	float fFOV = 80.f;
	Fvector vCameraPosition;
	Fvector vCameraDirection;
	Fvector vCameraTop;
	Fmatrix mProject;
	Fmatrix mView, mFullTransform, mInvFullTransform;
	Statistics* Statistic = nullptr;
};
extern DeviceState Device;
#define RDEVICE Device

void Msg(const char* format, ...);

// The engine's checks: a failed one is counted for the view drawing now (the slice is built with DEBUG, so the wallmark engine's
// own frame check runs too).
void verify_failed();
#define VERIFY(expr) ((expr) ? (void)0 : verify_failed())
#define VERIFY2(expr, text) VERIFY(expr)
inline void Log(const char*, u32) {}
