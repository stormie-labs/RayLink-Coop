// Anomaly Coop unit tests: a spawn whose id a game object on its way out still holds waits for it, and a stale copy in the
// way of a spawn leaves the level. Rules: xrCoop/coop_spawn_wait_rules.h; engine: coop_events.cpp client_spawn_gate and
// client_evict_stale, Level_network_spawn.cpp cl_Process_Spawn (re-queues a waiting M_SPAWN into game_events).
// The first crash it guards (Server mode, a player's client): "Object with ID already exists! ID=19465
// self=sim_default_stalker_019465 other=sim_default_stalker_019465", the same for 19468, then the process died in the stock
// soft fail of the half-made stalker.
// The decision has no mode input: a Coop client and a Server player both stand in a mirror world (join::world_is_mirror),
// and the guard is Ядро. The scenarios give the facts each mode's client meets at each of the two callers of
// cl_Process_Spawn: ProcessGameEvents (Level.cpp, the direct M_SPAWN: no prefetch, an item without a visual, the loading
// screen) and ProcessSpawnEvents (Level.cpp, an M_SPAWN that waited for its models: stalkers, the crash's path).
#include "test_util.h"

#include "coop_spawn_wait_rules.h"

#include <algorithm>
#include <utility>
#include <vector>

namespace sw = coop::spawn_wait;
namespace ident = coop::identity;

namespace
{
// client_spawn_gate with the facts it reads: the server entity under the id (entity_here, same_section), the level's game
// object under the id (present, destroying, same_kind: its section is the spawn's), what holds the id of the spawn's holder
// (holder: judged against the server's entity under that id), whether a stale copy in the way may leave here (evictable)
// and the frames this id waited already.
sw::Verdict gate(bool mirror, bool entity_here, bool same_section, bool present, bool destroying, bool same_kind,
    sw::Holder holder, uint32_t waited, bool evictable = true)
{
	const sw::Holder self = sw::holder_of(present, destroying, same_kind);
	const ident::Spawn v = ident::spawn_verdict(mirror, entity_here, same_section, self == sw::Holder::SameKind);
	return sw::decide(mirror, v, self, holder, evictable, waited);
}

// The spawn of an entity that is here, of its section, with no holder: only the object under the id differs.
sw::Verdict free_entity(bool present, bool destroying, bool same_kind, uint32_t waited)
{
	return gate(true, true, true, present, destroying, same_kind, sw::Holder::None, waited);
}

using Held = std::vector<std::pair<uint16_t, uint16_t>>; // (id, holder id) of each held game object of a level

size_t step_of(const std::vector<sw::EvictStep>& plan, uint16_t id)
{
	const auto it = std::find_if(plan.begin(), plan.end(), [id](const sw::EvictStep& s) { return s.id == id; });
	return size_t(it - plan.begin());
}
} // namespace

TEST(spawn_wait_holder_of)
{
	CHECK_EQ(sw::holder_of(false, false, false), sw::Holder::None);
	CHECK_EQ(sw::holder_of(false, true, true), sw::Holder::None);
	CHECK_EQ(sw::holder_of(true, true, true), sw::Holder::Leaving);
	CHECK_EQ(sw::holder_of(true, true, false), sw::Holder::Leaving);
	CHECK_EQ(sw::holder_of(true, false, true), sw::Holder::SameKind);
	CHECK_EQ(sw::holder_of(true, false, false), sw::Holder::OtherKind);
}

// Coop mode, the direct caller (ProcessGameEvents): the co-op host switched a rookie squad offline and online again, the
// client applied both EntitySwitch words in one pump, its own server sent GE_DESTROY and M_SPAWN of 19465, and the level ran
// both in one ProcessGameEvents. The object was marked, not live, so the identity guard alone said Make and the stock check
// failed. The spawn waits; the destroy queue takes the old object at the frame's end, the next frame makes it.
TEST(spawn_wait_coop_client_switch_pair_in_one_pump_waits_then_is_made)
{
	sw::WaitBook book;
	const uint16_t stalker = 19465;
	uint32_t frame = 5000;
	CHECK_EQ(free_entity(true, true, true, book.waited(stalker, frame)), sw::Verdict::Wait);
	book.wait(stalker, frame);
	++frame; // the destroy queue ran: no object under the id
	CHECK_EQ(book.waited(stalker, frame), 1u);
	CHECK_EQ(free_entity(false, false, false, book.waited(stalker, frame)), sw::Verdict::Make);
	book.done(stalker);
	CHECK_EQ(book.waited(stalker, frame), 0u);
	CHECK_EQ(book.size(), size_t(0));
}

