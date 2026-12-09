#include "test_util.h"
#include "coop_voice_jitter.h"

TEST(voice_jitter_limits_initial_wait_to_two_frames_or_40_ms)
{
	using coop::voice_jitter::ready;
	CHECK(!ready(1, false, 1000, 1039));
	CHECK(ready(2, false, 1000, 1000));
	CHECK(ready(1, false, 1000, 1040));
	CHECK(ready(1, true, 1000, 1001));
	CHECK(!ready(0, false, 1000, 1100));
}
