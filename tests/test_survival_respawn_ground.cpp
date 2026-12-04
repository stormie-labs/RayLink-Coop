// Anomaly Coop unit tests: where the owner stands up after a respawn order (coop_death_rules.h death::respawn_stand, wired in
// xrGame/coop/coop_survival.cpp finish_respawn).
//
// The process that picks a respawn point puts it on the ground of its own AI map (arrival::settle in coop_checkpoints.cpp).
// A world server leads no level of the player it orders back: it has no AI map of his level and sends the point it picked as
// it is (a checkpoint taken on a stair, a stale server entity position), lifted by the respawn's lift. The owner's machine
// always has his level's AI map, so it puts the ordered point on that ground the same way. The order carries no vertex: when
// the ground under the point lies more than a floor under it (a stair, a landing, an upper storey whose own floor has no vertex
// in the point's cell), the owner takes his floor's vertex from the cells around the point (arrival::floor_around), as the
// picker takes the vertex the point was stored with.
//
// Per mode: Co-op - the host picked the point on the same AI map, the owner's settle finds the same ground and the point is
// unchanged. Server - the world server's point lands on the ground of the client's level within the arrival band, on the
// floor it was taken on.
#include "test_util.h"

#include "coop_death_rules.h"

#include <cmath>
#include <cstring>
#include <fstream>
#include <map>
#include <sstream>
#include <string>
#include <utility>
#include <vector>

namespace
{
using coop::arrival::Centre;
using coop::arrival::Ground;
using coop::arrival::Point;
using coop::arrival::Settle;
using coop::arrival::Settled;
using coop::death::respawn_stand;

constexpr float kOrderLift = 0.2f; // the respawn's lift (xrGame/coop/coop_survival_state.h kRespawnLift)
constexpr float kCell = 0.7f; // the AI map's cell (CLevelGraph header cell_size of the shipped levels)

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

// A level's AI map with floors above each other on the kCell grid: each vertex is a cell and the height of its (flat) plane.
// The probe answers as CLevelGraph::vertex_id does: the vertex of the cell nearest at or below the probe's height, else the
// nearest above; a vertex's centre is its cell's centre on its plane, as CLevelGraph::vertex_position gives it.
struct Storeys
{
	struct Vertex
	{
		int i = 0;
		int j = 0;
		float y = 0.f;
	};
	std::vector<Vertex> vertices;
	std::map<std::pair<int, int>, std::vector<uint32_t>> cells;

	uint32_t add(int i, int j, float y)
	{
		const uint32_t id = uint32_t(vertices.size());
		vertices.push_back(Vertex{i, j, y});
		cells[{i, j}].push_back(id);
		return id;
	}
	static int cell_of(float c) { return int(std::floor(c / kCell)); }
	static float mid(int c) { return (float(c) + 0.5f) * kCell; }
	Point centre_of(uint32_t id) const { return Point{mid(vertices[id].i), vertices[id].y, mid(vertices[id].j)}; }

