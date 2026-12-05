// Anomaly Coop unit tests: the state a zone starts in when it comes online. CCustomZone::load sets m_eZoneState from the
// entity's client_data with no OnStateSwitch, so no switch is relayed. Each machine reads its own client_data: the host's is
// written by its saves, a client's copy keeps what its join save or spawn packet carried (a client never saves). A zone the
// host turned off after the client's copy was made comes back armed on the client and never wakes there; the authority
// relays the state its zone starts in, and the copy takes it (apply_zone changes nothing when it is already there).
#include "test_util.h"

#include <algorithm>
#include <fstream>
#include <iterator>
#include <string>

namespace
{
std::string game_file(const char* name)
{
	std::string path = __FILE__;
	path.resize(path.find_last_of("\\/") + 1);
	std::ifstream in(path + "../engine/src/xrGame/" + name, std::ios::binary);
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

constexpr size_t npos = std::string::npos;
} // namespace

// The start state comes from client_data with no switch: that is why it must be relayed at all.
TEST(zone_start_state_load_sets_the_state_without_a_switch)
{
	const std::string load = slice(game_file("CustomZone.cpp"), "void CCustomZone::load(IReader& input_packet)", "\n}\n");
	REQUIRE(!load.empty());
	CHECK(load.find("m_eZoneState = eZoneStateDisabled;") != npos);
	CHECK(load.find("OnStateSwitch") == npos);
}

// The hook runs once the object is up: after the base spawn that loads client_data, at the end of the zone's own spawn.
TEST(zone_start_state_hook_ends_the_zones_spawn)
{
	const std::string spawn = slice(game_file("CustomZone.cpp"), "BOOL CCustomZone::net_Spawn(CSE_Abstract* DC)", "\n}\n");
	REQUIRE(!spawn.empty());
	const size_t base = spawn.find("if (!inherited::net_Spawn(DC))");
	const size_t hook = spawn.find("coop::objects::on_zone_spawn(this); // coop:");
	const size_t done = spawn.rfind("return (TRUE);");
	CHECK(base != npos && hook != npos && done != npos);
	CHECK(base < hook && hook < done);
	CHECK(spawn.find("on_zone_spawn", hook + std::string("coop::objects::on_zone_spawn").size()) == npos);
}

// Only the machine that runs the zone relays it, as a switch of it is relayed (on_zone_state), and only its state: a campfire's
// fire and a moving zone's phase have hooks of their own (campfire_turn_blocked, zone_anim_dt), so those fields stay "unchanged".
TEST(zone_start_state_is_relayed_by_the_authority_only)
{
	const std::string objects = game_file("coop/coop_objects.cpp");
	const std::string body = slice(objects, "void on_zone_spawn(CCustomZone* zone)", "\n}\n");
	REQUIRE(!body.empty());
	const size_t gate = body.find("if (!zone || !mode().decides_here())");
	const size_t state = body.find("e.state = u8(zone->ZoneState());");
	const size_t lock = body.find("xrCriticalSectionGuard guard(g_lock);");
	const size_t push = body.find("g_ev_zones.push_back(e);");
	CHECK(gate != npos && state != npos && lock != npos && push != npos);
	CHECK(gate < state && state < push && lock < push);
	CHECK(body.find("e.campfire") == npos);
	CHECK(body.find("e.anim") == npos);
	CHECK(body.find("g_zone_switch_ms") == npos); // no switch happened: a client's phase stays at its start
	CHECK(game_file("coop/coop_objects.h").find("void on_zone_spawn(CCustomZone* zone);") != npos);
}

// The relay rides the zone states the host already sends (host_flush_events): no new message.
TEST(zone_start_state_rides_the_zone_batch)
{
	const std::string flush = slice(game_file("coop/coop_objects.cpp"), "void host_flush_events()", "\n}\n");
	REQUIRE(!flush.empty());
	CHECK(flush.find("zones.swap(g_ev_zones);") != npos);
	CHECK(flush.find("Batcher b(Msg::ZoneState, u8(ZoneKind::Zones)") != npos);
}
