// Anomaly Coop unit tests: the stock hooks ask mode() (step S4 of docs/plans/2026-11-18-two-modes.md, unit A-S4H; docs/MODES.md
// section 4 "Хуки в стоке", section 3 rule 7, critique H5).
//
// The engine files cannot run here; what the step asks for is read from the sources:
// - the stock hooks (alife_switch_manager.cpp, alife_update_manager.cpp, GameObject.cpp, xrServer.h) name no server function of
//   tools/srv_entry.txt: they ask the session's mode (xrCoop/coop_mode.h, the H5 hooks);
// - the server functions behind them ask no mode any more: each is reached only through the server mode whose process has it, and
//   that mode's answer is written in its own class (srv/coop_srv_mode.cpp); the co-op's answers are the empty ones;
// - the frame of a map server waits for its world's Welcome as before, the stats of a server's process run from the server's boot;
// - the server's console names and the Lua table srv.*.
// GameObject's hook asks `!g_dedicated_server` alone: that is the one flag of a server's windowless process
// (xrEngine/srv/coop_server_process.cpp); mode_hooks_dedicated_means_headless keeps that so.
#include "test_util.h"
#include "test_xfer_sources.h"

#include <fstream>
#include <map>
#include <regex>
#include <sstream>
#include <string>
#include <vector>

