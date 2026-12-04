// Anomaly Coop unit tests: the points where the engine asks a script (xrCoop/coop_lua_hooks.h). The engine names the point and
// what it asks; the script that answers binds its own function there (coop.bind_hook), so no script name of a mod is in the
// engine (CODE_RULES MOD-1, MOD-5).
#include "test_util.h"

#include "coop_lua_hooks.h"

#include <fstream>
#include <iterator>
#include <regex>
#include <string>

using namespace coop::lua_hooks;

TEST(lua_hooks_every_point_has_one_name)
{
	const Hook all[] = {Hook::TradeGrant, Hook::TradeWindow, Hook::SilencerCondition, Hook::RiderCarry, Hook::RiderCarried,
		Hook::MoveRules};
	static_assert(sizeof(all) / sizeof(all[0]) == kHooks, "every point is listed");
	for (Hook h : all)
	{
		Hook back = Hook::MoveRules;
		REQUIRE(hook_of(hook_name(h), back));
		CHECK(back == h);
		for (Hook other : all)
			CHECK(other == h || std::string(hook_name(other)) != hook_name(h));
	}
	Hook none = Hook::TradeGrant;
	CHECK(!hook_of("", none));
	CHECK(!hook_of("trade_grant ", none));
	CHECK(!hook_of("Trade_Grant", none));
	CHECK(!hook_of("no_such_point", none));
}

TEST(lua_hooks_nothing_is_bound_until_a_script_binds_it)
{
	Table t;
	CHECK(t.find(Hook::TradeGrant) == nullptr);
	CHECK(t.find(Hook::MoveRules) == nullptr);
	CHECK(t.bind("move_rules", "some_rules.admit") == Bound::Bound);
	const Binding* b = t.find(Hook::MoveRules);
	REQUIRE(b != nullptr);
	CHECK_EQ(std::string(b->module), std::string("some_rules"));
	CHECK_EQ(std::string(b->fn), std::string("admit"));
	CHECK(t.find(Hook::TradeGrant) == nullptr); // one point bound, the others still answer "missing"
}

// The same binding again (a script's on_game_start runs at every game start) is accepted; another function for a bound point is
// refused: two scripts would answer one question, and the later one would silently win.
TEST(lua_hooks_a_bound_point_keeps_its_function)
{
	Table t;
	REQUIRE(t.bind("trade_grant", "a_terminal.take_grant") == Bound::Bound);
	CHECK(t.bind("trade_grant", "a_terminal.take_grant") == Bound::Same);
	CHECK(t.bind("trade_grant", "another_terminal.take_grant") == Bound::Taken);
	CHECK(t.bind("trade_grant", "a_terminal.other_grant") == Bound::Taken);
	CHECK_EQ(std::string(t.find(Hook::TradeGrant)->module), std::string("a_terminal"));
	CHECK_EQ(std::string(t.find(Hook::TradeGrant)->fn), std::string("take_grant"));
	t.clear();
	CHECK(t.find(Hook::TradeGrant) == nullptr);
	CHECK(t.bind("trade_grant", "another_terminal.take_grant") == Bound::Bound);
}

TEST(lua_hooks_refuse_an_unknown_point_and_a_path_that_is_not_module_dot_function)
{
	Table t;
	CHECK(t.bind("no_such_point", "m.f") == Bound::UnknownHook);
	const std::string too_long(kMaxName + 1, 'a');
	const std::string longest(kMaxName, 'a');
	for (const std::string& bad : {std::string(""), std::string("module"), std::string(".fn"), std::string("module."),
			 std::string("a.b.c"), std::string("1module.fn"), std::string("module.2fn"), std::string("mod ule.fn"),
			 std::string("module.f-n"), std::string("module:fn"), too_long + ".fn", "module." + too_long})
		CHECK(t.bind("silencer_condition", bad) == Bound::BadPath);
	CHECK(t.find(Hook::SilencerCondition) == nullptr);
	CHECK(t.bind("silencer_condition", longest + "." + longest) == Bound::Bound);
	CHECK_EQ(std::string(t.find(Hook::SilencerCondition)->module), longest);
	CHECK(t.bind("rider_carry", "_items.carry_2") == Bound::Bound);
	for (Bound b : {Bound::Bound, Bound::Same, Bound::UnknownHook, Bound::BadPath, Bound::Taken})
		CHECK(std::string(bound_text(b)) != "?");
	CHECK(bound_ok(Bound::Bound) && bound_ok(Bound::Same));
	CHECK(!bound_ok(Bound::UnknownHook) && !bound_ok(Bound::BadPath) && !bound_ok(Bound::Taken));
}

namespace
{
// Read only the definition so a call in a neighbouring function cannot satisfy a check.
std::string hook_caller(const char* file, const char* head)
{
	const std::string here = __FILE__;
	const size_t slash = here.find_last_of("/\\");
	const std::string dir = slash == std::string::npos ? "." : here.substr(0, slash);
	std::ifstream in(dir + "/../engine/src/xrGame/coop/" + file, std::ios::binary);
	const std::string source((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
	const size_t start = source.find(head);
	if (start == std::string::npos)
		return {};
	const size_t end = source.find("\n}", start);
	return end == std::string::npos ? std::string() : source.substr(start, end - start);
}
} // namespace

TEST(lua_hooks_move_and_silencer_callers_use_their_own_points)
{
	const std::string silencer = hook_caller("coop_requests_item_events.cpp", "float silencer_state(");
	REQUIRE(!silencer.empty());
	CHECK(silencer.find("script::call_hook(lua_hooks::Hook::SilencerCondition,") != std::string::npos);
	CHECK(std::regex_search(silencer, std::regex(R"(if\s*\(f == luafn::Fail::Missing\)\s*return 1\.f;)")));

	const std::string move = hook_caller("coop_requests_moves.cpp", "admission::Answer ask_move_rules(");
	REQUIRE(!move.empty());
	CHECK(move.find("script::call_hook(lua_hooks::Hook::MoveRules,") != std::string::npos);
	CHECK(std::regex_search(move, std::regex(R"(if\s*\(f == luafn::Fail::Missing\)\s*\{[^}]*return admission::Answer::NoRule;)")));

	const std::string carried = hook_caller("coop_requests_moves.cpp", "void host_take_carried(");
	REQUIRE(!carried.empty());
	CHECK(carried.find("script::call_hook(lua_hooks::Hook::RiderCarried,") != std::string::npos);

	const std::string carry = hook_caller("coop_requests_moves.cpp", "std::string client_carry(");
	REQUIRE(!carry.empty());
	CHECK(carry.find("script::call_hook(lua_hooks::Hook::RiderCarry,") != std::string::npos);
}

TEST(lua_hooks_trade_grants_use_the_shared_bridge)
{
	const std::string grant = hook_caller("coop_trade_window_lua.cpp", "bool call_grant(");
	REQUIRE(!grant.empty());
	CHECK(std::regex_search(grant, std::regex(R"(return\s+script::call_hook\(h, push, 3, read, error\);)")));
	const std::string bridge = hook_caller("coop_script.cpp", "luafn::Fail detail::dispatch_hook(");
	REQUIRE(!bridge.empty());
	CHECK(bridge.find("return luafn::call_hook(ai().script_engine().lua(), g_hooks, h,") != std::string::npos);
}
