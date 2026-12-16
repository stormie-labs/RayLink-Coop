// R32 WP4 (W9): one generator per slice. A map server's pool is its slice and the blocks the world gave it; it hands out its own free
// ids and nothing else (an empty pool answers kNoObject, never a stock id); a refused id stays reserved; below the low-water mark it
// asks for another block, once per kIdAskAgainMs. The world gives blocks of its own free ids below the slices, never one twice, and
// takes a Spawn under a block it gave that bridge (review WP4 #4). Not tested here (review WP4 #5): an empty pool's create is refused
// at its start under coop_writer_gate = enforce and otherwise takes a logged stock id (srv/coop_id_pool).
#include "test_util.h"

#include "coop_writer_rules.h"
#include "srv/coop_levels_accept.h"
#include "srv/coop_levels_journal.h"
#include "srv/coop_levels_keeper.h"

#include <set>

using namespace coop;
using namespace coop::levels;

TEST(levels_ids_the_pool_hands_out_only_its_own_ids)
{
	IdPool pool;
	pool.reset(0x9000, 8);
	std::set<uint16_t> taken;
	const auto free_here = [&](uint16_t id) { return taken.count(id) == 0; }; // the stock generator: every id it has not handed out
	for (int i = 0; i < 8; ++i)
	{
		const uint16_t id = pool.next(free_here);
		REQUIRE(id != wire::kNoObject);
		CHECK(id >= 0x9000 && id < 0x9008);
		CHECK(taken.insert(id).second);
	}
	// every id of the pool is in use: no id at all, although the stock generator has thousands more
	CHECK_EQ(pool.next(free_here), wire::kNoObject);
	taken.erase(0x9003); // one comes back
	CHECK_EQ(pool.next(free_here), uint16_t(0x9003));
}

// The pool alone: with no slice, a slice out of range or every id in use it answers no id (what the engine then does with it is
// PerformIDgen's, see the head of this file).
TEST(levels_ids_an_empty_pool_answers_no_id)
{
	IdPool pool;
	pool.reset(0, 0); // no slice (no map server number)
	CHECK_EQ(pool.size(), size_t(0));
	CHECK_EQ(pool.next([](uint16_t) { return true; }), wire::kNoObject);
	pool.reset(leader_ids_of(kLeaderSlots + 1), kLeaderIdsEach); // a number beyond the slices: leader_ids_of says 0
	CHECK_EQ(pool.next([](uint16_t) { return true; }), wire::kNoObject);
	pool.reset(leader_ids_of(1), kLeaderIdsEach);
	CHECK_EQ(pool.next([](uint16_t) { return false; }), wire::kNoObject); // all in use: refused here, the create finds no id
}

TEST(levels_ids_a_refused_id_stays_reserved)
{
	IdPool pool;
	pool.reset(0x9000, 3);
	pool.reserve(0x9001);
	pool.reserve(0x1234); // not of the pool: nothing
	CHECK(pool.reserved(0x9001));
	CHECK(!pool.reserved(0x1234));
	std::set<uint16_t> got;
	for (int i = 0; i < 6; ++i)
		got.insert(pool.next([](uint16_t) { return true; }));
	CHECK(got.count(0x9001) == 0);
	CHECK_EQ(pool.free_count([](uint16_t) { return true; }), size_t(2));
	pool.reset(0x9000, 3); // a new world
	CHECK(!pool.reserved(0x9001));
}

