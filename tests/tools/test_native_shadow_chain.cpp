// CPU fixture for the renderer's caster planes, alignment and ray propagation.
#include <algorithm>
#include <cassert>
#include <cmath>
#include <vector>

using std::abs;
using u32 = unsigned;
template<typename T> using xr_vector = std::vector<T>;
#define VERIFY assert
#define _min std::min
#define _max std::max
#define _abs fabsf
#define FALSE false
#define IC
#define ICF
#define BOOL bool
constexpr float EPS = 1e-5f, EPS_S = 1e-7f, EPS_L = 1e-3f;
bool fis_zero(float x, float e = EPS) { return abs(x) < e; }

struct Fvector {
    float x, y, z;
    void set(float a, float b, float c) { *this = {a,b,c}; }
    void add(Fvector v) { x+=v.x; y+=v.y; z+=v.z; }
    void sub(Fvector v) { x-=v.x; y-=v.y; z-=v.z; }
    Fvector& sub(Fvector a, Fvector b) { *this=a; sub(b); return *this; }
    void mul(float a) { x*=a; y*=a; z*=a; }
    void mad(Fvector v, float a) { v.mul(a); add(v); }
    bool similar(Fvector v) { return abs(x-v.x)<EPS && abs(y-v.y)<EPS && abs(z-v.z)<EPS; }
    float dotproduct(Fvector v) const { return x*v.x+y*v.y+z*v.z; }
    float square_magnitude() const { return dotproduct(*this); }
    Fvector& normalize() { mul(1/sqrtf(square_magnitude())); return *this; }
    Fvector& normalize(Fvector v) { *this=v; return normalize(); }
    Fvector& crossproduct(Fvector a, Fvector b) {
        *this = {a.y*b.z-a.z*b.y, a.z*b.x-a.x*b.z, a.x*b.y-a.y*b.x};
        return *this;
    }
};
using Fvector3 = Fvector;
template<typename T> using _vector3 = Fvector;
struct Fplane {
    using SelfRef = Fplane&;
    using T = float;
    Fvector n;
    float d;
    // PLANE_METHODS
};
struct Fmatrix {
    float scale, _41, _42;
    void translate(Fvector v) { _41=v.x; _42=v.y; }
    void transform_dir(Fvector& a) const { a = {scale*a.x,scale*a.y,a.z}; }
};

// CASCADE_MODEL

static void check_chain(float resolution, int sign, float x, float spread, bool shiftedPhase) {
    const float y = -x;
    FixedConvexVolume<false> cube;
    cube.view_ray.P = {x,y,0};
    cube.view_ray.D = {0,float(sign),0};
    for (float a : {-spread,spread}) for (float b : {-0.3f,0.3f}) {
        Fvector direction = {a,float(sign),b};
        direction.normalize();
        Fvector start = cube.view_ray.P;
        start.mad(direction,0.1f);
        cube.view_frustum_rays.emplace_back(start,direction);
    }
    for (float size : {20.f,40.f,160.f}) {
        cube.light_ray.P = {x,y,-500};
        cube.light_ray.D = {0,0,1};
        for (int i=0; i<8; ++i)
            cube.light_cuboid_points[i] = {x+corners[i].x*size/2, y+corners[i].y*size/2, 600*corners[i].z-500};
        for (int i=0; i<4; ++i) for (int j=0; j<4; ++j)
            cube.light_cuboid_polys[i].points[j] = facetable[i][j];

        Fvector shift;
        assert(cube.align_caster_model(shift));
        Fmatrix map = {2/size,-2*(x+shift.x)/size,-2*(y+shift.y)/size};
        snap_sun_cascade(map,{size/2},shift,resolution,shiftedPhase ? 0.37 : 0,shiftedPhase ? -0.43 : 0);
        const auto extent = [&](Fvector p) {
            return std::max(abs(p.x*map.scale+map._41),abs(p.y*map.scale+map._42));
        };
        const auto incoming = cube.view_frustum_rays;
        for (const auto& ray : incoming) assert(extent(ray.P) <= 1+EPS);
        std::vector<Fplane> planes;
        cube.compute_caster_model_fixed(planes,shift,size,size==20);
        assert(planes.size() >= 4);
        for (unsigned i=0; i<4; ++i) {
            const auto p = cube.view_frustum_rays[i].P;
            Fvector travel;
            travel.sub(p,incoming[i].P);
            // A ray stops on a side plane or at the model's distance cap.
            assert(extent(p) <= 1+EPS);
            assert(abs(extent(p)-1) < EPS || abs(sqrtf(travel.square_magnitude())-size) < 0.0001f);
            for (auto it=planes.end()-4; it!=planes.end(); ++it)
                assert(it->classify(p) <= 0.0001f);
        }
    }
}

int main() {
    for (float resolution : {1024.f,2048.f,4096.f})
        for (int sign : {-1,1})
            for (int i=-100; i<=100; ++i)
                for (float spread : {0.5f,0.8f})
                    for (bool shiftedPhase : {false,true})
                        check_chain(resolution,sign,sign*(4+i*0.0001f),spread,shiftedPhase);
}
