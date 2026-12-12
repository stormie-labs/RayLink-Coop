// Geometric acceptance of a debug landing, for a host or the player of a server world.
#include "test_util.h"
#include "coop_debug_landing.h"

namespace
{
using namespace coop;
using namespace coop::debug::landing;

bool flat_ground(float, float, float, float& y, uint32_t& vertex)
{
	y = 1.f;
	vertex = 5;
	return true;
}

TEST(debug_landing_refuses_a_void_another_floor_and_a_blocked_volume)
{
	const arrival::Point target{4.f, 1.f, -8.f};
	auto free = [](const arrival::Point&, uint32_t) { return true; };
	auto blocked = [](const arrival::Point&, uint32_t) { return false; };
	arrival::Point to;
	CHECK(!find(target, false, {}, free, to));
	CHECK(!find(arrival::Point{4.f, 7.f, -8.f}, false, flat_ground, free, to));
	CHECK(!find(target, false, flat_ground, blocked, to));
	CHECK(find(target, false, flat_ground, free, to));
	CHECK_EQ(to.x, target.x);
	CHECK_EQ(to.z, target.z);
	CHECK_EQ(to.y, 1.f + arrival::kLift);
}

TEST(debug_landing_moves_as_little_as_possible_and_keeps_clear_of_a_campfire)
{
	const arrival::Point target{0.f, 1.f, 0.f};
	arrival::Point to;
	CHECK(find(target, false, flat_ground, [](const arrival::Point& at, uint32_t v) {
		return v == 5 && at.x < 0.f;
	}, to));
	CHECK(to.x < 0.f && to.x > -1.f);
	CHECK(find(target, true, flat_ground, [](const arrival::Point&, uint32_t) { return true; }, to));
	CHECK(to.x * to.x + to.z * to.z >= kCampClearance * kCampClearance);
}

TEST(debug_landing_an_active_ticket_cannot_be_replaced_during_a_vote)
{
	Ticket t;
	arrival::Point to;
	bool camp = false;
	CHECK(t.arm(9, {1.f, 2.f, 3.f}, true, 1));
	CHECK(t.busy(2));
	CHECK(!t.arm(9, {9.f, 8.f, 7.f}, false, 2));
	CHECK(!t.arm(10, {9.f, 8.f, 7.f}, false, 3));
	CHECK(t.take(9, true, 4, to, camp));
	CHECK_EQ(to.z, 3.f);
	CHECK(camp);
	CHECK(!t.busy(5));
	CHECK(t.arm(10, {9.f, 8.f, 7.f}, false, 5));
	CHECK(!t.busy(5 + kLifetimeMs));
	CHECK(t.arm(11, {7.f, 8.f, 9.f}, true, 5 + kLifetimeMs));
	CHECK(t.take(11, true, 6 + kLifetimeMs, to, camp));
	CHECK_EQ(to.z, 9.f);
}

TEST(debug_landing_transfer_expires_and_cannot_replay_or_follow_another_trip)
{
	Ticket t;
	arrival::Point to;
	bool camp = false;
	t.arm(9, {1.f, 2.f, 3.f}, true, 1);
	CHECK(!t.take(10, true, 3, to, camp));
	CHECK(!t.take(9, true, 4, to, camp));
	t.arm(9, {1.f, 2.f, 3.f}, true, 1);
	CHECK(!t.take(9, false, 4, to, camp));
	t.arm(9, {1.f, 2.f, 3.f}, true, 1);
	CHECK(!t.take(9, true, 1 + kLifetimeMs, to, camp));
	t.arm(9, {1.f, 2.f, 3.f}, true, 1);
	CHECK(t.take(9, true, 2, to, camp));
	CHECK_EQ(to.z, 3.f);
	CHECK(camp);
	CHECK(!t.take(9, true, 3, to, camp));
}
} // namespace
