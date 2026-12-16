// A restart always reconstructs the book from bytes, including holes in the receipt prefix.
#include "test_util.h"
#include "coop_world_ops.h"
#include "srv/coop_levels_journal.h"

using namespace coop;
namespace
{
using namespace world_ops;
Book restart(const Book& book)
{
	Writer w;
	book.write(w);
	Reader r(w.ptr(), w.size());
	Book loaded;
	REQUIRE(loaded.read(r));
	Reader short_save(w.ptr(), w.size() - 1);
	CHECK(!loaded.read(short_save));
	return loaded;
}

void journey(bool separate, bool accept)
{
	Book b;
	const std::string owner = "one";
	const uint64_t n = b.issue(owner, 1);
	REQUIRE(n);
	b = restart(b);
	CHECK(!b.admit(owner, n + 1, "plan"));
	CHECK(!b.admit("two", n, "plan"));
	CHECK(!b.find(owner, n));
	REQUIRE(b.admit(owner, n, "plan"));
	CHECK(!b.receive(owner, n));
	CHECK(!b.admit(owner, n, "changed"));
	b = restart(b);
	CHECK(b.find(owner, n)->phase == Phase::Prepared);
	unsigned calls = 0;
	auto apply = [&](Answer& a) {
		++calls;
		a.reason = accept ? 0 : 1;
		a.effects.push_back({Target::Object, 5, 6, accept ? 10u : 30u});
		a.effects.push_back({Target::Balance, 7, 8, 99});
	};
	if (separate)
	{
		levels::journal::Entry row;
		REQUIRE(levels::journal::body_entry(levels::wire::LevelEntityHead::Operation, Proof{1, n, 0, "plan"}, row));
		levels::journal::Batcher batch;
		REQUIRE(batch.add(row));
		auto sent = batch.take();
		Writer w;
		REQUIRE(sent.front().write(w));
		Reader r(w.ptr(), w.size());
		levels::wire::LevelJournalMsg msg;
		REQUIRE(msg.read(r));
		Proof proof;
		const auto& raw = msg.entries.front().body;
		Reader body(raw.data(), raw.size());
		REQUIRE(proof.read(body));
		CHECK(proof.number == n && proof.intent == "plan");
		b = restart(b);
	}
	REQUIRE(b.decide(owner, n, "plan", apply));
	b = restart(b);
	REQUIRE(b.decide(owner, n, "plan", apply));
	CHECK_EQ(calls, 1u);
	auto answer = b.find(owner, n)->answer;
	CHECK_EQ(answer.reason, accept ? 0 : 1);
	REQUIRE(answer.effects.size() == 2);
	CHECK_EQ(answer.effects[1].version, 8u);
	CHECK_EQ(answer.effects[0].value, accept ? 10u : 30u);
	CHECK(b.find(owner, n)->phase == Phase::Decided);
	b = restart(b);
	CHECK(b.receive(owner, n));
	b = restart(b);
	CHECK(b.receive(owner, n));
	CHECK(!b.admit(owner, n, "plan"));
	CHECK(!b.decide(owner, n, "plan", apply));
	CHECK_EQ(calls, 1u);
	CHECK(b.issue(owner, 1) > n);
}
} // namespace

TEST(world_ops_coop_restart_and_loss) { journey(false, true); journey(false, false); }
TEST(world_ops_server_replace_map_and_loss) { journey(true, true); journey(true, false); }

TEST(world_ops_capacity_and_sparse_receipts)
{
	using namespace world_ops;
	Book b;
	const std::string owner = "one";
	const auto n = b.issue(owner, kWindow);
	REQUIRE(n);
	for (unsigned i = 0; i < kWindow; ++i)
	{
		REQUIRE(b.admit(owner, n + i, "data"));
		REQUIRE(b.decide(owner, n + i, "data", [](Answer& a) { a.reason = 2; }));
	}
	CHECK(!b.issue(owner, 1));
	for (unsigned i = 1; i < kWindow; ++i)
		CHECK(b.receive(owner, n + i));
	b = restart(b);
	CHECK(!b.admit(owner, n + 1, "data"));
	REQUIRE(b.find(owner, n));
	CHECK(b.receive(owner, n));
	CHECK(b.issue(owner, 1) == n + kWindow);
}

TEST(world_ops_abandoned_ranges_release_capacity_but_keep_results)
{
	using namespace world_ops;
	Book book;
	for (unsigned i = 0; i < kMaxOpen / kWindow; ++i)
		REQUIRE(book.issue(std::to_string(i), kWindow));
	CHECK(!book.issue("another", 1));
	REQUIRE(book.admit("0", 1, "prepared"));
	REQUIRE(book.admit("1", 1, "done"));
	REQUIRE(book.decide("1", 1, "done", [](Answer& a) { a.reason = 7; }));
	book = restart(book);
	book.retire_sessions();
	CHECK(book.issue("another", kWindow));
	CHECK(book.issue("2", kWindow) > kWindow);
	REQUIRE(book.find("0", 1));
	REQUIRE(book.find("1", 1));
	CHECK(book.find("0", 1)->answer.reason == 1);
	CHECK(book.find("1", 1)->answer.reason == 7);
	CHECK(!book.admit("2", 1, "old"));
}