namespace
{
// engine/src, found next to this source file (tests\ -> ..\engine\src)
std::string engine_src()
{
	std::string here = __FILE__;
	const size_t slash = here.find_last_of("\\/");
	if (slash == std::string::npos)
		return "engine/src";
	here.resize(slash);
	std::ifstream probe(here + "/../engine/src/xrCoop/coop_mode.h");
	if (probe)
		return here + "/../engine/src";
	return here + "/../../engine/src"; // temp\s4h\ while the test is written
}

std::string read_text(const std::string& path)
{
	std::ifstream in(path, std::ios::binary);
	std::ostringstream s;
	s << in.rdbuf();
	return s.str();
}

// The source with // and /* */ comments blanked (string literals kept).
std::string code_of(const std::string& src)
{
	std::string out = src;
	enum class St
	{
		Code,
		Line,
		Block,
		Str,
		Chr
	} st = St::Code;
	for (size_t i = 0; i < out.size(); ++i)
	{
		const char c = out[i];
		const char n = i + 1 < out.size() ? out[i + 1] : '\0';
		switch (st)
		{
		case St::Code:
			if (c == '/' && n == '/')
			{
				st = St::Line;
				out[i] = out[i + 1] = ' ';
				++i;
			}
			else if (c == '/' && n == '*')
			{
				st = St::Block;
				out[i] = out[i + 1] = ' ';
				++i;
			}
			else if (c == '"')
				st = St::Str;
			else if (c == '\'')
				st = St::Chr;
			break;
		case St::Line:
			if (c == '\n')
				st = St::Code;
			else
				out[i] = ' ';
			break;
		case St::Block:
			if (c == '*' && n == '/')
			{
				out[i] = out[i + 1] = ' ';
				++i;
				st = St::Code;
			}
			else if (c != '\n')
				out[i] = ' ';
			break;
		case St::Str:
			if (c == '\\')
				++i;
			else if (c == '"')
				st = St::Code;
			break;
		case St::Chr:
			if (c == '\\')
				++i;
			else if (c == '\'')
				st = St::Code;
			break;
		}
	}
	return out;
}

std::string collapse(const std::string& s)
{
	std::string r = std::regex_replace(s, std::regex(R"(\s+)"), " ");
	return std::regex_replace(r, std::regex(R"(^ | $)"), "");
}

// The body between the braces that open at `open` (the index of '{'); "" when they do not close.
std::string braced(const std::string& code, size_t open)
{
	int depth = 1;
	size_t i = open + 1;
	for (; i < code.size() && depth; ++i)
		depth += code[i] == '{' ? 1 : (code[i] == '}' ? -1 : 0);
	return depth ? "" : code.substr(open + 1, i - 2 - open);
}

// The body of the first function whose head matches `head` (a regex ending at the name); "" and a failure of the test when there is
// none.
std::string body_of(const std::string& code, const std::string& head)
{
	std::smatch m;
	const std::regex rx(head + R"(\s*\([^;{]*\)\s*(?:const\s*)?(?:override\s*)?(?:final\s*)?\{)");
	if (!std::regex_search(code, m, rx))
	{
		t::report_failure(__FILE__, __LINE__, "no function " + head);
		return "";
	}
	return braced(code, size_t(m.position(0) + m.length(0) - 1));
}

// The body of `class <name>` (its braces).
std::string class_body(const std::string& code, const std::string& name)
{
	std::smatch m;
	if (!std::regex_search(code, m, std::regex(R"(\bclass\s+)" + name + R"(\b[^;{]*\{)")))
	{
		t::report_failure(__FILE__, __LINE__, "no class " + name);
		return "";
	}
	return braced(code, size_t(m.position(0) + m.length(0) - 1));
}

// The collapsed body of a mode's hook `name` in a class body ("<none>" when the class has no such override).
std::string hook(const std::string& cls, const std::string& name)
{
	std::smatch m;
	const std::regex rx(R"(\b)" + name + R"(\s*\([^;{)]*\)\s*(?:const\s*)?override\s*\{)");
	if (!std::regex_search(cls, m, rx))
		return "<none>";
	return collapse(braced(cls, size_t(m.position(0) + m.length(0) - 1)));
}

bool has(const std::string& text, const std::string& what) { return text.find(what) != std::string::npos; }

bool calls(const std::string& code, const std::string& name)
{
	return std::regex_search(code, std::regex(R"((?:^|[^\w])(?:coop\s*::\s*)?)" + name + R"(\s*\()"));
}

// The names of tools/srv_entry.txt: one per line, `#` comments, `ns::name` qualified.
std::vector<std::string> srv_entries()
{
	std::vector<std::string> out;
	std::istringstream in(read_text(engine_src() + "/../../tools/srv_entry.txt"));
	std::string line;
	while (std::getline(in, line))
	{
		line = collapse(line);
		if (line.empty() || line[0] == '#')
			continue;
		out.push_back(std::regex_replace(line, std::regex(R"(::)"), R"(\s*::\s*)"));
	}
	return out;
}

using LuaRows = std::map<std::string, std::string>;

LuaRows lua_rows(const std::string& registrar, const char* name)
{
	std::smatch m;
	const std::regex table(std::string(R"(\bluaL_Reg\s+)") + name + R"(\s*\[\s*\]\s*=\s*\{)");
	REQUIRE(std::regex_search(registrar, m, table));
	const std::string entries = collapse(braced(registrar, size_t(m.position(0) + m.length(0) - 1)));
	const std::string sentinel = "{nullptr, nullptr},";
	const size_t end = entries.find(sentinel);
	REQUIRE(end != std::string::npos && end + sentinel.size() == entries.size());
	const std::string bindings = entries.substr(0, end);
	const std::regex row(R"rx(\{\s*"(\w+)"\s*,\s*&?(\w+)\s*\}\s*,)rx");
	LuaRows rows;
	for (std::sregex_iterator it(bindings.begin(), bindings.end(), row), last; it != last; ++it)
	{
		const std::string key = (*it)[1].str();
		if (!rows.emplace(key, (*it)[2].str()).second)
			t::report_failure(__FILE__, __LINE__, std::string(name) + " registers " + key + " twice");
	}
	CHECK(collapse(std::regex_replace(bindings, row, "")).empty());
	return rows;
}

std::vector<std::string> lua_fills(const std::string& registrar)
{
	const std::regex fill(R"(\blua_api::fill(?:_global)?\([^;]*\);)");
	std::vector<std::string> calls;
	for (std::sregex_iterator it(registrar.begin(), registrar.end(), fill), end; it != end; ++it)
		calls.push_back(collapse(it->str()));
	return calls;
}

const char* const kStockHooks[] = {"/xrGame/alife_switch_manager.cpp", "/xrGame/alife_update_manager.cpp", "/xrGame/GameObject.cpp",
    "/xrGame/xrServer.h"};
const char* const kHooks[] = {"online_elsewhere", "binder_may_update", "held_update", "switched_offline", "new_id",
    "may_create"};
// A mode without a map server's transfers: the answers of xrCoop/coop_mode.h NoneMode.
const char* const kEmpty[] = {"return false;", "return true;", "", "", "return stock.take(id);", "return true;"};
} // namespace

