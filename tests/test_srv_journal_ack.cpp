// The bridge's side of the map journal: the world applies each numbered batch of a bridge once and in order, and answers
// it with Ack pieces that carry the refusals and the id block.
#include "test_util.h"

#include "srv/coop_levels_journal.h"
#include "srv/coop_levels_keeper.h"

#include <vector>

using namespace coop;
using namespace coop::levels;
using Head = wire::LevelEntityHead;
namespace jr = coop::levels::journal;

TEST(srv_journal_ack_carries_refusals_and_the_block)
{
	using Ack = wire::LevelJournalAckMsg;
	std::vector<Ack> plain = jr::acks_of(7, {});
	REQUIRE(plain.size() == 1);
	CHECK_EQ(plain[0].upto, 7u);
	CHECK(plain[0].refusals.empty());
	CHECK(plain[0].blocks.empty());

	std::vector<Ack::Refusal> rows;
	for (uint32_t i = 0; i < 300; ++i)
		rows.push_back({7, Head::Destroy, uint16_t(0x9000 + i), jr::Identity});
	const std::vector<Ack> acks = jr::acks_of(7, rows, {{0x8C00, kIdBlockSize}});
	REQUIRE(acks.size() == 2);
	CHECK_EQ(acks[0].refusals.size(), Ack::kMaxRefusals);
	CHECK_EQ(acks[1].refusals.size(), size_t(300 - Ack::kMaxRefusals));
	CHECK(acks[0].blocks.empty());
	CHECK(!acks[1].blocks.empty());
	std::vector<Ack::Refusal> back_rows;
	for (const Ack& a : acks)
	{
		CHECK_EQ(a.upto, 7u);
		Writer w;
		REQUIRE(a.write(w));
		Reader r(w.ptr(), w.size());
		Ack back;
		REQUIRE(back.read(r));
		CHECK_EQ(r.remaining(), size_t(0));
		back_rows.insert(back_rows.end(), back.refusals.begin(), back.refusals.end());
		if (!back.blocks.empty())
		{
			CHECK_EQ(back.blocks.front().first, uint16_t(0x8C00));
			CHECK_EQ(back.blocks.front().count, kIdBlockSize);
		}
	}
	REQUIRE(back_rows.size() == rows.size());
	for (size_t i = 0; i < rows.size(); ++i)
		CHECK_EQ(back_rows[i].id, rows[i].id);
	// a block that is no block is left out, never sent broken
	CHECK(jr::acks_of(7, {}, {{0xFFF0, 0x100}}).back().blocks.empty());
	// the last Ack of a batch always has fewer than kMaxRefusals rows: exactly full rows get an empty last Ack with the block
	rows.resize(Ack::kMaxRefusals);
	const std::vector<Ack> full = jr::acks_of(7, rows, {{0x8C00, kIdBlockSize}});
	REQUIRE(full.size() == 2);
	CHECK(full[0].refusals.size() == Ack::kMaxRefusals && full[0].blocks.empty());
	CHECK(full[1].refusals.empty() && !full[1].blocks.empty() && full[1].upto == 7u);
}

TEST(srv_journal_receiver_applies_each_batch_once)
{
	jr::Receiver rx;
	CHECK(rx.look(258, 1) == jr::Receiver::Seen::Next);
	rx.applied(258, 1);
	CHECK(rx.look(258, 1) == jr::Receiver::Seen::Repeat);
	CHECK(rx.look(258, 2) == jr::Receiver::Seen::Next);
	CHECK(rx.look(258, 4) == jr::Receiver::Seen::Gap);
	rx.applied(258, 4);
	CHECK_EQ(rx.last(258), 4u);
	CHECK(rx.look(258, 3) == jr::Receiver::Seen::Repeat);
	rx.applied(258, 2); // never backwards
	CHECK_EQ(rx.last(258), 4u);
	CHECK(rx.look(257, 1) == jr::Receiver::Seen::Next); // bridges apart
	rx.forget(258); // gone: its next connection numbers from 1
	CHECK(rx.look(258, 1) == jr::Receiver::Seen::Next);
}

TEST(srv_journal_missing_parent_invalidates_later_flushes_until_bridge_restart)
{
	jr::Receiver rx;
	rx.applied(258, 1);
	CHECK(rx.look(258, 3) == jr::Receiver::Seen::Gap);
	rx.applied(258, 3);
	// The missing second batch changed the holder. A later marker cannot certify it.
	CHECK(rx.look(258, 4) != jr::Receiver::Seen::Next);
	rx.applied(258, 4);
	CHECK(rx.look(258, 5) != jr::Receiver::Seen::Next);
	CHECK(rx.look(257, 1) == jr::Receiver::Seen::Next);
	rx.forget(258);
	rx.applied(258, 1);
	CHECK(rx.look(258, 2) == jr::Receiver::Seen::Next);
}

TEST(srv_journal_loss_gap_and_multipart)
{
	using Ack = wire::LevelJournalAckMsg;
	for (size_t count : {254u, 255u, 256u})
	{
		std::vector<Ack::Refusal> rows(count, {1, Head::Done, 13, jr::Refused});
		const auto pages = jr::acks_of(1, rows, {{55, 10}});
		jr::Flight flight;
		Writer w;
		w.u32(1);
		flight.sent(1, std::move(w), 0);
		CHECK_EQ(flight.room(), jr::kFlight - 1);
		if (pages.size() > 1)
			CHECK(!flight.accept(pages.back()));
		auto gap = pages.front();
		gap.upto = 2;
		CHECK(!flight.accept(gap));
		unsigned deliveries = 0;
		flight.retry(1000, [&](Writer&) { ++deliveries; });
		CHECK_EQ(deliveries, 1u);
		for (const Ack& page : pages)
		{
			Writer bytes;
			REQUIRE(page.write(bytes));
			Reader r(bytes.ptr(), bytes.size());
			Ack arrived;
			REQUIRE(arrived.read(r));
			CHECK(flight.accept(arrived));
			CHECK(!flight.accept(arrived));
		}
		CHECK_EQ(flight.room(), jr::kFlight);
		flight.retry(2000, [&](Writer&) { ++deliveries; });
		CHECK_EQ(deliveries, 1u);
	}
}
