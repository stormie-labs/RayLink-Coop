#include "test_util.h"
#include "coop_frame_probe_rules.h"

using namespace coop::frame_probe;

TEST(frame_probe_only_the_selected_cap_and_observed_menu_states_count)
{
	CHECK_EQ(pacing(true, 0, 60, 0, 0, 0, 0.f).reason, 0);
	CHECK_EQ(pacing(false, 30, 60, 30, 0, 0, 1.f / 30).reason, int(User));
	CHECK_EQ(pacing(false, 60, 60, 60, 0, 0, 1.f / 60).reason, int(User));
	CHECK_EQ(pacing(false, 0, 0, 0, 0, 0, 0.f).effective, 0);
	const auto limited = pacing(false, 0, 60, 60, 0, 1, 1.f / 30);
	CHECK_EQ(limited.reason, Background | Menu);
	CHECK_EQ(limited.effective, 30);
	CHECK_EQ(limited.targetUs, 33333);
	CHECK_EQ(pacing(true, 0, 0, 0, 1, 1, 1.f / 60).reason, Pause | Menu);
	CHECK_EQ(pacing(true, 0, 0, 0, 1, -1, 1.f / 60).reason, int(Pause));
}

TEST(frame_probe_camera_wraps_north_and_rejects_missing_data)
{
	static_assert(wrap_yaw(-1000) == 359000);
	static_assert(wrap_yaw(720001) == 1);
	static_assert(yaw_delta(359000, 1000) == 2000);
	static_assert(yaw_delta(1000, 359000) == -2000);
	CHECK_EQ(camera(0.f, 0.f, 0.f).valid, 0);
	CHECK_EQ(camera(NAN, 0.f, 70.f).yaw, -1);
	CHECK_EQ(camera(0.f, 0.f, 70.f).valid, 1);
	CHECK_EQ(camera(-1.f, -2.5f, 70.f).pitch, -2500);
	CHECK_EQ(camera(359.9999f, 0.f, 70.f).yaw, 0);
}

TEST(frame_probe_cycles_require_two_valid_reads_on_one_thread)
{
	const CyclePoint start{7, 100};
	CHECK_EQ(delta(start, start), 0LL);
	CHECK_EQ(delta(start, {7, 100 + (1ull << 40)}), 1LL << 40);
	CHECK_EQ(delta({}, start), -1LL);
	CHECK_EQ(delta(start, {}), -1LL);
	CHECK_EQ(delta(start, {8, 110}), -1LL);
	CHECK_EQ(delta(start, {7, 99}), -1LL);
	CHECK_EQ(delta(start, {7, UINT64_MAX}), -1LL);
}
