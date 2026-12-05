// Anomaly Coop unit tests: the looping path of a moving zone across machines (xrCoop/coop_loop_path_rules.h: every machine
// rolled its own Ghost path of Dynamic Anomalies Overhaul and stepped it by its own frame time). The rule the tests run under
// is the one the DAO adapter registers (gamedata/scripts/coop_mods_dao_fx.script): the engine holds no number of the mod.
#include "test_util.h"

#include "coop_loop_path_rules.h"

#include <cmath>
#include <cstring>
#include <fstream>
#include <iterator>
#include <limits>
#include <string>
#include <vector>

using namespace coop::looppath;
using coop::Reader;
using coop::Writer;

namespace
{
// The Ghost's rule as the adapter registers it (drx_da_main: tick 22 ms, sin_lut's 0.0174533, max_offset_y 0.5,
// generate_distance() * 2.5 + 0.5, random_choice(1, 2, 3) and at most 4 for j, 10 m from the origin).
Rule ghost_rule()
{
	Rule r;
	r.tick_ms = 22;
	r.rad_per_degree = 0.0174533;
	r.max_step_y = 0.5f;
	r.min_amplitude = 0.5f;
	r.max_amplitude = 3.0f;
	r.max_i_step = 3;
	r.max_j_step = 4;
	r.reach = 10.f;
	return r;
}

// A path DAO can roll: random_choice(0, 45, 90, 135, 180), i_step 2 -> j_step random_choice(1, 3), two amplitudes
// random() * 2.5 + 0.5 with a sign.
Path ghost()
{
	Path p;
	p.id = 4242;
	p.section_hash = coop::fnv1a32("zone_mine_ghost");
	p.origin[0] = 120.5f;
	p.origin[1] = -3.25f;
	p.origin[2] = 77.f;
	p.i0 = 90;
	p.i_step = 2;
	p.j_step = 3;
	p.x_mod = 2.2f;
	p.z_mod = -1.4f;
	return p;
}

// The native suite can also check the engine call sites that it cannot link.
std::string engine_source(const char* name)
{
	const std::string here = __FILE__;
	const size_t slash = here.find_last_of("\\/");
	std::ifstream file(here.substr(0, slash) + "/../engine/src/xrGame/coop/" + name, std::ios::binary);
	return {std::istreambuf_iterator<char>(file), std::istreambuf_iterator<char>()};
}

// From `head` to the next "\n}" (the end of a top-level function); "" when `head` is missing.
std::string function_of(const std::string& source, const char* head)
{
	const size_t first = source.find(head);
	if (first == std::string::npos)
		return std::string();
	const size_t last = source.find("\n}", first);
	return last == std::string::npos ? std::string() : source.substr(first, last - first);
}

bool near(float a, float b) { return std::fabs(a - b) < 1e-4f; }

bool same_point(const Point& a, const Point& b) { return near(a.x, b.x) && near(a.y, b.y) && near(a.z, b.z); }

// Flat ground 0.1 m under the spawn point.
struct Flat
{
	int* calls;
	bool operator()(float, float y, float, float& out) const
	{
		++*calls;
		out = y - 0.1f;
		return true;
	}
};

// The stock step of drx_da_main (:2473-2475) after `frames` frames of `frame_ms`: i = floor(i + i_step * min(50, dt) / 22).
uint32_t stock_i(const Path& p, uint32_t frame_ms, uint32_t frames)
{
	double i = p.i0;
	const double delta = double(frame_ms < 50 ? frame_ms : 50) / 22.0;
	for (uint32_t f = 0; f < frames; ++f)
	{
		if (i >= 360.0)
			i = std::fmod(i, 360.0);
		i = std::floor(i + p.i_step * delta);
	}
	return uint32_t(std::fmod(i, 360.0));
}

std::string golden_hex(const uint8_t* p, size_t n)
{
	static const char digits[] = "0123456789abcdef";
	std::string s;
	for (size_t i = 0; i < n; ++i)
	{
		s += digits[p[i] >> 4];
		s += digits[p[i] & 15];
	}
	return s;
}

uint32_t float_bits(float f)
{
	uint32_t u = 0;
	std::memcpy(&u, &f, sizeof(u));
	return u;
}
} // namespace

