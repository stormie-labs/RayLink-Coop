#include "test_util.h"
#include "coop_entity_lifetime.h"
#include "srv/coop_restore_queue.h"
#include <type_traits>
#include "srv/coop_levels_journal.h"
#include "srv/coop_levels_keeper.h"
#include "srv/coop_xfer_holder.h"
#include "srv/coop_levels_accept.h"
#include "coop_reconcile.h"

#include <algorithm>
#include <chrono>
#include <cstdio>
#include <map>

using namespace coop;
using Head = levels::wire::LevelEntityHead;
namespace jr = coop::levels::journal;

namespace
{
static_assert(!std::is_constructible_v<lifetime::Name, uint16_t>);
static_assert(!std::is_default_constructible_v<lifetime::Name>);

bool can_restore(lifetime::Book& map, uint16_t id, uint16_t root, uint64_t birth, lifetime::Restore tag)
{
	lifetime::Ticket t;
	t.kind = lifetime::Ticket::Restoring;
	t.restore = tag;
	const auto owner = root == id ? lifetime::absent : lifetime::Name{root, tag.birth};
	return map.admit({id, birth}, owner, lifetime::absent, false, 0, &t, root) == lifetime::Admit::Take;
}

void delayed_restore(int replace_at)
{
	using Ack = levels::wire::LevelJournalAckMsg;
	lifetime::Book world, map;
	constexpr uint16_t id = 42;
	constexpr uint32_t order = 71;
	const auto a = world.get(id, order);
	map.adopt(id, a.birth);
	Writer body;
	const uint64_t birth = map.get(id, order).birth;
	jr::write_destroy(body, id, birth, order);
	jr::Entry entry;
	REQUIRE(jr::object_entry(Head::Destroy, jr::ObjectHead{id, 1, 0, birth}, body, entry));
	map.erase(id);
	const auto row = jr::refusal_of(entry, 9, jr::Refused);
	Writer ack;
	REQUIRE(jr::acks_of(9, {row}, false, 0, 0).front().write(ack));
	Ack reply;
	Reader wire(ack.ptr(), ack.size());
	REQUIRE(reply.read(wire) && reply.refusals.size() == 1);
	const auto& f = reply.refusals.front();
	CHECK_EQ(f.birth, a.birth);
	CHECK_EQ(f.order, order);
	auto replace = [&]() {
		map.get(id, 88);
		map.decide(id, map.get(id).birth, 88, 52, jr::Identity);
	};
	if (replace_at == 1)
		replace();
	Writer request;
	const bool sent = map.request_restore(request, id, f.id, f.birth, f.order, f.seq);
	CHECK_EQ(sent, replace_at != 1);
	if (sent)
	{
		Reader input(request.ptr(), request.size());
		CHECK_EQ(input.u16(), id);
		CHECK_EQ(input.u8(), uint8_t(0)); // never Replace
		lifetime::Restore tag;
		REQUIRE(tag.read(input) && world.matches(id, tag.birth, tag.order));
		Writer spawn;
		spawn.u64(a.birth);
		tag.write(spawn);
		if (replace_at == 2)
			replace();
		Reader response(spawn.ptr(), spawn.size());
		const auto birth = response.u64();
		lifetime::Restore echoed;
		REQUIRE(echoed.read(response));
		const bool take = can_restore(map, id, id, birth, echoed);
		CHECK_EQ(take, !replace_at);
		if (take)
			map.adopt(id, birth);
		CHECK(!can_restore(map, id, id, birth, echoed));
	}
	const auto current = map.get(id);
	if (replace_at)
	{
		CHECK(current.birth != a.birth);
		CHECK_EQ(current.order, 88u);
		CHECK_EQ(current.batch, 52u);
		CHECK_EQ(current.reason, uint8_t(jr::Identity));
	}
	else
		CHECK_EQ(current.birth, a.birth);
}
}

