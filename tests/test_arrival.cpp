// Anomaly Coop unit tests: where a client's character stands and how healthy it is when it arrives on a new level
// (coop_arrival.h).
// Live report 2026-11-07 (owner, a client of a G.A.M.M.A. session): "he walked through a level changer with the group, lost
// health and his leg broke". Two co-op causes, both absent in single player:
//  - the host puts each moving client's character 1.5 m beside the level changer's point at the point's height
//    (coop_join.cpp host_place_movers): the host still stands on the old level and has no ground of the new one. On a slope
//    or at a wall the client's actor spawns in the air (a fall) or under the ground (it drops through the level);
//  - the client's actor spawned with the health of its NPC proxy on the host (an unharmable stalker: 1.0) and only after
//    going live was set to the player's own health (coop_equip.cpp client_restore_vitals): a drop of up to 0.95 in one
//    frame, which GAMMA's Body Health System books as a hit on a random body part (a leg breaks at 5 points).
#include "test_util.h"

#include "coop_arrival.h"

#include <cmath>
#include <fstream>
#include <iterator>
#include <map>
#include <string>
#include <utility>
#include <vector>

using namespace coop;
using namespace coop::arrival;

namespace
{
// A level graph for the rule: ground by 1.5 m cell, missing cells are off the AI map.
struct FakeGround
{
	std::map<std::pair<int, int>, float> cells;
	void set(float x, float z, float y) { cells[key(x, z)] = y; }
	static std::pair<int, int> key(float x, float z)
	{
		return {int(std::floor(x / 0.7f)), int(std::floor(z / 0.7f))};
	}
	Ground fn() const
	{
		return [this](float x, float probe_y, float z, float& ground_y, uint32_t& vertex)
		{
			const auto it = cells.find(key(x, z));
			if (it == cells.end() || it->second > probe_y)
				return false;
			ground_y = it->second;
			vertex = uint32_t(it->first.first * 1000 + it->first.second + 500000);
			return true;
		};
	}
};

bool near(float a, float b) { return std::fabs(a - b) < 1e-3f; }
} // namespace

TEST(arrival_flat_ground_puts_the_character_on_it)
{
	FakeGround g;
	g.set(101.5f, 50.f, 10.f);
	g.set(100.f, 50.f, 10.f);
	const Point own{101.5f, 10.f, 50.f};
	const Point anchor{100.f, 10.f, 50.f};
	const Placed p = place(own, anchor, g.fn());
	CHECK(p.how == How::Snapped);
	CHECK(near(p.at.x, 101.5f) && near(p.at.z, 50.f));
	CHECK(near(p.at.y, 10.f + kLift));
	CHECK(near(p.ground_y, 10.f));
}

TEST(arrival_downhill_offset_no_longer_spawns_in_the_air)
{
	// The level changer's point is on a slope; 1.5 m to the side the ground is 2.4 m lower: before, a 2.4 m fall.
	FakeGround g;
	g.set(100.f, 50.f, 10.f);
	g.set(101.5f, 50.f, 7.6f);
	const Placed p = place(Point{101.5f, 10.f, 50.f}, Point{100.f, 10.f, 50.f}, g.fn());
	CHECK(p.how == How::Snapped);
	CHECK(near(p.at.y, 7.6f + kLift));
	CHECK(near(p.drop, 2.4f)); // what the old placement would have dropped him
}

TEST(arrival_uphill_offset_no_longer_spawns_under_the_ground)
{
	// 1.2 m higher ground beside the point: before, the actor's feet were 1.2 m inside the hill and he fell through it.
	FakeGround g;
	g.set(100.f, 50.f, 10.f);
	g.set(101.5f, 50.f, 11.2f);
	const Placed p = place(Point{101.5f, 10.f, 50.f}, Point{100.f, 10.f, 50.f}, g.fn());
	CHECK(p.how == How::Snapped);
	CHECK(near(p.at.y, 11.2f + kLift));
	CHECK(near(p.drop, -1.2f));
}

TEST(arrival_offset_off_the_map_moves_next_to_the_point)
{
	// Beside the point is a wall or a cliff (no AI vertex there, or the ground far below): another place around the point.
	FakeGround g;
	g.set(100.f, 50.f, 10.f);
	g.set(100.f, 51.5f, 10.1f); // the second place of the ring (0, +1.5)
	g.set(101.5f, 50.f, 2.f); // 8 m below: the foot of a cliff, not the place
	const Placed p = place(Point{101.5f, 10.f, 50.f}, Point{100.f, 10.f, 50.f}, g.fn());
	CHECK(p.how == How::Moved);
	CHECK(near(p.at.x, 100.f) && near(p.at.z, 51.5f));
	CHECK(near(p.at.y, 10.1f + kLift));
}