TEST(zone_path_accepts_every_roll_of_dao)
{
	const Rule r = ghost_rule();
	const uint16_t starts[] = {0, 45, 90, 135, 180};
	const uint8_t i_steps[] = {1, 2, 3};
	const uint8_t j_steps[3][2] = {{2, 3}, {1, 3}, {2, 4}}; // :2417-2423
	for (uint16_t i0 : starts)
		for (int s = 0; s < 3; ++s)
			for (uint8_t j : j_steps[s])
				for (float m : {0.5f, 1.75f, 2.9999f, -0.5f, -3.f})
				{
					Path p = ghost();
					p.i0 = i0;
					p.i_step = i_steps[s];
					p.j_step = j;
					p.x_mod = m;
					p.z_mod = -m;
					CHECK(valid(p, r));
				}
}

TEST(zone_path_refuses_what_dao_cannot_roll)
{
	const Rule r = ghost_rule();
	const float nan = std::numeric_limits<float>::quiet_NaN();
	const float inf = std::numeric_limits<float>::infinity();
	Path p = ghost();
	p.i0 = 360;
	CHECK(!valid(p, r));
	p = ghost();
	p.i_step = 0;
	CHECK(!valid(p, r));
	p.i_step = 4;
	CHECK(!valid(p, r));
	p = ghost();
	p.j_step = 0;
	CHECK(!valid(p, r));
	p.j_step = 5;
	CHECK(!valid(p, r));
	for (float bad : {0.2f, 3.5f, -40.f, nan, inf})
	{
		p = ghost();
		p.x_mod = bad;
		CHECK(!valid(p, r));
		p = ghost();
		p.z_mod = bad;
		CHECK(!valid(p, r));
	}
	for (int k = 0; k < 3; ++k)
	{
		p = ghost();
		p.origin[k] = nan;
		CHECK(!valid(p, r));
		p.origin[k] = 2e6f;
		CHECK(!valid(p, r));
	}
}

TEST(zone_path_period_brings_both_angles_back)
{
	const Rule r = ghost_rule();
	struct Case
	{
		uint8_t i, j;
		uint32_t ticks;
	};
	const Case cases[] = {{1, 2, 360}, {1, 3, 360}, {2, 1, 360}, {2, 3, 360}, {3, 2, 360}, {3, 4, 360}, {2, 4, 180},
		{3, 3, 120}, {2, 2, 180}};
	for (const Case& c : cases)
	{
		Path p = ghost();
		p.i_step = c.i;
		p.j_step = c.j;
		CHECK_EQ(period_ticks(p), c.ticks);
		CHECK_EQ(period_ms(p, r), c.ticks * r.tick_ms);
		uint32_t i0 = 0, j0 = 0, i1 = 0, j1 = 0;
		angles(p, 0, i0, j0);
		angles(p, period_ticks(p), i1, j1);
		CHECK_EQ(i1, i0);
		CHECK_EQ(j1, j0);
		bool earlier = false; // no tick before the period is back at the start
		for (uint32_t t = 1; t < period_ticks(p); ++t)
		{
			angles(p, t, i1, j1);
			earlier = earlier || (i1 == i0 && j1 == j0);
		}
		CHECK(!earlier);
	}
}