// Server mode, the prefetch caller (ProcessSpawnEvents): the player's map server decides the switches of its level and they
// reach the player as the same EntitySwitch words; the stalkers' M_SPAWNs waited for their models and ran sorted, both
// top-level spawns first, in the frame whose ProcessGameEvents ran their GE_DESTROYs. The crash log's order: 19465, then
// 19468. Each waits on its own; the next frame makes both.
TEST(spawn_wait_server_client_two_prefetched_stalkers_in_one_frame_wait_each)
{
	sw::WaitBook book;
	const uint16_t first = 19465, second = 19468;
	uint32_t frame = 9000;
	CHECK_EQ(free_entity(true, true, true, book.waited(first, frame)), sw::Verdict::Wait);
	book.wait(first, frame);
	CHECK_EQ(free_entity(true, true, true, book.waited(second, frame)), sw::Verdict::Wait);
	book.wait(second, frame);
	CHECK_EQ(book.size(), size_t(2));
	frame += 2; // the re-queued M_SPAWN goes through the prefetch again: a frame or two later
	CHECK_EQ(free_entity(false, false, false, book.waited(first, frame)), sw::Verdict::Make);
	book.done(first);
	CHECK_EQ(free_entity(false, false, false, book.waited(second, frame)), sw::Verdict::Make);
	book.done(second);
	CHECK_EQ(book.size(), size_t(0));
}

// Both modes: online, offline, online, offline, online in one pump queues two M_SPAWNs of one id behind two GE_DESTROYs.
// The frame counts once; the next frame the first spawn is made and the second is the guard's Duplicate.
TEST(spawn_wait_two_spawns_of_one_id_in_a_frame_count_once_and_make_one_object)
{
	sw::WaitBook book;
	const uint16_t stalker = 19468;
	const uint32_t frame = 300;
	CHECK_EQ(free_entity(true, true, true, book.waited(stalker, frame)), sw::Verdict::Wait);
	book.wait(stalker, frame);
	CHECK_EQ(free_entity(true, true, true, book.waited(stalker, frame)), sw::Verdict::Wait);
	book.wait(stalker, frame);
	CHECK_EQ(book.waited(stalker, frame + 1), 1u);
	CHECK_EQ(free_entity(false, false, false, book.waited(stalker, frame + 1)), sw::Verdict::Make);
	book.done(stalker);
	// the first one is the level's object of the entity now
	CHECK_EQ(free_entity(true, false, true, book.waited(stalker, frame + 1)), sw::Verdict::Refuse);
}

// Both modes, both callers: a stalker's item comes online with it. Its own id is free (the old copy of the item went with
// the old stalker, or it is new), but its holder's object under the holder's id is the old, dying stalker: made now, its
// GE_OWNERSHIP_TAKE would go to that one and the item would die with it. It waits with its holder.
TEST(spawn_wait_item_waits_for_its_dying_holder)
{
	sw::WaitBook book;
	const uint16_t item = 19466;
	const uint32_t frame = 70;
	CHECK_EQ(gate(true, true, true, false, false, false, sw::Holder::Leaving, book.waited(item, frame)), sw::Verdict::Wait);
	book.wait(item, frame);
	// next frame: the old stalker is gone (the new one is made first, or comes after: the stock order of the queues)
	CHECK_EQ(gate(true, true, true, false, false, false, sw::Holder::None, book.waited(item, frame + 1)), sw::Verdict::Make);
	CHECK_EQ(gate(true, true, true, false, false, false, sw::Holder::SameKind, book.waited(item, frame + 1)), sw::Verdict::Make);
	// an item whose own old copy is still marked waits for that too
	CHECK_EQ(gate(true, true, true, true, true, true, sw::Holder::Leaving, 0), sw::Verdict::Wait);
}

