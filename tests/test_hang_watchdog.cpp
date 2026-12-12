// Anomaly Coop unit tests: the hang watchdog (coop_device_stalls.h HangClock, xrEngine/coop/coop_hang_watchdog.cpp). When the
// main thread has not begun a pass of its loop for hang_watchdog_sec (60 by default, 0 = off), the process writes a minidump
// and a stack report, logs "! [hang] ..." and closes. A stretch in which the frame stands legitimately does not count: a load
// step, a modal loop of the window (dragging it, a menu), a dialog box, a debugger, a crash being handled. The time counts from
// the last moment such an excuse was seen, so a long load never adds up into a hang when it ends. Before the first frame the
// watchdog waits. Every process runs it the same way, in either mode: client, host, world server and map servers.
#include "test_util.h"

#include "coop_device_stalls.h"

#include <string>

using namespace coop::device;

TEST(hang_watchdog_frame_watch_standing_time)
{
	FrameWatch w;
	CHECK_EQ(w.standing_ms(5000), 0u); // no pass yet
	w.began(1000);
	CHECK_EQ(w.standing_ms(1500), 500u);
	CHECK_EQ(w.standing_ms(900), 0u); // a clock read out of order
	CHECK(w.stalled(7000, 5000)); // the freeze watcher's mark does not change the time
	CHECK_EQ(w.standing_ms(7000), 6000u);
	w.began(7100);
	CHECK_EQ(w.standing_ms(7100), 0u);
}

TEST(hang_watchdog_off_or_before_the_first_frame)
{
	static_assert(kHangDefaultSec == 60, "the default of hang_watchdog_sec");
	HangClock c;
	CHECK(!c.hung(1000000, 900000, false, 0)); // hang_watchdog_sec 0: off
	CHECK(!c.hung(1000000, 0, false, 60)); // no frame yet: a slow start is no hang
}

// The watchdog looks once a second (coop_hang_watchdog.cpp kLookMs). Looks from `from` to `to` ms, one a second, at a pass that
// began at `pass`; `excused(t)` says whether the look at t found the frame standing legitimately. The ms of the first look
// that found a hang, 0 if none did.
template <class Excused> uint64_t looks(HangClock& c, uint64_t from, uint64_t to, uint64_t pass, Excused&& excused)
{
	for (uint64_t t = from; t <= to; t += 1000)
		if (c.hung(t, uint32_t(t - pass), excused(t), 60))
			return t;
	return 0;
}
uint64_t looks(HangClock& c, uint64_t from, uint64_t to, uint64_t pass, bool excused = false)
{
	return looks(c, from, to, pass, [excused](uint64_t) { return excused; });
}

TEST(hang_watchdog_counts_a_stretch_without_frames)
{
	// a pass began at 40 s and stands; the watchdog looks every second
	HangClock c;
	CHECK_EQ(looks(c, 41000, 200000, 40000), 100000u);
	CHECK_EQ(c.counted_ms(), 60000u);
}

// The watchdog's own clock stopped between two looks (the process frozen by a debugger or a suspend, a paused virtual machine,
// the PC asleep or hibernated): the main thread stood just as long through no fault of its own. Such a look is excused and
// the count starts again from it.
TEST(hang_watchdog_a_jump_between_looks_is_no_hang)
{
	static_assert(kLookGapMs == 5000, "a look this much later than the one before: the watchdog itself stood");
	HangClock c;
	CHECK_EQ(looks(c, 41000, 50000, 40000), 0u);
	// the PC slept for 30 minutes: the first look after it sees the frame standing that long
	CHECK(!c.hung(1850000, 1810000, false, 60));
	CHECK_EQ(c.counted_ms(), 0u);
	// the main thread does not come back: counted from the look after the sleep
	CHECK_EQ(looks(c, 1851000, 2000000, 40000), 1910000u);
	CHECK_EQ(c.counted_ms(), 60000u);
	// a look just within the gap still counts
	HangClock d;
	CHECK_EQ(looks(d, 41000, 50000, 40000), 0u);
	CHECK(!d.hung(55000, 15000, false, 60));
	CHECK_EQ(d.counted_ms(), 15000u);
	// with the watchdog off the looks are still recorded: turning it on after a sleep finds no hang
	HangClock e;
	CHECK(!e.hung(41000, 1000, false, 0));
	CHECK(!e.hung(500000, 460000, false, 60));
}