TEST(srv_restore_held_root_keeps_identity_on_retry)
{
	xfer::Holder holder(1);
	constexpr uint16_t id = 42;
	Writer pin;
	jr::write_destroy(pin, id, 0x1122334455667788ull, 77);
	levels::Keeper keeper;
	keeper.connect(257);
	const auto spawn = holder.spawned(id, {1}, 0);
	REQUIRE(spawn.size() == 1);
	keeper.on_up(257, spawn.front(), nullptr, 0);
	keeper.take_changes();
	const auto sent = holder.destroyed(id, 1, pin.data());
	REQUIRE(sent.size() == 1);
	const auto retry = holder.tick(90000);
	REQUIRE(retry.size() == 1);
	for (const auto& packet : {sent.front(), retry.front()})
	{
		levels::wire::LevelXferUpMsg message;
		REQUIRE(levels::up_of(packet, message));
		CHECK(levels::packet_of(message).payload == pin.data());
		keeper.on_up(257, levels::packet_of(message), nullptr, 1);
	}
	const auto changes = keeper.take_changes();
	REQUIRE(changes.size() == 1);
	CHECK(changes.front().kind == levels::Keeper::Kind::Gone);
	CHECK(changes.front().bridge == 257 && changes.front().state == pin.data());
}

TEST(srv_restore_old_ack_cannot_reopen_after_second_destroy)
{
	lifetime::Book map;
	const auto a = map.get(42, 71);
	map.erase(42);
	Writer first;
	REQUIRE(map.request_restore(first, 42, 42, a.birth, a.order, 7));
	lifetime::Restore tag{42, a.birth, a.order, 7};
	REQUIRE(can_restore(map, 42, 42, a.birth, tag));
	map.adopt(42, a.birth, &tag);
	CHECK(can_restore(map, 43, 42, 21, tag));
	map.get(43, 81);
	CHECK(!can_restore(map, 43, 42, 21, tag));
	map.erase(42);
	Writer duplicate;
	CHECK(!map.request_restore(duplicate, 42, 42, a.birth, a.order, 7));
	CHECK(!can_restore(map, 42, 42, a.birth, tag));
	Writer next;
	CHECK(map.request_restore(next, 42, 42, a.birth, a.order, 8));
	CHECK(!can_restore(map, 42, 42, a.birth, tag));
}

TEST(srv_restore_reuse_before_ack) { delayed_restore(1); }
TEST(srv_restore_reuse_after_request) { delayed_restore(2); }
TEST(srv_restore_same_birth_without_replacement) { delayed_restore(0); }

TEST(srv_restore_session_reset_preserves_live_birth_only)
{
	lifetime::Book map;
	const auto a = map.get(42, 71);
	map.decide(42, a.birth, 71, 9, jr::Refused);
	const auto b = map.get(43, 72);
	map.erase(43);
	map.reset_operations();
	const auto now = map.get(42);
	CHECK(now.birth == a.birth && !now.order && !now.batch && !now.reason);
	Writer request;
	CHECK(!map.request_restore(request, 43, 43, b.birth, 72, 10));
	CHECK(map.get(43).birth != b.birth);
}

TEST(srv_restore_log_first_final_and_suppressed)
{
	lifetime::Decisions log;
	CHECK(log.note(42, 17, 71, jr::Refused).emit);
	for (int i = 0; i < 1000; ++i)
		CHECK(!log.note(42, 17, 71, jr::Refused).emit);
	const auto result = log.note(42, 17, 71, 0);
	CHECK(result.emit && result.skipped == 1000);
	CHECK(log.note(42, 18, 71, jr::Refused).emit);
}