// Both modes, both callers: a stale copy outlived its entity on this client (its destroy never came) and the id went to an
// entity of another section, whose spawn comes now (an NPC of a map the player just entered, an ammo box of a reused item
// id). The stock net_Spawn would refuse the spawn while the copy holds the id, and nothing else ever takes the copy away: it
// stood in its spawn pose without snapshots and took no damage, and the entity of the id never got its object on this
// client until a rejoin. The copy leaves this level at once (Evict), the spawn waits for it as for any object on its way out,
// and the next frame makes it.
TEST(spawn_wait_stale_copy_under_the_id_leaves_and_the_spawn_is_made)
{
	sw::WaitBook book;
	const uint16_t npc = 31007;
	uint32_t frame = 4000;
	CHECK_EQ(ident::spawn_verdict(true, true, true, false), ident::Spawn::Make);
	CHECK_EQ(free_entity(true, false, false, book.waited(npc, frame)), sw::Verdict::Evict);
	book.wait(npc, frame);
	// the same frame: a second spawn of the id meets the copy marked for destruction
	CHECK_EQ(free_entity(true, true, false, book.waited(npc, frame)), sw::Verdict::Wait);
	++frame; // the destroy queue took the copy at the frame's end
	CHECK_EQ(free_entity(false, false, false, book.waited(npc, frame)), sw::Verdict::Make);
	book.done(npc);
	CHECK_EQ(book.size(), size_t(0));
}

// Both modes: an item of an NPC comes online while the NPC's id is still held by a stale copy of another section (the
// item's spawn ran before its holder's: the holder waited for its models). Made now, its ownership event would go to the
// copy and leave with it. The copy leaves at once and the item waits for its holder like for any dying one.
TEST(spawn_wait_item_whose_holder_id_a_stale_copy_holds_evicts_it_and_waits)
{
	sw::WaitBook book;
	const uint16_t item = 31010;
	uint32_t frame = 50;
	CHECK_EQ(gate(true, true, true, false, false, false, sw::Holder::OtherKind, book.waited(item, frame)), sw::Verdict::Evict);
	book.wait(item, frame);
	CHECK_EQ(gate(true, true, true, false, false, false, sw::Holder::Leaving, book.waited(item, frame)), sw::Verdict::Wait);
	++frame; // the holder's spawn re-runs first and is made
	CHECK_EQ(gate(true, true, true, false, false, false, sw::Holder::SameKind, book.waited(item, frame)), sw::Verdict::Make);
	// its own id and its holder's both held by stale copies: one verdict, both leave
	CHECK_EQ(gate(true, true, true, true, false, false, sw::Holder::OtherKind, 0), sw::Verdict::Evict);
}

// Both modes: a copy that may not leave by this rule (the player's own character, or what carries it) keeps the bounded
// wait: the spawn is not made after kMaxWaitFrames, as the stock net_Spawn would end, without the half-made object.
TEST(spawn_wait_stale_copy_that_may_not_leave_keeps_the_bounded_wait)
{
	CHECK_EQ(gate(true, true, true, true, false, false, sw::Holder::None, 0, false), sw::Verdict::Wait);
	CHECK_EQ(gate(true, true, true, true, false, false, sw::Holder::None, sw::kMaxWaitFrames - 1, false), sw::Verdict::Wait);
	CHECK_EQ(gate(true, true, true, true, false, false, sw::Holder::None, sw::kMaxWaitFrames, false), sw::Verdict::GiveUp);
	CHECK_EQ(gate(true, true, true, false, false, false, sw::Holder::OtherKind, 0, false), sw::Verdict::Wait);
	// nothing stale in the way: the flag changes nothing
	CHECK_EQ(gate(true, true, true, false, false, false, sw::Holder::None, 0, false), sw::Verdict::Make);
	CHECK_EQ(gate(true, true, true, true, true, true, sw::Holder::None, 0, false), sw::Verdict::Wait);
}