TEST(hang_watchdog_a_load_never_adds_up)
{
	HangClock c;
	// a pass began at 10 s, then a load step ran for 90 s
	CHECK_EQ(looks(c, 11000, 100000, 10000, true), 0u);
	// the load step is over but the next pass has not begun yet: counted from the last excused look
	CHECK_EQ(looks(c, 101000, 200000, 10000), 160000u);
	CHECK_EQ(c.counted_ms(), 60000u);
}

TEST(hang_watchdog_an_excuse_of_an_earlier_stretch_does_not_carry)
{
	HangClock c;
	// a dialog was up in the stretch from 50 s to 100 s
	CHECK_EQ(looks(c, 51000, 100000, 50000, true), 0u);
	// a new pass began at 101 s and stands: counted from its pass
	CHECK_EQ(looks(c, 102000, 200000, 101000), 161000u);
}

// A stretch of blocking work the game announced (coop::on_blocking_work: a save, a level torn down, a load stage, a device
// reset, a window switch, the world's save of a join) excuses the frame it stands in: a justified stand never counts.
TEST(hang_watchdog_blocking_work_excuses_its_frame)
{
	BlockingMark m;
	CHECK(!m.excuses(10000, 20000)); // nothing announced
	m.mark(12000); // a save starts at 12 s in the pass that began at 10 s
	CHECK(m.excuses(10000, 12000));
	CHECK(m.excuses(10000, 12000 + coop::link_hold::kLoadHoldMs - 1));
	CHECK(!m.excuses(10000, 12000 + coop::link_hold::kLoadHoldMs)); // no announcement excuses forever: a stuck save is a hang
	CHECK(!m.excuses(13000, 20000)); // announced before this pass began: the work ended with that pass
	CHECK(m.excuses(12000, 12000)); // in the same ms as the pass
	CHECK(m.excuses(10000, 11000)); // a clock read before the mark: still excused
}

TEST(hang_watchdog_justified_stand_does_not_count)
{
	HangClock c;
	BlockingMark m;
	// a pass began at 10 s; a save announced at 11 s writes for 100 s, with no load step queued: never counted
	m.mark(11000);
	const auto announced = [&m](uint64_t t) { return m.excuses(10000, t); };
	CHECK_EQ(looks(c, 12000, 130000, 10000, announced), 0u);
	// the announcement has run out (kLoadHoldMs) and the pass still stands: counted from the last excused look, not from the pass
	CHECK_EQ(looks(c, 131000, 300000, 10000, announced), 190000u);
	CHECK_EQ(c.counted_ms(), 60000u);
	// the next pass is excused by nothing announced before it
	CHECK(!m.excuses(200000, 201000));
	// a stretch with no announcement counts from its pass
	HangClock d;
	BlockingMark none;
	CHECK_EQ(looks(d, 11000, 100000, 10000, [&none](uint64_t t) { return none.excuses(10000, t); }), 70000u);
}

// The line goes into the log before the minidump is written (a dump of its own process stops every other thread and may
// never end); the dump's name follows in a second line.
TEST(hang_watchdog_lines)
{
	CHECK_EQ(std::string(hang_line(63500, 60).text),
		std::string("! [hang] the main thread has not finished a frame for 63 s (hang_watchdog_sec 60): writing a minidump, "
					"then the process closes"));
	CHECK_EQ(std::string(hang_dump_line("game_hang_20261211-090507.mdmp").text),
		std::string("! [hang] minidump game_hang_20261211-090507.mdmp"));
	CHECK_EQ(std::string(hang_dump_line("").text), std::string("! [hang] no minidump"));
	CHECK_EQ(std::string(hang_dump_line(nullptr).text), std::string("! [hang] no minidump"));
}