TEST(zone_path_angles_and_sine_are_the_mods)
{
	const Rule r = ghost_rule();
	const Path p = ghost(); // i0 90, i_step 2, j_step 3
	uint32_t i = 0, j = 0;
	angles(p, 0, i, j);
	CHECK_EQ(i, 90u);
	CHECK_EQ(j, 0u);
	angles(p, 5, i, j);
	CHECK_EQ(i, 100u);
	CHECK_EQ(j, 15u);
	angles(p, 140, i, j); // past the full circle: wrapped like `i % full_circle`
	CHECK_EQ(i, 10u);
	CHECK_EQ(j, 60u);
	float x = 0.f, z = 0.f;
	xz_at(p, r, 140, x, z);
	CHECK(near(x, p.origin[0] + float(std::sin(10 * 0.0174533)) * p.x_mod));
	CHECK(near(z, p.origin[2] + float(std::sin(60 * 0.0174533)) * p.z_mod));
	// one tick is 22 ms (the mod's divisor, from its rule), the tick wraps at the period
	CHECK_EQ(tick_at(p, r, 0), 0u);
	CHECK_EQ(tick_at(p, r, 21), 0u);
	CHECK_EQ(tick_at(p, r, 22), 1u);
	CHECK_EQ(tick_at(p, r, uint64_t(period_ms(p, r)) * 1000 + 44), 2u);
	CHECK_EQ(phase_ms(p, r, uint64_t(period_ms(p, r)) * 7 + 100), 100u);
}

// The numbers are the rule's, not the engine's: another tick and another sine scale move the same path differently.
TEST(loop_path_runs_by_the_numbers_of_its_rule)
{
	Rule r = ghost_rule();
	r.tick_ms = 10;
	r.rad_per_degree = 3.14159265358979 / 180.0;
	r.max_step_y = 2.f;
	const Path p = ghost();
	CHECK_EQ(tick_at(p, r, 21), 2u);
	CHECK_EQ(period_ms(p, r), period_ticks(p) * 10u);
	float x = 0.f, z = 0.f;
	xz_at(p, r, 140, x, z);
	CHECK(near(x, p.origin[0] + float(std::sin(10 * (3.14159265358979 / 180.0))) * p.x_mod));
	// a 1 m step onto a roof: followed under this rule's 2 m, not under the Ghost's 0.5 m
	auto step = [&](float, float y, float, float& out) {
		out = y + 1.f;
		return true;
	};
	const std::vector<float> ys = heights(p, r, step);
	CHECK(near(ys[0], p.origin[1] + 1.f));
	const std::vector<float> ghost_ys = heights(p, ghost_rule(), step);
	CHECK(near(ghost_ys[0], p.origin[1]));
	Rule wide = ghost_rule();
	wide.max_i_step = 9;
	Path fast = ghost();
	fast.i_step = 9;
	CHECK(valid(fast, wide));
	CHECK(!valid(fast, ghost_rule()));
	float pos[3] = {p.origin[0] + 15.f, p.origin[1], p.origin[2]};
	wide.reach = 20.f;
	CHECK(same_zone(p.section_hash, p.section_hash, p.origin, pos, wide.reach));
	CHECK(!same_zone(p.section_hash, p.section_hash, p.origin, pos, ghost_rule().reach));
}

TEST(loop_path_rule_bounds)
{
	CHECK(rule_ok(ghost_rule()));
	const double nan = std::numeric_limits<double>::quiet_NaN();
	Rule r = ghost_rule();
	r.tick_ms = 0;
	CHECK(!rule_ok(r));
	r.tick_ms = kMaxTickMs + 1;
	CHECK(!rule_ok(r));
	r = ghost_rule();
	for (double bad : {0.0, -0.01, 0.5, nan})
	{
		r.rad_per_degree = bad;
		CHECK(!rule_ok(r));
	}
	r = ghost_rule();
	r.max_step_y = 0.f;
	CHECK(!rule_ok(r));
	r = ghost_rule();
	r.min_amplitude = 4.f; // above the most
	CHECK(!rule_ok(r));
	r = ghost_rule();
	r.min_amplitude = 0.f;
	CHECK(!rule_ok(r));
	r = ghost_rule();
	r.max_amplitude = kMaxAmplitudeBound * 2.f;
	CHECK(!rule_ok(r));
	r = ghost_rule();
	r.max_i_step = 0;
	CHECK(!rule_ok(r));
	r = ghost_rule();
	r.max_j_step = 0;
	CHECK(!rule_ok(r));
	r = ghost_rule();
	r.reach = 0.f;
	CHECK(!rule_ok(r));
	r.reach = float(nan);
	CHECK(!rule_ok(r));
}

