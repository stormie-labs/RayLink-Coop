// Anomaly Coop unit tests: the Lua sampling profile (coop_lua_profile_rules.h, xrGame/coop/coop_lua_profile.cpp).
// The console command coop_lua_profile starts LuaJIT's own timer sampler on the game's Lua state; each sample names the running
// function as "name@source:line" (or "source:line"). The tally counts samples per function and adds them up per script file, so
// the cost of any script, whoever wrote it, reads straight from the log without naming a mod. The tally has a bound: functions
// past it count as "other", never dropped silently. The command runs in the process it is typed in, the same in either mode.
#include "test_util.h"

#include "coop_lua_profile_rules.h"

#include <string>

using namespace coop::lua_profile;

TEST(lua_profile_source_is_the_part_between_the_name_and_the_line)
{
	CHECK(source_of("update@scripts\\bind_stalker.script:120") == "scripts\\bind_stalker.script");
	CHECK(source_of("scripts\\_g.script:5") == "scripts\\_g.script");
	CHECK(source_of("f@[C]:-1") == "[C]");
	CHECK(source_of("a@b@c.script:7") == "b@c.script"); // only the first '@' ends the name
	CHECK(source_of("") == "?");
	CHECK(source_of("nocolon") == "nocolon");
}

TEST(lua_profile_counts_samples_per_function_heaviest_first)
{
	Tally t;
	t.add("a@x.script:1", 3, 'I');
	t.add("b@y.script:9", 5, 'N');
	t.add("a@x.script:1", 1, 'I');
	CHECK_EQ(t.total(), uint64_t(9));
	const auto top = t.top_functions(10);
	REQUIRE(top.size() == 2);
	CHECK(top[0].first == "b@y.script:9");
	CHECK_EQ(top[0].second, uint64_t(5));
	CHECK(top[1].first == "a@x.script:1");
	CHECK_EQ(top[1].second, uint64_t(4));
	CHECK_EQ(t.top_functions(1).size(), size_t(1));
}

TEST(lua_profile_adds_functions_up_per_script_file)
{
	Tally t;
	t.add("a@x.script:1", 2, 'I');
	t.add("b@x.script:40", 2, 'I');
	t.add("c@y.script:3", 3, 'I');
	const auto files = t.top_sources(10);
	REQUIRE(files.size() == 2);
	CHECK(files[0].first == "x.script");
	CHECK_EQ(files[0].second, uint64_t(4));
	CHECK(files[1].first == "y.script");
}

TEST(lua_profile_ties_are_ordered_by_name)
{
	Tally t;
	t.add("b@y.script:1", 1, 'I');
	t.add("a@x.script:1", 1, 'I');
	const auto top = t.top_functions(10);
	REQUIRE(top.size() == 2);
	CHECK(top[0].first == "a@x.script:1");
}

TEST(lua_profile_counts_the_vm_state_of_each_sample)
{
	Tally t;
	t.add("a@x.script:1", 2, 'N');
	t.add("a@x.script:1", 1, 'G');
	t.add("a@x.script:1", 1, 'Q'); // not a state LuaJIT names: counted as other
	CHECK_EQ(t.state(state_index('N')), uint64_t(2));
	CHECK_EQ(t.state(state_index('G')), uint64_t(1));
	CHECK_EQ(t.state(state_index('Q')), uint64_t(1));
	CHECK(state_index('Q') == kStates - 1);
}

TEST(lua_profile_past_the_bound_counts_as_other_and_known_ones_still_count)
{
	Tally t;
	for (size_t i = 0; i < kMaxFunctions; ++i)
		t.add("f@s.script:" + std::to_string(i), 1, 'I');
	t.add("new@s.script:99999", 2, 'I');
	CHECK_EQ(t.other(), uint64_t(2));
	t.add("f@s.script:0", 1, 'I'); // a known function keeps counting
	CHECK_EQ(t.top_functions(1)[0].second, uint64_t(2));
	CHECK_EQ(t.total(), uint64_t(kMaxFunctions + 3));
}