TEST(arrival_falls_back_to_the_point_itself)
{
	FakeGround g;
	g.set(100.f, 50.f, 10.f); // only the level changer's own point has ground
	const Placed p = place(Point{101.5f, 10.f, 50.f}, Point{100.f, 10.f, 50.f}, g.fn());
	CHECK(p.how == How::Moved);
	CHECK(near(p.at.x, 100.f) && near(p.at.z, 50.f));
	CHECK(near(p.at.y, 10.f + kLift));
}

TEST(arrival_without_any_ground_keeps_the_point)
{
	FakeGround g;
	const Placed p = place(Point{101.5f, 10.f, 50.f}, Point{100.f, 10.f, 50.f}, g.fn());
	CHECK(p.how == How::NoGround);
	CHECK(near(p.at.x, 101.5f) && near(p.at.y, 10.f) && near(p.at.z, 50.f));
}

TEST(arrival_basement_under_the_road_is_not_the_place)
{
	// The only vertex in the column is 5 m lower (a cellar under the road): the ring around the point is tried instead.
	FakeGround g;
	g.set(100.f, 50.f, 10.f);
	g.set(101.5f, 50.f, 5.f);
	const Placed p = place(Point{101.5f, 10.f, 50.f}, Point{100.f, 10.f, 50.f}, g.fn());
	CHECK(p.how == How::Moved);
	CHECK(near(p.at.y, 10.f + kLift));
}

TEST(arrival_vitals_line_gives_the_players_own_health)
{
	float v[kVitalsCount] = {};
	CHECK(parse_vitals("[coop]\nkey = abc\nvitals = 0.420,0.800,0.100,1.000,0.900,0.000\n", v));
	CHECK(near(v[0], 0.42f) && near(v[1], 0.8f) && near(v[2], 0.1f) && near(v[5], 0.f));
	CHECK(!parse_vitals("[coop]\nkey = abc\n", v));
	CHECK(!parse_vitals(nullptr, v));
	CHECK(!parse_vitals("vitals = 0.5,0.5", v));
}

TEST(arrival_actor_spawns_with_his_own_health_not_the_proxys)
{
	// RED before the fix: the role swap gave the actor the proxy's 1.0, the restore after going live took it to 0.3 in a frame.
	CHECK(near(spawn_health("[coop]\nvitals = 0.300,1.000,0.000,1.000,1.000,0.000\n", 1.f), 0.3f));
	CHECK(near(spawn_health("[coop]\nnick = a\n", 0.77f), 0.77f)); // a new character: the proxy's, as before
	CHECK(near(spawn_health("[coop]\nvitals = 0.010,1,0,1,1,0\n", 1.f), kMinSpawnHealth)); // same floor as the restore
	CHECK(near(spawn_health("[coop]\nvitals = 7,1,0,1,1,0\n", 1.f), 1.f));
	CHECK(near(spawn_health("[coop]\nvitals = nan,1,0,1,1,0\n", 0.6f), 0.6f));
}

TEST(arrival_marker_is_set_read_and_cleared)
{
	std::string text = "[coop]\nkey = k\nvitals = 0.5,1,0,1,1,0\n";
	CHECK(!placed_by_host(text));
	mark_placed(text, Point{7.f, 1.f, 225.f});
	CHECK(placed_by_host(text));
	Point at;
	CHECK(placed_at(text, at) && near(at.x, 7.f) && near(at.y, 1.f) && near(at.z, 225.f));
	CHECK(text.find("vitals = 0.5") != std::string::npos);
	clear_placed(text);
	CHECK(!placed_by_host(text));
	CHECK(!placed_at(text, at));
	CHECK(text.find("key = k") != std::string::npos);
}