// A section's rule is registered once on each machine; its script registers again at every game start.
TEST(loop_path_rules_one_per_section)
{
	Rules rules;
	const uint32_t ghost_hash = coop::fnv1a32("zone_mine_ghost");
	CHECK(rules.find(ghost_hash) == nullptr); // no rule: no path of that section runs
	CHECK(rules.add(ghost_hash, ghost_rule()) == Rules::Add::Added);
	CHECK(rules.add(ghost_hash, ghost_rule()) == Rules::Add::Same);
	Rule other = ghost_rule();
	other.tick_ms = 30;
	CHECK(rules.add(ghost_hash, other) == Rules::Add::Taken);
	REQUIRE(rules.find(ghost_hash) != nullptr);
	CHECK(same_rule(*rules.find(ghost_hash), ghost_rule()));
	Rule bad = ghost_rule();
	bad.tick_ms = 0;
	CHECK(rules.add(coop::fnv1a32("zone_mine_other"), bad) == Rules::Add::Bad);
	CHECK(rules.find(coop::fnv1a32("zone_mine_other")) == nullptr);
	CHECK_EQ(rules.size(), size_t(1));
	for (uint32_t k = 1; rules.size() < kMaxRules; ++k)
		REQUIRE(rules.add(ghost_hash + k, ghost_rule()) == Rules::Add::Added);
	CHECK(rules.add(ghost_hash + 1000, ghost_rule()) == Rules::Add::Full);
	for (Rules::Add a : {Rules::Add::Added, Rules::Add::Same, Rules::Add::Bad, Rules::Add::Taken, Rules::Add::Full})
		CHECK(std::string(add_text(a)) != "?");
	rules.clear();
	CHECK(rules.find(ghost_hash) == nullptr);
}

// "Participants get different trajectories": two viewers at 60 and 30 frames a second and the host at 144 put the zone at the
// same point at the same moment; the stock per-frame step does not.
TEST(zone_path_frame_rates_agree_where_the_stock_step_drifts)
{
	const Rule r = ghost_rule();
	const Path p = ghost();
	int calls = 0;
	const std::vector<float> ys = heights(p, r, Flat{&calls});
	for (uint64_t t = 0; t <= 60000; t += 528) // 528 ms: a frame of 16 ms and of 33 ms both end there
	{
		Point fast, slow, host;
		// each machine asks at its own frame ends; at t all three have a frame
		for (uint64_t f = 0; f <= t; f += 16)
			fast = point_at(p, r, ys, f);
		for (uint64_t f = 0; f <= t; f += 33)
			slow = point_at(p, r, ys, f);
		host = point_at(p, r, ys, t);
		CHECK(same_point(fast, host));
		CHECK(same_point(slow, host));
	}
	// what the mod does: the same 10.56 s at 16 ms and at 33 ms frames ends at different angles (and at 16 ms frames an i_step
	// of 1 never moves: floor(i + 0.73) == i)
	CHECK(stock_i(p, 16, 660) != stock_i(p, 33, 320));
	Path one = p;
	one.i_step = 1;
	CHECK_EQ(stock_i(one, 16, 660), uint32_t(one.i0));
	uint32_t i = 0, j = 0;
	angles(one, tick_at(one, r, 10560), i, j);
	CHECK(i != uint32_t(one.i0)); // the rule moves it at the mod's intended speed
}