TEST(srv_journal_release_lifetime_is_per_incarnation)
{
	lifetime::Book world, map;
	const std::map<uint16_t, int> objects{{uint16_t(42), 0}, {uint16_t(43), 0}};
	const auto birth = world.get(42, 71).birth;
	Writer save;
	world.save(save, objects);
	auto exists = [](uint16_t id) { return id == 42; };
	REQUIRE(map.load(10, Reader(save.ptr(), save.size()), exists));
	CHECK_EQ(map.get(42).birth, birth);
	CHECK(!map.matches(42, birth, 71)); // no pending Lua command in a snapshot
	CHECK(!map.matches(43, world.get(43).birth, 0)); // not saved by ALife
	const auto pinned = map.get(42, 71);
	map.erase(42);
	CHECK(map.get(42).birth != birth);
	CHECK(!map.matches(42, birth, 0));
	world.decide(42, birth, 71, 9, jr::Refused);
	CHECK_EQ(world.get(42).batch, 9u);
	CHECK_EQ(world.get(42).reason, uint8_t(jr::Refused));
	map.erase(42);
	map.adopt(42, birth);
	CHECK_EQ(map.get(42, 71).birth, birth);
	CHECK(world.matches(42, pinned.birth, pinned.order));
	CHECK(!world.matches(42, pinned.birth, 72));
	world.erase(42);
	const auto next = world.get(42, 72);
	CHECK(!world.matches(42, pinned.birth, 0));
	world.decide(42, birth, 71, 10, jr::Identity);
	CHECK_EQ(world.get(42).batch, 0u);
	CHECK(next.birth != birth);
	CHECK(!map.load(10, Reader(save.ptr(), save.size() - 1), exists));
	CHECK(!map.matches(42, birth, 0));
}

TEST(srv_journal_destroy_binds_birth_and_order)
{
	Writer w;
	jr::write_destroy(w, 0x1234, 0x1020304050607080ull, 0x12345678);
	jr::Entry e;
	REQUIRE(jr::object_entry(Head::Destroy, jr::ObjectHead{0x1234, 1, 0, 0x1020304050607080ull}, w, e));
	const std::vector<uint8_t> expected{0x34, 0x12, 0x80, 0x70, 0x60, 0x50, 0x40, 0x30, 0x20, 0x10, 0x78, 0x56, 0x34, 0x12};
	CHECK(std::vector<uint8_t>(e.body.begin() + jr::ObjectHead::kSize, e.body.end()) == expected);
	for (size_t n = 0; n < e.body.size(); ++n)
		CHECK(!jr::body_ok(e.op, e.body.data(), n));
	auto bad = e.body;
	std::fill_n(bad.begin() + jr::ObjectHead::kSize + 2, 8, uint8_t(0));
	CHECK(!jr::body_ok(e.op, bad));
}

