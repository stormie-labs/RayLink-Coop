// Anomaly Coop unit tests: simultaneous entries into the game's one Lua state (coop_vm_entry_rules.h,
// xrGame/coop/coop_vm_entry.cpp, console command coop_vm_entry). The state has no lock; only the order of the frame's tasks
// keeps it to one thread at a time. The book only counts: a thread entering again nests, a thread entering while another holds
// the state is a conflict, and the first conflict is kept whole (both threads, both kinds of entry, whether the frame rendered).
#include "test_util.h"

#include "coop_vm_entry_rules.h"

#include <cstring>
#include <future>
#include <thread>

using namespace coop::vm_entry;

namespace
{
constexpr uint32_t kMain = 101;
constexpr uint32_t kWorker = 202;
constexpr uint32_t kCollector = 303;

void switch_on(Book& b)
{
	b.set_on(true);
	REQUIRE(b.on());
}
} // namespace

TEST(vm_entry_one_thread_enters_and_leaves_without_conflict)
{
	Book b;
	switch_on(b);
	const Entered e = b.enter(kMain, Kind::LuaCall, false);
	CHECK(e.token != kUntracked);
	CHECK(!e.first_conflict);
	CHECK_EQ(b.holders(), size_t(1));
	b.leave(e.token);
	CHECK_EQ(b.holders(), size_t(0));
	CHECK_EQ(b.conflicts(), uint64_t(0));
	CHECK(!b.has_first());
}

TEST(vm_entry_the_same_thread_nests_without_conflict)
{
	Book b;
	switch_on(b);
	const Entered outer = b.enter(kCollector, Kind::ParallelGc, true);
	const Entered inner = b.enter(kCollector, Kind::LuaCall, true); // a finalizer calls into Lua from the collector's step
	const Entered deepest = b.enter(kCollector, Kind::LuaResume, true);
	CHECK(!inner.first_conflict && !deepest.first_conflict);
	CHECK_EQ(b.holders(), size_t(1));
	b.leave(deepest.token);
	b.leave(inner.token);
	CHECK_EQ(b.holders(), size_t(1));
	b.leave(outer.token);
	CHECK_EQ(b.holders(), size_t(0));
	CHECK_EQ(b.conflicts(), uint64_t(0));
}

TEST(vm_entry_a_second_thread_while_the_state_is_held_is_a_conflict_kept_whole)
{
	Book b;
	switch_on(b);
	const Entered holder = b.enter(kCollector, Kind::ParallelGc, true);
	const Entered entrant = b.enter(kWorker, Kind::LuaCall, true);
	CHECK(entrant.first_conflict);
	CHECK(entrant.token != kUntracked);
	CHECK_EQ(b.conflicts(), uint64_t(1));
	REQUIRE(b.has_first());
	const Conflict& c = b.first();
	CHECK_EQ(c.holder.thread, kCollector);
	CHECK(c.holder.kind == Kind::ParallelGc);
	CHECK_EQ(c.entrant.thread, kWorker);
	CHECK(c.entrant.kind == Kind::LuaCall);
	CHECK(c.rendering);
	CHECK_EQ(b.holders(), size_t(2));
	b.leave(entrant.token);
	b.leave(holder.token);
	CHECK_EQ(b.holders(), size_t(0));
}

TEST(vm_entry_later_conflicts_are_counted_and_the_first_is_not_overwritten)
{
	Book b;
	switch_on(b);
	const Entered gc = b.enter(kCollector, Kind::ParallelGc, false);
	const Entered first = b.enter(kWorker, Kind::LuaResume, false);
	b.leave(first.token);
	const Entered second = b.enter(kMain, Kind::LuaCall, true);
	CHECK(!second.first_conflict);
	const Entered third = b.enter(kWorker, Kind::ScriptProcess, true);
	CHECK(!third.first_conflict);
	CHECK_EQ(b.conflicts(), uint64_t(3));
	REQUIRE(b.has_first());
	CHECK_EQ(b.first().entrant.thread, kWorker);
	CHECK(b.first().entrant.kind == Kind::LuaResume);
	CHECK(!b.first().rendering);
	b.leave(third.token);
	b.leave(second.token);
	b.leave(gc.token);
	CHECK_EQ(b.holders(), size_t(0));
}

TEST(vm_entry_an_entrant_that_outstays_the_holder_holds_the_state_itself)
{
	Book b;
	switch_on(b);
	const Entered a = b.enter(kMain, Kind::LuaCall, false);
	const Entered c = b.enter(kCollector, Kind::ParallelGc, false);
	b.leave(a.token);
	const Entered again = b.enter(kMain, Kind::LuaCall, false);
	CHECK_EQ(b.conflicts(), uint64_t(2));
	CHECK_EQ(b.first().holder.thread, kMain); // the first conflict still names the first pair
	b.leave(again.token);
	b.leave(c.token);
	const Entered alone = b.enter(kMain, Kind::LuaCall, false);
	CHECK_EQ(b.conflicts(), uint64_t(2));
	b.leave(alone.token);
}

TEST(vm_entry_the_script_processor_while_the_collector_holds_is_a_conflict_of_its_kind)
{
	Book b;
	switch_on(b);
	const Entered gc = b.enter(kCollector, Kind::ParallelGc, false);
	const Entered processor = b.enter(kWorker, Kind::ScriptProcess, false);
	CHECK(processor.first_conflict);
	REQUIRE(b.has_first());
	CHECK(b.first().holder.kind == Kind::ParallelGc);
	CHECK(b.first().entrant.kind == Kind::ScriptProcess);
	CHECK_EQ(b.first().entrant.thread, kWorker);
	b.leave(processor.token);
	b.leave(gc.token);
}

