// Anomaly Coop unit tests: a client's own actor in the world it is leaving (xrGame/coop/coop_survival.cpp leaving_world,
// ignores_hits, intercept_actor_kill).
//
// From LoadWait Prepared (a group load), a rejoin or a map change until the next world's save loads, a client is in phase
// ReceivingWorld: its old level still runs, survival is not live there (live() = decides_world() || is_live_client()) and the
// router no longer drops the hits of the host's creatures (coop_events.cpp router_on: LoadingWorld or Live). The player's
// condition already went with him (players::condition_carry_take) or the host's record replaces it, and a downed player was
// stood up at a few hundredths of health when the world was left (leave_session). Before, one hit of the creature that downed
// him was the stock death there, with every death handler of the game's scripts, in a world nobody plays any more. The
// native runner cannot link xrGame, so the shape of the guard is checked in the source.
//
// Per mode: Core, no mode branch. Co-op client (group load, rejoin) and Server client (map change, rejoin): the departing
// actor takes no hit and does not die the stock way. The world server, a map server and the Co-op host decide their world:
// survival is live there and nothing changes.
#include "test_util.h"

#include <fstream>
#include <sstream>
#include <string>

namespace
{
std::string leaving_source(const char* file)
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
std::string leaving_function(const std::string& code, const char* signature)
{
	const size_t start = code.find(signature);
	REQUIRE(start != std::string::npos);
	const size_t end = code.find("\n}", start);
	REQUIRE(end != std::string::npos);
	return code.substr(start, end - start);
}

constexpr size_t kNotFound = std::string::npos;
} // namespace

TEST(survival_leaving_world_is_a_client_receiving_the_next_world)
{
	const std::string survival = leaving_source("coop_survival.cpp");
	const size_t at = survival.find("bool leaving_world()");
	REQUIRE(at != kNotFound);
	const std::string body = survival.substr(at, survival.find('}', at) - at);
	CHECK(body.find("mgr().active()") != kNotFound);
	CHECK(body.find("!mode().decides_world()") != kNotFound); // the world server and a map server decide their world: live
	CHECK(body.find("Phase::ReceivingWorld") != kNotFound);
	CHECK(body.find("Phase::LoadingWorld") == kNotFound); // held by own_condition_held and the router from there on
}

TEST(survival_leaving_world_drops_every_hit_of_the_own_actor)
{
	// Not live: in the world being left every hit is dropped; with no session or in a world still loading, as before.
	const std::string hits = leaving_function(leaving_source("coop_survival.cpp"), "bool ignores_hits()");
	const size_t not_live = hits.find("if (!live())");
	const size_t leaving = hits.find("return leaving_world();");
	const size_t life = hits.find("const Life l = g_me.life;");
	REQUIRE(not_live != kNotFound && leaving != kNotFound && life != kNotFound);
	CHECK(not_live < leaving && leaving < life);
}

TEST(survival_leaving_world_has_no_stock_death_effector)
{
	// ActorCondition.cpp starts the stock death effector under 0.05 health unless survival suppresses it; a downed player
	// stood up at the world's leave is below that.
	const std::string survival = leaving_source("coop_survival.cpp");
	CHECK(survival.find("bool suppress_death_effector() { return live() || leaving_world(); }") != kNotFound);
}

TEST(survival_leaving_world_refuses_the_stock_death_of_the_own_actor)
{
	// The own actor's kill in the world being left: refused before the "not live" exit lets the stock death run. It does not
	// go down (no Wounded hook): nothing of that world counts, the next world brings the player's condition.
	const std::string kill = leaving_function(leaving_source("coop_survival.cpp"), "bool intercept_actor_kill(CEntity* victim, u16 killer_id)");
	const size_t leaving = kill.find("leaving_world()");
	const size_t not_live = kill.find("if (!victim || !live())");
	REQUIRE(leaving != kNotFound && not_live != kNotFound);
	CHECK(leaving < not_live);
	const std::string guard = kill.substr(leaving, not_live - leaving);
	CHECK(guard.find("g_actor") != kNotFound); // only this machine's own actor
	CHECK(guard.find("return true;") != kNotFound);
	CHECK(guard.find("kDownHealth") == kNotFound && guard.find("g_hook_life") == kNotFound);
}
