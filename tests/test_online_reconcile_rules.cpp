#include "test_util.h"

#include "coop_online_reconcile_rules.h"
#include "coop_world_gate.h"

#include <filesystem>
#include <fstream>
#include <iterator>
#include <string_view>

using namespace coop;
using namespace coop::online_reconcile;
using namespace coop::wgate;

TEST(online_reconcile_coop_holds_only_current_lifecycle_during_join)
{
	const Stamp current{7, 3};
	for (Msg type : {Msg::EntitySpawn, Msg::EntityDestroy, Msg::EntitySwitch, Msg::EntityDied})
	{
		CHECK(decide(type, World::Joining, current, current) == Act::Hold);
		CHECK(decide(type, World::Joining, {6, 3}, current) == Act::Drop);
		CHECK(decide(type, World::Joining, {}, {}) == Act::Drop);
		CHECK(decide(type, World::Absent, current, current) == Act::Drop);
		CHECK(decide(type, World::Up, {7, 2}, current) == Act::Drop);
		CHECK(decide(type, World::Up, current, current) == Act::Run);
	}
	CHECK(decide(Msg::EntityParent, World::Joining, current, current) == Act::Drop);
	CHECK(decide(Msg::EntitySnapshot, World::Joining, current, current) == Act::Drop);
	CHECK(decide(Msg::SessionReset, World::Joining, current, current) == Act::Run);
}

TEST(online_reconcile_server_voids_old_level_and_counts_hold_losses_by_type)
{
	HoldQueue q({2, 8, 100});
	const Stamp loaded{7, 4};
	auto push = [&](Msg type, uint16_t level, size_t size) {
		Held h;
		h.type = uint16_t(type);
		h.epoch = loaded.epoch;
		h.level = level;
		h.bytes = std::make_shared<std::vector<uint8_t>>(size);
		q.push(std::move(h));
	};
	push(Msg::EntityDestroy, 3, 4);
	push(Msg::EntityDied, 3, 4);
	push(Msg::EntitySwitch, 4, 4);
	push(Msg::EntitySpawn, 4, 9);
	std::vector<uint16_t> replayed;
	q.drain(loaded, 1, [] { return true; }, [&](const Held& h) {
		replayed.push_back(h.type);
		return true;
	});
	CHECK(replayed == std::vector<uint16_t>{uint16_t(Msg::EntitySwitch)});
	CHECK_EQ(q.losses(Msg::EntityDestroy).evicted, uint64_t(1));
	CHECK_EQ(q.losses(Msg::EntitySpawn).evicted, uint64_t(1));
	CHECK_EQ(q.losses(Msg::EntityDied).voided, uint64_t(1));
	CHECK_EQ(q.losses(Msg::EntitySwitch).voided, uint64_t(0));
}

TEST(online_reconcile_marker_only_applies_once_to_its_ready_world)
{
	MarkerFence fence;
	const Stamp loaded{9, 4};
	CHECK(!fence.accept(false, loaded, loaded));
	CHECK(!fence.accept(true, {8, 4}, loaded));
	CHECK(!fence.accept(true, {9, 3}, loaded));
	CHECK(!fence.accept(true, {}, {}));
	CHECK(fence.accept(true, loaded, loaded));
	CHECK(!fence.accept(true, loaded, loaded)); // A newer online delta must survive a duplicate marker.
	fence.reset();
	CHECK(fence.accept(true, loaded, loaded));
}

TEST(online_reconcile_only_absent_top_level_online_mirrors_switch_offline)
{
	CHECK(switch_offline(12, true, kNoId, false, false));
	CHECK(!switch_offline(12, true, kNoId, false, true));
	CHECK(!switch_offline(12, false, kNoId, false, false));
	CHECK(!switch_offline(0, true, kNoId, false, false));
	CHECK(!switch_offline(12, true, 13, false, false));
	CHECK(!switch_offline(12, true, kNoId, true, false));
}

TEST(online_reconcile_overflow_never_completes_partial_join)
{
	CHECK(join_action(false, false) == JoinAction::Wait);
	CHECK(join_action(true, false) == JoinAction::Flush);
	CHECK(join_action(false, true) == JoinAction::Rejoin);
	CHECK(join_action(true, true) == JoinAction::Rejoin);
}

namespace
{
std::string entities_source()
{
	const auto root = std::filesystem::path(__FILE__).parent_path().parent_path();
	std::ifstream in(root / "engine/src/xrGame/coop/coop_entities.cpp", std::ios::binary);
	REQUIRE(in.is_open());
	return {std::istreambuf_iterator<char>(in), std::istreambuf_iterator<char>()};
}

std::string_view function_body(const std::string& source, std::string_view signature)
{
	const size_t first = source.find(signature);
	REQUIRE(first != std::string::npos);
	// The closing brace of a top-level function starts in the first column.
	const size_t end = source.find("\n}", first);
	REQUIRE(end != std::string::npos);
	return std::string_view(source).substr(first, end - first);
}
}

TEST(online_reconcile_authority_sends_completion_after_positive_switches)
{
	const auto source = entities_source();
	const auto body = function_body(source, "void host_send_online_to(");
	const auto positive = body.find("net::host_send(to, Msg::EntitySwitch");
	const auto complete = body.find("net::host_send(to, Msg::OnlineSetComplete");
	CHECK(complete != std::string_view::npos && positive < complete);
}

TEST(online_reconcile_client_applies_only_offline_switches_after_the_fence)
{
	const auto source = entities_source();
	const auto body = function_body(source, "bool client_online_set_complete(");
	const auto fence = body.find("accept_online_set(epoch, level)");
	const auto offline = body.find("client_apply_mirror_offline(");
	CHECK(offline != std::string_view::npos && fence < offline);
	CHECK(body.find("online_reconcile::switch_offline(") != std::string_view::npos);
	CHECK(body.find("client_remove(") == std::string_view::npos);
}