	Ground ground() const
	{
		return [this](float x, float probe_y, float z, float& ground_y, uint32_t& vertex)
		{
			const auto it = cells.find({cell_of(x), cell_of(z)});
			if (it == cells.end())
				return false;
			bool found = false, below = false;
			float best = 0.f;
			for (uint32_t id : it->second)
			{
				const float y = vertices[id].y;
				const bool under = y <= probe_y;
				if (!found || (under && !below) || (under == below && (under ? y > best : y < best)))
				{
					found = true;
					below = under;
					best = y;
					vertex = id;
				}
			}
			ground_y = best;
			return found;
		};
	}
	Centre centre() const
	{
		return [this](uint32_t id, Point& at)
		{
			if (id >= vertices.size())
				return false;
			at = centre_of(id);
			return true;
		};
	}
};

// A hall (y 0) under a landing 2.5 m over it: the landing's vertices cover the cells i >= 11; its edge reaches into the cells
// i = 10, which hold only the hall's vertex (the AI map's generator left that cell to the floor below).
Storeys two_storeys()
{
	Storeys s;
	for (int i = 5; i <= 16; ++i)
		for (int j = 5; j <= 15; ++j)
		{
			s.add(i, j, 0.f);
			if (i >= 11)
				s.add(i, j, 2.5f);
		}
	return s;
}

// A stair one cell wide over a hall (y 0): the cells i = 10..16 of the row j = 10 rise 0.4 m each (a 30 degree flight), from
// 0.4 m to 2.8 m. The cells i = 10 and i = 13 of the flight hold only the hall's vertex.
Storeys stair_over_hall()
{
	Storeys s;
	for (int i = 5; i <= 20; ++i)
		for (int j = 7; j <= 13; ++j)
		{
			s.add(i, j, 0.f);
			if (j == 10 && i >= 11 && i <= 16 && i != 13)
				s.add(i, j, 0.4f * float(i - 9));
		}
	return s;
}

bool same_point(const Point& a, const Point& b)
{
	return std::memcmp(&a.x, &b.x, sizeof(float)) == 0 && std::memcmp(&a.y, &b.y, sizeof(float)) == 0 &&
		std::memcmp(&a.z, &b.z, sizeof(float)) == 0;
}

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
	const Settled s = respawn_stand(Point{10.5f, 2.5f + kOrderLift, 20.5f}, c.fn(), Centre(), kCell, kOrderLift);
	CHECK(s.how == Settle::Ground);
	CHECK(close_to(s.at.x, 10.5f) && close_to(s.at.y, kOrderLift) && close_to(s.at.z, 20.5f));
	CHECK(s.vertex == 42);
}

TEST(respawn_stand_a_server_point_under_the_floor_comes_up)
{
	// A body sunk 1 m into the floor, its server entity's position sent as it is: before, he stood up under the map.
	const Column c{10.5f, 20.5f, {0.f}};
	const Settled s = respawn_stand(Point{10.5f, -1.f + kOrderLift, 20.5f}, c.fn(), Centre(), kCell, kOrderLift);
	CHECK(s.how == Settle::Ground);
	CHECK(close_to(s.at.y, kOrderLift));
}

TEST(respawn_stand_a_point_the_picker_settled_stays_where_it_is)
{
	// Co-op: the host settled the point on the same AI map and lifted it; the owner finds the same ground.
	const Column c{10.5f, 20.5f, {3.25f}};
	const Point ordered{10.5f, 3.25f + kOrderLift, 20.5f};
	const Settled s = respawn_stand(ordered, c.fn(), Centre(), kCell, kOrderLift);
	CHECK(s.how == Settle::Ground);
	CHECK(s.at.x == ordered.x && s.at.y == ordered.y && s.at.z == ordered.z);
}

TEST(respawn_stand_keeps_the_floor_the_point_is_on)
{
	// A landing 4 m over the hall: a point on the landing stays on it, a point in the hall stays in the hall.
	const Column c{10.5f, 20.5f, {0.f, 4.f}};
	const Settled up = respawn_stand(Point{10.5f, 4.f + 0.4f + kOrderLift, 20.5f}, c.fn(), Centre(), kCell, kOrderLift);
	CHECK(up.how == Settle::Ground && close_to(up.at.y, 4.f + kOrderLift));
	const Settled down = respawn_stand(Point{10.5f, 0.3f + kOrderLift, 20.5f}, c.fn(), Centre(), kCell, kOrderLift);
	CHECK(down.how == Settle::Ground && close_to(down.at.y, kOrderLift));
}