// Rule 7 (critique H5): no stock hook reaches a server function; each asks the session's mode.
TEST(mode_hooks_stock_files_ask_the_mode)
{
	const std::string src = engine_src();
	const std::vector<std::string> entries = srv_entries();
	REQUIRE(!entries.empty());
	for (const char* file : kStockHooks)
	{
		const std::string code = code_of(read_text(src + file));
		REQUIRE(!code.empty());
		for (const std::string& name : entries)
			if (calls(code, name))
				t::report_failure(__FILE__, __LINE__, std::string(file) + " calls the server entry " + name);
		CHECK(!has(code, "coop::levels::"));
		CHECK(!has(code, "coop_levels.h"));
		CHECK(has(code, "#include \"xrCoop/coop_mode.h\""));
	}
	const std::string sw = code_of(read_text(src + kStockHooks[0]));
	const std::string on = collapse(body_of(sw, R"(void\s+CALifeSwitchManager::switch_online)"));
	CHECK(has(on, "if (coop::mode().online_elsewhere(object->ID)) return; object->switch_online();"));
	const std::string off = collapse(body_of(sw, R"(void\s+CALifeSwitchManager::switch_offline)"));
	CHECK(has(off, "if (coop::mode().online_elsewhere(object->ID)) return; "
	               "const bool publish = coop::spawn_commit::needs_offline_publication(object); object->switch_offline(); "
	               "coop::spawn_commit::stock_offline(object, publish); coop::mode().switched_offline(object->ID);"));

	const std::string up = code_of(read_text(src + kStockHooks[1]));
	CHECK(has(collapse(body_of(up, R"(void\s+CALifeUpdateManager::update_scheduled)")),
	    "if (coop::sync::alife_frozen()) { coop::mode().held_update(); return; }"));
	CHECK(has(collapse(body_of(up, R"(void\s+CALifeUpdateManager::teleport_object)")),
	    "if (coop::mode().online_elsewhere(id)) return; if (object->m_bOnline) switch_offline(object);"));

	const std::string go = code_of(read_text(src + kStockHooks[2]));
	const std::string update = collapse(body_of(go, R"(void\s+CGameObject::shedule_Update)"));
	CHECK(std::regex_search(update, std::regex(R"(if \(!g_dedicated_server \|\| coop::mode\(\)\.binder_may_update\(this\)\) [^;]*\bCScriptBinder::shedule_Update\(dt\);)")));
	CHECK(!has(update, "g_coop_headless"));

	const std::string server = code_of(read_text(src + kStockHooks[3]));
	CHECK(has(collapse(body_of(server, R"(IC\s+u16\s+PerformIDgen)")),
	    "return coop::mode().new_id(ID, *this);"));
}

// g_dedicated_server is the one flag of a server's windowless process: the key reader of a server's process
// (xrEngine/srv/coop_server_process.cpp) sets it, and otherwise only a DEDICATED_SERVER build, which no project defines.
TEST(mode_hooks_dedicated_means_headless)
{
	const std::string src = engine_src();
	const std::string x_ray = code_of(read_text(src + "/xrEngine/x_ray.cpp"));
	const std::string server = code_of(read_text(src + "/xrEngine/srv/coop_server_process.cpp"));
	REQUIRE(!x_ray.empty() && !server.empty());
	CHECK(!has(x_ray + server, "g_coop_headless"));
	const std::regex set_true(R"(\bg_dedicated_server\s*=\s*true\s*;)");
	std::vector<size_t> at;
	for (std::sregex_iterator it(x_ray.begin(), x_ray.end(), set_true), end; it != end; ++it)
		at.push_back(size_t(it->position(0)));
	REQUIRE(at.size() == 1);
	const std::string key = body_of(server, R"(void\s+coop_headless_read_key)");
	CHECK(has(collapse(key), "if (!map_server && !g_coop_dedicated) return; g_dedicated_server = true;"));
	// the one in x_ray.cpp is the #else of `#ifndef DEDICATED_SERVER`: a DEDICATED_SERVER build's
	const size_t open = x_ray.rfind("#ifndef DEDICATED_SERVER", at[0]);
	REQUIRE(open != std::string::npos);
	int depth = 0;
	bool in_else = false;
	const std::string part = x_ray.substr(open, at[0] - open);
	const std::regex directive(R"(#\s*(if|else|endif))");
	for (std::sregex_iterator it(part.begin(), part.end(), directive), end; it != end; ++it)
	{
		const std::string word = (*it)[1].str();
		if (word == "if")
			++depth;
		else if (word == "endif")
			--depth;
		else if (depth == 1)
			in_else = true;
	}
	CHECK(depth == 1 && in_else);
	for (const char* project : {"/xrEngine/xrEngine.vcxproj", "/xrGame/xrGame.vcxproj"})
	{
		const std::string text = read_text(src + project);
		REQUIRE(!text.empty());
		CHECK(!has(text, "DEDICATED_SERVER"));
	}
}

