#include "coop_arrival.h"
#include <cstdio>

using u32 = uint32_t;
using string256 = char[256];
constexpr u32 absent = 0xffffffffu;
#define xr_sprintf std::sprintf
void Msg(const char*, ...) {}

struct Fvector
{
	float x, y, z;
	void set(float a, float b, float c) { x=a; y=b; z=c; }
};

std::string scenario;
struct CLevelGraph
{
	bool valid_vertex_position(const Fvector&) const { return true; }
	bool valid_vertex_id(u32 id) const { return id < 3; }
	u32 vertex_id(const Fvector& p) const
	{
		if (scenario=="road" && p.x==8.5f && p.z==225.f) return 1;
		if (scenario=="nearby" && p.x==7.f && p.z==226.5f) return 2;
		return absent;
	}
	float vertex_plane_y(u32, float, float) const { return 1.f; }
	Fvector vertex_position(u32) const { return {-120.f, 3.f, -40.f}; }
};
struct CSE_ALifeCreatureActor
{
	Fvector o_Position{8.5f,1.f,225.f};
	u32 m_tNodeID=absent;
} player;
struct AI
{
	CLevelGraph level;
	CLevelGraph* get_level_graph() { return &level; }
	AI* get_alife() { return this; }
	AI& alife() { return *this; }
	AI& graph() { return *this; }
	CSE_ALifeCreatureActor* actor() { return &player; }
} sim;
AI& ai() { return sim; }
namespace coop::join
{
struct { bool arrival_check=true; std::string arrival_mark; } g_join;
struct { void place(const char*) {} } g_arrival;
#include "registration.inc"
}

int main(int argc, char** argv)
{
	using namespace coop;
	if (argc!=2) return 1;
	scenario=argv[1];
	auto& j=join::g_join;
	arrival::mark_placed(j.arrival_mark, {7.f,1.f,225.f});
	if (scenario=="legacy" || scenario=="bad")
	{
		j.arrival_mark="[coop]\nplaced = 1\n";
		if (scenario=="bad") j.arrival_mark+="placed_at = nan,1,225\n";
		player.m_tNodeID=0;
	}
	if (scenario=="saved") j.arrival_check=false;
	join::on_alife_registered();
	if (j.arrival_check) return 2;
	const Fvector& p=player.o_Position;
	if (scenario=="shortcut")
		return p.x==7.f && p.y==1.f && p.z==225.f && player.m_tNodeID==absent ? 0 : 3;
	if (scenario=="nearby")
		return p.x==7.f && p.z==226.5f && p.y==1.f+arrival::kLift && player.m_tNodeID==2 ? 0 : 4;
	if (scenario=="road")
		return p.x==8.5f && p.z==225.f && p.y==1.f+arrival::kLift && player.m_tNodeID==1 ? 0 : 5;
	return p.x==8.5f && p.y==1.f && p.z==225.f ? 0 : 6;
}
