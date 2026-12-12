// Anomaly Coop unit tests: when the host sends the place of a task's target (xrCoop/coop_task_target.h, tasks audit C1:
// a client's spot, edge pointer and compass stood at the place the target had when the client joined).
#include "test_util.h"

#include <algorithm>
#include <fstream>
#include <iterator>
#include <regex>

#include "coop_task_target.h"

using coop::task_target::due;
using coop::task_target::kMinGapMs;
using coop::task_target::moved;
using coop::task_target::Place;

namespace
{
Place at(float x, float y, float z, uint16_t vertex)
{
	Place p;
	p.x = x;
	p.y = y;
	p.z = z;
	p.game_vertex = vertex;
	return p;
}
} // namespace

// A new target goes out at once, whatever the clock says.
TEST(task_target_first_place_is_sent)
{
	const Place p = at(1, 2, 3, 7);
	CHECK(due(Place(), 0, p, 1));
	CHECK(due(Place(), 0, p, 500000));
}

// Standing still costs nothing.
TEST(task_target_standing_still_is_not_sent)
{
	const Place p = at(100, 0, 100, 7);
	CHECK(!due(p, 1000, p, 1000 + 10 * kMinGapMs));
	CHECK(!due(p, 1000, at(104, 0, 100, 7), 1000 + 10 * kMinGapMs));
}

TEST(task_target_a_walk_is_sent)
{
	const Place p = at(100, 0, 100, 7);
	CHECK(due(p, 1000, at(105, 0, 100, 7), 1000 + kMinGapMs));
	CHECK(due(p, 1000, at(100, 6, 100, 7), 1000 + kMinGapMs));
	CHECK(moved(p, at(103, 4, 100, 7))); // exactly 5 m
}

// A target that runs still goes out at most once per gap.
TEST(task_target_rate_limit)
{
	const Place p = at(100, 0, 100, 7);
	CHECK(!due(p, 1000, at(900, 0, 100, 7), 1000 + kMinGapMs - 1));
	CHECK(due(p, 1000, at(900, 0, 100, 7), 1000 + kMinGapMs));
}

// Another game vertex can be another level: the name of the map comes from it, however near the numbers are.
TEST(task_target_new_game_vertex_is_a_move)
{
	const Place p = at(100, 0, 100, 7);
	CHECK(moved(p, at(100, 0, 100, 8)));
	CHECK(due(p, 1000, at(100, 0, 100, 8), 1000 + kMinGapMs));
	CHECK(!due(p, 1000, at(100, 0, 100, 8), 1000 + kMinGapMs - 1));
}

// --- client: what it does with the host's place (owner 2026-11-07, GAMMA "General cleanup": the markers differ)
using coop::task_target::Here;
using coop::task_target::Take;
using coop::task_target::take;

TEST(task_target_default_here_has_no_authority_or_object)
{
	CHECK(!std::is_aggregate_v<Here>); // plain default initialization must use the same defaults as Here{}
	Here h{};
	CHECK(!h.level_object && !h.map_authority);
	h.known = h.online = true;
	CHECK(take(h) == Take::Online);
}

namespace
{
Here here(bool known, bool online, bool level_object, bool map_authority)
{
	Here h;
	h.known = known;
	h.online = online;
	h.level_object = level_object;
	h.map_authority = map_authority;
	return h;
}
} // namespace

// A dominance task's target is a squad the host keeps online (squad.force_online). A squad has no game object of its own
// (CSE_ALifeOnlineOfflineGroup::switch_online brings its members online, not itself): the spot and the compass read the
// squad's server entity, and on a client nothing moves an online squad's entity (the commander's binder that copies his
// place into it, sim_squad_scripted:update, runs on the host only). The host's place is the only one there is.
TEST(task_target_online_squad_takes_the_hosts_place)
{
	CHECK(take(here(true, true, false, false)) == Take::Online);
}

// An online creature is a game object here: its spot follows that object, which the host's updates move.
TEST(task_target_online_object_follows_itself)
{
	CHECK(take(here(true, true, true, false)) == Take::Follow);
	CHECK(take(here(true, true, true, true)) == Take::Follow);
}

TEST(task_target_offline_copy_takes_the_hosts_place)
{
	CHECK(take(here(true, false, false, false)) == Take::Offline);
	CHECK(take(here(true, false, false, true)) == Take::Offline); // as before on a map server: offline is the world server's
}

// A map server computes its own level: the commander's binder runs there and moves the squad.
TEST(task_target_online_squad_of_a_map_server_is_its_own)
{
	CHECK(take(here(true, true, false, true)) == Take::Own);
}

TEST(task_target_unknown_here)
{
	CHECK(take(here(false, false, false, false)) == Take::Unknown);
	CHECK(take(here(false, true, true, true)) == Take::Unknown);
}