TEST(levels_ids_low_water_asks_for_a_block_once_until_it_comes)
{
	IdPool pool;
	pool.reset(0x9000, kLeaderIdsEach);
	const auto all_free = [](uint16_t) { return true; };
	CHECK_EQ(pool.free_count(all_free, kIdLowWater), kIdLowWater); // the count stops at the mark
	CHECK(!pool.ask_now(pool.free_count(all_free, kIdLowWater), 0)); // plenty: no ask
	const size_t low = kIdLowWater - 1;
	CHECK(pool.ask_now(low, 1000));
	CHECK(pool.asking());
	CHECK(!pool.ask_now(low, 1000 + kIdAskAgainMs - 1)); // asked: no second ask before the answer or the timeout
	CHECK(pool.ask_now(low, 1000 + kIdAskAgainMs)); // no answer: again
	CHECK(pool.add_blocks({{0x8C00, kIdBlockSize}}));
	CHECK(!pool.asking());
	CHECK(pool.owns(0x8C00));
	CHECK(pool.owns(0x8FFF));
	CHECK(!pool.owns(0x8BFF));
	CHECK_EQ(pool.size(), size_t(kLeaderIdsEach) + kIdBlockSize);
	// the block's ids are handed out too once the slice is used up
	const auto only_block = [](uint16_t id) { return id >= 0x8C00 && id < 0x9000; };
	const uint16_t id = pool.next(only_block);
	CHECK(id >= 0x8C00 && id < 0x9000);
}

TEST(levels_ids_a_block_that_does_not_fit_is_refused)
{
	IdPool pool;
	pool.reset(0x9000, kLeaderIdsEach);
	CHECK(!pool.add_blocks({{0x9100, 16}})); // inside the slice
	CHECK(!pool.add_blocks({{0xFFF0, 0x10}})); // reaches kNoObject
	CHECK(!pool.add_blocks({{0x8000, 0}})); // empty
	for (size_t i = 0; i < kIdBlocksEach; ++i)
		CHECK(pool.add_blocks({{uint16_t(0x7000 + i * 0x100), 0x100}}));
	CHECK(!pool.add_blocks({{0x6000, 0x100}})); // over the limit
	CHECK(!pool.ask_now(0, 0)); // and asks no more
}

TEST(levels_ids_the_world_gives_free_blocks_below_the_slices_never_twice)
{
	IdGrants grants;
	std::set<uint16_t> world; // ids the world's objects hold
	world.insert(0x8F00); // an object in the top run
	const auto is_free = [&](uint16_t id) { return world.count(id) == 0; };
	IdBlock a, b;
	REQUIRE(grants.grant(1, is_free, a));
	CHECK_EQ(a.count, kIdBlockSize);
	CHECK(uint32_t(a.first) + a.count <= kIdGrantTop);
	CHECK(a.first >= kIdGrantFloor);
	CHECK(!a.has(0x8F00)); // never an id an object holds
	REQUIRE(grants.grant(2, is_free, b));
	CHECK(!a.meets(b)); // two bridges never share an id
	CHECK(grants.granted_to(1, a.first));
	CHECK(!grants.granted_to(2, a.first));
	CHECK(grants.granted_to(2, b.first));
	CHECK_EQ(grants.all().size(), size_t(2));
	// the limit per bridge, and the range runs out
	IdBlock c;
	size_t given = 1;
	while (grants.grant(1, is_free, c))
		++given;
	CHECK(given <= kIdBlocksEach);
	// gone: its blocks may be given again
	const std::vector<IdBlock> back = grants.forget(1);
	CHECK_EQ(back.size(), given);
	CHECK(!grants.granted_to(1, a.first));
	IdBlock again;
	CHECK(grants.grant(3, is_free, again));
}

TEST(levels_ids_nothing_left_gives_no_block)
{
	IdGrants grants;
	IdBlock out;
	CHECK(!grants.grant(1, [](uint16_t) { return false; }, out)); // a world with every id below the slices in use
	CHECK_EQ(out.count, uint16_t(0));
}