// B1001 ("the guest lands inside a closed van" after the Bar - Garbage shortcut of lc_custom): the mod's trip takes its
// vertex with level.vertex_id on Bar, the level it leaves; the host gives that number to the guest's character with a point
// 1.5 m beside the group's point. Where that point has no ground (a van), the ring went around the centre of that vertex on
// Garbage's AI map (another place of the map), or around his own point when the number is no vertex there, and with no
// ground anywhere around it he stayed in the van. The ring goes around the group's point of arrival the host marked.
TEST(arrival_ring_goes_around_the_marked_point_of_arrival_not_a_vertex_of_another_map)
{
	FakeGround g;
	g.set(7.f, 225.f, 1.f); // the group's point: the host stands there
	g.set(7.f, 226.5f, 1.1f); // a free place of the ring around it
	// the guest's own point (8.5, 225) is inside the van: no ground; the vertex he was given is the centre of another place
	const Point own{8.5f, 1.f, 225.f};
	const Point vertex_far{-120.f, 3.f, -40.f};
	g.set(-120.f, -40.f, 3.f);
	std::string ini = "[coop]\nkey = k\n";
	mark_placed(ini, Point{7.f, 1.f, 225.f});
	const Point anchor = anchor_of(ini, own, &vertex_far);
	CHECK(near(anchor.x, 7.f) && near(anchor.z, 225.f));
	const Placed p = place(own, anchor, g.fn());
	CHECK(p.how == How::Moved);
	CHECK(near(p.at.x, 7.f) && near(p.at.z, 226.5f));
	// the same with a number that is no vertex on this map: not his own point in the van
	const Placed q = place(own, anchor_of(ini, own, nullptr), g.fn());
	CHECK(q.how == How::Moved && !(near(q.at.x, 8.5f) && near(q.at.z, 225.f)));
}

TEST(arrival_a_mark_without_its_point_keeps_the_vertex_then_his_own_point)
{
	const Point own{8.5f, 1.f, 225.f};
	const Point vertex_at{7.f, 1.f, 225.f};
	std::string ini = "[coop]\nplaced = 1\n";
	Point a = anchor_of(ini, own, &vertex_at);
	CHECK(near(a.x, 7.f) && near(a.z, 225.f));
	a = anchor_of(ini, own, nullptr);
	CHECK(near(a.x, 8.5f) && near(a.z, 225.f));
	ini = "[coop]\nplaced = 1\nplaced_at = nan,1,2\n";
	a = anchor_of(ini, own, &vertex_at);
	CHECK(near(a.x, 7.f)); // a point that does not read is no point
}

// B2044 ("after a transition the player looks at the way back"): a teleport moves only the place, and the guest's actor took
// his view from the character's o_torso, the way he faced on the old level. He gets the exit's angles as the stock actor does.
TEST(arrival_a_moved_character_faces_as_the_stock_actor_does)
{
	const Facing f = facing(Point{0.1f, 2.5f, 0.f});
	CHECK(near(f.angles.x, 0.1f) && near(f.angles.y, 2.5f) && near(f.angles.z, 0.f));
	CHECK(near(f.torso_yaw, 2.5f) && near(f.torso_pitch, 0.1f) && near(f.torso_roll, 0.f));
	CHECK(near(f.model, 2.5f));
}

TEST(arrival_journal_tells_where_the_health_went)
{
	Journal j;
	Vitals4 before;
	before.health = 0.6f;
	before.bleeding = 0.f;
	before.radiation = 0.1f;
	before.satiety = 0.7f;
	j.begin("group exit", "l02_garbage", before, 1000);
	CHECK(j.active());
	j.apply("swap", 1.f, 0.6f); // the spawn health
	j.frame(0.6f, 2000);
	j.place("snapped [1.0 2.0 3.0] ground 1.8");
	j.hit("fall", 0.3f, "self", 0, false);
	j.frame(0.45f, 2100); // the hit took 0.15
	j.frame(0.44f, 2200); // the condition's own update (bleeding): -0.01
	j.hit("wound", 0.1f, "dog_strong", 12, true); // behind the held screen: dropped
	j.frame(0.44f, 2300);
	j.arrived(2300);
	CHECK(!j.due(2300 + kWindowMs - 1));
	CHECK(j.due(2300 + kWindowMs));
	Vitals4 after;
	after.health = 0.44f;
	after.bleeding = 0.02f;
	after.radiation = 0.1f;
	after.satiety = 0.69f;
	const std::string line = j.finish(after);
	CHECK(!j.active());
	CHECK(line.find("group exit") != std::string::npos);
	CHECK(line.find("l02_garbage") != std::string::npos);
	CHECK(line.find("before hp 0.600") != std::string::npos);
	CHECK(line.find("after hp 0.440") != std::string::npos);
	CHECK(line.find("hits -0.150") != std::string::npos);
	CHECK(line.find("own -0.010") != std::string::npos);
	CHECK(line.find("coop 0.000") != std::string::npos); // the swap happened before the first frame: no jump
	CHECK(line.find("fall 0.300 by self bone 0") != std::string::npos);
	CHECK(line.find("1 dropped") != std::string::npos);
	CHECK(line.find("snapped") != std::string::npos);
}

