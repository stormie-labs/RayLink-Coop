// Anomaly Coop unit tests: personal map zones (xrCoop/coop_local_zones.h). A script_zone a client's script creates without
// a parent (Personal Adjustable Waypoint: the zone behind every pin and every right click on the PDA map) exists on that
// machine only, under an id the host lent it (coop_id_lease.h ClientPool). The book hands the ids out, keeps some of the
// lease for items, tells the host which ids it took (IdLeaseKeep) and keeps a released zone's id for the next zone.
#include "test_util.h"

#include "coop_id_lease.h"
#include "coop_local_zones.h"

#include <cstdlib>
#include <fstream>
#include <regex>
#include <set>
#include <sstream>
#include <string>
#include <vector>

using namespace coop;

namespace
{
// A pool the way client_on_lease fills it: the ids are reserved here, none is taken yet.
lease::ClientPool pool_of(size_t n, uint16_t first = 300)
{
	lease::ClientPool pool;
	std::vector<uint16_t> ids, rejected;
	for (size_t i = 0; i < n; ++i)
		ids.push_back(uint16_t(first + i));
	pool.add(1, ids, [](uint16_t) { return true; }, rejected);
	return pool;
}

bool reserve_ok(uint16_t) { return true; }
bool reserve_no(uint16_t) { return false; }
} // namespace

// The section is the map script's to say (the PAW adapter registers script_zone, coop.personal_section): with none registered
// no create is personal.
TEST(zones_which_creates_are_personal)
{
	zones::Sections none;
	CHECK(!none.has("script_zone"));
	CHECK(!zones::wants(none, "script_zone", zones::kNoId));
	zones::Sections sections;
	REQUIRE(sections.add("script_zone"));
	CHECK(sections.has("script_zone"));
	CHECK(!sections.has(""));
	CHECK(!sections.has("script_zone_2"));
	CHECK(!sections.has("Script_Zone"));
	CHECK(!sections.has("wpn_pm"));
	CHECK(!sections.has("anomaly_zone"));
	CHECK(zones::wants(sections, "script_zone", zones::kNoId)); // alife():create(section, pos, lvid, gvid): no parent
	CHECK(!zones::wants(sections, "script_zone", 0)); // into the actor: an item's business, never a zone
	CHECK(!zones::wants(sections, "script_zone", 1234));
	CHECK(!zones::wants(sections, "wpn_pm", zones::kNoId)); // a world spawn of anything else stays the host's
	CHECK(!zones::wants(sections, "", zones::kNoId));
}

// A script registers at every game start: the same section again is accepted; a name that is no section, and more sections
// than kMaxSections, are refused.
TEST(zones_personal_sections_are_registered_and_bounded)
{
	zones::Sections sections;
	CHECK(sections.add("script_zone"));
	CHECK(sections.add("script_zone"));
	CHECK_EQ(sections.size(), size_t(1));
	CHECK(!sections.add(""));
	CHECK(!sections.add(std::string(spawn::kMaxSection + 1, 'a')));
	CHECK(sections.add(std::string(spawn::kMaxSection, 'a')));
	CHECK(!sections.add("bad\nname"));
	CHECK(!sections.add("bad:name"));
	CHECK(!sections.add(std::string("script_zone\0x", 13)));
	CHECK(!sections.add("bad..name"));
	for (size_t i = sections.size(); i < zones::kMaxSections; ++i)
		REQUIRE(sections.add("zone_" + std::to_string(i)));
	CHECK(!sections.add("one_too_many"));
	CHECK(sections.add("script_zone")); // a registered one still is
	CHECK_EQ(sections.size(), zones::kMaxSections);
	sections.clear();
	CHECK(!sections.has("script_zone"));
}

TEST(zones_issue_takes_the_ids_of_the_pool_in_order)
{
	lease::ClientPool pool = pool_of(20);
	zones::Book book;
	const uint16_t a = book.issue(pool);
	const uint16_t b = book.issue(pool);
	CHECK_EQ(a, uint16_t(300));
	CHECK_EQ(b, uint16_t(301));
	CHECK(book.has(a) && book.has(b));
	CHECK(!pool.has(a) && !pool.has(b)); // an id is a zone's or the pool's, never both
	CHECK_EQ(pool.size(), size_t(18));
	CHECK_EQ(book.size(), size_t(2));
	CHECK(!book.has(302));
}

