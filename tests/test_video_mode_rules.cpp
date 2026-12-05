// Anomaly Coop unit tests: the size a swap chain is made with (coop_device_rules.h choose_video_mode, called by
// CHW::selectResolution). Exclusive fullscreen shows the saved vid_mode only when the output has that mode; a size it does
// not have (another monitor, a mode the monitor lost) takes the output's desktop for the session and the saved vid_mode
// stays as the player set it. Stock took the first listed mode (800x600 on most monitors) and wrote it over vid_mode.
#include "test_util.h"

#include "coop_device_rules.h"

using coop::device::choose_video_mode;
using coop::device::video_mode;
using coop::device::video_mode_choice;

namespace
{
constexpr int kWindowed = 0;
constexpr int kBorderless = 1;
constexpr int kFullscreen = 2;

// a 1080p monitor's own list (DXGI keeps modes from 800 wide)
const video_mode kList1080[] = {{800, 600}, {1024, 768}, {1280, 720}, {1600, 900}, {1920, 1080}};
constexpr unsigned kList1080Count = sizeof(kList1080) / sizeof(kList1080[0]);
constexpr video_mode kDesk1080{1920, 1080};

bool is(const video_mode_choice& c, unsigned w, unsigned h, bool desktop_instead)
{
	return c.mode.width == w && c.mode.height == h && c.desktop_instead == desktop_instead;
}
} // namespace

TEST(video_mode_fullscreen_keeps_a_saved_size_the_output_lists)
{
	CHECK(is(choose_video_mode(kFullscreen, {1600, 900}, kList1080, kList1080Count, kDesk1080), 1600, 900, false));
	CHECK(is(choose_video_mode(kFullscreen, {1920, 1080}, kList1080, kList1080Count, kDesk1080), 1920, 1080, false));
	CHECK(is(choose_video_mode(kFullscreen, {800, 600}, kList1080, kList1080Count, kDesk1080), 800, 600, false));
}

TEST(video_mode_fullscreen_takes_the_desktop_for_a_saved_size_the_output_lacks)
{
	// a 2560x1440 profile on a 1080p monitor: the desktop, not the first listed 800x600
	CHECK(is(choose_video_mode(kFullscreen, {2560, 1440}, kList1080, kList1080Count, kDesk1080), 1920, 1080, true));
	// a size the monitor lost (a laptop panel without 1600x900)
	const video_mode laptop[] = {{800, 600}, {1024, 768}, {1366, 768}};
	CHECK(is(choose_video_mode(kFullscreen, {1600, 900}, laptop, 3, {1366, 768}), 1366, 768, true));
}

TEST(video_mode_fullscreen_keeps_the_desktop_size_even_when_the_list_does_not_name_it)
{
	// a portrait output lists its modes unrotated; its desktop is always a mode it shows
	const video_mode unrotated[] = {{1024, 768}, {1920, 1080}};
	CHECK(is(choose_video_mode(kFullscreen, {1080, 1920}, unrotated, 2, {1080, 1920}), 1080, 1920, false));
}

TEST(video_mode_fullscreen_without_facts_keeps_the_saved_size)
{
	// no list (no output, the mode query failed) or no desktop: nothing proves the saved size wrong
	CHECK(is(choose_video_mode(kFullscreen, {2560, 1440}, nullptr, 0, kDesk1080), 2560, 1440, false));
	CHECK(is(choose_video_mode(kFullscreen, {2560, 1440}, kList1080, kList1080Count, {0, 0}), 2560, 1440, false));
}

TEST(video_mode_windowed_and_borderless_keep_the_saved_size)
{
	// a window takes any size: the saved one stays (borderless scales it to the monitor as stock does)
	CHECK(is(choose_video_mode(kWindowed, {2560, 1440}, kList1080, kList1080Count, kDesk1080), 2560, 1440, false));
	CHECK(is(choose_video_mode(kBorderless, {2560, 1440}, kList1080, kList1080Count, kDesk1080), 2560, 1440, false));
	CHECK(is(choose_video_mode(kBorderless, {1600, 900}, kList1080, kList1080Count, kDesk1080), 1600, 900, false));
}

TEST(video_mode_without_a_saved_size_takes_the_desktop)
{
	CHECK(is(choose_video_mode(kFullscreen, {0, 0}, kList1080, kList1080Count, kDesk1080), 1920, 1080, false));
	CHECK(is(choose_video_mode(kBorderless, {0, 1080}, kList1080, kList1080Count, kDesk1080), 1920, 1080, false));
}
