// Anomaly Coop unit tests: the lines a game's log gets when its main thread stands still in the device's own work
// (coop_device_stalls.h). A Server player's game stood about 20 s in an alt-tab of exclusive fullscreen and the world server
// dropped him at its 10 s silence timeout; his log said nothing of the stretch. A window switch or a monitor enumeration of a
// second or more now says how long it took, and the freeze watcher tells a stretch without frames once when it reaches the stock
// limit and once when frames come back, with its length; all on the steady clock of the transport's lines. Shorter stretches
// print nothing. Every process with a window runs this code, in either mode; a server's process has no window switch.
#include "test_util.h"

#include "coop_device_stalls.h"

#include <atomic>
#include <string>
#include <thread>

using namespace coop;

namespace
{
std::string str(const device::Text& t) { return t.text; }
} // namespace

TEST(device_stall_line_is_silent_under_a_second)
{
	const char* head = "* device: deactivating the window took";
	CHECK(!device::took(head, 50000, 50000));
	CHECK(!device::took(head, 50000, 50000 + device::kLongMs - 1)); // the alt-tab of a window: no line
	CHECK(!device::took(head, 50000, 49000)); // a clock read out of order is no stretch
	static_assert(device::kLongMs == 1000, "the transport's helper leaves a silent owner's link alone after a second");
	const device::Text line = device::took(head, 50000, 50000 + device::kLongMs);
	REQUIRE(line);
	CHECK_EQ(str(line), std::string("* device: deactivating the window took 1000 ms (steady clock 50000 to 51000 ms)"));
	CHECK_EQ(str(device::took("* device: activating the window took", 1000, 21345)),
		std::string("* device: activating the window took 20345 ms (steady clock 1000 to 21345 ms)"));
}

TEST(device_stall_tail_of_the_monitor_enumeration_line)
{
	// fill_vid_monitor_list: "* vid_monitor: enumerated N monitor(s)" plus this tail only when the enumeration was long
	CHECK_EQ(str(device::took(" in", 7000, 7999)), std::string());
	CHECK_EQ(str(device::took(" in", 7000, 9500)), std::string(" in 2500 ms (steady clock 7000 to 9500 ms)"));
}

TEST(device_stall_span_is_clamped)
{
	static_assert(device::span_ms(10, 10) == 0, "no stretch");
	static_assert(device::span_ms(10, 5) == 0, "a clock read out of order");
	static_assert(device::span_ms(0, UINT64_MAX) == UINT32_MAX, "clamped");
	static_assert(device::span_ms(5, 5 + uint64_t(UINT32_MAX) - 1) == UINT32_MAX - 1, "the longest it tells");
	const device::Text line = device::took("x", 0, UINT64_MAX); // the buffer holds the longest line
	CHECK(std::string(line.text).find("(steady clock 0 to 18446744073709551615 ms)") != std::string::npos);
}

TEST(device_stall_freeze_watch_tells_a_stretch_once_and_its_end_once)
{
	constexpr uint32_t kLimit = 5000; // mt_FreezeThread outside a load
	device::FrameWatch w;
	CHECK(!w.stalled(90000, kLimit)); // the watcher starts before the main thread's first pass
	CHECK(!w.began(100000));
	CHECK(!w.stalled(100000 + kLimit - 1, kLimit));
	CHECK(!w.began(100016)); // frames: silent
	CHECK(!w.stalled(100016 + kLimit - 1, kLimit));

	// The main thread stands still in a window message (an alt-tab of exclusive fullscreen).
	const device::Text stop = w.stalled(100016 + kLimit, kLimit);
	REQUIRE(stop);
	CHECK_EQ(str(stop), std::string("! device: no frame has run for 5000 ms, the main thread stands still (steady clock 100016 to "
		"105016 ms)"));
	CHECK(!w.stalled(105516, kLimit)); // once per stretch
	CHECK(!w.stalled(120016, kLimit));

	const device::Text back = w.began(120016); // 20 s without a frame
	REQUIRE(back);
	CHECK_EQ(str(back), std::string("* device: frames run again after 20000 ms without one (steady clock 100016 to 120016 ms)"));
	CHECK(!w.began(120032)); // the frames after it: silent
	CHECK(!w.stalled(120032 + kLimit - 1, kLimit));

	// The next stretch is told again.
	CHECK(w.stalled(120032 + kLimit, kLimit));
	CHECK(w.began(130000));
}

TEST(device_stall_freeze_watch_keeps_the_stock_limit_of_a_load)
{
	constexpr uint32_t kLoadLimit = 25000; // mt_FreezeThread while load steps are queued
	device::FrameWatch w;
	CHECK(!w.began(1000));
	CHECK(!w.stalled(1000 + 20000, kLoadLimit)); // a long load stage: no line
	CHECK(!w.began(21000)); // and no "again" line for a stretch nobody told of
	CHECK(w.stalled(21000 + kLoadLimit, kLoadLimit));
}

TEST(device_stall_freeze_watch_a_pass_racing_the_watcher_never_leaves_a_line_unpaired)
{
	// Each round the main thread begins a pass just as the watcher looks at a stretch past the limit: the watcher tells of it
	// only when it marked the word before the pass replaced it, and then that pass, and no other, says the frames are back.
	constexpr uint32_t kLimit = 5000;
	constexpr int kRounds = 4000;
	auto base_of = [](int r) { return uint64_t(r + 1) * 100000; };
	device::FrameWatch w;
	std::atomic<int> go{-1}, done{-1};
	std::vector<char> told(kRounds, 0), back(kRounds, 0);
	std::thread watcher([&] {
		for (int r = 0; r < kRounds; ++r)
		{
			while (go.load() != r)
				std::this_thread::yield();
			told[size_t(r)] = w.stalled(base_of(r) + kLimit + 10, kLimit) ? 1 : 0;
			done.store(r);
		}
	});
	bool late = false;
	for (int r = 0; r < kRounds; ++r)
	{
		CHECK(!w.began(base_of(r))); // the last pass before the stretch
		go.store(r);
		back[size_t(r)] = w.began(base_of(r) + kLimit + 5) ? 1 : 0; // the pass that races the watcher's look
		while (done.load() != r)
			std::this_thread::yield();
		late = late || bool(w.began(base_of(r) + kLimit + 50000)); // nothing told after the racing pass
	}
	watcher.join();
	int unpaired = 0;
	for (int r = 0; r < kRounds; ++r)
		unpaired += told[size_t(r)] != back[size_t(r)];
	CHECK_EQ(unpaired, 0);
	CHECK(!late);
}
