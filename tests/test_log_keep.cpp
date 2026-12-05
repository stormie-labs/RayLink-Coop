// Anomaly Coop unit tests: the game log of the last runs is kept (xrCoop/coop_log_keep.h, used by xrCore log.cpp).
// Live 2026-11-07: "2 of my 3 artefacts vanished" and "handler error" reports came after a new launch had overwritten
// xray_<nick>.log; the old log now goes to logs\old\<name>_<yyyy-mm-dd_hh-mm-ss of its last write>.log, the newest 10 stay.
#include "test_util.h"

#include "coop_log_keep.h"

#include <algorithm>
#include <cstring>
#include <fstream>
#include <initializer_list>
#include <iterator>
#include <set>
#include <string>
#include <vector>

using namespace coop;

namespace
{
const log_keep::Stamp kWhen{2026, 11, 7, 21, 5, 9};

// A source of the engine, as text (the world server's side is not built here).
std::string engine_text(const char* rel)
{
	std::string path = __FILE__;
	path.resize(path.find_last_of("\\/") + 1);
	std::ifstream in(path + "../engine/src/" + rel, std::ios::binary);
	return in.good() ? std::string((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>()) : std::string();
}

// The text from `head` to the end of its function ("" when there is no `head`).
std::string body_of(const std::string& src, const char* head)
{
	const size_t at = src.find(head);
	if (at == std::string::npos)
		return std::string();
	const size_t end = src.find("\n}", at);
	return end == std::string::npos ? std::string() : src.substr(at, end - at);
}

// Each part in `text`, in this order.
bool in_order(const std::string& text, std::initializer_list<const char*> parts)
{
	size_t at = 0;
	for (const char* part : parts)
	{
		at = text.find(part, at);
		if (at == std::string::npos)
			return false;
		at += std::strlen(part);
	}
	return true;
}
} // namespace

TEST(log_keep_stem_and_folder_of_the_log_path)
{
	CHECK_EQ(log_keep::stem_of("C:\\Users\\a\\AppData\\Roaming\\RayLink\\profiles\\bob\\gamma\\logs\\xray_bob.log"),
	    std::string("xray_bob"));
	CHECK_EQ(log_keep::stem_of("xray_bob.LOG"), std::string("xray_bob"));
	CHECK_EQ(log_keep::stem_of("D:/x/logs/xray_bob.log"), std::string("xray_bob"));
	CHECK_EQ(log_keep::stem_of("C:\\logs\\xray_bob.txt"), std::string("")); // not a .log: nothing is moved
	CHECK_EQ(log_keep::stem_of("C:\\logs\\.log"), std::string(""));
	CHECK_EQ(log_keep::folder_of("C:\\a\\logs\\xray_bob.log"), std::string("C:\\a\\logs\\"));
	CHECK_EQ(log_keep::folder_of("D:/x/logs/xray_bob.log"), std::string("D:/x/logs/"));
	CHECK_EQ(log_keep::folder_of("xray_bob.log"), std::string(""));
}

TEST(log_keep_archive_name_carries_the_time_of_the_last_write)
{
	CHECK_EQ(log_keep::archive_name("xray_bob", kWhen), std::string("xray_bob_2026-11-07_21-05-09.log"));
	CHECK_EQ(log_keep::archive_name("xray_bob", kWhen, 2), std::string("xray_bob_2026-11-07_21-05-09_2.log"));
	CHECK_EQ(log_keep::archive_name("xray_bob", kWhen, 1), log_keep::archive_name("xray_bob", kWhen));
}

TEST(log_keep_free_name_never_overwrites_a_kept_log)
{
	std::set<std::string> there;
	auto exists = [&](const std::string& n) { return there.count(n) != 0; };
	CHECK_EQ(log_keep::free_name("xray_bob", kWhen, exists), std::string("xray_bob_2026-11-07_21-05-09.log"));
	there.insert("xray_bob_2026-11-07_21-05-09.log"); // two launches in the same second
	CHECK_EQ(log_keep::free_name("xray_bob", kWhen, exists), std::string("xray_bob_2026-11-07_21-05-09_2.log"));
	for (unsigned n = 2; n <= 9; ++n)
		there.insert(log_keep::archive_name("xray_bob", kWhen, n));
	CHECK_EQ(log_keep::free_name("xray_bob", kWhen, exists), std::string("")); // all taken: the log is not moved
}

TEST(log_keep_an_empty_log_is_not_kept)
{
	CHECK(!log_keep::worth_keeping(0));
	CHECK(log_keep::worth_keeping(1));
}

TEST(log_keep_only_archives_of_this_log_are_recognised)
{
	CHECK(log_keep::is_archive_of("xray_bob_2026-11-07_21-05-09.log", "xray_bob"));
	CHECK(log_keep::is_archive_of("XRAY_BOB_2026-11-07_21-05-09.LOG", "xray_bob")); // Windows names ignore the case
	CHECK(log_keep::is_archive_of("xray_bob_2026-11-07_21-05-09_3.log", "xray_bob"));
	CHECK(!log_keep::is_archive_of("xray_bob.log", "xray_bob"));
	CHECK(!log_keep::is_archive_of("xray_bobby_2026-11-07_21-05-09.log", "xray_bob"));
	CHECK(!log_keep::is_archive_of("xray_bob_2026-11-07_21-05.log", "xray_bob"));
	CHECK(!log_keep::is_archive_of("xray_bob_2026-11-07_21-05-09_x.log", "xray_bob"));
	CHECK(!log_keep::is_archive_of("xray_bob_2026-11-07_21-05-09_1.log", "xray_bob")); // never written by free_name
	CHECK(!log_keep::is_archive_of("xray_bob_2026-11-07_21-05-09.txt", "xray_bob"));
	CHECK(!log_keep::is_archive_of("crash_2026-11-07_21-05-09.log", "xray_bob"));
	CHECK(!log_keep::is_archive_of("xray_bob_2026-11-07_21-05-09.log", ""));
}

TEST(log_keep_prunes_the_oldest_beyond_ten_and_nothing_else)
{
	std::vector<std::string> names;
	for (int day = 1; day <= 12; ++day) // 12 kept logs, listed in no particular order
	{
		const log_keep::Stamp t{2026, 10, day, 12, 0, 0};
		names.push_back(log_keep::archive_name("xray_bob", t));
	}
	std::swap(names[0], names[7]);
	std::swap(names[1], names[11]);
	names.push_back("notes.log"); // not ours
	names.push_back("xray_alice_2026-09-01_10-00-00.log"); // another log's archive
	names.push_back("xray_bob_2026-10-12_12-00-00_2.log"); // the second launch of the newest second
	std::vector<std::string> gone = log_keep::to_prune(names, "xray_bob");
	std::set<std::string> got(gone.begin(), gone.end());
	const std::set<std::string> want{"xray_bob_2026-10-01_12-00-00.log", "xray_bob_2026-10-02_12-00-00.log",
	    "xray_bob_2026-10-03_12-00-00.log"};
	CHECK(got == want);
	CHECK_EQ(gone.size(), size_t(3));
}

TEST(log_keep_nothing_is_pruned_at_ten_or_fewer)
{
	std::vector<std::string> names;
	for (int day = 1; day <= 10; ++day)
		names.push_back(log_keep::archive_name("xray_bob", log_keep::Stamp{2026, 10, day, 0, 0, 0}));
	CHECK(log_keep::to_prune(names, "xray_bob").empty());
	CHECK(log_keep::to_prune(names, "xray_bob", 9).size() == 1);
	CHECK(log_keep::to_prune(names, "xray_bob", 9)[0] == "xray_bob_2026-10-01_00-00-00.log");
	CHECK(log_keep::to_prune({}, "xray_bob").empty());
}

TEST(log_keep_a_newer_second_launch_sorts_after_its_first)
{
	std::vector<std::string> names{"xray_bob_2026-10-01_12-00-00_2.log", "xray_bob_2026-10-01_12-00-00.log",
	    "xray_bob_2026-10-02_12-00-00.log"};
	const std::vector<std::string> gone = log_keep::to_prune(names, "xray_bob", 2);
	CHECK(gone.size() == 1 && gone[0] == "xray_bob_2026-10-01_12-00-00.log");
}

// The log of the first death of a series of map-server deaths is kept apart (srv/coop_mapserver.cpp keep_first_crash_log): its
// name is no archive's, so the archives' pruning never takes it, however many restarts the series runs.
TEST(log_keep_the_first_crash_of_a_series_is_never_pruned_as_an_archive)
{
	const std::string first = log_keep::first_crash_name("xray_bob", log_keep::Stamp{2026, 10, 1, 9, 0, 0});
	CHECK_EQ(first, std::string("xray_bob_2026-10-01_09-00-00_first_crash.log"));
	CHECK(!log_keep::is_archive_of(first, "xray_bob"));
	CHECK(log_keep::is_first_crash_of(first, "xray_bob"));
	CHECK(log_keep::is_first_crash_of("XRAY_BOB_2026-10-01_09-00-00_2_FIRST_CRASH.LOG", "xray_bob"));
	CHECK(!log_keep::is_first_crash_of("xray_bob_2026-10-01_09-00-00.log", "xray_bob"));
	CHECK(!log_keep::is_first_crash_of("xray_alice_2026-10-01_09-00-00_first_crash.log", "xray_bob"));
	CHECK(!log_keep::is_first_crash_of("xray_bob_first_crash.log", "xray_bob"));
	CHECK(!log_keep::is_first_crash_of("_first_crash.log", "xray_bob"));
	// twelve restarts after it: the archives lose their two oldest, the first crash stays
	std::vector<std::string> names{first};
	for (int minute = 1; minute <= 12; ++minute)
		names.push_back(log_keep::archive_name("xray_bob", log_keep::Stamp{2026, 10, 1, 9, minute, 0}));
	const std::vector<std::string> gone = log_keep::to_prune(names, "xray_bob");
	CHECK_EQ(gone.size(), size_t(2));
	CHECK(std::find(gone.begin(), gone.end(), first) == gone.end());
	CHECK(log_keep::first_crashes_to_prune(names, "xray_bob").empty());
}

// Only the newest kKeepFirstCrashes first-crash logs of one log stay; archives and other logs are none of their business.
TEST(log_keep_keeps_the_newest_first_crashes)
{
	CHECK_EQ(log_keep::kKeepFirstCrashes, size_t(5));
	std::vector<std::string> names;
	for (int day = 1; day <= 7; ++day)
		names.push_back(log_keep::first_crash_name("xray_bob", log_keep::Stamp{2026, 10, day, 12, 0, 0}));
	names.push_back(log_keep::first_crash_name("xray_bob", log_keep::Stamp{2026, 10, 7, 12, 0, 0}, 2)); // the same second, later
	names.push_back(log_keep::archive_name("xray_bob", log_keep::Stamp{2026, 9, 1, 0, 0, 0}));
	names.push_back("xray_alice_2026-09-01_00-00-00_first_crash.log");
	std::swap(names[0], names[5]);
	const std::vector<std::string> gone = log_keep::first_crashes_to_prune(names, "xray_bob");
	const std::set<std::string> got(gone.begin(), gone.end());
	const std::set<std::string> want{"xray_bob_2026-10-01_12-00-00_first_crash.log",
	    "xray_bob_2026-10-02_12-00-00_first_crash.log", "xray_bob_2026-10-03_12-00-00_first_crash.log"};
	CHECK(got == want);
	CHECK(log_keep::first_crashes_to_prune(names, "xray_bob", 8).empty());
	// a free name in the same second goes on with _2 .. _9, as the archives do
	const std::set<std::string> taken{"xray_bob_2026-10-07_12-00-00_first_crash.log"};
	CHECK_EQ(log_keep::free_name("xray_bob", log_keep::Stamp{2026, 10, 7, 12, 0, 0},
	             [&taken](const std::string& n) { return taken.count(n) != 0; }, log_keep::kFirstCrashTag),
	    std::string("xray_bob_2026-10-07_12-00-00_2_first_crash.log"));
}

// A map server writes the log of the same name as its world server, under its own data folder.
TEST(log_keep_the_same_log_under_another_root)
{
	CHECK_EQ(log_keep::rebased("D:\\G\\gamma_world\\logs\\xray_bob.log", "D:\\G\\gamma_world\\", "D:\\G\\appdata_ms1\\"),
	    std::string("D:\\G\\appdata_ms1\\logs\\xray_bob.log"));
	CHECK_EQ(log_keep::rebased("d:\\g\\GAMMA_WORLD\\logs\\xray_bob.log", "D:\\G\\gamma_world", "D:\\G\\appdata_ms1"),
	    std::string("D:\\G\\appdata_ms1\\logs\\xray_bob.log")); // letter case, no trailing separator
	CHECK_EQ(log_keep::rebased("D:\\G\\gamma_world2\\logs\\x.log", "D:\\G\\gamma_world\\", "D:\\G\\ms1\\"), std::string()); // a sibling
	CHECK_EQ(log_keep::rebased("E:\\logs\\x.log", "D:\\G\\gamma_world\\", "D:\\G\\ms1\\"), std::string()); // logs kept elsewhere
	CHECK_EQ(log_keep::rebased("D:\\G\\gamma_world\\", "D:\\G\\gamma_world\\", "D:\\G\\ms1\\"), std::string()); // no file
	CHECK_EQ(log_keep::rebased("x.log", "", "D:\\G\\ms1\\"), std::string());
}

// The give-up line of a series of map-server deaths names the log kept for that series only: a series that began with a start that
// failed (no process, no log) names none, never the log of an older series.
TEST(log_keep_the_give_up_names_the_log_of_its_own_series)
{
	log_keep::SeriesLog log;
	CHECK_EQ(log.of(0), std::string());
	CHECK_EQ(log.of(1), std::string());
	CHECK(!log.kept_for(1));
	log.keep(1, "D:\\ms1\\logs\\old\\xray_bob_2026-10-01_09-00-00_first_crash.log");
	CHECK(log.kept_for(1));
	CHECK_EQ(log.of(1), std::string("D:\\ms1\\logs\\old\\xray_bob_2026-10-01_09-00-00_first_crash.log"));
	// series 2 began with a launch that failed: nothing was kept for it
	CHECK(!log.kept_for(2));
	CHECK_EQ(log.of(2), std::string());
	// series 3 began with a death whose log could not be kept
	log.keep(3, std::string());
	CHECK(log.kept_for(3));
	CHECK_EQ(log.of(3), std::string());
	CHECK_EQ(log.of(1), std::string()); // an older series is not named again
}

// The next start of a number waits while the log of its first death is copied (that start moves the log away), at most kCopyHoldMs:
// a copy that takes longer lets the players go on rather than hold them.
TEST(log_keep_a_copy_holds_the_next_start_for_a_bounded_time)
{
	static_assert(log_keep::kExitWaitHereMs < log_keep::kExitWaitMs, "the frame's own wait is the short one");
	static_assert(log_keep::kExitWaitMs < log_keep::kCopyHoldMs, "the copy's thread waits for the process inside the hold");
	static_assert(log_keep::kCopyHoldMs <= 30000u, "well inside the loading screen a death keeps its movers on");
	const unsigned long long since = 5000;
	CHECK(log_keep::copy_holds_start(true, since, since));
	CHECK(log_keep::copy_holds_start(true, since, since + log_keep::kCopyHoldMs - 1));
	CHECK(!log_keep::copy_holds_start(true, since, since + log_keep::kCopyHoldMs));
	CHECK(!log_keep::copy_holds_start(false, since, since)); // done: nothing holds
	CHECK(log_keep::copy_holds_start(true, since, since - 1000)); // a clock that went back counts as no time passed
}

// The world server's side (xrGame/coop/srv/coop_mapserver.cpp). A killed process ends asynchronously: the log of a first death is
// copied once its process is gone (a bounded wait), on a thread of its own, so the world server's frame never waits for the disk
// (with no thread: here, with a short wait). The next start of that number moves that log away, so it waits for the process and
// the copy; the frame lets them go first. The give-up line names the log kept for its own series only.
TEST(log_keep_first_crash_wiring_in_the_world_server)
{
	const std::string src = engine_text("xrGame/coop/srv/coop_mapserver.cpp");
	REQUIRE(!src.empty());
	const size_t none = std::string::npos;

	CHECK(in_order(body_of(src, "void run_copy("),
	    {"WaitForSingleObject(c.process, wait_ms)", "CopyFileA(c.from.c_str(), c.to.c_str(), TRUE)", "first_crashes_to_prune("}));
	const std::string keep = body_of(src, "void keep_first_crash_log(");
	CHECK(!keep.empty());
	CHECK(keep.find("CopyFileA(") == none); // never on the world server's frame
	CHECK(in_order(keep, {"s.log.keep(series, std::string());", "DuplicateHandle(", "s.log.keep(series, job->to);", "start_copy(job)"}));
	CHECK(in_order(body_of(src, "HANDLE start_copy("), {"GetModuleHandleExA(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS", "CreateThread(",
	                                                     "return thread;", "run_copy(*job, log_keep::kExitWaitHereMs);"}));
	CHECK(in_order(body_of(src, "DWORD WINAPI copy_thread("),
	    {"run_copy(*start->job, log_keep::kExitWaitMs);", "FreeLibraryAndExitThread(module, 0);"}));

	// a process that is ended is kept until it is gone, never closed right after TerminateProcess
	const std::string end = body_of(src, "void end_process(");
	CHECK(in_order(end, {"TerminateProcess(s.process, 1);", "g.gone.push_back("}));
	CHECK(end.find("CloseHandle(") == none);
	const std::string retire = body_of(src, "void retire_bridge(");
	CHECK(in_order(retire, {"const HANDLE dying = s.process;", "end_process(s);", "keep_first_crash_log(level, s, next.series(), dying);"}));
	CHECK(retire.find("\"at once\"") != none); // a first death is replaced at once, and the line says so

	// the next start of a number waits for its process and its copy, at most log_keep's bounds
	CHECK(in_order(body_of(src, "void host_frame()"), {"sweep_gone(now);", "for (auto it = g.servers.begin();", "!start_held(s, now)",
	                                                     "s.life.started(now);", "launch(level, s, join::host_world_epoch())"}));
	CHECK(in_order(body_of(src, "bool start_held("), {"d.process", "log_keep::copy_holds_start("}));
	CHECK(in_order(body_of(src, "void sweep_gone("), {"log_keep::kExitWaitMs", "CloseHandle(d.process);", "tell_copy(*d.copy);"}));

	// the give-up line: the log of its own series, never one that outlives it
	CHECK(body_of(src, "void give_up_on_level(").find("first_crash_text(s, series)") != none);
	CHECK(body_of(src, "std::string first_crash_text(").find("s.log.of(series)") != none);
	CHECK(src.find("first_crash_log;") == none);

	// the session's end waits a little for the copies still running, then lets everything go
	CHECK(in_order(body_of(src, "void reset()"), {"end_process(it.second);", "WaitForSingleObject(d.thread", "g.gone.clear();"}));
}