TEST(respawn_stand_without_ground_in_the_band_keeps_the_order)
{
	// No AI map under it (outside the level's box, no vertex in the column) or only a cellar far under it: the ordered
	// point stays as it came, its lift included; nothing is made up.
	const Column none{10.5f, 20.5f, {}};
	const Point ordered{10.5f, 1.f + kOrderLift, 20.5f};
	const Settled a = respawn_stand(ordered, none.fn(), Centre(), kCell, kOrderLift);
	CHECK(a.how == Settle::AsIs);
	CHECK(a.at.x == ordered.x && a.at.y == ordered.y && a.at.z == ordered.z);
	const Settled no_map = respawn_stand(ordered, Ground(), Centre(), kCell, kOrderLift);
	CHECK(no_map.how == Settle::AsIs && no_map.at.y == ordered.y);
	const Column cellar{10.5f, 20.5f, {-6.f}};
	const Settled far = respawn_stand(ordered, cellar.fn(), Centre(), kCell, kOrderLift);
	CHECK(far.how == Settle::AsIs && far.at.y == ordered.y);
}

// --- the floor a Server point was taken on (the order carries no vertex)

TEST(respawn_stand_a_server_point_on_a_landing_keeps_his_floor)
{
	// The world server's point on the edge of a landing whose cell holds only the hall's vertex, 2.5 m down: before, he came
	// back in the hall under the landing. Now on the landing's vertex next to the point, where the Co-op picker puts the same
	// point stored with that vertex.
	const Storeys s = two_storeys();
	const Point on_edge{Storeys::mid(10) + 0.1f, 2.5f, Storeys::mid(10) + 0.1f};
	const Settled st =
	    respawn_stand(Point{on_edge.x, on_edge.y + kOrderLift, on_edge.z}, s.ground(), s.centre(), kCell, kOrderLift);
	CHECK(st.how == Settle::Vertex);
	REQUIRE(st.vertex < s.vertices.size());
	const Storeys::Vertex& v = s.vertices[st.vertex];
	CHECK(v.y == 2.5f && v.i == 11 && v.j >= 9 && v.j <= 11);
	CHECK(same_point(st.at, Point{Storeys::mid(v.i), 2.5f + kOrderLift, Storeys::mid(v.j)}));
	const Point own = s.centre_of(st.vertex);
	Settled host = coop::arrival::settle(on_edge, s.ground(), &own, st.vertex); // coop_checkpoints.cpp settle_on_ground
	host.at.y += kOrderLift;
	CHECK(host.how == Settle::Vertex && same_point(st.at, host.at));
	// a body that sank 0.3 m into the landing: the same floor
	const Settled sunk =
	    respawn_stand(Point{on_edge.x, 2.2f + kOrderLift, on_edge.z}, s.ground(), s.centre(), kCell, kOrderLift);
	CHECK(sunk.how == Settle::Vertex && std::fabs(sunk.at.y - (2.5f + kOrderLift)) < 1e-4f);
}

TEST(respawn_stand_a_server_point_on_a_stair_keeps_the_stair)
{
	// Half way up a flight whose cell holds only the hall's vertex 1.6 m down: before, he came back under the stairs. Now on
	// the flight's vertex next to the point, a step up or down.
	const Storeys s = stair_over_hall();
	const Point on_flight{Storeys::mid(13) + 0.1f, 1.6f, Storeys::mid(10) + 0.1f};
	const Settled st =
	    respawn_stand(Point{on_flight.x, on_flight.y + kOrderLift, on_flight.z}, s.ground(), s.centre(), kCell, kOrderLift);
	CHECK(st.how == Settle::Vertex);
	REQUIRE(st.vertex < s.vertices.size());
	const Storeys::Vertex& v = s.vertices[st.vertex];
	CHECK(v.j == 10 && (v.i == 12 || v.i == 14) && v.y > 1.f);
	CHECK(same_point(st.at, Point{Storeys::mid(v.i), v.y + kOrderLift, Storeys::mid(v.j)}));
	// low on the flight (its cell has no stair vertex either) the hall 0.4 m down is the ground: a start 0.2 m over it clears
	// the first step
	const Point low{Storeys::mid(10) + 0.1f, 0.4f, Storeys::mid(10) + 0.1f};
	const Settled first = respawn_stand(Point{low.x, low.y + kOrderLift, low.z}, s.ground(), s.centre(), kCell, kOrderLift);
	CHECK(first.how == Settle::Ground && same_point(first.at, Point{low.x, 0.f + kOrderLift, low.z}));
}