// The server functions behind the hooks ask no mode: the server mode that has them calls them (critique H5, docs/MODES.md section 4).
TEST(mode_hooks_server_functions_ask_no_mode)
{
	const std::string src = engine_src();
	const std::string xfer = code_of(xfer_sources());
	REQUIRE(!xfer.empty());
	const char* const words[] = {"is_map_server", "is_world_server", "is_host(", "is_client(", "has_role", "split()", "dedicated"};
	for (const char* fn : {"bool\\s+logic_may_update", "bool\\s+online_at_server", "void\\s+xfer_scheduled",
	         "void\\s+xfer_on_switched_offline", "u16\\s+leader_free_id"})
	{
		const std::string body = body_of(xfer, fn);
		REQUIRE(!body.empty());
		for (const char* word : words)
			if (has(body, word))
				t::report_failure(__FILE__, __LINE__, std::string(fn) + " asks " + word);
	}
	CHECK(!calls(xfer, "leader_takes_ids")); // a map server's mode answers new_id itself (srv/coop_id_pool)
	const std::string levels = code_of(read_text(src + "/xrGame/coop/coop_levels.cpp"));
	const std::string world_tick = collapse(body_of(levels, R"(void\s+frame)"));
	CHECK_EQ(world_tick, std::string("if (mgr().active() && mode().decides_world()) { host_seat_self(); "
	                                "mapserver::host_frame(); const u64 now = mgr().now_ms(); "
	                                "if (g.map_due || now - g.map_sent_at >= kMapEveryMs) host_send_map(); xfer_host_frame(); }"));
	// coop.levels.online_at_server asks the hook the switch manager asks, not the world server's function
	const std::string lua_online = collapse(body_of(levels, R"(int\s+l_online_at_server)"));
	CHECK(has(lua_online, "mode().online_elsewhere(u16(id))"));
	CHECK(!calls(lua_online, "online_at_server"));
	const std::string map = code_of(read_text(src + "/xrGame/coop/srv/coop_mapserver.cpp"));
	CHECK(!has(body_of(map, R"(void\s+host_frame)"), "is_host("));
	const std::string serve = body_of(map, R"(void\s+server_frame)");
	CHECK(!has(serve, "is_map_server"));
	// The map-server step waits for the world's Welcome. Transfer replay may run before that step.
	CHECK(has(collapse(serve).substr(0, 40), "if (!levels::split()) return;"));
	const std::string stats = code_of(read_text(src + "/xrGame/coop/srv/coop_mapserver_stats.cpp"));
	CHECK(!has(body_of(stats, R"(void\s+mapserver_stats_frame)"), "g_coop_headless"));
	const std::string manager = code_of(read_text(src + "/xrGame/coop/coop_manager.cpp"));
	REQUIRE(!manager.empty());
	CHECK(!calls(manager, "mapserver_stats_frame")); // the Core's frame: the server's boot runs it
}

TEST(mode_hooks_level_logic_is_private_to_server)
{
	const std::string src = engine_src();
	const std::string core = code_of(read_text(src + "/xrGame/coop/coop_levels.h"));
	const std::string levels = code_of(read_text(src + "/xrGame/coop/coop_levels.cpp"));
	const std::string alife = code_of(read_text(src + "/xrGame/coop/srv/coop_levels_alife.h"));
	REQUIRE(!core.empty() && !levels.empty() && !alife.empty());
	CHECK(!has(core, "coop_levels_logic.h"));
	CHECK(!has(core, "logic_kind("));
	CHECK(!has(core, "host_character_elsewhere("));
	CHECK(!has(levels, "host_character_elsewhere("));
	CHECK(!has(levels, "view_known"));
	CHECK(has(alife, "logic::Kind logic_kind(CSE_ALifeDynamicObject* e);"));
}

// Each mode answers the hooks of its own process: the world server's transfers keep its objects (online at a map server), a map
// server holds, updates, gives back and numbers its own; a player of a server world and both co-op modes answer the empty ones.
TEST(mode_hooks_each_mode_answers_its_own)
{
	const std::string src = engine_src();
	const std::string srv = code_of(read_text(src + "/xrGame/coop/srv/coop_srv_mode.cpp"));
	const std::string coop = code_of(read_text(src + "/xrGame/coop/hostplay/coop_hostplay_mode.cpp"));
	REQUIRE(!srv.empty() && !coop.empty());
	const std::map<std::string, std::vector<std::string>> want = {
		{"WorldServerMode",
		    {"return levels::online_at_server(id);", "return true;", "", "", "return stock.take(id);", "return true;"}},
		{"MapServerMode",
		    {"return false;", "return levels::logic_may_update(object);", "levels::xfer_scheduled();",
		        "levels::xfer_on_switched_offline(id);", "return id_pool::take(id, stock);", "return id_pool::may_create(what);"}},
		{"ServerClientMode", std::vector<std::string>(std::begin(kEmpty), std::end(kEmpty))},
		{"CoopHostMode", std::vector<std::string>(std::begin(kEmpty), std::end(kEmpty))},
		{"CoopClientMode", std::vector<std::string>(std::begin(kEmpty), std::end(kEmpty))},
	};
	for (const auto& w : want)
	{
		// both co-op modes answer these in their common base (CoopModeBase), after their own overrides
		const bool co = w.first.rfind("Coop", 0) == 0;
		const std::string cls = co ? class_body(coop, w.first) + class_body(coop, "CoopModeBase") : class_body(srv, w.first);
		REQUIRE(!cls.empty());
		for (size_t i = 0; i < w.second.size(); ++i)
		{
			const std::string got = hook(cls, kHooks[i]);
			if (got != w.second[i])
				t::report_failure(__FILE__, __LINE__, w.first + "::" + kHooks[i] + " is '" + got + "', not '" + w.second[i] + "'");
		}
	}
	// the stats line of a server's process (60 s; plan F3a 1.8): the server's boot runs it in its own processes, the co-op names none
	CHECK(has(collapse(body_of(srv, R"(bool\s+boot_frame)")), "if (g_dedicated_server) mapserver_stats_frame();"));
	CHECK(!has(coop, "mapserver_stats"));
}