TEST(arrival_journal_books_a_coop_apply_after_spawn)
{
	// The old order: spawned at 1.0, set to 0.3 after going live. The jump is booked to the co-op apply, not to hits.
	Journal j;
	Vitals4 before;
	before.health = 0.3f;
	j.begin("group exit", "l03_agroprom", before, 0);
	j.frame(1.f, 10);
	j.apply("restore", 1.f, 0.3f);
	j.frame(0.3f, 20);
	j.arrived(20);
	Vitals4 after;
	after.health = 0.3f;
	const std::string line = j.finish(after);
	CHECK(line.find("coop -0.700") != std::string::npos);
	CHECK(line.find("hits 0.000") != std::string::npos);
	CHECK(line.find("restore 1.000->0.300") != std::string::npos);
}

TEST(arrival_journal_keeps_its_notes_bounded)
{
	Journal j;
	j.begin("join", "x", Vitals4(), 0);
	for (int i = 0; i < 100; ++i)
		j.hit("wound", 0.01f, "rat", 1, false);
	j.arrived(0);
	const std::string line = j.finish(Vitals4());
	CHECK(line.size() < 1200);
	CHECK(line.find("+") != std::string::npos); // "... +N more"
}

// ---------------------------------------------------------------- round 2: the host's wounds (live 2026-11-07, cause 4)
// The actor's client data in the save is the host's, wounds included. client_restore_vitals cleared them only when the
// player's own bleeding was zero: a bleeding client went on bleeding with the HOST's wounds after every level change.
namespace
{
// engine/src/xrGame/coop/<name>, next to this source file (tests\ -> ..\engine\src\xrGame\coop)
std::string arrival_coop_source(const char* name)
{
	std::string here = __FILE__;
	const size_t slash = here.find_last_of("\\/");
	here.resize(slash == std::string::npos ? 0 : slash);
	std::ifstream f(here + "/../engine/src/xrGame/coop/" + name, std::ios::binary);
	return std::string((std::istreambuf_iterator<char>(f)), std::istreambuf_iterator<char>());
}

std::string arrival_body_of(const std::string& src, const std::string& head)
{
	for (size_t at = src.find(head); at != std::string::npos; at = src.find(head, at + 1))
	{
		const size_t close = src.find(')', at);
		const size_t next = close == std::string::npos ? std::string::npos : src.find_first_not_of(" \t\r\n", close + 1);
		if (next == std::string::npos || src[next] != '{')
			continue; // a declaration
		const size_t end = src.find("\n}", at);
		return src.substr(at, end == std::string::npos ? std::string::npos : end - at);
	}
	return std::string();
}
} // namespace

TEST(arrival_own_bleeding_becomes_one_wound_of_its_size)
{
	// BleedingSpeed = sum of the wounds' sizes * bleed_speed_k (CEntityCondition::BleedingSpeed)
	CHECK(near(restore_wounds(0.f, 1.f), 0.f)); // not bleeding: no wound at all
	CHECK(near(restore_wounds(0.3f, 1.f), 0.3f));
	CHECK(near(restore_wounds(0.3f, 0.5f), 0.6f));
	CHECK(near(restore_wounds(50.f, 1.f), kWoundMax)); // CWound::AddHit clamps there anyway
	CHECK(near(restore_wounds(-1.f, 1.f), 0.f));
	CHECK(near(restore_wounds(std::nanf(""), 1.f), 0.f));
	CHECK(near(restore_wounds(0.3f, 0.f), 0.f)); // no coefficient measured: nothing made up
}