namespace
{
// A map server's journal row of `op` about `id`, named by the incarnation `birth` (its head), refused by the world: the Ack the map
// server reads back.
levels::wire::LevelJournalAckMsg::Refusal refused_row(uint8_t op, uint16_t id, uint64_t birth, uint8_t why)
{
	Writer layout;
	if (op == Head::Spawn)
	{
		layout.u16(id);
		layout.u64(birth); // the rest of an EntitySpawn layout is the world's reader's
	}
	else
	{
		layout.u16(id);
		layout.u16(kNoId);
		const float pos[3] = {};
		layout.vec3(pos);
	}
	jr::ObjectHead head{id, jr::section_crc("stalker"), 0, birth};
	jr::Entry entry;
	REQUIRE(jr::object_entry(op, head, layout, entry));
	Writer ack;
	REQUIRE(jr::acks_of(5, {jr::refusal_of(entry, 5, why)}, false, 0, 0).front().write(ack));
	levels::wire::LevelJournalAckMsg reply;
	Reader in(ack.ptr(), ack.size());
	REQUIRE(reply.read(in) && reply.refusals.size() == 1);
	return reply.refusals.front();
}

// A change the world refused, the map's side: the id reused before the Ack (0), after the Replace was asked (1), or kept (2).
// The request names the incarnation of the row; the world's Destroy echoes it and its spawns carry both births: another
// incarnation under the id is never destroyed nor written, and children land only under the replaced root.
void refused_change(int reuse)
{
	lifetime::Book world, map;
	constexpr uint16_t id = 42, child = 43;
	const auto a = map.get(id);
	const auto f = refused_row(Head::Parent, id, a.birth, jr::NotWriter);
	CHECK_EQ(f.birth, a.birth);
	auto take_id = [&]() {
		map.erase(id); // its own Destroy row goes up and answers for it
		map.get(id); // another incarnation under the reused id
	};
	if (reuse == 0)
		take_id();
	const bool asks = map.matches(id, f.birth, 0); // client_on_journal_ack: a change's repair needs the incarnation of its row
	CHECK_EQ(asks, reuse != 0);
	if (!asks)
		return;
	Writer request;
	reconcile::write_ask(request, id, reconcile::Replace, f.birth);
	Reader ask(request.ptr(), request.size());
	REQUIRE(ask.u16() == id);
	const uint8_t what = ask.u8();
	uint64_t named = 0;
	REQUIRE(reconcile::read_ask_birth(ask, what, named) && named == a.birth);
	const auto w = world.get(id); // the world's incarnation
	lifetime::Ticket ticket;
	ticket.kind = lifetime::Ticket::Replacing;
	ticket.replace = {id, w.birth, named};
	Writer spawn;
	ticket.write(spawn);
	if (reuse == 1)
		take_id();
	// EntityDestroy {id, named}: client_on_destroy on a map server
	const bool destroyed = map.matches(id, named, 0);
	CHECK_EQ(destroyed, reuse == 2);
	lifetime::Ticket echoed;
	Reader in(spawn.ptr(), spawn.size());
	REQUIRE(echoed.read(in) && echoed.kind == lifetime::Ticket::Replacing);
	if (destroyed)
		map.erase(id); // the Destroy took it: the world's root lands in its vacancy
	const auto root = map.admit({id, w.birth}, lifetime::absent, lifetime::absent, !destroyed, 0, &echoed, id);
	CHECK(root == (destroyed ? lifetime::Admit::Take : lifetime::Admit::Skip));
	if (root == lifetime::Admit::Take)
		map.adopt(id, w.birth);
	const auto below = map.admit({child, world.get(child).birth}, {id, w.birth}, lifetime::absent, false, 0, &echoed, id);
	CHECK(below == (destroyed ? lifetime::Admit::Take : lifetime::Admit::Skip)); // never under another incarnation of the root
	map.adopt(77, 700);
	const auto nested = map.admit({78, 701}, {77, 700}, lifetime::absent, false, 0, &echoed, id);
	CHECK(nested == (destroyed ? lifetime::Admit::Take : lifetime::Admit::Skip));
	if (reuse == 1)
		CHECK(map.get(id).birth != a.birth && map.get(id).birth != w.birth);
}
}

TEST(srv_repair_change_reuse_before_ack) { refused_change(0); }
TEST(srv_repair_change_reuse_after_request) { refused_change(1); }
TEST(srv_repair_change_same_copy) { refused_change(2); }

// A replacement with the copy still standing when the answer comes: the request's incarnation is replaced even under the same section;
// another one is left as it is, and the world's own repeat of a copy it already gave changes nothing.
TEST(srv_admit_replaces_only_the_named_copy)
{
	lifetime::Book map;
	const auto a = map.get(42);
	lifetime::Ticket t;
	t.kind = lifetime::Ticket::Replacing;
	t.replace = {42, 0x0aaa000000000001ull, a.birth};
	CHECK(map.admit({42, t.replace.root_birth}, lifetime::absent, lifetime::absent, true, 0, &t, 42) == lifetime::Admit::Replace);
	t.replace.replaced = a.birth + 1;
	CHECK(map.admit({42, t.replace.root_birth}, lifetime::absent, lifetime::absent, true, 0, &t, 42) == lifetime::Admit::Skip);
	lifetime::Ticket none;
	CHECK(map.admit({42, a.birth}, lifetime::absent, lifetime::absent, true, 0, &none, 42) == lifetime::Admit::Take); // the same incarnation: a repeat
	CHECK(map.admit({42, a.birth + 1}, lifetime::absent, lifetime::absent, true, 0, &none, 42) == lifetime::Admit::Skip); // another one: never replaced without a ticket
	CHECK(map.admit({44, 7}, lifetime::absent, lifetime::absent, false, 0, &none, 44) == lifetime::Admit::Take);
}