// A player who comes in when the path has run a while: he gets the phase it had when the word left and his own clock from
// then on. His Ghost is where the host's is, and where the one of a player who saw it start is.
TEST(zone_path_late_joiner_resumes_the_phase)
{
	const Rule r = ghost_rule();
	const Path p = ghost();
	int calls = 0;
	const std::vector<float> ys = heights(p, r, Flat{&calls});
	const uint64_t host_start = 1000; // the host's clock
	const uint64_t sent_at = host_start + 61234; // the host's clock when the word for the late player left
	const uint32_t phase = phase_ms(p, r, run_at(host_start, 0, sent_at));
	CHECK(phase < period_ms(p, r));

	// the word on the wire
	Writer w(64);
	write_path(w, p, phase);
	Reader rd(w.ptr(), w.size());
	Path got;
	uint32_t got_phase = 0;
	REQUIRE(read_path(rd, got, got_phase));
	REQUIRE(accepted(got, r, got_phase));
	CHECK_EQ(got_phase, phase);

	const uint64_t late_received = 9000000; // another machine, another clock
	const uint64_t early_received = 4321; // a player who got it with phase 0 when it started
	for (uint64_t later = 0; later <= 20000; later += 7)
	{
		const Point h = point_at(p, r, ys, run_at(host_start, 0, sent_at + later));
		const Point late = point_at(got, r, ys, run_at(late_received, got_phase, late_received + later));
		const Point early = point_at(p, r, ys, run_at(early_received, 0, early_received + (sent_at - host_start) + later));
		CHECK(same_point(h, late));
		CHECK(same_point(h, early));
	}
	// not back at the start: the late player resumes mid-path
	CHECK(!same_point(point_at(got, r, ys, run_at(late_received, got_phase, late_received)), point_at(p, r, ys, 0)));
	// a clock read before the word came does not run it back
	CHECK_EQ(run_at(late_received, got_phase, late_received - 50), uint64_t(got_phase));
}

TEST(zone_path_heights_follow_the_mods_rule)
{
	const Rule r = ghost_rule();
	Path p = ghost();
	p.i0 = 0;
	p.i_step = 1;
	p.j_step = 2;
	p.x_mod = 3.f;
	p.z_mod = 0.5f;
	const float spawn_y = p.origin[1];
	{
		int calls = 0;
		const std::vector<float> ys = heights(p, r, Flat{&calls});
		CHECK_EQ(ys.size(), size_t(period_ticks(p)));
		CHECK_EQ(calls, int(period_ticks(p))); // one level-graph question per tick of the period
		bool all = true;
		for (float y : ys)
			all = all && near(y, spawn_y - 0.1f);
		CHECK(all);
	}
	{
		// a roof 2 m up where x > origin + 1.5: the step onto it is more than 0.5 m, the zone stays at the spawn height there,
		// and it follows the ground again where the ground is near
		auto roof = [&](float x, float y, float, float& out) {
			out = x > p.origin[0] + 1.5f ? y + 2.f : y - 0.2f;
			return true;
		};
		const std::vector<float> ys = heights(p, r, roof);
		bool ok = true;
		for (uint32_t k = 0; k < period_ticks(p); ++k)
		{
			float x = 0.f, z = 0.f;
			xz_at(p, r, k, x, z);
			const float want = x > p.origin[0] + 1.5f ? spawn_y : spawn_y - 0.2f;
			ok = ok && near(ys[k], want);
		}
		CHECK(ok);
		// the same answer twice: every machine builds the same table
		CHECK(heights(p, r, roof) == ys);
	}
	{
		// no level graph under the point: the spawn height
		auto none = [](float, float, float, float&) { return false; };
		const std::vector<float> ys = heights(p, r, none);
		bool all = true;
		for (float y : ys)
			all = all && y == spawn_y;
		CHECK(all);
		// and a table that is not there gives the spawn height too
		CHECK(near(point_at(p, r, std::vector<float>(), 5000).y, spawn_y));
	}
}

