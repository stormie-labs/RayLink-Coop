// Anomaly Coop unit tests: a spawn whose id a game object on its way out still holds waits for it, a stale copy in the
// way of a spawn leaves the level (after a short wait, without what lives on elsewhere), and an object is not handed to a
// game object that is on its way out, nor moved by the decider's word into a stale copy. Rules:
// xrCoop/coop_spawn_wait_rules.h; engine: coop_events.cpp client_spawn_gate, client_evict_stale, client_hold_event and
// step_parent, Level_network_spawn.cpp cl_Process_Spawn (re-queues a waiting M_SPAWN into game_events), Level.cpp
// ProcessGameEvents (re-queues a held M_EVENT).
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
// client until a rejoin. The spawn waits kEvictAfterFrames frames (a destroy of the copy that comes late still takes it the
// stock way), then the copy leaves this level (Evict), the spawn waits for it as for any object on its way out, and the next
// frame makes it.
TEST(spawn_wait_stale_copy_under_the_id_leaves_and_the_spawn_is_made)
{
	sw::WaitBook book;
	const uint16_t npc = 31007;
	uint32_t frame = 4000;
	CHECK_EQ(ident::spawn_verdict(true, true, true, false), ident::Spawn::Make);
	for (uint32_t i = 0; i < sw::kEvictAfterFrames; ++i, ++frame)
	{
		CHECK_EQ(free_entity(true, false, false, book.waited(npc, frame)), sw::Verdict::Wait);
		book.wait(npc, frame);
	}
	CHECK_EQ(book.waited(npc, frame), sw::kEvictAfterFrames);
	CHECK_EQ(free_entity(true, false, false, book.waited(npc, frame)), sw::Verdict::Evict);
	book.wait(npc, frame);
	// the same frame: a second spawn of the id meets the copy marked for destruction
	CHECK_EQ(free_entity(true, true, false, book.waited(npc, frame)), sw::Verdict::Wait);
	++frame; // the destroy queue took the copy at the frame's end
	CHECK_EQ(free_entity(false, false, false, book.waited(npc, frame)), sw::Verdict::Make);
	book.done(npc);
	CHECK_EQ(book.size(), size_t(0));
}

// Both modes: the old path let a destroy of the copy come a few frames late; the eviction keeps that. The copy's GE_DESTROY
// comes while the spawn waits: the copy is on its way out the stock way, nothing is evicted, the spawn is made after it. Had
// the copy been evicted at once, such a late destroy would have reached the NEW object under the id.
TEST(spawn_wait_late_destroy_of_a_stale_copy_within_the_wait_takes_it_the_stock_way)
{
	sw::WaitBook book;
	const uint16_t npc = 31008;
	uint32_t frame = 600;
	CHECK_EQ(free_entity(true, false, false, book.waited(npc, frame)), sw::Verdict::Wait);
	book.wait(npc, frame);
	++frame; // its GE_DESTROY came in this frame's pump, before the re-queued spawn
	CHECK_EQ(free_entity(true, true, false, book.waited(npc, frame)), sw::Verdict::Wait);
	book.wait(npc, frame);
	++frame;
	CHECK_EQ(free_entity(false, false, false, book.waited(npc, frame)), sw::Verdict::Make);
	// the same for a stale copy under the holder's id
	CHECK_EQ(gate(true, true, true, false, false, false, sw::Holder::OtherKind, 0), sw::Verdict::Wait);
	CHECK_EQ(gate(true, true, true, false, false, false, sw::Holder::Leaving, 1), sw::Verdict::Wait);
	CHECK_EQ(gate(true, true, true, false, false, false, sw::Holder::SameKind, 2), sw::Verdict::Make);
}