TEST(mode_hooks_server_ticks_keep_their_frame_order)
{
	const std::string srv = code_of(read_text(engine_src() + "/xrGame/coop/srv/coop_srv_mode.cpp"));
	REQUIRE(!srv.empty());
	const std::string world = hook(class_body(srv, "WorldServerMode"), "frame");
	CHECK(has(world, "settings::settle_machine_settings(); levels::frame(); join_world_frame();"));
	const std::string map = hook(class_body(srv, "MapServerMode"), "frame");
	CHECK(has(map, "settings::settle_machine_settings(); if (mgr().active()) { levels::xfer_client_frame(); "
	               "if (levels::restores().size() && world_up()) levels::retry_restores(mgr().now_ms()); "
	               "mapserver::server_frame(); } if (world_up()) worldstate::level_sky_frame(mgr().now_ms());"));
	CHECK(!has(map, "levels::frame()"));
	const std::string player = hook(class_body(srv, "ServerClientMode"), "frame");
	CHECK(has(player, "settings::settle_machine_settings(); feed_frame();"));
	CHECK(!has(player, "levels::frame()"));
}

// docs/MODES.md section 6: A-S8 retires the old levels commands. Check the command handlers and machine settings too.
TEST(mode_hooks_srv_console_names)
{
	const std::string code = code_of(read_text(engine_src() + "/xrGame/coop/srv/coop_srv_console.cpp"));
	REQUIRE(!code.empty());
	struct Cmd
	{
		std::string cls, rest;
	};
	std::map<std::string, Cmd> cmds;
	const std::regex rx(R"rx(\bCMD[14]\s*\(\s*(\w+)\s*,\s*"(\w+)"\s*((?:,[^;]*?)?)\)\s*;)rx");
	for (std::sregex_iterator it(code.begin(), code.end(), rx), end; it != end; ++it)
	{
		if (cmds.count((*it)[2].str()))
			t::report_failure(__FILE__, __LINE__, "two commands " + (*it)[2].str());
		cmds[(*it)[2].str()] = Cmd{(*it)[1].str(), collapse((*it)[3].str())};
	}
	const std::map<std::string, std::string> settings = {
		{"max_map_servers", ", &settings::g_coop_max_map_servers, 0, 7"},
		{"mapserver_linger", ", &settings::g_coop_mapserver_linger, 0, 3600"},
		{"map_servers_rev", ", &settings::g_coop_map_servers_rev, 0, 1"},
	};
	for (const auto& s : settings)
		for (const std::string& name : {"srv_" + s.first, "coop_" + s.first})
		{
			const auto it = cmds.find(name);
			REQUIRE(it != cmds.end());
			// the old name is never saved (review A-REV-E-1, finding 7; tests/test_mode_review_e1.cpp)
			CHECK_EQ(it->second.cls, std::string(name.rfind("srv_", 0) == 0 ? "CCC_Integer" : "CCC_SrvOldName"));
			CHECK_EQ(it->second.rest, s.second);
		}
	const std::map<std::string, std::string> commands = {
		{"levels_status", "CCC_SrvLevelsStatus"},
		{"levels_audit", "CCC_SrvLevelsAudit"},
	};
	for (const auto& cmd : commands)
	{
		const auto now = cmds.find("srv_" + cmd.first);
		REQUIRE(now != cmds.end());
		CHECK_EQ(now->second.cls, cmd.second);
		CHECK(now->second.rest.empty());
		CHECK_EQ(cmds.count("coop_" + cmd.first), size_t(0));
	}
	const auto netstats = cmds.find("srv_netstats");
	REQUIRE(netstats != cmds.end());
	CHECK_EQ(netstats->second.cls, std::string("CCC_SrvNetStats"));
	CHECK(netstats->second.rest.empty());
	CHECK_EQ(cmds.size(), size_t(9));
	CHECK(has(collapse(body_of(code, R"(void\s+Execute)")), "levels::print_status();"));
	CHECK(calls(code, "levels\\s*::\\s*xfer_audit_now"));
}

TEST(mode_hooks_srv_stand_uses_canonical_console_names)
{
	const std::string stand = engine_src() + "/../../tools/stand/";
	for (const char* scenario : {"base_server.ps1", "carry_server.ps1", "phantoms_server.ps1"})
	{
		const std::string source = read_text(stand + scenario);
		CHECK(has(source, "'srv_levels_status'"));
		CHECK(!has(source, "'coop_levels_status'"));
	}
}