TEST(arrival_restore_vitals_always_drops_the_hosts_wounds)
{
	const std::string body = arrival_body_of(arrival_coop_source("coop_equip.cpp"), "void client_restore_vitals(");
	REQUIRE(!body.empty());
	CHECK(body.find("if (v.bleeding <= 0.f)") == std::string::npos); // the old condition kept the host's wounds
	const size_t clear = body.find("c.ClearWounds();\r\n\tconst float wound = arrival::restore_wounds(");
	const size_t clear_lf = body.find("c.ClearWounds();\n\tconst float wound = arrival::restore_wounds(");
	CHECK(clear != std::string::npos || clear_lf != std::string::npos); // always cleared, then his own bleeding
	CHECK(body.find("AddWound(") != std::string::npos);
}

// ---------------------------------------------------------------- a respawn point on the ground
// Agroprom underground: a player who gave up at the foot of the spiral stairs came back from his checkpoint under the map.
// Only arrival records were put on the AI map's ground; a checkpoint keeps where the actor stood, the body where it lies, and
// on a level with floors above each other such a point can lie under the floor it belongs to.

namespace
{
// A level graph with floors above each other: per 0.7 m cell the heights of its vertices. The probe answers as
// CLevelGraph::vertex_id does: the nearest vertex at or below the probe's height, else the nearest one above it.
struct Floors
{
	std::map<std::pair<int, int>, std::vector<float>> cells;
	void add(float x, float z, float y) { cells[FakeGround::key(x, z)].push_back(y); }
	Ground fn() const
	{
		return [this](float x, float probe_y, float z, float& ground_y, uint32_t& vertex)
		{
			const auto it = cells.find(FakeGround::key(x, z));
			if (it == cells.end() || it->second.empty())
				return false;
			bool below = false, above = false;
			float best_below = 0.f, best_above = 0.f;
			for (float y : it->second)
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
			vertex = uint32_t(it->first.first * 1000 + it->first.second + 500000) + uint32_t(ground_y * 10.f);
			return true;
		};
	}
};
} // namespace

TEST(arrival_settle_story_record_under_its_floor_comes_back_on_its_vertex)
{
	// A story record 5 m below the plane of its own vertex (nothing of the floor within the band under it): before, the
	// respawn used the stored point as it was and he came back under the map.
	Floors f;
	f.add(10.f, 20.f, 0.f);
	const Point stored{10.f, -5.f, 20.f};
	const Point own{10.1f, 0.f, 20.1f};
	const Settled s = settle(stored, f.fn(), &own, 777);
	CHECK(s.how == Settle::Vertex);
	CHECK(near(s.at.x, 10.1f) && near(s.at.y, 0.f) && near(s.at.z, 20.1f));
	CHECK(s.vertex == 777);
}

TEST(arrival_settle_a_point_sunk_into_the_floor_goes_on_that_floor)
{
	Floors f;
	f.add(10.f, 20.f, 0.f);
	const Settled s = settle(Point{10.f, -1.f, 20.f}, f.fn(), nullptr, 0xffffffffu); // a body 1 m into the floor
	CHECK(s.how == Settle::Ground);
	CHECK(near(s.at.x, 10.f) && near(s.at.y, 0.f) && near(s.at.z, 20.f));
}

TEST(arrival_settle_keeps_the_floor_he_stood_on)
{
	// The stairs' upper landing 4 m over the floor of the hall: a record taken on the landing stays on the landing.
	Floors f;
	f.add(10.f, 20.f, 0.f);
	f.add(10.f, 20.f, 4.f);
	const Settled up = settle(Point{10.f, 4.3f, 20.f}, f.fn(), nullptr, 0xffffffffu);
	CHECK(up.how == Settle::Ground && near(up.at.y, 4.f));
	const Settled down = settle(Point{10.f, 0.2f, 20.f}, f.fn(), nullptr, 0xffffffffu);
	CHECK(down.how == Settle::Ground && near(down.at.y, 0.f));
}

TEST(arrival_settle_a_point_in_the_air_comes_down_within_the_band)
{
	Floors f;
	f.add(10.f, 20.f, 0.f);
	const Settled s = settle(Point{10.f, 2.5f, 20.f}, f.fn(), nullptr, 0xffffffffu);
	CHECK(s.how == Settle::Ground && near(s.at.y, 0.f));
}

TEST(arrival_settle_without_ground_or_vertex_keeps_the_point)
{
	// No AI map here (another level's point) or nothing under it and no vertex stored: nothing is made up.
	Floors f;
	const Settled none = settle(Point{10.f, -5.f, 20.f}, f.fn(), nullptr, 0xffffffffu);
	CHECK(none.how == Settle::AsIs);
	CHECK(near(none.at.x, 10.f) && near(none.at.y, -5.f) && near(none.at.z, 20.f));
	const Settled no_map = settle(Point{10.f, -5.f, 20.f}, Ground(), nullptr, 0xffffffffu);
	CHECK(no_map.how == Settle::AsIs && near(no_map.at.y, -5.f));
}