// Both modes: a copy that did not leave (it is still there and staying a frame later) is taken out again, kMaxWaitFrames
// frames at most; then the spawn is not made, logged, as any wait.
TEST(spawn_wait_eviction_is_bounded)
{
	CHECK_EQ(free_entity(true, false, false, 1), sw::Verdict::Evict);
	CHECK_EQ(free_entity(true, false, false, sw::kMaxWaitFrames - 1), sw::Verdict::Evict);
	CHECK_EQ(free_entity(true, false, false, sw::kMaxWaitFrames), sw::Verdict::GiveUp);
	CHECK_EQ(gate(true, true, true, false, false, false, sw::Holder::OtherKind, sw::kMaxWaitFrames), sw::Verdict::GiveUp);
}

static_assert(sw::kMaxWaitFrames >= 2u, "a spawn may wait more than the one frame the destroy queue needs");
static_assert(sw::kForgetAfterFrames > sw::kMaxWaitFrames, "a wait in progress is never forgotten");

TEST(spawn_wait_is_bounded)
{
	CHECK_EQ(free_entity(true, true, true, sw::kMaxWaitFrames - 1), sw::Verdict::Wait);
	CHECK_EQ(free_entity(true, true, true, sw::kMaxWaitFrames), sw::Verdict::GiveUp);
	CHECK_EQ(free_entity(true, true, true, sw::kMaxWaitFrames + 7), sw::Verdict::GiveUp);
	CHECK_EQ(gate(true, true, true, false, false, false, sw::Holder::Leaving, sw::kMaxWaitFrames), sw::Verdict::GiveUp);
}

// Both modes: what the identity guard refuses is refused at once, whatever holds the id; waiting or taking a copy away would
// change nothing.
TEST(spawn_wait_never_for_a_spawn_the_identity_guard_refuses)
{
	// its entity is gone here (the spawn outlived its destroy), its old object still marked
	CHECK_EQ(gate(true, false, false, true, true, true, sw::Holder::None, 0), sw::Verdict::Refuse);
	CHECK_EQ(gate(true, false, false, false, false, false, sw::Holder::Leaving, 0), sw::Verdict::Refuse);
	// ... or a staying object of another section under its id, or under its holder's
	CHECK_EQ(gate(true, false, false, true, false, false, sw::Holder::None, 0), sw::Verdict::Refuse);
	CHECK_EQ(gate(true, false, false, false, false, false, sw::Holder::OtherKind, 0), sw::Verdict::Refuse);
	// the id belongs to an entity of another section now
	CHECK_EQ(gate(true, true, false, true, true, false, sw::Holder::None, 0), sw::Verdict::Refuse);
	CHECK_EQ(gate(true, true, false, true, false, false, sw::Holder::OtherKind, 0), sw::Verdict::Refuse);
	// a live object of it holds the id already (a repeated spawn)
	CHECK_EQ(gate(true, true, true, true, false, true, sw::Holder::None, 0), sw::Verdict::Refuse);
	CHECK_EQ(gate(true, true, true, true, false, true, sw::Holder::Leaving, 0), sw::Verdict::Refuse);
	CHECK_EQ(gate(true, true, true, true, false, true, sw::Holder::OtherKind, 0), sw::Verdict::Refuse);
}

TEST(spawn_wait_free_id_is_made_at_once)
{
	CHECK_EQ(free_entity(false, false, false, 0), sw::Verdict::Make);
	CHECK_EQ(gate(true, true, true, false, false, false, sw::Holder::None, 0), sw::Verdict::Make);
	CHECK_EQ(gate(true, true, true, false, false, false, sw::Holder::SameKind, 0), sw::Verdict::Make);
}

// The co-op host, the world server, a map server's own decisions and single player: the stock code (its soft fail stays
// theirs), whatever the facts.
TEST(spawn_wait_outside_a_mirror_is_stock)
{
	const sw::Holder holders[] = {sw::Holder::None, sw::Holder::Leaving, sw::Holder::SameKind, sw::Holder::OtherKind};
	for (int m = 0; m < 64; ++m)
		for (const sw::Holder h : holders)
			CHECK_EQ(gate(false, (m & 1) != 0, (m & 2) != 0, (m & 4) != 0, (m & 8) != 0, (m & 16) != 0, h,
			             sw::kMaxWaitFrames + 1, (m & 32) != 0),
			    sw::Verdict::Make);
}