TEST(respawn_stand_a_point_on_the_lower_floor_stays_there)
{
	// The hall beside and under the landing: its points stay in the hall. Also one 0.9 m over the hall's floor (a table, more
	// than a floor's step over it): the cells around hold the hall at his height, the landing is no nearer.
	const Storeys s = two_storeys();
	for (int i : {10, 12})
	{
		const Point hall{Storeys::mid(i) + 0.1f, 0.05f, Storeys::mid(10) + 0.1f};
		const Settled st =
		    respawn_stand(Point{hall.x, hall.y + kOrderLift, hall.z}, s.ground(), s.centre(), kCell, kOrderLift);
		CHECK(st.how == Settle::Ground && same_point(st.at, Point{hall.x, 0.f + kOrderLift, hall.z}));
	}
	const Point table{Storeys::mid(10) + 0.1f, 0.9f, Storeys::mid(10) + 0.1f};
	const Settled on_table =
	    respawn_stand(Point{table.x, table.y + kOrderLift, table.z}, s.ground(), s.centre(), kCell, kOrderLift);
	CHECK(on_table.how == Settle::Ground && same_point(on_table.at, Point{table.x, 0.f + kOrderLift, table.z}));
}

TEST(respawn_stand_keeps_every_point_the_co_op_host_settled)
{
	// Co-op: the host picks the point on the same AI map (arrival::settle with the vertex the point was stored with, or none)
	// and lifts it. Whatever it picked, the owner stands up where he did before (the cells around not looked at), and on the
	// two-storey map exactly at the ordered point: the cells around count only when the ground under the point lies more than
	// a floor under it, which a settled point never has. Every stored point over both maps, with no vertex and with each
	// vertex within a cell of it as the stored one.
	int orders = 0, changed = 0, moved = 0;
	int kinds[3] = {0, 0, 0};
	for (int map = 0; map < 2; ++map)
	{
		const Storeys s = map == 0 ? two_storeys() : stair_over_hall();
		const Ground g = s.ground();
		const Centre c = s.centre();
		for (int i = 8; i <= 15; ++i)
			for (int j = 8; j <= 12; ++j)
				for (float off : {0.05f, 0.35f, 0.62f})
					for (int k = 0; k <= 17; ++k)
					{
						const Point stored{Storeys::mid(i) - 0.35f + off, -1.f + 0.3f * float(k), Storeys::mid(j) - 0.35f + off};
						std::vector<uint32_t> owns{0xffffffffu};
						for (int di = -1; di <= 1; ++di)
							for (int dj = -1; dj <= 1; ++dj)
							{
								const auto it = s.cells.find({i + di, j + dj});
								if (it != s.cells.end())
									owns.insert(owns.end(), it->second.begin(), it->second.end());
							}
						for (uint32_t own_id : owns)
						{
							const bool have = own_id != 0xffffffffu;
							const Point own = have ? s.centre_of(own_id) : Point{};
							const Settled host = coop::arrival::settle(stored, g, have ? &own : nullptr, own_id);
							Point ordered = host.at;
							ordered.y += kOrderLift;
							const Settled before = respawn_stand(ordered, g, Centre(), kCell, kOrderLift);
							const Settled after = respawn_stand(ordered, g, c, kCell, kOrderLift);
							++orders;
							++kinds[int(host.how)];
							if (after.how != before.how || after.vertex != before.vertex || !same_point(after.at, before.at))
								++changed;
							if (map == 0 && host.how != Settle::AsIs && !same_point(after.at, ordered))
								++moved;
						}
					}
	}
	CHECK(changed == 0);
	CHECK(moved == 0);
	CHECK(orders > 10000);
	CHECK(kinds[int(Settle::Ground)] > 0 && kinds[int(Settle::Vertex)] > 0 && kinds[int(Settle::AsIs)] > 0);
}

