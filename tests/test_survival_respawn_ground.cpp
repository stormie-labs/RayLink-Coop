// Anomaly Coop unit tests: where the owner stands up after a respawn order (coop_death_rules.h death::respawn_stand, wired in
// xrGame/coop/coop_survival.cpp finish_respawn).
//
// The process that picks a respawn point puts it on the ground of its own AI map (arrival::settle in coop_checkpoints.cpp).
// A world server leads no level of the player it orders back: it has no AI map of his level and sends the point it picked as
// it is (a checkpoint taken on a stair, a stale server entity position), lifted by the respawn's lift. The owner's machine
// always has his level's AI map, so it puts the ordered point on that ground the same way.
//
// Per mode: Co-op - the host picked the point on the same AI map, the owner's settle finds the same ground and the point is
// unchanged. Server - the world server's point lands on the ground of the client's level within the arrival band.
#include "test_util.h"

#include "coop_death_rules.h"

#include <cmath>
#include <fstream>
#include <sstream>
#include <string>
#include <vector>

namespace
{
using coop::arrival::Ground;
using coop::arrival::Point;
using coop::arrival::Settle;
using coop::arrival::Settled;
using coop::death::respawn_stand;

constexpr float kOrderLift = 0.2f; // the respawn's lift (xrGame/coop/coop_survival_state.h kRespawnLift)

bool close_to(float a, float b) { return std::fabs(a - b) < 1e-4f; }

// The floors of one 1 m column: the nearest at or below the probe, else the nearest above, as CLevelGraph::vertex_id
// finds a vertex. Outside the column, or no floor in it: no ground (another level's point, no AI map).
struct Column
{
	float x = 0.f;
	float z = 0.f;
	std::vector<float> floors;

	Ground fn() const
	{
		return [this](float px, float probe_y, float pz, float& ground_y, uint32_t& vertex)
		{
			if (floors.empty() || std::floor(px) != std::floor(x) || std::floor(pz) != std::floor(z))
				return false;
			bool below = false, above = false;
			float best_below = 0.f, best_above = 0.f;
			for (float y : floors)
			{
				if (y <= probe_y && (!below || y > best_below))
				{
					best_below = y;
					below = true;
				}
				if (y > probe_y && (!above || y < best_above))
				{
					best_above = y;
					above = true;
				}
			}
			ground_y = below ? best_below : best_above;
			vertex = 42;
			return true;
		};
	}
};

std::string survival_source(const char* file)
{
	std::string path = __FILE__;
	const size_t slash = path.find_last_of("/\\");
	path = slash == std::string::npos ? "tests/" : path.substr(0, slash + 1);
	std::ifstream in(path + "../engine/src/xrGame/coop/" + file, std::ios::binary);
	std::ostringstream out;
	out << in.rdbuf();
	return out.str();
}

// The body of a function: from its signature to the first closing brace at the start of a line.
std::string survival_function(const std::string& code, const char* signature)
{
	const size_t start = code.find(signature);
	REQUIRE(start != std::string::npos);
	const size_t end = code.find("\n}", start);
	REQUIRE(end != std::string::npos);
	return code.substr(start, end - start);
}
} // namespace

TEST(respawn_stand_a_server_point_in_the_air_comes_down)
{
	// The world server's point 2.5 m over the floor of his level: before, he dropped 2.7 m on his own machine.
	const Column c{10.5f, 20.5f, {0.f}};
	const Settled s = respawn_stand(Point{10.5f, 2.5f + kOrderLift, 20.5f}, c.fn(), kOrderLift);
	CHECK(s.how == Settle::Ground);
	CHECK(close_to(s.at.x, 10.5f) && close_to(s.at.y, kOrderLift) && close_to(s.at.z, 20.5f));
	CHECK(s.vertex == 42);
}

TEST(respawn_stand_a_server_point_under_the_floor_comes_up)
{
	// A body sunk 1 m into the floor, its server entity's position sent as it is: before, he stood up under the map.
	const Column c{10.5f, 20.5f, {0.f}};
	const Settled s = respawn_stand(Point{10.5f, -1.f + kOrderLift, 20.5f}, c.fn(), kOrderLift);
	CHECK(s.how == Settle::Ground);
	CHECK(close_to(s.at.y, kOrderLift));
}

TEST(respawn_stand_a_point_the_picker_settled_stays_where_it_is)
{
	// Co-op: the host settled the point on the same AI map and lifted it; the owner finds the same ground.
	const Column c{10.5f, 20.5f, {3.25f}};
	const Point ordered{10.5f, 3.25f + kOrderLift, 20.5f};
	const Settled s = respawn_stand(ordered, c.fn(), kOrderLift);
	CHECK(s.how == Settle::Ground);
	CHECK(s.at.x == ordered.x && s.at.y == ordered.y && s.at.z == ordered.z);
}

TEST(respawn_stand_keeps_the_floor_the_point_is_on)
{
	// A landing 4 m over the hall: a point on the landing stays on it, a point in the hall stays in the hall.
	const Column c{10.5f, 20.5f, {0.f, 4.f}};
	const Settled up = respawn_stand(Point{10.5f, 4.f + 0.4f + kOrderLift, 20.5f}, c.fn(), kOrderLift);
	CHECK(up.how == Settle::Ground && close_to(up.at.y, 4.f + kOrderLift));
	const Settled down = respawn_stand(Point{10.5f, 0.3f + kOrderLift, 20.5f}, c.fn(), kOrderLift);
	CHECK(down.how == Settle::Ground && close_to(down.at.y, kOrderLift));
}

TEST(respawn_stand_without_ground_in_the_band_keeps_the_order)
{
	// No AI map under it (outside the level's box, no vertex in the column) or only a cellar far under it: the ordered
	// point stays as it came, its lift included; nothing is made up.
	const Column none{10.5f, 20.5f, {}};
	const Point ordered{10.5f, 1.f + kOrderLift, 20.5f};
	const Settled a = respawn_stand(ordered, none.fn(), kOrderLift);
	CHECK(a.how == Settle::AsIs);
	CHECK(a.at.x == ordered.x && a.at.y == ordered.y && a.at.z == ordered.z);
	const Settled no_map = respawn_stand(ordered, Ground(), kOrderLift);
	CHECK(no_map.how == Settle::AsIs && no_map.at.y == ordered.y);
	const Column cellar{10.5f, 20.5f, {-6.f}};
	const Settled far = respawn_stand(ordered, cellar.fn(), kOrderLift);
	CHECK(far.how == Settle::AsIs && far.at.y == ordered.y);
}

TEST(respawn_stand_is_wired_on_the_owners_machine)
{
	// The owner's survival puts the ordered point on its own AI map (coop_ground.h ground::under) before the actor is moved
	// there; the new-life path, which returns from the same function, uses the same point.
	const std::string survival = survival_source("coop_survival.cpp");
	CHECK(survival.find("#include \"coop_ground.h\"") != std::string::npos);
	const std::string finish = survival_function(survival, "void finish_respawn(CActor* a, u64 t)");
	const size_t stand = finish.find("death::respawn_stand(");
	const size_t moved = finish.find("ForceTransform(");
	const size_t fresh = finish.find("finish_new_life(");
	REQUIRE(stand != std::string::npos);
	REQUIRE(moved != std::string::npos && fresh != std::string::npos);
	CHECK(finish.find("&ground::under", stand) != std::string::npos);
	CHECK(finish.find("kRespawnLift", stand) != std::string::npos);
	CHECK(stand < moved && moved < fresh);
	const size_t put = finish.find("g_me.respawn_pos.set(", stand);
	CHECK(put != std::string::npos && put < moved);
}