// The events that take a stale copy out of the level follow the stock destroy (xrServer::Process_event_destroy): what it
// holds goes first, each object after all it holds, each taken out of its holder just before its destroy; the copy goes
// last. Nothing else of the level is touched.
TEST(spawn_wait_eviction_plan_takes_what_the_copy_holds_first)
{
	// copy 900 (an NPC) holds 901 (a rifle holding 903) and 902; 904 is held by another NPC 905 and stays
	const Held held{{901, 900}, {902, 900}, {903, 901}, {904, 905}};
	const std::vector<sw::EvictStep> plan = sw::eviction_plan(900, sw::kNoHolder, held);
	REQUIRE(plan.size() == 4u);
	CHECK_EQ(plan.back().id, uint16_t(900));
	CHECK_EQ(plan.back().holder, sw::kNoHolder);
	CHECK(step_of(plan, 903) < step_of(plan, 901));
	CHECK(step_of(plan, 901) < step_of(plan, 900));
	CHECK(step_of(plan, 902) < step_of(plan, 900));
	CHECK_EQ(plan[step_of(plan, 901)].holder, uint16_t(900));
	CHECK_EQ(plan[step_of(plan, 902)].holder, uint16_t(900));
	CHECK_EQ(plan[step_of(plan, 903)].holder, uint16_t(901));
	CHECK_EQ(step_of(plan, 904), plan.size());
	CHECK_EQ(step_of(plan, 905), plan.size());
}

// A stale item copy in the inventory of a live NPC: taken out of it and destroyed; the NPC and its other items stay.
TEST(spawn_wait_eviction_plan_of_a_held_copy_takes_it_out_of_its_holder)
{
	const std::vector<sw::EvictStep> plan = sw::eviction_plan(700, 1, Held{{700, 1}, {2, 1}});
	REQUIRE(plan.size() == 1u);
	CHECK_EQ(plan[0].holder, uint16_t(1));
	CHECK_EQ(plan[0].id, uint16_t(700));
}

// Holder links that loop (a broken level) end: each object once.
TEST(spawn_wait_eviction_plan_ends_on_a_holder_loop)
{
	const std::vector<sw::EvictStep> plan = sw::eviction_plan(10, sw::kNoHolder, Held{{11, 10}, {10, 11}, {12, 11}});
	REQUIRE(plan.size() == 3u);
	CHECK_EQ(plan.back().id, uint16_t(10));
	CHECK(step_of(plan, 12) < step_of(plan, 11));
	CHECK(step_of(plan, 11) < step_of(plan, 10));
}

TEST(spawn_wait_book_counts_frames_and_forgets)
{
	sw::WaitBook book;
	CHECK_EQ(book.waited(7, 10), 0u);
	book.wait(7, 10);
	book.wait(7, 10);
	book.wait(7, 11);
	book.wait(7, 13);
	CHECK_EQ(book.waited(7, 14), 3u);
	CHECK_EQ(book.waited(8, 14), 0u);
	// a wait whose spawn never came back (the stock pipeline dropped it) is forgotten
	CHECK_EQ(book.waited(7, 13 + sw::kForgetAfterFrames), 3u);
	CHECK_EQ(book.waited(7, 14 + sw::kForgetAfterFrames), 0u);
	book.wait(7, 14 + sw::kForgetAfterFrames);
	CHECK_EQ(book.waited(7, 15 + sw::kForgetAfterFrames), 1u);
	book.done(7);
	CHECK_EQ(book.waited(7, 15 + sw::kForgetAfterFrames), 0u);
	book.wait(1, 1);
	book.wait(2, 1);
	CHECK_EQ(book.size(), size_t(2));
	book.reset();
	CHECK_EQ(book.size(), size_t(0));
	CHECK_EQ(book.waited(1, 2), 0u);
}