// The server's commands and table are registered where the Core's are, through the switchboard (the one place of the Core that names
// the layers): the commands before user.ltx is read (a machine's saved settings), the table with every Lua state. The co-op layer has
// none of its own; the levels register no command any more.
TEST(mode_hooks_layers_register_their_own)
{
	const std::string src = engine_src();
	const std::string board = code_of(read_text(src + "/xrGame/coop/coop_mode.cpp"));
	CHECK_EQ(collapse(body_of(board, R"(void\s+register_layers_console)")),
	    std::string("for (Layer* layer : layers().list) layer->register_console();"));
	CHECK_EQ(collapse(body_of(board, R"(void\s+register_layers_lua)")),
	    std::string("for (Layer* layer : layers().list) layer->register_lua(L);"));
	const std::string console = code_of(read_text(src + "/xrGame/coop/coop_console.cpp"));
	CHECK(calls(console, "register_layers_console"));
	CHECK(!calls(console, "levels\\s*::\\s*register_console"));
	CHECK(calls(code_of(read_text(src + "/xrGame/coop/coop_lua_tables.cpp")), "register_layers_lua"));
	const std::string levels = code_of(read_text(src + "/xrGame/coop/coop_levels.cpp"));
	CHECK(!std::regex_search(levels, std::regex(R"(\bCMD\d\s*\()")));
	CHECK(!has(levels, "\"coop_max_map_servers\""));
	const std::string layer = class_body(code_of(read_text(src + "/xrGame/coop/srv/coop_srv_mode.cpp")), "ServerLayer");
	CHECK_EQ(hook(layer, "register_console"), std::string("srv::register_console();"));
	CHECK_EQ(hook(layer, "register_lua"), std::string("srv::register_lua(L);"));
	const std::string coop = class_body(code_of(read_text(src + "/xrGame/coop/hostplay/coop_hostplay_mode.cpp")), "CoopLayer");
	CHECK_EQ(hook(coop, "register_console"), std::string("<none>"));
	CHECK_EQ(hook(coop, "register_lua"), std::string("steam::register_lua(L);")); // INTEG-C: Steam is the co-op's
}

TEST(mode_hooks_world_sync_reset_keeps_both_fanout_slots)
{
	const std::string src = engine_src();
	const std::string sync = collapse(code_of(read_text(src + "/xrGame/coop/coop_sync.cpp")));
	CHECK(has(sync, "&callgate::reset, &levels::reset, &forget_joining, &debug::on_session_started,"));
	CHECK(has(sync, "&callgate::reset, &levels::reset, &debug::reset, &forget_joining,"));
	const std::string levels = code_of(read_text(src + "/xrGame/coop/coop_levels.cpp"));
	CHECK_EQ(collapse(body_of(levels, R"(void\s+reset)")),
	    std::string("g.table.clear(); g.map_due = false; g.map_sent_at = 0; g.host_split = game_split(); "
	                "g.view = wire::LevelMapMsg(); g_mode_stamp.bump(); reset_layers_world_sync();"));
	const std::string header = code_of(read_text(src + "/xrCoop/coop_mode.h"));
	CHECK(has(collapse(class_body(header, "Layer")), "virtual void reset_world_sync() {}"));
	const std::string board = code_of(read_text(src + "/xrGame/coop/coop_mode.cpp"));
	CHECK_EQ(collapse(body_of(board, R"(void\s+reset_layers_world_sync)")),
	    std::string("for (Layer* layer : layers().list) layer->reset_world_sync();"));
	const std::string srv = code_of(read_text(src + "/xrGame/coop/srv/coop_srv_mode.cpp"));
	CHECK_EQ(hook(class_body(srv, "ServerLayer"), "reset_world_sync"),
	    std::string("mapserver::reset(); levels::xfer_reset();"));
	const std::string coop = code_of(read_text(src + "/xrGame/coop/hostplay/coop_hostplay_mode.cpp"));
	CHECK_EQ(hook(class_body(coop, "CoopLayer"), "reset_world_sync"), std::string("<none>"));
}

