// Anomaly Coop unit tests: how a new entity of the deciding process reaches the other machines when its ALife does not register
// it (xrCoop/coop_spawn.h relays_as_local). A bolt that a script makes in a player's character goes out with EntityLocal from the
// process that decides for him: the co-op host, the map server of his map (the world server has no map with game objects, so a
// create there for a character takes the registering spawn_item and its EntitySpawn). One that the deciding process's own actor
// or an NPC holds is announced to nobody. A client's machine and single player never announce anything; an entity the ALife
// registers goes out with the registry's EntitySpawn. Each process kind with its own answers (tests/support/fake_mode.h); the
// engine call sites are run by tests/tools/test_script_spawn_relay.py.
#include "test_util.h"

#include "coop_spawn.h"
#include "support/fake_mode.h"

#include <string>
#include <string_view>

namespace
{
// What each kind does with an unregistered entity it made in a player's character: true = announced with EntityLocal.
bool relays_unregistered(std::string_view kind)
{
	return kind == "coop_host" || kind == "world_server" || kind == "map_server";
}

std::string said(const char* kind, bool relayed) { return std::string(kind) + (relayed ? " relays" : " keeps it"); }
} // namespace

TEST(local_relay_of_an_unregistered_entity_per_process_kind)
{
	for (const t::ModeCase& c : t::mode_cases())
	{
		t::FakeMode m(c);
		const bool in_session = std::string_view(c.name) != "none";
		CHECK_EQ(said(c.name, coop::spawn::relays_as_local(in_session, m.decides_here(), false, true)),
		    said(c.name, relays_unregistered(c.name)));
	}
}

TEST(local_relay_never_repeats_the_registry_spawn)
{
	for (const t::ModeCase& c : t::mode_cases())
	{
		t::FakeMode m(c);
		CHECK_EQ(said(c.name, coop::spawn::relays_as_local(true, m.decides_here(), true, true)), said(c.name, false));
	}
}

TEST(local_relay_only_for_what_a_player_holds)
{
	// the deciding process's own actor or an NPC holds it: no other machine needs it (the stock keeps an NPC's bolt local)
	for (const t::ModeCase& c : t::mode_cases())
	{
		t::FakeMode m(c);
		CHECK_EQ(said(c.name, coop::spawn::relays_as_local(true, m.decides_here(), false, false)), said(c.name, false));
	}
}

TEST(local_relay_needs_a_session)
{
	for (const t::ModeCase& c : t::mode_cases())
	{
		t::FakeMode m(c);
		CHECK(!coop::spawn::relays_as_local(false, m.decides_here(), false, true));
	}
}