// An online item in a holder goes with its holder (its game object is the holder's business): not placed.
TEST(task_target_online_held_item_goes_with_its_holder)
{
	Here h = here(true, true, false, false);
	h.held = true;
	CHECK(take(h) == Take::Follow);
	h.online = false;
	CHECK(take(h) == Take::Offline); // offline it took the host's place before, and still does
}

// The "unknown here" line: the first one at once, then once a minute per id.
TEST(task_target_unknown_log_rate)
{
	using coop::task_target::kUnknownLogMs;
	using coop::task_target::log_due;
	CHECK(log_due(0, 5));
	CHECK(!log_due(1000, 1000 + kUnknownLogMs - 1));
	CHECK(log_due(1000, 1000 + kUnknownLogMs));
}

// The native harness cannot construct a CGameTaskManager. Check the engine's diagnostic gate and the counter it protects.
TEST(task_target_unknown_log_requires_a_local_task_but_always_counts)
{
	std::string path = __FILE__;
	path.resize(path.find_last_of("\\/") + 1);
	std::ifstream in(path + "../engine/src/xrGame/coop/coop_story_targets.cpp", std::ios::binary);
	REQUIRE(in.good());
	const std::string src((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
	const size_t first = src.find("void log_unknown_target(");
	REQUIRE(first != std::string::npos);
	const size_t last = src.find("void note_target_rx(", first);
	REQUIRE(last != std::string::npos);
	const std::string body = src.substr(first, last - first);
	CHECK(std::regex_search(body, std::regex(R"(\{\s*\+\+g_target_unknown;)")));
	CHECK(std::regex_search(body, std::regex(R"(m_map_object_id == local\)[\s\S]+if \(!by\)\s*return;)")));
	const size_t guard = body.find("if (!by)");
	const size_t stamp = body.find("task_target::unknown_line(seen, now)");
	const size_t asked = body.find("is unknown here: asked the host for it");
	const size_t still = body.find("! [coop] story: task target %u of the host (task '%s') is still unknown here");
	CHECK(guard < stamp && stamp < asked && asked < still && still != std::string::npos);
	// the first sighting is asked for at once: only a target still unknown after the ask is a "!" line
	CHECK(body.find("! [coop] story: task target %u of the host (task '%s') is unknown here") == std::string::npos);
}

// #437: the first sighting of an unknown target is the ask, not a failure; the "!" comes when a later place of the host finds
// it still unknown kAskAnswerMs after the ask, then once a minute.
TEST(task_target_unknown_is_a_failure_only_after_the_ask)
{
	using namespace coop::task_target;
	UnknownSeen seen;
	CHECK(unknown_line(seen, 1000) == UnknownLine::Asked);
	CHECK(unknown_line(seen, 1000 + kAskAnswerMs - 1) == UnknownLine::None);
	CHECK(unknown_line(seen, 1000 + kAskAnswerMs) == UnknownLine::StillUnknown);
	CHECK(unknown_line(seen, 1000 + kAskAnswerMs + kUnknownLogMs - 1) == UnknownLine::None);
	CHECK(unknown_line(seen, 1000 + kAskAnswerMs + kUnknownLogMs) == UnknownLine::StillUnknown);
	UnknownSeen at_zero;
	CHECK(unknown_line(at_zero, 0) == UnknownLine::Asked);
	CHECK(unknown_line(at_zero, 0) == UnknownLine::None); // a clock at 0 still counts as asked
	CHECK(unknown_line(at_zero, kAskAnswerMs + 1) == UnknownLine::StillUnknown);
}


namespace
{
std::string engine_source(const char* name)
{
	std::string path = __FILE__;
	path.resize(path.find_last_of("\\/") + 1);
	std::ifstream in(path + "../engine/src/xrGame/coop/" + name, std::ios::binary);
	std::string src((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
	src.erase(std::remove(src.begin(), src.end(), '\r'), src.end()); // a slice ends at "\n}\n" whatever the checkout's line ends
	return src;
}

std::string slice(const std::string& src, const char* from, const char* to)
{
	const size_t first = src.find(from);
	if (first == std::string::npos)
		return std::string();
	const size_t last = src.find(to, first);
	return src.substr(first, last == std::string::npos ? std::string::npos : last - first);
}
} // namespace

// A target the client has no copy of is asked for: its spot, HUD mark and compass read that copy, and an offline target is
// mirrored only when it spawns or switches. Only the Unknown branch asks; a known target is placed as before.
TEST(task_target_unknown_target_is_asked_for)
{
	const std::string body = slice(engine_source("coop_story_targets.cpp"), "void client_on_task_targets(", "\n}\n");
	REQUIRE(!body.empty());
	const size_t unknown = body.find("if (take == task_target::Take::Unknown)");
	const size_t log = body.find("log_unknown_target(id, local, now);", unknown);
	const size_t ask = body.find("entities::client_ask_missing(local);", unknown);
	const size_t skip = body.find("continue;", unknown);
	CHECK(unknown != std::string::npos && log != std::string::npos && ask != std::string::npos);
	CHECK(log < ask && ask < skip);
	CHECK(body.find("client_ask_missing") == ask + std::string("entities::").size()); // nothing before it asks
	CHECK(body.find("client_ask_missing", ask + std::string("entities::client_ask_missing").size()) == std::string::npos);
}

// Server: a creature a map server holds is marked online in the world server's ALife (mark_object; a member bound into a squad
// held there, coop_bind_members). The stock add_online drops a creature's offline path (brain().on_switch_online); the mark
// does it too. A kept path makes draw_level_position, the place a task target is sent from (target_place), walk the edge it had
// here from the game vertex the map server reports, instead of the place that map server reports.
TEST(srv_creature_online_at_a_map_server_keeps_no_offline_path)
{
	const std::string path = engine_source("../alife_monster_detail_path_manager.cpp");
	const std::string draw = slice(path, "Fvector CALifeMonsterDetailPathManager::draw_level_position(", "\n}\n");
	REQUIRE(!draw.empty());
	CHECK(std::regex_search(draw, std::regex(R"(if \(path\(\)\.empty\(\)\)\s*return \(object\(\)\.get_object\(\)\.Position\(\)\);)")));
	CHECK(std::regex_search(slice(path, "void CALifeMonsterDetailPathManager::on_switch_online(", "\n}\n"),
	    std::regex(R"(m_path\.clear\(\);)")));

	const std::string alife = engine_source("srv/coop_levels_alife.cpp");
	const std::string drop = slice(alife, "void drop_offline_path(", "\n}\n");
	CHECK(std::regex_search(drop, std::regex(R"(smart_cast<CSE_ALifeMonsterAbstract\*>\(e\)\)\s*m->brain\(\)\.on_switch_online\(\);)")));
	const std::string mark = slice(alife, "void mark_object(", "\n}\n");
	REQUIRE(!mark.empty());
	CHECK(std::regex_search(mark, std::regex(R"(m\.second->m_bOnline = true;[^\n]*\n\s*drop_offline_path\(m\.second\);)")));
	CHECK(std::regex_search(mark, std::regex(R"(e->m_bOnline = true;\s*drop_offline_path\(e\);)")));

	const std::string squad = engine_source("srv/coop_squad_journal.cpp");
	const std::string bind = slice(squad, "::coop_bind_members(", "\n}\n");
	REQUIRE(!bind.empty());
	CHECK(std::regex_search(bind, std::regex(R"(monster->m_bOnline = m_bOnline;\s*if \(m_bOnline\)\s*monster->brain\(\)\.on_switch_online\(\);)")));
}

// The ask is the roster's own missing-entity repair: paced per id (reconcile::Watch), merged in the queue, sent at the rate of
// StateDumpRequest by client_reconcile. Only a live copy of a world asks; the id goes out in the host's numbering.
TEST(task_target_ask_is_the_rosters_missing_entity_repair)
{
	const std::string roster = engine_source("coop_roster.cpp");
	const std::string body = slice(roster, "void client_ask_missing(u16 id)", "\n}\n");
	REQUIRE(!body.empty());
	CHECK(body.find("id == kNoId") != std::string::npos);
	CHECK(body.find("!mgr().is_live_client()") != std::string::npos);
	CHECK(body.find("const u16 id_host = join::to_host(id);") != std::string::npos);
	const size_t allow = body.find("if (g_rc_watch.allow(id_host, mgr().now_ms()))");
	const size_t push = body.find("g_rc_repairs.push(id_host, reconcile::kAskMissing);");
	CHECK(allow != std::string::npos && push != std::string::npos && allow < push);
	// exported: declared in coop_roster.h and defined outside the file's anonymous namespace
	CHECK(engine_source("coop_roster.h").find("void client_ask_missing(u16 id);") != std::string::npos);
	const size_t def = roster.find("void client_ask_missing(u16 id)");
	const size_t open = roster.rfind("\nnamespace\n{", def);
	const size_t close = roster.rfind("} // namespace\n", def);
	CHECK(open == std::string::npos || (close != std::string::npos && close > open));
}

// A target that became known drops its record: a later unknown spell is asked for anew, without "!".
TEST(task_target_known_target_forgets_its_unknown_spell)
{
	const std::string body = slice(engine_source("coop_story_targets.cpp"), "void client_on_task_targets(", "\n}\n");
	REQUIRE(!body.empty());
	const size_t skip = body.find("continue;", body.find("if (take == task_target::Take::Unknown)"));
	const size_t erase = body.find("g_target_unknown_logged.erase(id);");
	CHECK(skip != std::string::npos && erase != std::string::npos && skip < erase);
}