// The map's side: the refusal of a Spawn names the incarnation the row named; one born under the id since (before the
// flush, between the flush and the send, after the send) is not released.
TEST(srv_repair_refused_spawn_names_its_incarnation)
{
	for (int reuse = 0; reuse < 2; ++reuse)
	{
		lifetime::Book map;
		const auto a = map.get(42);
		const auto f = refused_row(Head::Spawn, 42, a.birth, jr::IdRange);
		CHECK(jr::repair_of(f.op, f.why) == jr::Repair::ReleaseKeepId);
		CHECK_EQ(f.birth, a.birth);
		if (reuse)
		{
			map.erase(42);
			map.get(42);
		}
		CHECK_EQ(map.matches(42, f.birth, 0), reuse == 0); // client_on_journal_ack releases only on a match
	}
}

// The world's side: a Spawn is a repeat only of the incarnation it names; the same section under another birth is refused.
TEST(srv_world_spawn_repeat_is_by_birth)
{
	lifetime::Book world;
	world.adopt(42, 0x000a000000000005ull); // the map server's A, taken from its first Spawn
	levels::accept::Facts f;
	f.op = Head::Spawn;
	f.id_in_slice = true;
	f.exists = true;
	const auto check = [&](uint64_t birth) {
		return levels::accept::accepts(f, world, {42, birth}, lifetime::absent, lifetime::absent, 0);
	};
	CHECK(check(0x000a000000000005ull).ok && check(0x000a000000000005ull).repeat);
	const auto v = check(0x000a000000000006ull);
	CHECK(!v.ok);
}

TEST(srv_wire_layouts_are_exact)
{
	for (uint8_t what : {uint8_t(reconcile::Spawn), uint8_t(reconcile::Gone), uint8_t(reconcile::Replace | reconcile::State)})
	{
		Writer w;
		reconcile::write_ask(w, 9, what, 77);
		CHECK_EQ(w.size(), size_t(reconcile::names_copy(what) ? 11 : 3));
		uint64_t birth = 0;
		Reader whole(w.ptr(), w.size());
		whole.u16();
		CHECK(reconcile::read_ask_birth(whole, whole.u8(), birth) && birth == (reconcile::names_copy(what) ? 77u : 0u));
		if (reconcile::names_copy(what))
		{
			Reader cut(w.ptr(), w.size() - 1);
			cut.u16();
			CHECK(!reconcile::read_ask_birth(cut, cut.u8(), birth));
		}
		Writer longer;
		longer.bytes(w.ptr(), w.size());
		longer.u8(0);
		Reader more(longer.ptr(), longer.size());
		more.u16();
		CHECK(!reconcile::read_ask_birth(more, more.u8(), birth));
	}
	lifetime::Ticket t;
	t.kind = lifetime::Ticket::Replacing;
	t.replace = {5, 6, 7};
	Writer w;
	t.write(w);
	CHECK_EQ(w.size(), size_t(12 + 2 + 8 + 8));
	for (size_t n = 0; n < w.size(); ++n)
	{
		lifetime::Ticket cut;
		Reader r(w.ptr(), n);
		CHECK(!cut.read(r));
	}
	w.u8(0);
	lifetime::Ticket longer;
	Reader r(w.ptr(), w.size());
	CHECK(!longer.read(r));
	Writer none;
	lifetime::Ticket().write(none);
	CHECK_EQ(none.size(), size_t(12));
	Writer unknown;
	unknown.u8(3);
	lifetime::Ticket odd;
	Reader ur(unknown.ptr(), unknown.size());
	CHECK(!odd.read(ur));
	jr::MemberBody m{1, 2, 0x55};
	Writer mw;
	REQUIRE(m.write(mw));
	jr::MemberBody back;
	CHECK(jr::reads_whole(Reader(mw.ptr(), mw.size()), back) && back.birth == 0x55);
	Writer ack;
	REQUIRE(jr::acks_of(3, {}, false, 0, 0).front().write(ack));
	ack.u8(0);
	levels::wire::LevelJournalAckMsg msg;
	Reader ar(ack.ptr(), ack.size());
	CHECK(!msg.read(ar)); // nothing may follow an Ack
}