TEST(zones_leave_some_of_the_lease_to_items)
{
	lease::ClientPool pool = pool_of(zones::kKeepForItems + 3);
	zones::Book book;
	std::set<uint16_t> got;
	for (int i = 0; i < 10; ++i)
	{
		const uint16_t id = book.issue(pool);
		if (id != zones::kNoId)
			got.insert(id);
	}
	CHECK_EQ(got.size(), size_t(3)); // the pool never goes below kKeepForItems for a zone
	CHECK_EQ(pool.size(), zones::kKeepForItems);
	CHECK_EQ(book.issue(pool), zones::kNoId); // no id to spare: no zone (the old refusal, nil)
	CHECK_EQ(book.stats().refused, uint64_t(8)); // 7 of the ten asks of the loop, and this one
	// items still get every id that is left
	size_t items = 0;
	while (pool.take() != lease::kNoId)
		++items;
	CHECK_EQ(items, zones::kKeepForItems);
}

TEST(zones_an_empty_pool_gives_nothing)
{
	lease::ClientPool pool;
	zones::Book book;
	CHECK_EQ(book.issue(pool), zones::kNoId);
	CHECK_EQ(book.size(), size_t(0));
	lease::ClientPool exact = pool_of(zones::kKeepForItems); // exactly what items keep: nothing to spare
	CHECK_EQ(book.issue(exact), zones::kNoId);
	CHECK_EQ(exact.size(), zones::kKeepForItems);
}

TEST(zones_a_released_zone_keeps_its_id_for_the_next_zone)
{
	lease::ClientPool pool = pool_of(20);
	zones::Book book;
	const uint16_t id = book.issue(pool);
	CHECK((book.take_unsent(lease::kMaxIdsPerMsg) == std::vector<uint16_t>{id})); // told to the host once (IdLeaseKeep)
	std::vector<uint16_t> reserved;
	const zones::Fate fate = book.retire(id, [&reserved](uint16_t i) { reserved.push_back(i); return true; });
	CHECK(fate == zones::Fate::Spare);
	CHECK_EQ(reserved.size(), size_t(1)); // it is reserved again in the generator before it waits for a zone
	CHECK_EQ(reserved.front(), id);
	CHECK(!pool.has(id)); // not the items': the host keeps it for our zones, out of the lease
	CHECK(!book.has(id));
	CHECK(book.spare_has(id));
	CHECK_EQ(book.kept(), size_t(1));
	CHECK_EQ(pool.size(), size_t(19));
	// the next zone takes it before any id of the pool, and the host hears nothing of it
	CHECK_EQ(book.issue(pool), id);
	CHECK_EQ(pool.size(), size_t(19));
	CHECK(book.take_unsent(lease::kMaxIdsPerMsg).empty());
	CHECK_EQ(book.stats().reused, uint64_t(1));
	CHECK_EQ(book.stats().reported, uint64_t(1));
}

TEST(zones_an_id_that_is_not_a_zones_goes_nowhere)
{
	lease::ClientPool pool = pool_of(20);
	zones::Book book;
	const uint16_t id = book.issue(pool);
	int asked = 0;
	const auto counting = [&asked](uint16_t) { ++asked; return true; };
	CHECK(book.retire(999, counting) == zones::Fate::NotOurs); // an id nobody leased
	CHECK(book.retire(0, counting) == zones::Fate::NotOurs); // the actor
	CHECK(book.retire(lease::kNoId, counting) == zones::Fate::NotOurs);
	CHECK(book.retire(302, counting) == zones::Fate::NotOurs); // in the pool, not issued
	CHECK_EQ(asked, 0); // nothing was reserved for them
	CHECK_EQ(pool.size(), size_t(19));
	CHECK(book.retire(id, counting) == zones::Fate::Spare);
	CHECK(book.retire(id, counting) == zones::Fate::NotOurs); // a second release of the same zone changes nothing
	CHECK_EQ(asked, 1);
	CHECK_EQ(book.spare(), size_t(1)); // no id twice among the spares
	CHECK_EQ(pool.size(), size_t(19));
}