// The original coop and coop.levels keys have one owner even when srv publishes an alias.
TEST(levels_lua_rows_are_complete)
{
	const std::string src = engine_src();
	const std::string core = code_of(read_text(src + "/xrGame/coop/coop_levels.cpp"));
	const std::string srv = code_of(read_text(src + "/xrGame/coop/srv/coop_srv_script.cpp"));
	const std::string core_registrar = body_of(core, R"(void\s+register_lua)");
	const std::string srv_registrar = body_of(srv, R"(void\s+register_lua)");
	const std::vector<std::string> core_fills = {
		"lua_api::fill(L, nullptr, roles);",
		"lua_api::fill(L, \"levels\", registry);",
	};
	CHECK(lua_fills(core_registrar) == core_fills);

	const LuaRows core_roles = lua_rows(core_registrar, "roles");
	const LuaRows core_levels = lua_rows(core_registrar, "registry");
	const LuaRows srv_roles = lua_rows(srv_registrar, "coop_compat");
	const LuaRows srv_levels = lua_rows(srv_registrar, "levels_compat");
	CHECK_EQ(core_roles.size(), size_t(2));
	CHECK_EQ(core_levels.size(), size_t(7));
	CHECK_EQ(srv_roles.size(), size_t(4));
	CHECK_EQ(srv_levels.size(), size_t(14));

	LuaRows legacy;
	const auto collect = [&](const LuaRows& rows, const char* prefix) {
		for (const auto& row : rows)
		{
			const std::string key = prefix + row.first;
			if (!legacy.emplace(key, row.second).second)
				t::report_failure(__FILE__, __LINE__, key + " has two registrars");
		}
	};
	collect(core_roles, "coop.");
	collect(srv_roles, "coop.");
	collect(core_levels, "coop.levels.");
	collect(srv_levels, "coop.levels.");
	const char* const keys[] = {
		"coop.is_world_server", "coop.is_player", "coop.is_dedicated", "coop.dedicated_new_world", "coop.is_mirror", "coop.is_map_server",
		"coop.levels.split", "coop.levels.my_level", "coop.levels.level_of_player", "coop.levels.players_on",
		"coop.levels.online_at_server", "coop.levels.holder_of", "coop.levels.recall", "coop.levels.far_place",
		"coop.levels.body_stays", "coop.levels.level_name", "coop.levels.map_servers", "coop.levels.squads_at",
		"coop.levels.carried", "coop.levels.logic_put", "coop.levels.logic_bytes", "coop.levels.logic_look",
		"coop.levels.bridge_of_player", "coop.levels.talking", "coop.levels.talk_partner",
		"coop.levels.release_instance", "coop.levels.release_result",
	};
	CHECK_EQ(legacy.size(), sizeof(keys) / sizeof(*keys));
	for (const char* key : keys)
		if (legacy.count(key) != 1)
			t::report_failure(__FILE__, __LINE__, std::string("missing Lua key ") + key);
	CHECK_EQ(legacy["coop.levels.my_level"], std::string("lua_my_level"));

	// The reference bodies come from coop_levels.cpp at fc591c5aa.
	const std::pair<const char*, const char*> moved[] = {
		{"l_compat_is_world_server", R"(lua_pushboolean(L, mgr().active() && mode().decides_world()); return 1;)"},
		{"l_compat_is_map_server", R"(lua_pushboolean(L, net::client() && mode().leads_level()); return 1;)"},
		{"l_map_servers", R"(
	lua_newtable(L);
	int n = 0;
	if (mgr().is_host())
		for (const PeerId bridge : mapserver::host_bridges())
		{
			lua_newtable(L);
			lua_pushnumber(L, lua_Number(bridge));
			lua_setfield(L, -2, "bridge");
			lua_pushnumber(L, lua_Number(mapserver::level_of_bridge(bridge)));
			lua_setfield(L, -2, "level");
			lua_rawseti(L, -2, ++n);
		}
	return 1;
		)"},
		{"l_bridge_of_player", R"(
	u32 peer = 0;
	const PeerId bridge = arg_whole_u32(L, 1, double(kMaxPeerSlots - 1), peer) && mgr().is_host() && !on_host_level(PeerId(peer)) ?
	    mapserver::bridge_of(level_of_player(PeerId(peer))) :
	    kInvalidPeer;
	if (bridge == kInvalidPeer)
		lua_pushnil(L);
	else
		lua_pushnumber(L, lua_Number(bridge));
	return 1;
		)"},
		{"push_talk", R"(
	u32 peer = 0;
	BodyFacts facts;
	const bool told = arg_whole_u32(L, 1, double(kMaxPeerSlots - 1), peer) && mgr().is_host() && body_facts(join::proxy_of_peer(PeerId(peer)), facts);
	if (!partner)
		lua_pushboolean(L, told && facts.talking);
	else if (told && facts.talking && facts.partner != wire::kNoObject)
		lua_pushnumber(L, lua_Number(facts.partner));
	else
		lua_pushnil(L);
	return 1;
		)"},
		{"l_talking", R"(return push_talk(L, false);)"},
		{"l_talk_partner", R"(return push_talk(L, true);)"},
		{"l_holder_of", R"(
	u32 id = 0;
	const PeerId bridge = arg_whole_u32(L, 1, double(0xfffe), id) ? holder_of(u16(id)) : kInvalidPeer;
	if (bridge == kInvalidPeer)
		lua_pushnil(L);
	else
		lua_pushnumber(L, lua_Number(bridge));
	return 1;
		)"},
		{"l_recall", R"(
	u32 id = 0, ms = kRecallPinMs;
	const bool args = arg_whole_u32(L, 1, double(0xfffe), id) && (lua_isnoneornil(L, 2) || arg_whole_u32(L, 2, double(kRecallPinMaxMs), ms));
	lua_pushboolean(L, args && recall(u16(id), ms));
	return 1;
		)"},
		{"l_body_stays", R"(lua_pushboolean(L, host_body_stays(u16(lua_tonumber(L, 1)))); return 1;)"},
		{"l_squads_at", R"(
	u32 bridge = 0;
	lua_newtable(L);
	if (arg_whole_u32(L, 1, double(0xffff), bridge))
	{
		int n = 0;
		for (const u16 id : squads_at(PeerId(bridge)))
		{
			lua_pushnumber(L, lua_Number(id));
			lua_rawseti(L, -2, ++n);
		}
	}
	return 1;
		)"},
		{"l_logic_put", R"(
	size_t size = 0;
	const char* bytes = lua_tolstring(L, 1, &size);
	logic_put(bytes ? bytes : "", bytes ? size : 0);
	return 0;
		)"},
		{"l_logic_bytes", R"(
	const std::string& bytes = logic_bytes();
	lua_pushlstring(L, bytes.data(), bytes.size());
	return 1;
		)"},
		{"l_logic_look", R"(lua_pushboolean(L, logic_looking()); return 1;)"},
	};
	for (const auto& expected : moved)
		CHECK_EQ(collapse(body_of(srv, R"(\bint\s+)" + std::string(expected.first))), collapse(expected.second));

	const std::string script = code_of(read_text(src + "/xrGame/coop/coop_script.cpp"));
	CHECK(calls(body_of(script, R"(void\s+register_raw)"), "register_module_tables"));
	const std::string tables = code_of(read_text(src + "/xrGame/coop/coop_lua_tables.cpp"));
	CHECK(has(collapse(body_of(tables, R"(void\s+register_module_tables)")), "levels::register_lua(L); register_layers_lua(L);"));
}