// The same number of free ids either in one run or separated by objects from a save.
// The receiving map must be able to refill before a trader creates a large batch.
TEST(levels_ids_fragmented_world_refills_both_map_slots_through_the_journal)
{
	constexpr uint16_t free_total = 6402;
	constexpr uint16_t run = 213;
	const auto scattered = [&](uint16_t id) {
		const uint16_t n = id - kIdGrantFloor;
		return n / (run + 1) * run + n % (run + 1) < free_total && n % (run + 1) < run;
	};
	IdGrants control;
	IdBlock full;
	REQUIRE(control.grant(1, [&](uint16_t id) { return id < kIdGrantFloor + free_total; }, full));
	CHECK_EQ(full.count, kIdBlockSize);

	for (uint32_t first : {1u, 2u})
	{
		IdGrants grants;
		std::set<uint16_t> issued;
		for (uint32_t slot : {first, 3u - first})
		{
			IdPool map;
			const uint16_t slice = leader_ids_of(slot);
			map.reset(slice, kLeaderIdsEach);
			const auto available = [&](uint16_t id) { return id < kIdGrantTop && scattered(id) && !issued.count(id); };
			REQUIRE(map.ask_now(map.free_count(available, map.refill_target()), 1));
			const auto blocks = journal::grant_blocks([&](IdBlock& b) { return grants.grant(slot, scattered, b); });
			const auto pages = journal::acks_of(1, {}, blocks);
			REQUIRE(pages.size() == 1);
			Writer w;
			REQUIRE(pages.front().write(w));
			CHECK_EQ(w.size(), size_t(7 + 4 * kIdBlocksEach));
			Reader r(w.ptr(), w.size());
			wire::LevelJournalAckMsg ack;
			REQUIRE(ack.read(r));
			REQUIRE(ack.blocks.size() == kIdBlocksEach);
			for (const auto& b : ack.blocks)
				CHECK_EQ(b.count, run);
			REQUIRE(map.add_blocks(ack.blocks));
			CHECK(!map.add_blocks(ack.blocks));
			CHECK(!map.ask_now(0, kIdAskAgainMs));
			IdBlock excess;
			CHECK(!grants.grant(slot, scattered, excess));
			for (size_t i = 0; i < 676; ++i)
			{
				const uint16_t id = map.next(available);
				REQUIRE(id != wire::kNoObject);
				REQUIRE(scattered(id));
				REQUIRE(issued.insert(id).second);
				CHECK(id_is_senders(id, slice, grants, slot));
				CHECK(!id_is_senders(id, leader_ids_of(3 - slot), grants, 3 - slot));
			}
		}
		const auto back = grants.forget(first);
		REQUIRE(back.size() == kIdBlocksEach);
		for (const IdBlock& b : back)
		{
			CHECK(!grants.granted_to(first, b.first));
		}
		IdBlock reused;
		REQUIRE(grants.grant(3, [&](uint16_t id) { return scattered(id) && !issued.count(id); }, reused));
		for (uint32_t id = reused.first; id < uint32_t(reused.first) + reused.count; ++id)
		{
			CHECK(!issued.count(uint16_t(id)));
		}
	}
}

TEST(levels_ids_prefer_a_full_run_then_the_longest_remaining_hole)
{
	IdGrants grants;
	const auto available = [](uint16_t id) {
		return id < kIdGrantFloor + 224 || id >= kIdGrantTop - 1 ||
		    (id >= kIdGrantFloor + 500 && id < kIdGrantFloor + 500 + kIdBlockSize);
	};
	IdBlock block;
	REQUIRE(grants.grant(1, available, block));
	CHECK_EQ(block.count, kIdBlockSize);
	REQUIRE(grants.grant(2, available, block));
	CHECK_EQ(block.first, kIdGrantFloor);
	CHECK_EQ(block.count, uint16_t(224));
	REQUIRE(grants.grant(1, available, block));
	CHECK_EQ(block.first, uint16_t(kIdGrantTop - 1));
	CHECK_EQ(block.count, uint16_t(1));
	CHECK(!grants.grant(2, available, block));
	CHECK_EQ(block.count, uint16_t(0));
}

TEST(levels_ids_short_refill_stops_at_target_and_resets_on_world_change)
{
	IdPool pool;
	pool.reset(leader_ids_of(1), kLeaderIdsEach);
	CHECK_EQ(pool.refill_target(), kIdLowWater);
	REQUIRE(pool.add_blocks({{kIdGrantFloor, 224}}));
	CHECK_EQ(pool.refill_target(), size_t(kIdBlockSize));
	CHECK(!pool.ask_now(kIdBlockSize, 1));
	CHECK(pool.ask_now(kIdBlockSize - 1, 2));
	CHECK(!pool.ask_now(0, 3));
	REQUIRE(pool.add_blocks({{kIdGrantFloor + 256, kIdBlockSize}}));
	CHECK(!pool.ask_now(kIdLowWater, 4));
	REQUIRE(pool.add_blocks({{kIdGrantFloor + 2048, 213}}));
	pool.reset(leader_ids_of(2), kLeaderIdsEach);
	CHECK(!pool.owns(kIdGrantFloor));
	CHECK(!pool.asking());
	CHECK_EQ(pool.refill_target(), kIdLowWater);
}

