// Anomaly Coop unit tests: a container reached through another object (xrCoop/coop_container_reach.h). Hideout Furniture keeps the
// box of a workbench, a stove or an artefact harvester 50 m under it and opens it from the furniture's dialog; the decider measured a
// client's move into or out of it, and a removal from it, at the box (coop_requests_moves.cpp host_move / host_destroy, 15 m), so every
// one was refused as too far and only the host could use the box. The decider's Lua links the box to the object it is reached
// through (coop.items.reach_through) and the reach is measured there. The book is tested here; its wiring in the engine is read in
// the source (the engine is not built here), as test_trade_permit.cpp does. The mode does not enter: the co-op host and the map
// server of the player's level run the same code.
#include "test_util.h"

#include "coop_container_reach.h"

#include <fstream>
#include <iterator>
#include <string>

using namespace coop::container_reach;

namespace
{
constexpr uint16_t kBox = 650;
constexpr uint16_t kBench = 610;

// engine/src/xrGame/<name>, next to this source file (tests\ -> ..\engine\src\xrGame)
std::string game_source(const char* name)
{
	std::string here = __FILE__;
	const size_t slash = here.find_last_of("\\/");
	here.resize(slash == std::string::npos ? 0 : slash);
	std::ifstream f(here + "/../engine/src/xrGame/" + name, std::ios::binary);
	return std::string((std::istreambuf_iterator<char>(f)), std::istreambuf_iterator<char>());
}

// From `head` to the closing brace at column 0; "" if `head` is missing.
std::string function_body(const std::string& src, const std::string& head)
{
	const size_t at = src.find(head);
	if (at == std::string::npos)
		return std::string();
	const size_t end = src.find("\n}", at);
	return src.substr(at, end == std::string::npos ? std::string::npos : end - at);
}

bool has(const std::string& body, const char* what) { return body.find(what) != std::string::npos; }
} // namespace

// A box is reached through the object it is linked to; without a link, at itself.
TEST(container_reach_a_linked_box_is_reached_through_its_object)
{
	Book book;
	CHECK_EQ(book.through(kBox), kNone);
	REQUIRE(book.link(kBox, kBench));
	CHECK_EQ(book.through(kBox), kBench);
	CHECK_EQ(book.through(kBench), kNone); // the furniture itself is no linked box
	CHECK_EQ(book.size(), size_t(1));
	REQUIRE(book.link(kBox, kBench)); // asked again: the same link
	CHECK_EQ(book.size(), size_t(1));
	CHECK(book.unlink(kBox));
	CHECK_EQ(book.through(kBox), kNone);
	CHECK(!book.unlink(kBox));
}

// One link per box and one per object: the furniture's new box replaces its old link (a box made again after a lost one), and a
// box linked to another object leaves the first.
TEST(container_reach_one_link_per_box_and_per_object)
{
	Book book;
	REQUIRE(book.link(kBox, kBench));
	REQUIRE(book.link(651, kBench)); // the bench's new box
	CHECK_EQ(book.through(kBox), kNone);
	CHECK_EQ(book.through(651), kBench);
	REQUIRE(book.link(651, 612)); // the box now opens from another bench
	CHECK_EQ(book.through(651), uint16_t(612));
	CHECK_EQ(book.size(), size_t(1));
}

// No id outside 1..0xfffe, no box linked to itself; 0 is the decider's own actor.
TEST(container_reach_refuses_bad_links)
{
	Book book;
	CHECK(!book.link(0, kBench));
	CHECK(!book.link(kNone, kBench));
	CHECK(!book.link(kBox, 0));
	CHECK(!book.link(kBox, kNone));
	CHECK(!book.link(kBox, kBox));
	CHECK_EQ(book.size(), size_t(0));
	CHECK_EQ(object_of(650.0), uint16_t(650));
	CHECK_EQ(object_of(0.0), kNone);
	CHECK_EQ(object_of(65535.0), kNone);
	CHECK_EQ(object_of(650.5), kNone);
	CHECK_EQ(object_of(-1.0), kNone);
}