TEST(zones_an_id_the_generator_will_not_reserve_is_lost_not_kept)
{
	lease::ClientPool pool = pool_of(20);
	zones::Book book;
	const uint16_t id = book.issue(pool);
	CHECK(book.retire(id, reserve_no) == zones::Fate::Lost);
	CHECK(!pool.has(id)); // somebody else holds it here: never lent out again
	CHECK(!book.has(id));
	CHECK(!book.spare_has(id));
	CHECK_EQ(book.kept(), size_t(0));
	CHECK_EQ(pool.size(), size_t(19));
	CHECK_EQ(book.stats().lost, uint64_t(1));
}

TEST(zones_made_and_released_again_and_again_do_not_use_the_lease_up)
{
	lease::ClientPool pool = pool_of(lease::kLeaseSize);
	zones::Book book;
	std::vector<uint16_t> alive;
	size_t told = 0;
	for (int round = 0; round < 1000; ++round)
	{
		const uint16_t id = book.issue(pool);
		REQUIRE(id != zones::kNoId);
		alive.push_back(id);
		if (alive.size() > 5) // a few pins at a time, the oldest goes
		{
			CHECK(book.retire(alive.front(), reserve_ok) == zones::Fate::Spare);
			alive.erase(alive.begin());
		}
		told += book.take_unsent(lease::kMaxIdsPerMsg).size();
	}
	CHECK_EQ(book.size(), alive.size());
	CHECK_EQ(book.kept(), size_t(6)); // the most alive at once: the spares serve every later zone
	CHECK_EQ(told, size_t(6)); // the host kept six ids, never more
	CHECK_EQ(pool.size() + book.kept(), lease::kLeaseSize); // every id is somewhere, none given back to the host
	CHECK_EQ(book.stats().issued, uint64_t(1000));
	CHECK_EQ(book.stats().refused, uint64_t(0));
	CHECK_EQ(book.stats().lost, uint64_t(0));
}

TEST(zones_keep_at_most_kMaxKeptIds)
{
	lease::ClientPool pool = pool_of(lease::kMaxKeptIds + 50);
	zones::Book book;
	size_t made = 0;
	while (book.issue(pool) != zones::kNoId)
		++made;
	CHECK_EQ(made, lease::kMaxKeptIds); // the host keeps no more for one player: the next pin answers nil
	CHECK_EQ(pool.size(), size_t(50));
	CHECK_EQ(book.stats().refused, uint64_t(1));
	CHECK_EQ(book.take_unsent(1000).size(), lease::kMaxKeptIds);
}

TEST(zones_an_id_of_a_zone_that_was_not_made)
{
	lease::ClientPool pool = pool_of(20);
	zones::Book book;
	// the host was not told of it yet: it is still the lease's, the caller returns it there
	const uint16_t id = book.issue(pool);
	CHECK(book.cancel(id, reserve_ok) == zones::Fate::Lease);
	CHECK(!book.has(id));
	CHECK(!pool.has(id));
	CHECK(book.take_unsent(lease::kMaxIdsPerMsg).empty());
	CHECK_EQ(book.kept(), size_t(0));
	CHECK(book.cancel(id, reserve_ok) == zones::Fate::NotOurs);
	CHECK(book.cancel(500, reserve_ok) == zones::Fate::NotOurs);
	CHECK(book.retire(id, reserve_ok) == zones::Fate::NotOurs);
	// told already: the host keeps it for us, so it waits for the next zone
	const uint16_t told = book.issue(pool);
	CHECK_EQ(book.take_unsent(lease::kMaxIdsPerMsg).size(), size_t(1));
	CHECK(book.cancel(told, reserve_ok) == zones::Fate::Spare);
	CHECK(book.spare_has(told));
}