TEST(arrival_settle_far_off_floor_is_not_the_ground)
{
	// The only vertex of the column is a cellar 6 m under the point: not his floor, his own vertex instead.
	Floors f;
	f.add(10.f, 20.f, -6.f);
	const Point own{12.f, 0.f, 20.f};
	const Settled s = settle(Point{10.f, 0.1f, 20.f}, f.fn(), &own, 5);
	CHECK(s.how == Settle::Vertex && near(s.at.x, 12.f) && near(s.at.y, 0.f));
}

// A checkpoint on an upper storey, a landing or a stair whose own floor has no vertex in the point's cell: the probe finds the
// floor below in that cell, within the band. The vertex the point was stored with is on his floor: he comes back there, not
// on the floor below (in another room, under the stairs).
TEST(arrival_settle_a_landing_without_a_vertex_in_its_cell_keeps_his_floor)
{
	Floors f;
	f.add(10.f, 20.f, 0.f); // the hall under the landing, 2.5 m down, in the point's cell
	f.add(10.8f, 20.f, 2.5f); // the landing's vertex, one cell over
	const Point own{10.85f, 2.5f, 20.05f};
	const Settled s = settle(Point{10.f, 2.5f, 20.f}, f.fn(), &own, 4321);
	CHECK(s.how == Settle::Vertex);
	CHECK(near(s.at.x, 10.85f) && near(s.at.y, 2.5f) && near(s.at.z, 20.05f));
	CHECK(s.vertex == 4321);
	// a body that sank 0.3 m into that landing: the same
	const Settled sunk = settle(Point{10.f, 2.2f, 20.f}, f.fn(), &own, 4321);
	CHECK(sunk.how == Settle::Vertex && near(sunk.at.y, 2.5f));
}

TEST(arrival_settle_a_stair_without_a_vertex_in_its_cell_keeps_the_stair)
{
	// Half way up a stair (its cell has no stair vertex): the hall 1.6 m down is not his ground, the stair's vertex next to it
	// (0.2 m under the point) is. Low on the stair the hall is the ground (a start 0.2 m over it clears the first step).
	Floors f;
	f.add(10.f, 20.f, 0.f);
	const Point stair{10.75f, 1.4f, 20.f};
	const Settled mid = settle(Point{10.f, 1.6f, 20.f}, f.fn(), &stair, 99);
	CHECK(mid.how == Settle::Vertex && near(mid.at.y, 1.4f) && near(mid.at.x, 10.75f));
	const Point low_stair{10.75f, 0.2f, 20.f};
	const Settled low = settle(Point{10.f, 0.3f, 20.f}, f.fn(), &low_stair, 99);
	CHECK(low.how == Settle::Ground && near(low.at.x, 10.f) && near(low.at.y, 0.f));
}

TEST(arrival_settle_his_vertex_on_the_same_floor_leaves_the_ground_under_the_point)
{
	// A checkpoint taken on a crate 1.2 m over the hall, his vertex on the hall floor beside it: the ground under the point,
	// where he stood (no move across the room to the vertex).
	Floors f;
	f.add(10.f, 20.f, 0.f);
	const Point own{12.f, 0.05f, 21.f};
	const Settled s = settle(Point{10.f, 1.2f, 20.f}, f.fn(), &own, 7);
	CHECK(s.how == Settle::Ground && near(s.at.x, 10.f) && near(s.at.y, 0.f) && near(s.at.z, 20.f));
}

TEST(arrival_settle_a_point_that_was_fine_moves_only_down_to_its_plane)
{
	// A checkpoint on the tread of a stair, 0.12 m over the plane of the stair's vertex in its cell (a vertex plane runs
	// through the steps: a tread lies at most half a rise over it). It stays where it is across, its height is the plane's;
	// the respawn's lift (0.2 m) starts the feet over the tread.
	Floors f;
	f.add(10.f, 20.f, 1.f);
	const Point own{10.1f, 1.f, 20.1f};
	const Settled s = settle(Point{10.f, 1.12f, 20.f}, f.fn(), &own, 11);
	CHECK(s.how == Settle::Ground);
	CHECK(near(s.at.x, 10.f) && near(s.at.z, 20.f) && near(s.at.y, 1.f));
	CHECK(1.12f - s.at.y < kLift);
}