// The book is bounded: a link past kMaxLinks replaces the oldest (it is made again at that box's next open), never refused.
TEST(container_reach_book_is_bounded_and_replaces_the_oldest)
{
	Book book;
	for (size_t i = 0; i < kMaxLinks; ++i)
		REQUIRE(book.link(uint16_t(1000 + i), uint16_t(5000 + i)));
	CHECK_EQ(book.size(), kMaxLinks);
	CHECK_EQ(book.evicted(), uint64_t(0));
	REQUIRE(book.link(1000, 5000)); // asked again: it becomes the newest
	REQUIRE(book.link(9000, 9500));
	CHECK_EQ(book.size(), kMaxLinks);
	CHECK_EQ(book.evicted(), uint64_t(1));
	CHECK_EQ(book.through(1001), kNone); // the oldest one went
	CHECK_EQ(book.through(1000), uint16_t(5000));
	CHECK_EQ(book.through(9000), uint16_t(9500));
	book.clear();
	CHECK_EQ(book.size(), size_t(0));
	CHECK_EQ(book.through(9000), kNone);
}

// The decider measures a client's move into or out of a container, and a removal from one, at the object the container is reached
// through: the box under the furniture is within reach of a player at the furniture. The stock rule stands without a link.
TEST(container_reach_moves_and_removals_measure_at_the_object)
{
	const std::string src = game_source("coop/coop_requests_moves.cpp");
	REQUIRE(!src.empty());
	const std::string move = function_body(src, "Reason host_move(");
	REQUIRE(!move.empty());
	CHECK(has(move, "position_of(q.proxy).distance_to(position_of(reach_point(far_side))) > kReachRange"));
	CHECK(!has(move, "distance_to(position_of(far_side))"));
	const std::string destroy = function_body(src, "Reason host_destroy(");
	REQUIRE(!destroy.empty());
	CHECK(has(destroy, "position_of(q.proxy).distance_to(position_of(reach_point(root))) > kReachRange"));
	CHECK(!has(destroy, "distance_to(position_of(root))"));
	// the root container's link, while the object it is reached through is here; else the side itself
	const std::string point = function_body(src, "u16 reach_point(");
	REQUIRE(!point.empty());
	CHECK(has(point, "reach_book().through(events::root_of(id))"));
	CHECK(has(point, "world::server_entity(through)"));
	// a new world forgets the links of the old one
	const std::string book = function_body(src, "container_reach::Book& reach_book(");
	REQUIRE(!book.empty());
	CHECK(has(book, "join::world_generation()"));
	CHECK(has(book, "g_reach_book.clear()"));
}

// coop.items.reach_through(box, through | nil): only where the process decides, only an inventory box, only an object that is no
// player's character; the registrar of coop.items names it.
TEST(container_reach_lua_links_only_on_the_decider)
{
	const std::string src = game_source("coop/coop_requests_moves.cpp");
	const std::string lua = function_body(src, "int lua_reach_through(lua_State* L)");
	REQUIRE(!lua.empty());
	CHECK(has(lua, "mode().decides_here()"));
	CHECK(has(lua, "lua_api::arg_object_id(L, 1, box)"));
	CHECK(has(lua, "smart_cast<CSE_ALifeInventoryBox*>(world::server_entity(box))"));
	CHECK(has(lua, "is_player(through)"));
	CHECK(has(lua, "reach_book().unlink(box)"));
	CHECK(has(lua, "reach_book().link(box, through)"));
	const std::string registrar = function_body(game_source("coop/coop_initial_state.cpp"), "void register_lua(lua_State* L)");
	REQUIRE(!registrar.empty());
	CHECK(has(registrar, "{\"reach_through\", &requests::lua_reach_through}"));
	CHECK(has(game_source("coop/coop_requests.h"), "int lua_reach_through(lua_State* L);"));
}