TEST(zone_path_wire_round_trip)
{
	const Path in = ghost();
	Writer w(64);
	write_path(w, in, 777);
	Reader r(w.ptr(), w.size());
	Path out;
	uint32_t phase = 0;
	REQUIRE(read_path(r, out, phase));
	CHECK(accepted(out, ghost_rule(), phase));
	CHECK_EQ(out.id, in.id);
	CHECK_EQ(out.section_hash, in.section_hash);
	CHECK(out.origin[0] == in.origin[0] && out.origin[1] == in.origin[1] && out.origin[2] == in.origin[2]);
	CHECK_EQ(out.i0, in.i0);
	CHECK_EQ(out.i_step, in.i_step);
	CHECK_EQ(out.j_step, in.j_step);
	CHECK(out.x_mod == in.x_mod && out.z_mod == in.z_mod);
	CHECK_EQ(phase, 777u);
	CHECK_EQ(r.remaining(), size_t(0));
}

// The bytes of one path word and the points of the path, bit for bit (CPP-5): the values the engine gave when the Ghost's
// numbers were its own constants, and that it gives now under the rule the adapter registers.
TEST(zone_path_wire_and_points_golden)
{
	const Rule r = ghost_rule();
	const Path p = ghost();
	Writer w(64);
	write_path(w, p, 777);
	CHECK_EQ(golden_hex(w.ptr(), w.size()), std::string("9210b36749cb0000f142000050c000009a425a000203cdcc0c403333b3bf09030000"));
	int calls = 0;
	const std::vector<float> ys = heights(p, r, Flat{&calls});
	std::string bits;
	for (uint64_t run : {uint64_t(0), uint64_t(21), uint64_t(22), uint64_t(1000), uint64_t(7919), uint64_t(61234)})
	{
		const Point at = point_at(p, r, ys, run);
		bits += std::to_string(float_bits(at.x)) + "," + std::to_string(float_bits(at.y)) + "," +
		    std::to_string(float_bits(at.z)) + ";";
	}
	CHECK_EQ(bits, std::string("1123378790,3226887782,1117388800;1123378790,3226887782,1117388800;1123378615,3226887782,"
							   "1117379196;1123090432,3226887782,1117259045;1123378615,3226887782,1117398403;1122810639,"
							   "3226887782,1117217487;"));
}

TEST(zone_path_wire_refuses_a_broken_word)
{
	const Rule rule = ghost_rule();
	{
		// cut short
		Writer w(64);
		write_path(w, ghost(), 10);
		Reader r(w.ptr(), w.size() - 3);
		Path out;
		uint32_t phase = 0;
		CHECK(!read_path(r, out, phase));
	}
	{
		// a phase past the period
		const Path p = ghost();
		Writer w(64);
		write_path(w, p, period_ms(p, rule));
		Reader r(w.ptr(), w.size());
		Path out;
		uint32_t phase = 0;
		CHECK(read_path(r, out, phase));
		CHECK(!accepted(out, rule, phase));
	}
	{
		// a step the mod never rolls
		Path p = ghost();
		p.j_step = 9;
		Writer w(64);
		write_path(w, p, 0);
		Reader r(w.ptr(), w.size());
		Path out;
		uint32_t phase = 0;
		CHECK(read_path(r, out, phase));
		CHECK(!accepted(out, rule, phase));
	}
	{
		// an amplitude that would throw the zone across the map
		Path p = ghost();
		p.x_mod = 500.f;
		Writer w(64);
		write_path(w, p, 0);
		Reader r(w.ptr(), w.size());
		Path out;
		uint32_t phase = 0;
		CHECK(read_path(r, out, phase));
		CHECK(!accepted(out, rule, phase));
	}
}