TEST(zones_a_new_world_forgets_them)
{
	lease::ClientPool pool = pool_of(20);
	zones::Book book;
	const uint16_t a = book.issue(pool);
	const uint16_t b = book.issue(pool);
	book.take_unsent(lease::kMaxIdsPerMsg);
	CHECK(book.retire(b, reserve_ok) == zones::Fate::Spare);
	book.issue(pool);
	book.clear();
	pool.clear(); // the ids went with the old generator (client_pump: lease_sync_world_locked), the host voided our kept ids
	CHECK_EQ(book.size(), size_t(0));
	CHECK_EQ(book.spare(), size_t(0));
	CHECK_EQ(book.kept(), size_t(0));
	CHECK(book.take_unsent(lease::kMaxIdsPerMsg).empty()); // nothing of the old world is told to the new one
	CHECK(!book.has(a));
	CHECK(book.retire(a, reserve_ok) == zones::Fate::NotOurs); // a release of a zone of the old world
	CHECK_EQ(pool.size(), size_t(0));
}

TEST(zones_a_zone_forgotten_with_its_world_is_not_told)
{
	lease::ClientPool pool = pool_of(20);
	zones::Book book;
	const uint16_t id = book.issue(pool);
	CHECK(book.forget(id));
	CHECK(!book.forget(id));
	CHECK(!book.has(id) && !book.spare_has(id));
	CHECK(book.take_unsent(lease::kMaxIdsPerMsg).empty());
	CHECK_EQ(book.kept(), size_t(0));
}

// ---------------------------------------------------------------- the engine's release of a zone (report #859)
// local_zone_release (engine/src/xrGame/coop/coop_local_zones.cpp) cannot be linked into this exe; tests/tools/test_local_zone_release.py
// runs it over stubs. This guard keeps its wiring in the native suite: a zone of ours released while the world is not ready (the
// client leaves it: a disconnect, a rejoin, a load; builds 56-57 gave one red line per zone and then the stock release a client's
// world call cannot make) is taken out of the book and handled here, without a line and without the stock release.
// COOP_REQUESTS_CPP=<file> reads that copy instead of the tree's (mutation checks).
namespace
{
std::string zones_requests_source()
{
	std::string path;
	if (const char* other = std::getenv("COOP_REQUESTS_CPP"))
		path = other;
	else
	{
		const std::string here = __FILE__;
		const size_t slash = here.find_last_of("/\\");
		path = (slash == std::string::npos ? std::string(".") : here.substr(0, slash) + "/..") +
		       "/engine/src/xrGame/coop/coop_local_zones.cpp";
	}
	std::ifstream in(path, std::ios::binary);
	if (!in.good())
		t::report_failure(__FILE__, __LINE__, "cannot read " + path);
	std::ostringstream out;
	out << in.rdbuf();
	return out.str();
}

// One top-level function (it closes at the start of a line), comments dropped, white space folded. Empty when absent.
std::string zones_function_of(const std::string& source, const char* signature)
{
	const size_t start = source.find(signature);
	if (start == std::string::npos)
		return std::string();
	const size_t end = source.find("\n}", start);
	if (end == std::string::npos)
		return std::string();
	std::string body = std::regex_replace(source.substr(start, end + 2 - start), std::regex(R"(//[^\n]*)"), "");
	return std::regex_replace(body, std::regex(R"(\s+)"), " ");
}
} // namespace

TEST(zones_a_release_while_the_world_goes_is_retired_quietly)
{
	const std::string code = zones_function_of(zones_requests_source(), "bool local_zone_release(");
	REQUIRE(!code.empty());
	const size_t has = code.find("if (!g_zones.has(id)) return false;");
	const size_t going = code.find("if (!lease_world_ready()) {");
	const size_t red = code.find("is not an offline object of ours here");
	CHECK(has != std::string::npos);
	CHECK(going != std::string::npos);
	CHECK(red != std::string::npos);
	if (has == std::string::npos || going == std::string::npos || red == std::string::npos)
		return;
	CHECK(has < going); // only a zone of ours
	CHECK(going < red); // before the red line of a ready world
	const size_t close = code.find('}', going);
	REQUIRE(close != std::string::npos);
	const std::string branch = code.substr(going, close - going);
	CHECK(branch.find("g_zones.forget(id)") != std::string::npos); // out of the book: its id goes with that world's pool
	CHECK(branch.find("++g_lc.zones_left") != std::string::npos);
	CHECK(branch.find("return true;") != std::string::npos); // handled: no stock release
	CHECK(branch.find("Msg(") == std::string::npos); // no line
	CHECK(branch.find("release(") == std::string::npos); // nothing released from a world that is going
}
