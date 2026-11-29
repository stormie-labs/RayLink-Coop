// Server: the map server sees the online roots; the world server knows their holds and which players are seated there.
// Co-op: the playing host switches its own objects. There is no Holder, bridge, or map-server retirement.
#include "test_util.h"

#include "srv/coop_handback_rules.h"
#include "srv/coop_scope.h"
#include "srv/coop_xfer_holder.h"

namespace
{
using namespace coop;
namespace hb = levels::handback;
using levels::ServerState;
using xfer::Holder;
using xfer::Op;

constexpr uint16_t kRoot = 42;
constexpr uint32_t kGen = 7;

xfer::Packet down(const Holder& holder, Op op, uint32_t gen)
{
	return xfer::detail::packet(op, kRoot, gen, xfer::kWorld, holder.self(), {});
}
} // namespace

TEST(srv_handback_offline_only_a_departing_online_npc_root_is_published)
{
	using Kind = writer::RootKind;
	const writer::RootFacts unit{Kind::Unit, kRoot, 5};
	CHECK(hb::publish_offline(true, true, unit, kRoot, kRoot)); // squad or lone NPC
	CHECK(hb::publish_offline(true, true, {Kind::Resident, kRoot, 5}, kRoot, kRoot)); // a body still held after death
	CHECK(!hb::publish_offline(false, true, unit, kRoot, kRoot)); // already offline
	CHECK(!hb::publish_offline(true, false, unit, kRoot, kRoot)); // a request alone is not a hold to return
	CHECK(!hb::publish_offline(true, true, unit, kRoot + 1, kRoot + 1)); // a child or bound member
	CHECK(!hb::publish_offline(true, true, unit, kRoot, kRoot + 1)); // an unbound member votes with its squad
	CHECK(!hb::publish_offline(true, true, {Kind::Character, kRoot, 5}, kRoot, kRoot)); // a character or ghost
}

TEST(srv_handback_offline_uses_only_the_old_level)
{
	CHECK(level_passes(Msg::EntitySwitch, true, true));
	CHECK(!level_passes(Msg::EntitySwitch, true, false));
}

TEST(srv_handback_offline_last_delta_blocks_even_a_timed_out_stop)
{
	hb::OfflineFlush flush;
	CHECK(hb::may_stop(true, false, flush.pending(10)));
	CHECK(!hb::may_stop(false, false, flush.pending(10)));
	flush.queued(10); // queued after this frame's entity flush
	CHECK(!hb::may_stop(true, false, flush.pending(10)));
	CHECK(!hb::may_stop(false, true, flush.pending(10)));
	CHECK(hb::may_stop(true, false, flush.pending(11)));
	flush.queued(11); // a final reclaim in the next frame must wait for its own flush
	CHECK(!hb::may_stop(true, true, flush.pending(11)));
	CHECK(hb::may_stop(false, true, flush.pending(12)));
	flush.reset();
	CHECK(!flush.pending(11));
}

TEST(srv_handback_offline_each_bridge_exit_resolves_live_seats_but_holds_arrivals)
{
	CHECK(hb::retirement_of(ServerState::Stopping, false) == hb::Retirement::Stopped);
	CHECK(hb::retirement_of(ServerState::Stopping, true) == hb::Retirement::Lost);
	CHECK(hb::retirement_of(ServerState::Starting, true) == hb::Retirement::Lost);
	CHECK(hb::retirement_of(ServerState::Serving, false) == hb::Retirement::Lost);
	for (const auto exit : {hb::Retirement::Stopped, hb::Retirement::Lost})
	{
		CHECK(hb::reset_seat(exit, true, true)); // still live, on this bridge's level in this world
		CHECK(!hb::reset_seat(exit, true, false)); // a loading arrival waits for the ready replacement
		CHECK(!hb::reset_seat(exit, false, true)); // changing the world owns its own reseat
	}
	for (const auto state : {ServerState::Off, ServerState::Lost})
	{
		const auto exit = hb::retirement_of(state, false);
		CHECK(exit == hb::Retirement::None);
		CHECK(!hb::reset_seat(exit, true, true));
	}
	CHECK(!hb::ready_for_arrivals(ServerState::Stopping));
	CHECK(!hb::ready_for_arrivals(ServerState::Lost));
	CHECK(!hb::ready_for_arrivals(ServerState::Starting));
	CHECK(hb::ready_for_arrivals(ServerState::Ready));
}

TEST(srv_handback_offline_late_abort_or_drop_cannot_remove_the_new_hold)
{
	CHECK(!hb::reclaim_covers(kGen, kGen - 1));
	CHECK(hb::reclaim_covers(kGen, kGen));
	CHECK(hb::reclaim_covers(kGen, kGen + 1));
	for (const auto op : {Op::Abort, Op::Drop})
	{
		Holder holder(1);
		holder.want_online(kRoot, 0);
		holder.on_packet(down(holder, Op::Grant, kGen), 1);
		holder.take_events();
		holder.on_packet(down(holder, op, kGen - 1), 2);
		CHECK(holder.take_events().empty());
		CHECK_EQ(holder.gen(kRoot), kGen);
		holder.on_packet(down(holder, op, kGen), 3);
		const auto events = holder.take_events();
		CHECK(!events.empty());
		if (!events.empty())
			CHECK(events.front().kind == Holder::Event::Kind::Remove);
		CHECK(!holder.authors(kRoot));
		holder.want_online(kRoot, 4);
		holder.on_packet(down(holder, Op::Grant, kGen + 1), 5);
		const auto granted = holder.take_events();
		CHECK_EQ(granted.size(), size_t(1));
		if (!granted.empty())
			CHECK(granted.front().kind == Holder::Event::Kind::Create);
		holder.on_packet(down(holder, op, kGen), 6);
		CHECK(holder.take_events().empty());
		CHECK_EQ(holder.gen(kRoot), kGen + 1);
	}
}