TEST(respawn_stand_floor_around_takes_the_vertex_nearest_his_height)
{
	// Around a point on the landing's edge: the hall's vertices 2.5 m under him and the landing's at his height.
	const Storeys s = two_storeys();
	Point own;
	uint32_t vertex = 0xffffffffu;
	CHECK(coop::arrival::floor_around(
	    Point{Storeys::mid(10) + 0.1f, 2.4f, Storeys::mid(10) + 0.1f}, kCell, s.ground(), s.centre(), own, vertex));
	REQUIRE(vertex < s.vertices.size());
	CHECK(s.vertices[vertex].y == 2.5f && s.vertices[vertex].i == 11);
	CHECK(same_point(own, s.centre_of(vertex)));
	// in the hall under the landing the hall's vertices are at his height
	CHECK(coop::arrival::floor_around(
	    Point{Storeys::mid(12) + 0.1f, 0.1f, Storeys::mid(10) + 0.1f}, kCell, s.ground(), s.centre(), own, vertex));
	CHECK(vertex < s.vertices.size() && s.vertices[vertex].y == 0.f);
}

TEST(respawn_stand_floor_around_without_an_ai_map_finds_nothing)
{
	// No probe, no centres, no cell size, or no vertex in the cells around (off the map): nothing found, nothing written.
	const Storeys s = two_storeys();
	Point own{1.f, 2.f, 3.f};
	uint32_t vertex = 0xffffffffu;
	const Point p{Storeys::mid(10) + 0.1f, 2.5f, Storeys::mid(10) + 0.1f};
	CHECK(!coop::arrival::floor_around(p, kCell, Ground(), s.centre(), own, vertex));
	CHECK(!coop::arrival::floor_around(p, kCell, s.ground(), Centre(), own, vertex));
	CHECK(!coop::arrival::floor_around(p, 0.f, s.ground(), s.centre(), own, vertex));
	CHECK(!coop::arrival::floor_around(Point{-50.f, 0.f, -50.f}, kCell, s.ground(), s.centre(), own, vertex));
	CHECK(vertex == 0xffffffffu && own.x == 1.f && own.y == 2.f && own.z == 3.f);
}

TEST(respawn_stand_is_wired_on_the_owners_machine)
{
	// The owner's survival puts the ordered point on its own AI map (coop_ground.h ground::under, and the vertices around it
	// by ground::centre and the map's cell size) before the actor is moved there; the new-life path, which returns from the
	// same function, uses the same point.
	const std::string survival = survival_source("coop_survival.cpp");
	CHECK(survival.find("#include \"coop_ground.h\"") != std::string::npos);
	const std::string finish = survival_function(survival, "void finish_respawn(CActor* a, u64 t)");
	const size_t stand = finish.find("death::respawn_stand(");
	const size_t moved = finish.find("ForceTransform(");
	const size_t fresh = finish.find("finish_new_life(");
	REQUIRE(stand != std::string::npos);
	REQUIRE(moved != std::string::npos && fresh != std::string::npos);
	CHECK(finish.find("&ground::under", stand) != std::string::npos);
	CHECK(finish.find("&ground::centre", stand) != std::string::npos);
	CHECK(finish.find("ground::cell_size()", stand) != std::string::npos);
	CHECK(finish.find("kRespawnLift", stand) != std::string::npos);
	CHECK(stand < moved && moved < fresh);
	const size_t put = finish.find("g_me.respawn_pos.set(", stand);
	CHECK(put != std::string::npos && put < moved);
	// the log tells a point put on his floor's vertex apart from one put on the ground under it
	CHECK(finish.find("arrival::Settle::Vertex", stand) != std::string::npos);
	// the AI map's side: a vertex's centre (CLevelGraph::vertex_position) and the size of its cell
	const std::string ground = survival_source("coop_ground.h");
	const size_t centre = ground.find("inline bool centre(");
	REQUIRE(centre != std::string::npos);
	CHECK(ground.find("vertex_position(", centre) != std::string::npos);
	const size_t cell = ground.find("inline float cell_size(");
	REQUIRE(cell != std::string::npos);
	CHECK(ground.find("header().cell_size()", cell) != std::string::npos);
}