// Review WP4 #4: the world takes a Spawn under an id of the sender's slice or of a block it gave that bridge (id_is_senders, which
// coop_levels_alife.cpp host_apply_fact asks through levels::host_id_is_senders), and refuses one under another bridge's block.
TEST(levels_ids_a_spawn_under_a_granted_block_is_the_senders)
{
	namespace acc = coop::levels::accept;
	constexpr coop::PeerId kOne = 101, kTwo = 102;
	IdGrants grants;
	IdBlock a, b;
	REQUIRE(grants.grant(kOne, [](uint16_t) { return true; }, a));
	REQUIRE(grants.grant(kTwo, [](uint16_t) { return true; }, b));
	const uint16_t slice = leader_ids_of(1);
	const auto spawn = [&](coop::PeerId sender, uint16_t id) {
		acc::Facts f; f.same = true;
		f.op = wire::LevelEntityHead::Spawn;
		f.sender = sender;
		f.sender_level = 5;
		f.exists = false;
		f.writer = coop::writer::other(sender); // it stands on the sender's map
		f.id_in_slice = id_is_senders(id, sender == kOne ? slice : leader_ids_of(2), grants, sender);
		return acc::authority(f);
	};
	CHECK(spawn(kOne, slice).ok); // its slice
	CHECK(spawn(kOne, uint16_t(a.first + 7)).ok); // its block
	const acc::Verdict foreign = spawn(kOne, uint16_t(b.first + 7)); // another bridge's block
	CHECK(!foreign.ok);
	CHECK_EQ(foreign.why, uint8_t(coop::levels::journal::IdRange));
	CHECK(!spawn(kOne, uint16_t(kIdGrantFloor - 1)).ok); // nobody's
	CHECK(spawn(kTwo, uint16_t(b.first)).ok);
	grants.forget(kOne); // its map server is gone: its block is nobody's
	CHECK(!spawn(kOne, uint16_t(a.first + 7)).ok);
	CHECK(!id_is_senders(slice, 0, grants, kOne)); // no slice
}

TEST(levels_ids_reject_whole_grant_on_conflict)
{
	IdPool pool;
	pool.reset(0x9000, 100);
	CHECK(!pool.add_blocks({{0x7000, 10}, {0x9001, 1}}));
	CHECK(!pool.add_blocks({{0x7000, 10}, {0x7009, 2}}));
	CHECK_EQ(pool.size(), size_t(100));
	IdGrants grants;
	const auto blocks = journal::grant_blocks([&](IdBlock& b) { return grants.grant(1, [](uint16_t) { return true; }, b); });
	REQUIRE(blocks.size() == 1);
	CHECK_EQ(blocks.front().count, kIdBlockSize);
}

TEST(levels_ids_reject_malformed_grants_before_applying_any_block)
{
	for (const std::vector<IdBlock>& blocks : std::vector<std::vector<IdBlock>>{
	         {{100, 10}, {109, 1}}, {{100, 1025}}, {{1, 1}, {2, 1}, {3, 1}, {4, 1}, {5, 1}}})
	{
		wire::LevelJournalAckMsg msg;
		msg.upto = 1;
		msg.blocks = blocks;
		Writer w;
		CHECK(!msg.write(w));
		CHECK_EQ(w.size(), size_t(0));
		w.u32(1);
		w.u8(0);
		w.u8(0);
		w.u8(uint8_t(blocks.size()));
		for (const auto& b : blocks)
		{
			w.u16(b.first);
			w.u16(b.count);
		}
		Reader r(w.ptr(), w.size());
		CHECK(!msg.read(r));
		CHECK(msg.blocks.empty());
	}
}
