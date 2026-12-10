#include "test_util.h"
#include "coop_voice_lifecycle.h"
#include "coop_voice_position.h"
#include "coop_voice_reverb.h"

TEST(voice_lifecycle_reports_live_after_a_ready_world_rebind)
{
	using namespace coop::voice_lifecycle;
	Tracker tracker;

	const Update initial = tracker.observe(1, 1, true);
	CHECK(initial.phase == Phase::Live);
	CHECK(initial.initial);
	CHECK(!initial.invalidate_world);

	CHECK(tracker.observe(1, 1, true).phase == Phase::None);

	const Update rebind = tracker.observe(2, 2, true);
	CHECK(rebind.phase == Phase::Rebind);
	CHECK(rebind.invalidate_world);
	CHECK(tracker.phase() == Phase::Rebind);

	const Update live = tracker.observe(2, 2, true);
	CHECK(live.phase == Phase::Live);
	CHECK(!live.invalidate_world);
	CHECK(tracker.phase() == Phase::Live);
	CHECK(tracker.observe(2, 2, true).phase == Phase::None);
}

TEST(voice_lifecycle_invalidates_once_across_transition_tokens)
{
	using namespace coop::voice_lifecycle;
	Tracker tracker;
	tracker.observe(1, 1, true);

	const Update wait = tracker.observe(2, 1, false);
	CHECK(wait.phase == Phase::WaitReady);
	CHECK(wait.invalidate_world);

	const Update second_token = tracker.observe(2, 2, false);
	CHECK(second_token.phase == Phase::None);
	CHECK(!second_token.invalidate_world);

	const Update live = tracker.observe(2, 2, true);
	CHECK(live.phase == Phase::Live);
	CHECK(!live.invalidate_world);

	const Update replacement = tracker.observe(3, 2, true);
	CHECK(replacement.phase == Phase::Rebind);
	CHECK(replacement.invalidate_world);
}

TEST(voice_reverb_samples_environment_while_playback_is_idle)
{
	using namespace coop::voice_reverb;

	const PlaybackWork idle = playback_work(0, false);
	CHECK(idle.sample_environment);
	CHECK(!idle.process_audio);

	const PlaybackWork queued = playback_work(kFrameSamples, false);
	CHECK(queued.sample_environment);
	CHECK(queued.process_audio);

	const PlaybackWork tail = playback_work(0, true);
	CHECK(tail.sample_environment);
	CHECK(tail.process_audio);
}

TEST(voice_position_rejects_old_world_and_obeys_freshness_boundary)
{
	using namespace coop::voice_position;

	CHECK(belongs_to_world(8, 12, 8, 12));
	CHECK(!belongs_to_world(7, 12, 8, 12));
	CHECK(!belongs_to_world(8, 11, 8, 12));
	CHECK(is_fresh(500, 500));
	CHECK(is_fresh(50, 500));
	CHECK(!is_fresh(501, 500));
}