// The roster's queue: a removal keeps the incarnation it was queued for; one of another supersedes it.
TEST(srv_queue_keeps_the_incarnation)
{
	reconcile::Queue q;
	q.push(42, reconcile::Gone, 11);
	q.push(42, reconcile::State);
	reconcile::Action a;
	REQUIRE(q.pop(a));
	CHECK(a.what == (reconcile::Gone | reconcile::State) && a.birth == 11);
	q.push(42, reconcile::Replace, 11);
	q.push(42, reconcile::Gone, 12);
	REQUIRE(q.pop(a));
	CHECK(a.what == reconcile::Gone && a.birth == 12);
	CHECK_EQ(q.superseded(), uint64_t(1));
	q.push(43, reconcile::Spawn, 99);
	REQUIRE(q.pop(a));
	CHECK_EQ(a.birth, uint64_t(0)); // no removal, no incarnation
}

// A restore whose id or holder is briefly taken is asked again with the same ticket, a bounded number of times, and ends.
TEST(srv_restore_retry_keeps_the_ticket_and_ends)
{
	lifetime::Book map;
	const auto a = map.get(42, 71);
	map.erase(42);
	Writer first;
	levels::RestoreQueue queue;
	const lifetime::Restore tag{42, a.birth, a.order, 7};
	REQUIRE(queue.request(map, first, 42, tag, 1000));
	unsigned sent = 0, failed = 0;
	auto tick = [&](uint64_t now) {
		queue.tick(map, now, [&](const Writer& w) { CHECK(w.data() == first.data()); ++sent; },
		    [&](const lifetime::Restore& t) { CHECK_EQ(t.birth, a.birth); ++failed; });
	};
	tick(1999);
	CHECK_EQ(sent, 0u);
	for (int i = 2; i <= 8; ++i)
		tick(1000 * uint64_t(i));
	CHECK_EQ(sent, 5u);
	CHECK_EQ(failed, 1u);
	CHECK_EQ(queue.size(), size_t(0));
	CHECK(!map.pending(42, tag));
	const auto b = map.get(43, 72);
	map.erase(43);
	Writer req;
	REQUIRE(queue.request(map, req, 43, {43, b.birth, b.order, 8}, 0));
	map.get(43);
	tick(5000);
	CHECK_EQ(queue.dropped, uint64_t(1));
	CHECK_EQ(sent, 5u);
}

// Measure live matches with the complete creator stamp.
TEST(srv_lifetime_cost)
{
	const auto t0 = std::chrono::steady_clock::now();
	lifetime::Book map;
	const auto t1 = std::chrono::steady_clock::now();
	for (uint16_t id = 1; id < 4096; ++id)
		map.get(id);
	const auto prefix = map.live(1) & ~uint64_t(0xffff);
	uint64_t found = 0;
	const auto t2 = std::chrono::steady_clock::now();
	for (int round = 0; round < 64; ++round)
		for (uint16_t id = 1; id < 4096; ++id)
			found += map.matches(id, prefix | id, 0);
	const auto t3 = std::chrono::steady_clock::now();
	map.reset_operations();
	const auto t4 = std::chrono::steady_clock::now();
	auto us = [](auto a, auto b) { return double(std::chrono::duration_cast<std::chrono::nanoseconds>(b - a).count()) / 1000.0; };
	std::printf("    book: construct %.0f us, 4095 births %.0f us, %.1f ns per refusal match, reset %.0f us (%llu)\n", us(t0, t1),
	    us(t1, t2), us(t2, t3) * 1000.0 / (64.0 * 4095.0), us(t3, t4), static_cast<unsigned long long>(found));
	CHECK_EQ(found, uint64_t(64 * 4095));
	CHECK(sizeof(lifetime::Instance) <= 32);
	std::printf("    slots %zu bytes, empty queue %zu bytes, journal head %zu bytes\n",
	    65536 * sizeof(lifetime::Instance), sizeof(levels::RestoreQueue), jr::ObjectHead::kSize);
}