TEST(mode_hooks_srv_lua_table)
{
	const std::string src = engine_src();
	const std::string code = code_of(read_text(src + "/xrGame/coop/srv/coop_srv_script.cpp"));
	const std::string registrar = body_of(code, R"(void\s+register_lua)");
	const std::vector<std::string> fills = {
		"lua_api::fill_global(L, \"srv\", fns);",
		"lua_api::fill(L, nullptr, coop_compat);",
		"lua_api::fill(L, \"levels\", levels_compat);",
	};
	CHECK(lua_fills(registrar) == fills);

	LuaRows srv = lua_rows(registrar, "fns");
	LuaRows compat = lua_rows(registrar, "coop_compat");
	LuaRows levels = lua_rows(registrar, "levels_compat");
	const char* const shared[] = {
		"split", "map_servers", "bridge_of_player", "holder_of", "recall", "body_stays", "squads_at",
		"logic_put", "logic_bytes", "logic_look", "talking", "talk_partner", "release_instance", "release_result",
	};
	for (const char* key : shared)
	{
		const std::string binding = std::string("l_") + key;
		CHECK_EQ(srv[key], binding);
		CHECK_EQ(levels[key], binding);
	}
	CHECK_EQ(srv["kill_record"], std::string("l_kill_record"));
	CHECK_EQ(srv["journal_done"], std::string("l_journal_done"));
	CHECK_EQ(srv["journal_done_state"], std::string("l_journal_done_state"));
	CHECK_EQ(srv.size(), size_t(21));
	CHECK_EQ(levels.size(), size_t(14));
	CHECK_EQ(compat.size(), size_t(4));

	const auto predicate = [&](const LuaRows& rows, const char* key, const char* answer) {
		const auto it = rows.find(key);
		REQUIRE(it != rows.end());
		CHECK_EQ(collapse(body_of(code, R"(\bint\s+)" + it->second)),
		    std::string("lua_pushboolean(L, ") + answer + "); return 1;");
	};
	predicate(srv, "is_dedicated", "dedicated::on()");
	predicate(srv, "dedicated_new_world", "dedicated::new_world()");
	predicate(srv, "is_map_server", "is_map_server()");
	predicate(srv, "split", "levels::split()");
	CHECK_EQ(compat["is_dedicated"], srv["is_dedicated"]);
	CHECK_EQ(compat["dedicated_new_world"], srv["dedicated_new_world"]);

	// An active co-op host decides its world. Only the dedicated process can answer true through srv.
	predicate(srv, "is_world_server", "dedicated::on() && is_world_server()");
	predicate(compat, "is_world_server", "mgr().active() && mode().decides_world()");
	predicate(compat, "is_map_server", "net::client() && mode().leads_level()");
}
