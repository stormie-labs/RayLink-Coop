#include <algorithm>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <deque>
#include <vector>

using u32 = unsigned;
using u64 = unsigned long long;
template <class T> using xr_vector = std::vector<T>;
template <class T> T _min(T a, T b) { return std::min(a, b); }

struct Vec
{
    float x = 0, y = 0;
    void mad(const Vec& v, float dt) { x += v.x * dt; y += v.y * dt; }
};
struct Pose { Vec p, v; };
struct Sample { u64 local_time; unsigned flags; xr_vector<Pose> poses; };
struct ClientBody { std::deque<Sample> samples; };
struct CGameObject
{
    bool creature;
    CGameObject* cast_entity_alive() { return creature ? this : nullptr; }
};
constexpr unsigned SfMoving = 1;
void blend_poses(const xr_vector<Pose>&, const xr_vector<Pose>&, float, xr_vector<Pose>&) { std::abort(); }

#include "sampling.inc"

int main()
{
    const Sample last{1000, SfMoving, {{{0, 0}, {1, 0}}, {{0.5f, 0}, {1, 6}}}};
    for (bool history : {false, true})
    {
        ClientBody b;
        if (history)
            b.samples.push_back({900, SfMoving, last.poses});
        b.samples.push_back(last);
        for (bool creature : {false, true})
        {
            CGameObject object{creature};
            for (u64 now : {1001, 1030, 1150, 1500})
            {
                xr_vector<Pose> out;
                if (!sample_at(b, now, out, &object) || out.size() != 2)
                    return 1;
                const float distance = std::hypot(out[0].p.x - out[1].p.x, out[0].p.y - out[1].p.y);
                std::printf("%d %d %llu %.6f %.6f %.6f %.6f\n", history, creature, now, distance,
                    out[0].p.x, out[1].p.y, out[1].v.y);
            }
        }
    }
}