// Both modes: an item of an NPC comes online while the NPC's id is still held by a stale copy of another section (the
// item's spawn ran before its holder's: the holder waited for its models). Made now, its ownership event would go to the
// copy and leave with it. After the short wait the copy leaves and the item waits for its holder like for any dying one.
TEST(spawn_wait_item_whose_holder_id_a_stale_copy_holds_evicts_it_and_waits)
{
	sw::WaitBook book;
	const uint16_t item = 31010;
	uint32_t frame = 50;
	for (uint32_t i = 0; i < sw::kEvictAfterFrames; ++i, ++frame)
	{
		CHECK_EQ(gate(true, true, true, false, false, false, sw::Holder::OtherKind, book.waited(item, frame)),
		    sw::Verdict::Wait);
		book.wait(item, frame);
	}
	CHECK_EQ(gate(true, true, true, false, false, false, sw::Holder::OtherKind, book.waited(item, frame)), sw::Verdict::Evict);
	book.wait(item, frame);
	CHECK_EQ(gate(true, true, true, false, false, false, sw::Holder::Leaving, book.waited(item, frame)), sw::Verdict::Wait);
	++frame; // the holder's spawn re-runs first and is made
	CHECK_EQ(gate(true, true, true, false, false, false, sw::Holder::SameKind, book.waited(item, frame)), sw::Verdict::Make);
	// its own id and its holder's both held by stale copies: one verdict, both leave
	CHECK_EQ(gate(true, true, true, true, false, false, sw::Holder::OtherKind, sw::kEvictAfterFrames), sw::Verdict::Evict);
	CHECK_EQ(gate(true, true, true, true, false, false, sw::Holder::OtherKind, 0), sw::Verdict::Wait);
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
	CHECK_EQ(free_entity(true, false, false, sw::kEvictAfterFrames - 1), sw::Verdict::Wait);
	CHECK_EQ(free_entity(true, false, false, sw::kEvictAfterFrames), sw::Verdict::Evict);
	CHECK_EQ(free_entity(true, false, false, sw::kEvictAfterFrames + 1), sw::Verdict::Evict);
	CHECK_EQ(free_entity(true, false, false, sw::kMaxWaitFrames - 1), sw::Verdict::Evict);
	CHECK_EQ(free_entity(true, false, false, sw::kMaxWaitFrames), sw::Verdict::GiveUp);
	CHECK_EQ(gate(true, true, true, false, false, false, sw::Holder::OtherKind, sw::kMaxWaitFrames), sw::Verdict::GiveUp);
}

static_assert(sw::kMaxWaitFrames >= 2u, "a spawn may wait more than the one frame the destroy queue needs");
static_assert(sw::kForgetAfterFrames > sw::kMaxWaitFrames, "a wait in progress is never forgotten");
static_assert(sw::kEvictAfterFrames >= 1u, "a destroy of a stale copy that comes a frame late still takes it");
static_assert(sw::kEvictAfterFrames + 2u <= sw::kMaxWaitFrames, "an evicted copy leaves before the spawn gives up");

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
	// nothing it holds lives on elsewhere (no live list): all of it is destroyed
	for (const sw::EvictStep& s : plan)
		CHECK(s.destroy);
}

// Both modes: a child of the stale copy whose entity lives on with the level's server (same section, online) and is held
// there by something that is not destroyed with the copy (another NPC, a box, nobody) is only taken out of the copy: it
// lies free here with all it holds. Destroyed, it would be missing on this client until a rejoin: no spawn of it comes
// again (the server has it). A child whose entity is gone, of another section or offline is destroyed as before, and so is
// one the server holds in the copy's id (the new entity of that id, whose spawn the eviction makes way for) or in another
// destroyed object.
TEST(spawn_wait_eviction_plan_only_takes_out_a_child_whose_entity_lives_on)
{
	// copy 900 holds: 901 (its entity is held by NPC 905 on the server) holding 903; 902 (no entity: not listed);
	// 906 (its entity lies free on the server); 907 (its entity is held by 900, the new entity of the copy's id);
	// 908 (its entity is held by 902, destroyed with the copy)
	const Held held{{901, 900}, {902, 900}, {903, 901}, {906, 900}, {907, 900}, {908, 900}};
	const sw::LiveList live{{901, 905}, {903, 901}, {906, sw::kNoHolder}, {907, 900}, {908, 902}};
	const std::vector<sw::EvictStep> plan = sw::eviction_plan(900, sw::kNoHolder, held, live);
	REQUIRE(plan.size() == 6u);
	CHECK_EQ(plan.back().id, uint16_t(900));
	CHECK(plan.back().destroy);
	CHECK_EQ(plan[step_of(plan, 901)].holder, uint16_t(900));
	CHECK(!plan[step_of(plan, 901)].destroy);
	CHECK_EQ(step_of(plan, 903), plan.size()); // it stays in 901, which lies free
	CHECK(plan[step_of(plan, 902)].destroy);
	CHECK(!plan[step_of(plan, 906)].destroy);
	CHECK_EQ(plan[step_of(plan, 906)].holder, uint16_t(900));
	CHECK(plan[step_of(plan, 907)].destroy);
	CHECK(plan[step_of(plan, 908)].destroy);
	// still each object after all it holds
	for (const uint16_t id : {901, 902, 906, 907, 908})
		CHECK(step_of(plan, id) < step_of(plan, 900));
}