// ---------------------------------------------------------------- the guard of an arrival
// Clients load 20-30 s and the running world let mutants kill them before they had control. From his WorldLoaded his
// character is online on the level; until his own game runs (the catch-up of the join may stall it) nothing may hurt it.

namespace
{
const float kHere[3] = {100.f, 5.f, 50.f};
}

TEST(arrival_guard_drops_hits_before_his_game_runs)
{
	Guard g;
	g.begin(10000);
	CHECK(g.active());
	CHECK(g.protects(10000)); // the moment his character goes online
	CHECK(g.protects(14000)); // no report yet: his game has not run a frame since
	g.report(14500, kHere);
	CHECK(g.protects(14600));
	CHECK(g.end() == GuardEnd::None);
}

TEST(arrival_guard_ends_after_his_game_ran_steadily)
{
	Guard g;
	g.begin(10000);
	for (uint64_t t = 12000; t <= 12000 + kGuardGraceMs; t += 50)
	{
		CHECK(g.protects(t));
		g.report(t, kHere);
	}
	CHECK(!g.protects(12000 + kGuardGraceMs + 10)); // 3 s of his game: he sees where he is and can act
	CHECK(g.end() == GuardEnd::Steady);
	CHECK(!g.active());
}

TEST(arrival_guard_a_stall_of_his_game_starts_the_count_again)
{
	// His first frames, then the catch-up of the join stalls his game for 4 s: the 3 s count from the end of the stall.
	Guard g;
	g.begin(10000);
	g.report(10100, kHere);
	g.report(10150, kHere);
	g.report(10150 + 4000, kHere); // the stall
	for (uint64_t t = 14200; t < 14150 + kGuardGraceMs; t += 50)
		g.report(t, kHere);
	CHECK(g.protects(14150 + kGuardGraceMs - 1));
	g.report(14150 + kGuardGraceMs, kHere);
	CHECK(!g.protects(14150 + kGuardGraceMs));
	CHECK(g.end() == GuardEnd::Steady);
}

TEST(arrival_guard_ends_when_he_walks_off)
{
	Guard g;
	g.begin(10000);
	g.report(10100, kHere);
	const float step[3] = {kHere[0] + 1.f, kHere[1] - 3.f, kHere[2]}; // a fall of 3 m and a step: still where he arrived
	g.report(10200, step);
	CHECK(g.protects(10250));
	const float walked[3] = {kHere[0] + kGuardMoveM, kHere[1], kHere[2] + 0.5f};
	g.report(10300, walked);
	CHECK(!g.protects(10300));
	CHECK(g.end() == GuardEnd::Moved);
}

TEST(arrival_guard_ends_when_he_hits_something)
{
	Guard g;
	g.begin(10000);
	g.report(10100, kHere);
	g.acted();
	CHECK(!g.protects(10150));
	CHECK(g.end() == GuardEnd::Acted);
}

TEST(arrival_guard_never_lasts_longer_than_its_limit)
{
	// A machine that never reports (hung, or a cheat that stops its reports) is guarded kGuardMaxMs at most.
	Guard g;
	g.begin(10000);
	CHECK(g.protects(10000 + kGuardMaxMs - 1));
	CHECK(!g.protects(10000 + kGuardMaxMs));
	CHECK(g.end() == GuardEnd::Limit);
}

TEST(arrival_guard_ignores_reports_from_before_his_arrival)
{
	// The last reports of the level he left are older than his WorldLoaded: they say nothing of the new one.
	Guard g;
	g.begin(10000);
	for (uint64_t t = 5000; t < 9000; t += 50)
		g.report(t, kHere);
	CHECK(g.protects(10010));
	const float far_away[3] = {kHere[0] + 50.f, kHere[1], kHere[2]};
	g.report(10100, kHere);
	g.report(9990, far_away); // reordered, older than his arrival
	CHECK(g.protects(10200));
}

TEST(arrival_guard_not_begun_protects_nothing)
{
	Guard g;
	CHECK(!g.active());
	CHECK(!g.protects(12345));
	g.report(12345, kHere);
	g.acted();
	CHECK(!g.protects(12346));
	CHECK(g.end() == GuardEnd::None);
}