TEST(zone_path_authority_keeps_a_valid_start_after_a_slow_load)
{
	const std::string source = engine_source("coop_objects.cpp");
	const size_t first = source.find("void host_take_paths(u64 now)");
	REQUIRE(first != std::string::npos);
	const size_t last = source.find("void host_paths()", first);
	REQUIRE(last != std::string::npos);
	const std::string take = source.substr(first, last - first);

	// The enqueue timestamp sets the phase. Zone identity alone decides whether the queue entry is still usable.
	const size_t timestamp = take.find("run.base_ms = s.at;");
	REQUIRE(timestamp != std::string::npos);
	CHECK_EQ(take.find("s.at"), timestamp + sizeof("run.base_ms = ") - 1);
	CHECK(take.find("s.at", timestamp + sizeof("run.base_ms = s.at;") - 1) == std::string::npos);
	CHECK(take.find("looppath::same_zone(") < timestamp);

	const Rule r = ghost_rule();
	const Path p = ghost();
	const uint64_t queued_at = 1000;
	const uint64_t first_frame = queued_at + 125000;
	CHECK(same_zone(p.section_hash, p.section_hash, p.origin, p.origin, r.reach));
	CHECK_EQ(run_at(queued_at, 0, first_frame), uint64_t(125000));
	CHECK(tick_at(p, r, run_at(queued_at, 0, first_frame)) != 0u);
}

// The engine runs a path only under the rule of its section: the leader's start finds it before anything is queued, a viewer's
// word is accepted under it; a section without a rule runs nothing.
TEST(loop_path_engine_runs_a_path_only_under_its_rule)
{
	const std::string source = engine_source("coop_objects.cpp");
	const std::string start = function_of(source, "int l_loop_path(lua_State* L)");
	REQUIRE(!start.empty());
	const size_t rule = start.find("g_path_rules.find(");
	const size_t queued = start.find("g_ev_paths.push_back(");
	REQUIRE(rule != std::string::npos && queued != std::string::npos);
	CHECK(rule < queued);
	CHECK(start.find("looppath::valid(p, s.rule)") != std::string::npos);
	const std::string viewer = function_of(source, "void client_on_paths(Reader& r)");
	REQUIRE(!viewer.empty());
	const size_t found = viewer.find("rules.find(p.section_hash)");
	const size_t copied = viewer.find("return g_path_rules;");
	CHECK(copied != std::string::npos && viewer.find("xrCriticalSectionGuard guard(g_lock);") < copied && copied < found);
	CHECK(viewer.find("g_path_rules.find(") == std::string::npos);
	const size_t accept = viewer.find("looppath::accepted(p, held, phase)");
	REQUIRE(found != std::string::npos && accept != std::string::npos);
	CHECK(found < accept);
	const std::string registers = function_of(source, "int l_loop_path_rule(lua_State* L)");
	REQUIRE(!registers.empty());
	CHECK(registers.find("g_path_rules.add(") != std::string::npos);
}

TEST(zone_path_viewer_puts_only_the_right_copy_on_it)
{
	const Rule r = ghost_rule();
	const Path p = ghost();
	float pos[3] = {p.origin[0] + 3.f, p.origin[1] + 0.4f, p.origin[2] - 3.f}; // where a Ghost can be on its path
	CHECK(same_zone(p.section_hash, coop::fnv1a32("zone_mine_ghost"), p.origin, pos, r.reach));
	CHECK(!same_zone(p.section_hash, coop::fnv1a32("zone_mine_electric"), p.origin, pos, r.reach)); // another zone under that id
	pos[0] = p.origin[0] + 25.f;
	CHECK(!same_zone(p.section_hash, p.section_hash, p.origin, pos, r.reach)); // far from the path's origin
	pos[0] = std::numeric_limits<float>::quiet_NaN();
	CHECK(!same_zone(p.section_hash, p.section_hash, p.origin, pos, r.reach));
	CHECK(coop::fnv1a32("zone_mine_ghost") != coop::fnv1a32("zone_mine_ghosT"));
}