// The server's holder of a child may be another child that stays: then it stays too (one kept child can keep another, never
// the reverse). The copy itself is never kept, whatever the list says.
TEST(spawn_wait_eviction_plan_keeps_a_child_held_by_a_kept_one_and_never_the_copy)
{
	// copy 909 holds 910 (held by 911 on the server), 911 (free on the server), 912 (held by 913 there), 913 (no entity)
	const Held held{{910, 909}, {911, 909}, {912, 909}, {913, 909}};
	const sw::LiveList live{{909, sw::kNoHolder}, {910, 911}, {911, sw::kNoHolder}, {912, 913}};
	const std::vector<sw::EvictStep> plan = sw::eviction_plan(909, sw::kNoHolder, held, live);
	REQUIRE(plan.size() == 5u);
	CHECK_EQ(plan.back().id, uint16_t(909));
	CHECK(plan.back().destroy);
	CHECK(!plan[step_of(plan, 910)].destroy);
	CHECK(!plan[step_of(plan, 911)].destroy);
	CHECK(plan[step_of(plan, 912)].destroy);
	CHECK(plan[step_of(plan, 913)].destroy);
	// a held copy listed as living on: still taken out of its holder and destroyed
	const std::vector<sw::EvictStep> held_copy =
	    sw::eviction_plan(700, 1, Held{{700, 1}}, sw::LiveList{{700, sw::kNoHolder}});
	REQUIRE(held_copy.size() == 1u);
	CHECK_EQ(held_copy[0].holder, uint16_t(1));
	CHECK(held_copy[0].destroy);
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

// Both modes, the crash of the eviction (and of the older wait for a dying object): a spawn evicts the stale copy 200, the
// M_SPAWN goes back into the queue, and later in the same pass the server's GE_OWNERSHIP_TAKE (or GE_TRADE_BUY) of item 301
// for the NEW entity of id 200 runs. The level still finds the copy under 200 (it leaves at the destroy queue) and its
// handler attached 301 to it: the copy's children are swept only when its destroy is registered, so 301 kept a pointer to
// the freed copy and the next update of 301 crashed. The hand-over waits for the next frame, where id 200 is the new object.
// A later take-out for the same id in that pass waits too, so the two keep their order; anything else runs as it comes.
TEST(spawn_wait_hand_over_to_an_evicted_copy_runs_at_the_next_frame_on_the_new_object)
{
	sw::WaitBook events;
	const uint16_t npc = 200;
	uint32_t frame = 7000;
	// the spawn of the new entity evicts the copy (it waited kEvictAfterFrames frames): the copy is on its way out
	CHECK_EQ(free_entity(true, false, false, sw::kEvictAfterFrames), sw::Verdict::Evict);
	CHECK(sw::event_waits(true, sw::EventKind::HandOver, sw::Holder::Leaving, true, events.waits_in(npc, frame),
	    events.waited(npc, frame), false));
	events.wait(npc, frame);
	CHECK(events.waits_in(npc, frame));
	CHECK(sw::event_waits(true, sw::EventKind::TakeOut, sw::Holder::Leaving, true, events.waits_in(npc, frame),
	    events.waited(npc, frame), false));
	CHECK(!sw::event_waits(true, sw::EventKind::Other, sw::Holder::Leaving, true, true, 0, false)); // a hit, a destroy: as they come
	++frame; // the destroy queue freed the copy; the re-queued M_SPAWN ran first and made the new object
	CHECK_EQ(free_entity(false, false, false, sw::kEvictAfterFrames + 1), sw::Verdict::Make);
	CHECK(!events.waits_in(npc, frame));
	CHECK(!sw::event_waits(true, sw::EventKind::HandOver, sw::Holder::SameKind, true, events.waits_in(npc, frame),
	    events.waited(npc, frame), false));
	CHECK(!sw::event_waits(true, sw::EventKind::TakeOut, sw::Holder::SameKind, true, events.waits_in(npc, frame),
	    events.waited(npc, frame), false));
	events.done(npc);
	CHECK_EQ(events.size(), size_t(0));
}

// Both modes: the same holds while the stale copy still waits to be evicted (kEvictAfterFrames) and stays under the id of
// the new entity: what the server hands to that entity would go into the copy and be destroyed with it. A copy that may
// not leave (the player's own character, what carries it) gets it as before. A take-out with no hand-over held for the id
// in this frame runs as it comes: the stock destroy order takes things out before their holder's destroy.
TEST(spawn_wait_hand_over_waits_only_for_an_object_in_the_way)
{
	CHECK(sw::event_waits(true, sw::EventKind::HandOver, sw::Holder::OtherKind, true, false, 0, false));
	CHECK(!sw::event_waits(true, sw::EventKind::HandOver, sw::Holder::OtherKind, false, false, 0, false));
	CHECK(!sw::event_waits(true, sw::EventKind::HandOver, sw::Holder::SameKind, true, false, 0, false));
	CHECK(!sw::event_waits(true, sw::EventKind::HandOver, sw::Holder::None, true, false, 0, false));
	CHECK(!sw::event_waits(true, sw::EventKind::TakeOut, sw::Holder::Leaving, true, false, 0, false));
	CHECK(!sw::event_waits(true, sw::EventKind::TakeOut, sw::Holder::OtherKind, true, false, 0, false));
	CHECK(sw::event_waits(true, sw::EventKind::TakeOut, sw::Holder::OtherKind, true, true, 0, false));
	CHECK(!sw::event_waits(true, sw::EventKind::TakeOut, sw::Holder::OtherKind, false, true, 0, false));
	// bounded: an object that does not go when it should gets the event the stock way (it is not freed under it)
	CHECK(sw::event_waits(true, sw::EventKind::HandOver, sw::Holder::Leaving, true, false, sw::kMaxWaitFrames - 1, false));
	CHECK(!sw::event_waits(true, sw::EventKind::HandOver, sw::Holder::Leaving, true, false, sw::kMaxWaitFrames, false));
	CHECK(!sw::event_waits(true, sw::EventKind::TakeOut, sw::Holder::Leaving, true, true, sw::kMaxWaitFrames, false));
}

// The co-op host, the world server, a map server's own decisions and single player: every event runs as it comes.
TEST(spawn_wait_events_outside_a_mirror_are_stock)
{
	const sw::Holder holders[] = {sw::Holder::None, sw::Holder::Leaving, sw::Holder::SameKind, sw::Holder::OtherKind};
	const sw::EventKind kinds[] = {sw::EventKind::Other, sw::EventKind::HandOver, sw::EventKind::TakeOut};
	for (const sw::EventKind k : kinds)
		for (const sw::Holder h : holders)
			for (int m = 0; m < 8; ++m)
				CHECK(!sw::event_waits(false, k, h, (m & 1) != 0, (m & 2) != 0, 0, (m & 4) != 0));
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
	// a wait in this very frame (a later event of the same id keeps its place behind it)
	CHECK(book.waits_in(7, 13));
	CHECK(!book.waits_in(7, 14));
	CHECK(!book.waits_in(8, 13));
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

// Both modes with SPAWN_ANTIFREEZE (on by default): the hand-over held for the evicted copy of 200 outlived the copy, while
// the new entity's M_SPAWN made one more round through the prefetch queue (a re-queued spawn goes there again, and
// ProcessSpawnEvents runs after the events). In the next frame no object stood under 200: the hand-over ran to nothing and
// was dropped ("unknown dest"). The item stayed free on this client while the level's server had it in 200, and the roster,
// which compares entities, never saw it. The level's server has the entity of 200 registered, so its object is still to come:
// the hand-over waits for it, bounded as before. For an id whose entity is gone or offline it runs as it comes (the stock
// drop).
TEST(spawn_wait_hand_over_waits_for_a_new_object_postponed_after_the_eviction)
{
	sw::WaitBook events;
	const uint16_t npc = 200;
	uint32_t frame = 9000;
	for (const sw::Holder h : {sw::Holder::OtherKind, sw::Holder::Leaving}) // while the copy stands, and while it leaves
	{
		CHECK(sw::event_waits(true, sw::EventKind::HandOver, h, true, events.waits_in(npc, frame), events.waited(npc, frame),
		    false));
		events.wait(npc, frame++);
	}
	// the destroy queue freed the copy; the new object is still in the prefetch queue
	CHECK(sw::event_waits(true, sw::EventKind::HandOver, sw::Holder::None, true, events.waits_in(npc, frame),
	    events.waited(npc, frame), true));
	events.wait(npc, frame);
	CHECK(sw::event_waits(true, sw::EventKind::TakeOut, sw::Holder::None, true, events.waits_in(npc, frame),
	    events.waited(npc, frame), true)); // a take-out behind it keeps its place
	++frame; // made: the hand-over runs on it
	CHECK(!sw::event_waits(true, sw::EventKind::HandOver, sw::Holder::SameKind, true, events.waits_in(npc, frame),
	    events.waited(npc, frame), false));
	// nothing is coming for the id: as it comes
	CHECK(!sw::event_waits(true, sw::EventKind::HandOver, sw::Holder::None, true, false, 0, false));
	CHECK(!sw::event_waits(true, sw::EventKind::TakeOut, sw::Holder::None, true, false, 0, true)); // nothing held before it
	CHECK(!sw::event_waits(true, sw::EventKind::Other, sw::Holder::None, true, true, 0, true));
	// bounded: an object that never comes gets the event the stock way
	CHECK(sw::event_waits(true, sw::EventKind::HandOver, sw::Holder::None, true, false, sw::kMaxWaitFrames - 1, true));
	CHECK(!sw::event_waits(true, sw::EventKind::HandOver, sw::Holder::None, true, false, sw::kMaxWaitFrames, true));
}

// ---------------------------------------------------------------- a holder change from the decider (step_parent)

// Both modes, a mirror: the decider moves item 301 into the NEW entity of id 200 while the stale copy of the old one still
// stands under 200. step_parent gives the change to the level's server at once, and is_object_valid_on_svclient lets the copy
// pass for the new entity: the server's item has its new holder, while the level's hand-over waits for the copy to leave
// (event_waits), kMaxWaitFrames frames at most. A spawn SPAWN_ANTIFREEZE keeps longer in its prefetch queue lets it run into
// the copy (destroyed with it at the eviction: nothing spawns the item again) or to no object (dropped); the roster compares
// entities and sees neither. The step waits instead: while the copy stands, while it leaves and while the new entity's own
// object is still to come. Then it moves the item, server and level together.
TEST(spawn_wait_move_into_a_new_entity_waits_until_its_own_object_is_here)
{
	const sw::Holder copy = sw::holder_of(true, false, false);
	const sw::Holder leaving = sw::holder_of(true, true, false);
	const sw::Holder none = sw::holder_of(false, false, false);
	const sw::Holder own = sw::holder_of(true, false, true);
	for (uint32_t waited = 0; waited < sw::kEvictAfterFrames; ++waited) // the copy stands: the spawn of 200 waits for it
	{
		CHECK_EQ(free_entity(true, false, false, waited), sw::Verdict::Wait);
		CHECK_EQ(sw::parent_step_end(true, copy, true, true), sw::StepEnd::Wait);
	}
	CHECK_EQ(free_entity(true, false, false, sw::kEvictAfterFrames), sw::Verdict::Evict);
	CHECK_EQ(sw::parent_step_end(true, leaving, true, true), sw::StepEnd::Wait); // marked: it goes at the frame's end
	CHECK_EQ(sw::parent_step_end(true, none, true, true), sw::StepEnd::Wait); // freed; the new object is still on its way
	CHECK_EQ(free_entity(false, false, false, sw::kEvictAfterFrames + 1), sw::Verdict::Make);
	CHECK_EQ(sw::parent_step_end(true, own, true, true), sw::StepEnd::Go); // the item goes into the new object
}

// Both modes: the same move into a holder whose own object is still to come with no copy in the way (its spawn is in the
// level's queue or the prefetch queue). The step took "no game object" for "offline": it sent the item offline, brought it
// online again free at the holder (a destroy and a spawn of the item), and again every few frames until the holder's object
// came. It waits for that object, as it waits for the item's own.
TEST(spawn_wait_move_into_a_holder_whose_object_is_still_to_come_waits_for_it)
{
	CHECK_EQ(sw::parent_step_end(true, sw::Holder::None, true, true), sw::StepEnd::Wait);
	CHECK_EQ(sw::parent_step_end(true, sw::Holder::SameKind, true, true), sw::StepEnd::Go);
}

// Both modes: the new entity of id 200 is offline here, so no spawn of it comes and nothing evicts the copy. The copy passed
// for it on the step's first check, and the level's server refused the hand-over ("parent not found": an offline entity is
// not registered there) every frame until the step's timeout; the item never reached its holder. The copy is not the holder's
// object: the step goes the offline way (ALife attach), as with no game object under the id.
TEST(spawn_wait_move_into_an_offline_entity_passes_its_stale_copy_by)
{
	CHECK_EQ(sw::parent_step_end(true, sw::holder_of(true, false, false), true, false), sw::StepEnd::Absent);
	CHECK_EQ(sw::parent_step_end(true, sw::Holder::None, true, false), sw::StepEnd::Go); // an offline holder: as before
	CHECK_EQ(sw::parent_step_end(true, sw::Holder::Leaving, true, false), sw::StepEnd::Wait); // gone at the frame's end
}

// Both modes: a stale copy stands under the ITEM's id 301, waiting for the spawn of its new entity to evict it. The step's
// events name 301, so the level moved the copy into the holder; the eviction then took it out of that holder, and the new
// item was made from a spawn written before the move: free on this client, held on the server, for good. The step waits for
// the new item. An item whose entity is offline here has no game object of its own: the offline way.
TEST(spawn_wait_move_of_an_item_whose_id_a_stale_copy_holds_waits_for_the_new_item)
{
	const sw::Holder copy = sw::holder_of(true, false, false);
	CHECK_EQ(sw::parent_step_end(true, copy, true, true), sw::StepEnd::Wait);
	CHECK_EQ(sw::parent_step_end(true, copy, true, false), sw::StepEnd::Absent);
	CHECK_EQ(sw::parent_step_end(true, sw::holder_of(true, false, true), true, true), sw::StepEnd::Go);
}

// Both modes: a live object of its entity, and a copy that may not leave here (the player's own character or what carries
// it: the gate never evicts it either), take the step as before.
TEST(spawn_wait_move_with_nothing_in_the_way_goes_on)
{
	for (const bool online : {false, true})
	{
		CHECK_EQ(sw::parent_step_end(true, sw::Holder::SameKind, true, online), sw::StepEnd::Go);
		CHECK_EQ(sw::parent_step_end(true, sw::Holder::SameKind, false, online), sw::StepEnd::Go);
		CHECK_EQ(sw::parent_step_end(true, sw::Holder::OtherKind, false, online), sw::StepEnd::Go);
	}
}

// The co-op host, the world server and single player: stock, whatever stands under the id.
TEST(spawn_wait_moves_outside_a_mirror_are_stock)
{
	const sw::Holder holders[] = {sw::Holder::None, sw::Holder::Leaving, sw::Holder::SameKind, sw::Holder::OtherKind};
	for (const sw::Holder h : holders)
		for (int m = 0; m < 4; ++m)
			CHECK_EQ(sw::parent_step_end(false, h, (m & 1) != 0, (m & 2) != 0), sw::StepEnd::Go);
}