TEST(lua_profile_ignores_a_sample_without_count)
{
	Tally t;
	t.add("a@x.script:1", 0, 'I');
	t.add("a@x.script:1", -3, 'I');
	CHECK_EQ(t.total(), uint64_t(0));
	CHECK(t.top_functions(5).empty());
}

TEST(lua_profile_clear_forgets_everything)
{
	Tally t;
	t.add("a@x.script:1", 1, 'I');
	t.clear();
	CHECK_EQ(t.total(), uint64_t(0));
	CHECK_EQ(t.other(), uint64_t(0));
	CHECK(t.top_sources(5).empty());
}

TEST(lua_profile_command_words)
{
	Command c = parse_command("start");
	CHECK(c.kind == Command::Start);
	CHECK_EQ(c.value, kDefaultIntervalMs);
	c = parse_command("  start 5 ");
	CHECK(c.kind == Command::Start);
	CHECK_EQ(c.value, uint32_t(5));
	CHECK(parse_command("start 0").kind == Command::Bad);
	CHECK(parse_command("start 101").kind == Command::Bad);
	CHECK(parse_command("start x").kind == Command::Bad);
	CHECK(parse_command("stop").kind == Command::Stop);
	CHECK(parse_command("STOP").kind == Command::Stop);
	c = parse_command("print");
	CHECK(c.kind == Command::Print);
	CHECK_EQ(c.value, uint32_t(kDefaultTop));
	c = parse_command("print 50");
	CHECK_EQ(c.value, uint32_t(50));
	CHECK(parse_command("print 0").kind == Command::Bad);
	CHECK(parse_command("print 1000").kind == Command::Bad);
	CHECK(parse_command("clear").kind == Command::Clear);
	CHECK(parse_command("").kind == Command::Bad);
	CHECK(parse_command("stop now").kind == Command::Bad);
	CHECK(parse_command("explode").kind == Command::Bad);
}

TEST(lua_profile_sampler_mode_is_the_interval_in_ms)
{
	char mode[8];
	sampler_mode(1, mode);
	CHECK(std::string(mode) == "i1");
	sampler_mode(100, mode);
	CHECK(std::string(mode) == "i100");
}

TEST(lua_profile_share_is_a_percent_of_the_total)
{
	CHECK(share(1, 4) == 25.0);
	CHECK(share(3, 0) == 0.0);
}

TEST(lua_profile_sources_keep_only_the_file_name)
{
	// LuaJIT names a script by its loaded path, cut from the left when long: the tally keeps the file name only, so the
	// print carries no folder of the player's; the file system says where the file came from (coop_fs_origin_rules.h)
	CHECK(file_of("...ata\\scripts\\coop_core.script") == "coop_core.script");
	CHECK(file_of("e:/g/gamedata/scripts/a.script") == "a.script");
	CHECK(file_of("[C]") == "[C]");
	std::string key;
	compact("update@...ers\\x\\gamedata\\scripts\\bind_stalker.script:120", key);
	CHECK_EQ(key, std::string("update@bind_stalker.script:120"));
	compact("...\\scripts\\_g.script:5", key);
	CHECK_EQ(key, std::string("_g.script:5"));
	compact("f@[C]:-1", key);
	CHECK_EQ(key, std::string("f@[C]:-1"));
	compact("a@b\\c@d.script:7", key); // only the first '@' ends the name
	CHECK_EQ(key, std::string("a@c@d.script:7"));

	Tally t;
	t.add("a@...\\scripts\\x.script:1", 2, 'I');
	t.add("b@e:\\g\\scripts\\x.script:40", 1, 'I');
	REQUIRE(t.top_functions(10).size() == 2);
	CHECK_EQ(t.top_functions(10)[0].first, std::string("a@x.script:1"));
	REQUIRE(t.top_sources(10).size() == 1);
	CHECK_EQ(t.top_sources(10)[0].first, std::string("x.script"));
}

TEST(lua_profile_script_files)
{
	CHECK(is_script_file("coop_core.script"));
	CHECK(is_script_file("A.SCRIPT"));
	CHECK(!is_script_file("[C]"));
	CHECK(!is_script_file("console_command"));
	CHECK(!is_script_file(".script.bak"));
}