TEST(vm_entry_an_off_book_writes_nothing)
{
	Book b;
	CHECK(!b.on());
	const Entered held = b.enter(kCollector, Kind::ParallelGc, true);
	const Entered other = b.enter(kWorker, Kind::LuaCall, true);
	CHECK(held.token == kUntracked && other.token == kUntracked);
	CHECK(!other.first_conflict);
	CHECK_EQ(b.holders(), size_t(0));
	CHECK_EQ(b.conflicts(), uint64_t(0));
	CHECK_EQ(b.untracked(), uint64_t(0));
	CHECK(!b.has_first());
	b.leave(held.token);
	b.leave(other.token);
	CHECK_EQ(b.holders(), size_t(0));
}

TEST(vm_entry_switching_off_lets_the_entries_inside_leave)
{
	Book b;
	switch_on(b);
	const Entered held = b.enter(kMain, Kind::LuaCall, false);
	b.set_on(false);
	CHECK(b.enter(kWorker, Kind::LuaCall, false).token == kUntracked);
	CHECK_EQ(b.conflicts(), uint64_t(0));
	b.leave(held.token);
	CHECK_EQ(b.holders(), size_t(0));
}

TEST(vm_entry_reset_clears_everything_and_ignores_the_tokens_given_before)
{
	Book b;
	switch_on(b);
	const Entered gc = b.enter(kCollector, Kind::ParallelGc, true);
	const Entered entrant = b.enter(kWorker, Kind::LuaCall, true);
	REQUIRE(b.conflicts() == 1);
	b.reset();
	CHECK(b.on()); // the switch is the command's, not the book's record
	CHECK_EQ(b.conflicts(), uint64_t(0));
	CHECK_EQ(b.untracked(), uint64_t(0));
	CHECK_EQ(b.holders(), size_t(0));
	CHECK(!b.has_first());
	const Entered fresh = b.enter(kMain, Kind::LuaCall, false);
	b.leave(gc.token); // a token of the book before the reset frees nothing of the new one
	b.leave(entrant.token);
	CHECK_EQ(b.holders(), size_t(1));
	const Entered next = b.enter(kWorker, Kind::LuaCall, false);
	CHECK(next.first_conflict); // a conflict after the reset is the first one again
	CHECK_EQ(b.first().holder.thread, kMain);
	b.leave(next.token);
	b.leave(fresh.token);
	CHECK_EQ(b.holders(), size_t(0));
}

TEST(vm_entry_holders_past_the_bound_are_counted_not_lost)
{
	Book b;
	switch_on(b);
	Entered held[kMaxHolders];
	for (size_t i = 0; i < kMaxHolders; ++i)
		held[i] = b.enter(uint32_t(1000 + i), Kind::LuaCall, false);
	CHECK_EQ(b.holders(), kMaxHolders);
	CHECK_EQ(b.conflicts(), uint64_t(kMaxHolders - 1));
	const Entered past = b.enter(5000, Kind::LuaResume, false);
	CHECK(past.token == kUntracked);
	CHECK_EQ(b.untracked(), uint64_t(1));
	CHECK_EQ(b.conflicts(), uint64_t(kMaxHolders)); // its conflict still counts
	b.leave(past.token);
	for (size_t i = 0; i < kMaxHolders; ++i)
		b.leave(held[i].token);
	CHECK_EQ(b.holders(), size_t(0));
}

TEST(vm_entry_a_token_left_twice_frees_nothing_more)
{
	Book b;
	switch_on(b);
	const Entered outer = b.enter(kMain, Kind::LuaCall, false);
	const Entered inner = b.enter(kMain, Kind::LuaCall, false);
	b.leave(inner.token);
	b.leave(outer.token);
	b.leave(outer.token);
	CHECK_EQ(b.holders(), size_t(0));
	const Entered next = b.enter(kWorker, Kind::LuaCall, false);
	CHECK(!next.first_conflict);
	b.leave(next.token);
}

TEST(vm_entry_kind_names_are_distinct_and_named)
{
	for (size_t i = 0; i < kKinds; ++i)
	{
		CHECK(std::strlen(kind_name(Kind(i))) > 0);
		for (size_t j = i + 1; j < kKinds; ++j)
			CHECK(std::strcmp(kind_name(Kind(i)), kind_name(Kind(j))) != 0);
	}
}

// Real threads, ordered by promises only: the collector's worker holds the state while another thread enters.
TEST(vm_entry_two_real_threads_in_a_fixed_order)
{
	Book b;
	switch_on(b);
	std::promise<void> held, entered, released;
	std::future<void> entered_seen = entered.get_future();
	Token entrant_token = kUntracked;
	bool entrant_first = false;
	std::thread collector([&] {
		const Entered gc = b.enter(kCollector, Kind::ParallelGc, true);
		held.set_value();
		released.get_future().wait();
		b.leave(gc.token);
	});
	held.get_future().wait();
	std::thread worker([&] {
		const Entered e = b.enter(kWorker, Kind::LuaCall, true);
		entrant_token = e.token;
		entrant_first = e.first_conflict;
		entered.set_value();
	});
	entered_seen.wait();
	worker.join();
	CHECK(entrant_first);
	CHECK_EQ(b.conflicts(), uint64_t(1));
	CHECK_EQ(b.holders(), size_t(2));
	b.leave(entrant_token);
	released.set_value();
	collector.join();
	CHECK_EQ(b.holders(), size_t(0));
	CHECK_EQ(b.first().holder.thread, kCollector);
	CHECK_EQ(b.first().entrant.thread, kWorker);
}