TEST(srv_flush_spawn_destroy_reuse_died)
{
	jr::ParentNet net;
	net.unborn({42, 1});
	CHECK(net.unborn_here({42, 1}));
	CHECK(!net.unborn_here({42, 2}));
	net.spawned({42, 2});
	CHECK(!net.unborn_here({42, 1}));
	CHECK(!net.unborn_here({42, 2}));
	CHECK(net.send({42, 3}, {}, 43));
}

TEST(srv_death_cannot_move_before_its_own_spawn)
{
	struct Up
	{
		uint8_t op;
		uint16_t a, b;
		jr::ObjectHead head;
	};
	constexpr uint16_t member = 42, squad = 51;
	std::vector<Up> ups{{Head::Left, squad, member, {kNoId, 0, 0, 1}},
	    {Head::Spawn, member, kNoId, {member, 0, 0, 2}}};
	const auto death = jr::creature_place(ups, {member, 2}, kNoId, squad);
	CHECK_EQ(death.at, ups.size());
	CHECK(!death.before_left);
	CHECK_EQ(death.squad, kNoId);
	ups.pop_back();
	CHECK_EQ(jr::creature_place(ups, {member, 2}, kNoId, squad).squad, kNoId);
	ups[0].head.owner_birth = 77;
	const auto own = jr::creature_place(ups, {member, 1}, kNoId, squad);
	CHECK(own.before_left && own.at == 0 && own.squad == squad && own.squad_birth == 77);
	ups[0] = {Head::Spawn, member, kNoId, {member, 0, 0, 2}};
	CHECK_EQ(jr::creature_place(ups, {member, 2}, kNoId, squad).squad, kNoId);
}

TEST(srv_world_identity_is_never_implicit)
{
	for (auto op : {Head::Joined, Head::Left, Head::Info, Head::Died, Head::Parent})
	{
		levels::accept::Facts facts;
		facts.op = op;
		facts.exists = true;
		facts.sender = PeerId{257};
		facts.writer = writer::other(facts.sender);
		lifetime::Book world;
		world.adopt(1, 100);
		CHECK(!levels::accept::accepts(facts, world, {1, 0}, lifetime::absent, lifetime::absent, 0).ok);
		CHECK(!levels::accept::accepts(facts, world, {1, 101}, lifetime::absent, lifetime::absent, 0).ok);
		CHECK(!levels::accept::authority(facts).ok);
	}
}

TEST(srv_restore_overflow_releases_wait)
{
	lifetime::Book map;
	levels::RestoreQueue queue;
	for (uint16_t i = 1; i <= 65; ++i)
	{
		const auto a = map.get(i);
		map.erase(i);
		Writer request;
		const lifetime::Restore tag{i, a.birth, 0, 1};
		CHECK_EQ(queue.request(map, request, i, tag, 0), i <= 64);
		CHECK_EQ(map.pending(i, tag), i <= 64);
	}
	CHECK_EQ(queue.size(), size_t(64));
	CHECK_EQ(queue.overflow, uint64_t(1));
	CHECK_EQ(queue.given_up + queue.dropped, uint64_t(0));
}
