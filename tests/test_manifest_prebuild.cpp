// Anomaly Coop unit tests: the content manifest built from text sizes read ahead by a Prebuild (xrCoop/coop_manifest.h) is
// the one the old serial read builds, entry for entry, in the same order, with the same fingerprint.
//
// old_manifest below is the loop Manager::manifest() ran before (xrGame/coop/coop_manager.cpp), with the engine's file list
// and FS.r_open replaced by a walk of a folder and a whole-file read. It is the reference: the manifest a session compares
// must not change by one bit.
//
// COOP_MANIFEST_TREE=<a gamedata folder> also runs both builds on that tree and prints their times (a measurement, not a
// check of speed).
#include "test_util.h"

#include "coop_hash.h"
#include "coop_manifest.h"
#include "coop_protocol.h"

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <new>
#include <string>
#include <system_error>
#include <thread>
#include <vector>

using namespace coop;
namespace fs = std::filesystem;

namespace
{
// One file of the engine's file list: its name relative to gamedata (lowercase, '\\') and its size.
struct Listed
{
	std::string name;
	long size = 0;
};

// The engine's file list of a folder: every file under it, by name in strcmp order (FS_FileSet). A name outside ASCII
// (the engine lowers it by its locale) fails the fixture's test; on a real tree it is left out of both builds.
std::vector<Listed> engine_list(const fs::path& root, bool ascii_only = true)
{
	std::vector<Listed> list;
	const std::wstring& base = root.native();
	const size_t skip = base.size() + (base.empty() || base.back() == L'\\' || base.back() == L'/' ? 0 : 1);
	unsigned other = 0;
	for (const fs::directory_entry& e : fs::recursive_directory_iterator(root))
	{
		if (!e.is_regular_file())
			continue;
		std::string name;
		if (!content::list_name(e.path().native().substr(skip), name))
		{
			REQUIRE(!ascii_only);
			++other;
			continue;
		}
		list.push_back({name, long(e.file_size())});
	}
	if (other)
		std::printf("[manifest tree] %u file(s) with a name outside ASCII left out\n", other);
	std::sort(list.begin(), list.end(), [](const Listed& a, const Listed& b) { return std::strcmp(a.name.c_str(), b.name.c_str()) < 0; });
	return list;
}

std::vector<uint8_t> read_all(const fs::path& file)
{
	std::ifstream in(file, std::ios::binary);
	return std::vector<uint8_t>(std::istreambuf_iterator<char>(in), std::istreambuf_iterator<char>());
}

// The old Manager::manifest() loop over the loose files.
Manifest old_manifest(const fs::path& root, const std::vector<Listed>& list)
{
	Manifest m;
	for (const Listed& f : list)
	{
		if (manifest_game_written(f.name))
			continue;
		if (manifest_visual_only(f.name))
			continue;
		ManifestEntry e;
		e.path = std::string("gamedata\\").append(f.name);
		long size = f.size;
		if (manifest_text_file(f.name))
		{
			const std::vector<uint8_t> text = read_all(root / f.name);
			size = long(manifest_lf_size(text.data(), text.size()));
		}
		e.hash = fnv1a64(reinterpret_cast<const uint8_t*>(&size), sizeof(size));
		m.push_back(std::move(e));
	}
	return m;
}

// The new loop: loose_entry over the same list, a text size from `records` when there is one, else the old read.
Manifest new_manifest(const fs::path& root, const std::vector<Listed>& list, const content::TextRecords& records,
	content::TextCounts& counts)
{
	Manifest m;
	const auto read_now = [&](const std::string& name, long& size) {
		const std::vector<uint8_t> text = read_all(root / name);
		size = long(manifest_lf_size(text.data(), text.size()));
	};
	for (const Listed& f : list)
	{
		ManifestEntry e;
		if (content::loose_entry(f.name, f.size, records, read_now, e, counts))
			m.push_back(std::move(e));
	}
	return m;
}

bool same_entries(const Manifest& a, const Manifest& b)
{
	if (a.size() != b.size())
		return false;
	for (size_t i = 0; i < a.size(); ++i)
		if (a[i].path != b[i].path || a[i].hash != b[i].hash)
			return false;
	return true;
}

void write_file(const fs::path& file, const std::string& bytes)
{
	fs::create_directories(file.parent_path());
	std::ofstream out(file, std::ios::binary | std::ios::trunc);
	out.write(bytes.data(), std::streamsize(bytes.size()));
}

fs::path out_dir(const char* name)
{
	const char* output = std::getenv("COOP_TEST_OUT");
	const fs::path out = (output && *output ? fs::absolute(output) : fs::current_path() / "temp/tests") / name;
	std::error_code ec;
	fs::remove_all(out, ec);
	fs::create_directories(out);
	return out;
}

// A gamedata folder with every kind of file the manifest treats differently.
fs::path make_fixture(const char* name)
{
	const fs::path root = out_dir(name) / "gamedata";
	write_file(root / "configs/system.ltx", "[a]\r\nb = 1\r\n\r\n#include \"x.ltx\"\r\n");
	write_file(root / "configs/items/lf_only.ltx", "[item]\nweight = 1.5\n");
	write_file(root / "configs/mixed.xml", "<a>\r\n\r\r\n\n\r</a>\r");
	write_file(root / "Configs/Upper/Case.XML", "<b/>\r\n");
	write_file(root / "scripts/empty.script", "");
	write_file(root / "scripts/one_cr.lua", "\r");
	// A CRLF across the reader's 256 KiB pieces: the CR is the last byte of one read, the LF the first of the next.
	std::string big(256 * 1024 - 1, 'x');
	big += "\r\n";
	big += std::string(1000, 'y') + "\r\n\r\n";
	write_file(root / "scripts/big.script", big);
	write_file(root / "configs/deep/a/b/c/d.json", "{\r\n \"k\": 1\r\n}\r\n");
	write_file(root / "shaders/r3/model.ps", "float4 main() : SV_Target\r\n{\r\n}\r\n");
	// left out of the manifest: written by the game, visual only
	write_file(root / "configs/axr_options.ltx", "[options]\r\n");
	write_file(root / "configs/mod_settings_cache.ltx", "[c]\r\n");
	write_file(root / "configs/cached/x.ltx", "[c]\r\n");
	write_file(root / "textures/ui/a.dds", std::string(100, 'd'));
	write_file(root / "textures/a.ltx", "[t]\r\n");
	write_file(root / "Sounds/a.ogg", std::string(77, 'o'));
	// listed size: not text
	write_file(root / "meshes/a.ogf", std::string(300, '\r'));
	write_file(root / "spawns/all.spawn", "\r\n\r\n\r\n");
	return root;
}

std::atomic<int> g_background_on{0};
std::atomic<int> g_background_off{0};
void count_priority(bool background)
{
	(background ? g_background_on : g_background_off).fetch_add(1);
}

// A reader thread that runs out of memory: its call to go to the background throws, on the n-th call of all threads (from 0),
// or on every call (g_throw_at < 0).
std::atomic<int> g_priority_calls{0};
std::atomic<int> g_throw_at{-1};
void throwing_priority(bool background)
{
	if (!background)
		return;
	const int call = g_priority_calls.fetch_add(1);
	if (g_throw_at.load() < 0 || call == g_throw_at.load())
		throw std::bad_alloc();
}

// The system gives this many more threads (each call takes one), then none: false, or a throw of what std::thread throws then.
std::atomic<int> g_threads_left{0};
bool g_threads_throw = false;
bool thread_room()
{
	if (g_threads_left.fetch_sub(1) > 0)
		return true;
	if (g_threads_throw)
		throw std::system_error(std::make_error_code(std::errc::resource_unavailable_try_again));
	return false;
}

// Waits for the readers to finish by themselves (nobody waits for them: they keep their background priority).
bool readers_done(content::Prebuild& p)
{
	for (int i = 0; i < 5000 && !p.ready(); ++i)
		std::this_thread::sleep_for(std::chrono::milliseconds(1));
	return p.ready();
}
} // namespace

TEST(manifest_lf_counter_matches_whole_buffer)
{
	const std::string samples[] = {"", "\r", "\n", "\r\n", "\n\r", "\r\r\n\n", "a\r\nb\r\nc", "\r\n\r\n\r\n", "x\r", "\r\nx"};
	for (const std::string& s : samples)
	{
		const uint8_t* d = reinterpret_cast<const uint8_t*>(s.data());
		const uint64_t whole = manifest_lf_size(d, s.size());
		for (size_t cut = 0; cut <= s.size(); ++cut)
		{
			content::LfCounter two;
			two.feed(d, cut);
			two.feed(d + cut, s.size() - cut);
			CHECK_EQ(two.lf_size(), whole);
		}
		content::LfCounter bytes;
		for (size_t i = 0; i < s.size(); ++i)
			bytes.feed(d + i, 1);
		CHECK_EQ(bytes.lf_size(), whole);
	}
	const std::vector<uint8_t> noise = t::random_bytes(100000, 7);
	std::vector<uint8_t> text = noise;
	for (uint8_t& b : text)
		b = b < 64 ? '\r' : b < 128 ? '\n' : b; // many CR and LF next to each other
	content::LfCounter pieces;
	for (size_t at = 0; at < text.size(); at += 997)
		pieces.feed(text.data() + at, std::min<size_t>(997, text.size() - at));
	CHECK_EQ(pieces.lf_size(), manifest_lf_size(text.data(), text.size()));
}

TEST(manifest_list_name_is_the_engine_list_name)
{
	std::string name;
	CHECK(content::list_name(L"Configs/Items\\Weapons.LTX", name));
	CHECK_EQ(name, std::string("configs\\items\\weapons.ltx"));
	CHECK(!content::list_name(L"configs\\\x0442\x0435\x0441\x0442.ltx", name)); // a name outside ASCII: the old read
	CHECK(!content::list_name(L"", name));
	CHECK(content::sized_as_text("scripts\\a.script"));
	CHECK(!content::sized_as_text("configs\\axr_options.ltx"));
	CHECK(!content::sized_as_text("textures\\a.ltx"));
	CHECK(!content::sized_as_text("meshes\\a.ogf"));
}

// The sizes of a few fixture files, by hand: CRLF counts as one byte, a lone CR or LF as itself.
TEST(manifest_prebuild_text_sizes_by_hand)
{
	const fs::path root = make_fixture("manifest_by_hand");
	content::Prebuild p;
	p.start(root, 2);
	const content::TextRecords& r = p.wait();
	const auto lf_of = [&](const char* name) {
		const auto it = r.find(name);
		return it == r.end() ? ~uint64_t(0) : it->second.lf_size;
	};
	CHECK_EQ(lf_of("configs\\system.ltx"), uint64_t(28)); // 32 bytes, 4 CRLF
	CHECK_EQ(lf_of("configs\\items\\lf_only.ltx"), uint64_t(20)); // LF only: every byte counts
	CHECK_EQ(lf_of("configs\\mixed.xml"), uint64_t(13)); // 15 bytes, 2 CRLF; "\r\r\n" is one pair, a lone CR is a byte
	CHECK_EQ(lf_of("configs\\upper\\case.xml"), uint64_t(5));
	CHECK_EQ(lf_of("configs\\deep\\a\\b\\c\\d.json"), uint64_t(12));
	CHECK_EQ(lf_of("scripts\\empty.script"), uint64_t(0));
	CHECK_EQ(lf_of("scripts\\one_cr.lua"), uint64_t(1));
	CHECK_EQ(lf_of("scripts\\big.script"), uint64_t(256 * 1024 - 1 + 1 + 1000 + 2));
	// nothing the manifest leaves out or sizes by its listed size is read
	CHECK(r.count("configs\\axr_options.ltx") == 0);
	CHECK(r.count("configs\\cached\\x.ltx") == 0);
	CHECK(r.count("textures\\a.ltx") == 0);
	CHECK(r.count("meshes\\a.ogf") == 0);
	CHECK_EQ(p.stats().text_files, uint32_t(9));
	CHECK_EQ(p.stats().recorded, uint32_t(9));
	CHECK_EQ(p.stats().stale, uint32_t(0));
}

TEST(manifest_prebuild_same_manifest_as_serial_read)
{
	const fs::path root = make_fixture("manifest_same");
	const std::vector<Listed> list = engine_list(root);
	const Manifest before = old_manifest(root, list);
	REQUIRE(before.size() == 11); // 9 text files and 2 sized by the list; 6 left out

	for (const unsigned readers : {1u, 4u})
	{
		content::Prebuild p;
		p.start(root, readers);
		content::TextCounts counts;
		const Manifest after = new_manifest(root, list, p.wait(), counts);
		CHECK(same_entries(before, after));
		CHECK_EQ(manifest_fingerprint(after), manifest_fingerprint(before));
		CHECK_EQ(counts.recorded, uint32_t(9)); // every text size came from the readers
		CHECK_EQ(counts.read_now, uint32_t(0));
	}
	// Without a Prebuild loose_entry is the old loop: every text file read on the spot.
	content::TextCounts counts;
	const Manifest serial = new_manifest(root, list, content::TextRecords(), counts);
	CHECK(same_entries(before, serial));
	CHECK_EQ(counts.read_now, uint32_t(9));
}

TEST(manifest_prebuild_personal_option_marks_match_a_fresh_install)
{
	const fs::path root = out_dir("manifest_personal_options") / "gamedata";
	write_file(root / "configs/system.ltx", "[game]\r\n");
	const Manifest fresh = old_manifest(root, engine_list(root));
	REQUIRE(fresh.size() == 1);

	for (const char* value : {"applied", "player"})
	{
		write_file(root / "configs/coop_option_defaults.ltx", std::string("[paths]\r\nexample = ") + value + "\r\n");
		const auto files = engine_list(root);
		REQUIRE(files.size() == 2);
		content::Prebuild prebuild;
		prebuild.start(root, 1);
		content::TextCounts counts;
		const Manifest marked = new_manifest(root, files, prebuild.wait(), counts);
		CHECK_EQ(counts.recorded, uint32_t(1));
		CHECK_EQ(counts.read_now, uint32_t(0));
		CHECK(same_entries(fresh, old_manifest(root, files)));
		CHECK(same_entries(fresh, marked));
		CHECK_EQ(manifest_fingerprint(fresh), manifest_fingerprint(marked));
	}
}

// A file changed after it was read is read again at the manifest: the result is the old read's of the files as they are
// then.
TEST(manifest_prebuild_drops_files_changed_since)
{
	const fs::path root = make_fixture("manifest_changed");
	content::Prebuild p;
	p.start(root, 3);
	for (int i = 0; i < 5000 && !p.ready(); ++i)
		std::this_thread::sleep_for(std::chrono::milliseconds(1));
	REQUIRE(p.ready());

	write_file(root / "configs/system.ltx", "[a]\r\nb = 22\r\n"); // another size
	const fs::path same_size = root / "configs/items/lf_only.ltx";
	const fs::file_time_type was = fs::last_write_time(same_size);
	write_file(same_size, "[item]\r\nweight = 12\n"); // the same 20 bytes, one CRLF more
	fs::last_write_time(same_size, was + std::chrono::seconds(10));
	fs::remove(root / "scripts/one_cr.lua");
	write_file(root / "scripts/new_after.script", "x\r\n");

	const std::vector<Listed> list = engine_list(root);
	content::TextCounts counts;
	const Manifest after = new_manifest(root, list, p.wait(), counts);
	CHECK(same_entries(old_manifest(root, list), after));
	CHECK_EQ(p.stats().stale, uint32_t(3));
	CHECK_EQ(counts.read_now, uint32_t(3)); // the two changed files and the new one
	CHECK_EQ(counts.recorded, uint32_t(6));
}

TEST(manifest_prebuild_priority_and_stop)
{
	{
		content::Prebuild never;
		CHECK(never.wait().empty()); // not started: the old read for everything
	}
	{
		const fs::path root = make_fixture("manifest_stop");
		content::Prebuild p;
		p.start(root, 4, &count_priority);
		p.stop(); // at once: no reader outlives it, nothing is kept
		CHECK(p.wait().empty());
		p.stop();
	}
	const fs::path root = make_fixture("manifest_priority");
	g_background_on = 0;
	g_background_off = 0;
	{
		content::Prebuild p;
		p.start(root, 4, &count_priority);
		for (int i = 0; i < 5000 && !p.ready(); ++i) // nobody waits yet: the readers stay in the background
			std::this_thread::sleep_for(std::chrono::milliseconds(1));
		REQUIRE(p.ready());
		CHECK(g_background_on.load() >= 1);
		CHECK_EQ(p.wait().size(), size_t(9));
	}
	CHECK_EQ(g_background_off.load(), g_background_on.load()); // every thread that went to the background came back
	// An owner that waits at once: a reader that took the background priority before the wait leaves it for the wait.
	g_background_on = 0;
	g_background_off = 0;
	{
		content::Prebuild p;
		p.start(root, 4, &count_priority);
		CHECK_EQ(p.wait().size(), size_t(9));
	}
	CHECK_EQ(g_background_off.load(), g_background_on.load());
}

// A reader that runs out of memory ends only its own part of the read-ahead: no std::terminate, no wait for ever. The files the
// readers did not record are read at the manifest, the old way, so the manifest is the old one.
TEST(manifest_prebuild_a_reader_that_throws_ends_nothing)
{
	const fs::path root = make_fixture("manifest_throws");
	const std::vector<Listed> list = engine_list(root);
	const Manifest before = old_manifest(root, list);

	// Every thread throws: the walk itself fails. No record, every text file read now.
	g_priority_calls = 0;
	g_throw_at = -1;
	{
		content::Prebuild p;
		p.start(root, 4, &throwing_priority);
		REQUIRE(readers_done(p));
		CHECK(p.wait().empty());
		CHECK(p.stats().failed);
		content::TextCounts counts;
		const Manifest after = new_manifest(root, list, p.wait(), counts);
		CHECK(same_entries(before, after));
		CHECK_EQ(counts.read_now, uint32_t(9));
	}
	// One reader of several throws as it starts: the others read everything.
	for (const int at : {1, 2})
	{
		g_priority_calls = 0;
		g_throw_at = at;
		content::Prebuild p;
		p.start(root, 4, &throwing_priority);
		REQUIRE(readers_done(p));
		content::TextCounts counts;
		const Manifest after = new_manifest(root, list, p.wait(), counts);
		CHECK(same_entries(before, after));
		CHECK_EQ(counts.recorded + counts.read_now, uint32_t(9));
	}
	g_throw_at = -1;
}

// The PC is out of commit: no thread can be made (std::thread throws). The read-ahead does not start, started() says so, wait()
// returns at once with no record, and the manifest is the old serial read. A later start() starts nothing either.
TEST(manifest_prebuild_without_a_thread_reads_the_old_way)
{
	const fs::path root = make_fixture("manifest_no_thread");
	const std::vector<Listed> list = engine_list(root);
	const Manifest before = old_manifest(root, list);
	for (const bool throws : {false, true})
	{
		g_threads_left = 0;
		g_threads_throw = throws;
		content::Prebuild p;
		p.start(root, 4, nullptr, &thread_room);
		CHECK(!p.started());
		CHECK(p.wait().empty());
		CHECK(p.stats().failed);
		content::TextCounts counts;
		const Manifest after = new_manifest(root, list, p.wait(), counts);
		CHECK(same_entries(before, after));
		CHECK_EQ(counts.read_now, uint32_t(9));
		g_threads_left = 100;
		p.start(root, 4, nullptr, &thread_room); // once per Prebuild, failed or not
		CHECK(!p.started());
		p.stop();
	}
	g_threads_throw = false;
}

// Fewer threads than asked: the ones the system gives share the reads and the check, and the records are the same. A file
// changed after its read is still caught by a check that runs on the owner's thread alone.
TEST(manifest_prebuild_with_fewer_threads_than_asked)
{
	const fs::path root = make_fixture("manifest_few_threads");
	for (const int threads : {1, 2})
	{
		for (const bool throws : {false, true})
		{
			g_threads_left = threads; // the reading thread (and one helper), then none: no helper for the check either
			g_threads_throw = throws;
			content::Prebuild p;
			p.start(root, 4, nullptr, &thread_room);
			REQUIRE(p.started());
			REQUIRE(readers_done(p));
			CHECK_EQ(p.stats().recorded, uint32_t(9));
			write_file(root / "configs/system.ltx", throws ? "[a]\r\nb = 1\r\n" : "[a]\r\nb = 22\r\n\r\n");
			const std::vector<Listed> list = engine_list(root);
			content::TextCounts counts;
			const Manifest after = new_manifest(root, list, p.wait(), counts);
			CHECK(same_entries(old_manifest(root, list), after));
			CHECK_EQ(p.stats().stale, uint32_t(1));
			CHECK_EQ(counts.recorded, uint32_t(8));
			CHECK_EQ(counts.read_now, uint32_t(1));
			CHECK(p.stats().failed); // a helper was asked for and not given: the manifest's log says so
		}
	}
	g_threads_throw = false;
}

// The game's side (xrGame/coop/coop_manager.cpp, not built here): the readers start ahead only in a process that opens or
// joins a session by itself (a world server, a map server, -coop_host, -coop_connect, an invite), from the frame that knows it;
// a game that plays alone reads nothing. manifest() starts them if nobody did and waits for them, then takes the engine's list as
// before and makes every loose entry with loose_entry, reading a file the old way when there is no current record; the log line
// the stand reads is the old one; a failure of the readers is one more line; the readers end with the game.
TEST(manifest_prebuild_wiring_in_the_manager)
{
	std::string path = __FILE__;
	path.resize(path.find_last_of("\\/") + 1);
	std::ifstream in(path + "../engine/src/xrGame/coop/coop_manager.cpp", std::ios::binary);
	REQUIRE(in.good());
	const std::string src((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
	const auto body = [&](const char* head) {
		const size_t at = src.find(head);
		REQUIRE(at != std::string::npos);
		const size_t end = src.find("\n}", at);
		REQUIRE(end != std::string::npos);
		return src.substr(at, end - at);
	};
	const auto in_order = [](const std::string& text, std::initializer_list<const char*> parts) {
		size_t at = 0;
		for (const char* part : parts)
		{
			at = text.find(part, at);
			if (at == std::string::npos)
				return false;
			at += std::strlen(part);
		}
		return true;
	};

	const std::string frame = body("void Manager::frame()");
	CHECK(in_order(frame, {"autostart();", "if (session_ahead())", "start_text_sizes();"}));
	CHECK(frame.find("start_text_sizes();") > frame.find("if (session_ahead())")); // never before the question
	CHECK(body("bool session_ahead()").find("return g_auto.layer_owns || g_auto.host || !g_auto.connect.empty();") !=
		std::string::npos);
	CHECK(body("void Manager::app_end()").find("g_text_sizes.stop();") != std::string::npos);

	const std::string made = body("const Manifest& Manager::manifest()");
	CHECK(in_order(made, {"if (m_manifest_ready)", "return m_manifest;", "for (const auto& a : FS.m_archives)",
		"e.hash = content::size_hash(a.size);", "start_text_sizes();", "g_text_sizes.wait()",
		"FS.file_list(files, \"$game_data$\", FS_ListFiles);",
		"FS.r_open(\"$game_data$\", name.c_str())",
		"size = long(manifest_lf_size(static_cast<const uint8_t*>(text->pointer()), size_t(text->length())));",
		"for (const FS_File& f : files)", "if (f.attrib & FS_File::flVFS)",
		"content::loose_entry(f.name.c_str(), f.size, ahead, read_now, e, counts)", "m_manifest_ready = true;",
		"\"[coop] content manifest: %u entries, fingerprint %016llx, %u ms\"", "if (st.failed)", "g_text_sizes.stop();"}));
	// one size hash for the whole manifest: the header's
	CHECK(src.find("u64 size_hash(") == std::string::npos);
}

// A session chosen in the co-op window has no key on the command line, so frame() does not know it comes. The window asks the engine
// when it opens (coop.prepare_session(), scripts\coop_menu.script open): the readers start then, so the session's manifest() finds
// them done or nearly. The call only starts them (once per process, the same start_text_sizes()); frame() still asks session_ahead(),
// so a game that never opens the window reads nothing.
TEST(manifest_prebuild_the_coop_window_starts_the_readers)
{
	std::string path = __FILE__;
	path.resize(path.find_last_of("\\/") + 1);
	const auto read = [&](const char* file) {
		std::ifstream in(path + "../engine/src/xrGame/coop/" + file, std::ios::binary);
		REQUIRE(in.good());
		return std::string((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
	};
	const auto body = [](const std::string& src, const char* head) {
		const size_t at = src.find(head);
		REQUIRE(at != std::string::npos);
		const size_t end = src.find("\n}", at);
		REQUIRE(end != std::string::npos);
		return src.substr(at, end - at);
	};
	const std::string header = read("coop_manager.h");
	const std::string manager = read("coop_manager.cpp");
	const std::string script = read("coop_script.cpp");

	const size_t open = header.find("public:");
	const size_t closed = header.find("private:", open);
	const size_t decl = header.find("void prepare_session();");
	CHECK(decl != std::string::npos && decl > open && decl < closed); // the Manager's, for coop_script.cpp

	const std::string prepare = body(manager, "void Manager::prepare_session()");
	CHECK(prepare.find("start_text_sizes();") != std::string::npos);
	CHECK(prepare.find("session_ahead") == std::string::npos); // the window says a session may come: no other question
	CHECK(prepare.find("g_text_sizes.wait") == std::string::npos); // never waits: the window opens at once
	CHECK(body(manager, "void Manager::frame()").find("if (session_ahead())") != std::string::npos); // unchanged for the rest

	const std::string lua = body(script, "int l_prepare_session(lua_State*)");
	CHECK(lua.find("mgr().prepare_session();") != std::string::npos);
	CHECK(lua.find("return 0;") != std::string::npos);
	CHECK(script.find("{\"prepare_session\", &l_prepare_session}") != std::string::npos);
}

// COOP_MANIFEST_TREE=<gamedata>: both builds on a real tree, with times. Skipped without it.
TEST(manifest_prebuild_on_tree)
{
	const char* tree = std::getenv("COOP_MANIFEST_TREE");
	if (!tree || !*tree)
		return;
	using Clock = std::chrono::steady_clock;
	const auto ms = [](Clock::time_point from) {
		return long(std::chrono::duration_cast<std::chrono::milliseconds>(Clock::now() - from).count());
	};
	const fs::path root = fs::absolute(tree);
	Clock::time_point t0 = Clock::now();
	const std::vector<Listed> list = engine_list(root, false);
	std::printf("[manifest tree] %s: %u listed files, list %ld ms\n", root.string().c_str(), unsigned(list.size()), ms(t0));

	const auto run_new = [&](unsigned readers) {
		const Clock::time_point s = Clock::now();
		content::Prebuild p;
		p.start(root, readers);
		const content::TextRecords& records = p.wait();
		const long prebuild_ms = ms(s);
		const Clock::time_point m = Clock::now();
		content::TextCounts counts;
		const Manifest made = new_manifest(root, list, records, counts);
		const content::Prebuild::Stats& st = p.stats();
		std::printf("[manifest tree] prebuild %u reader(s): walk %u ms, read %u ms (%u files, %llu bytes), check %u ms "
					"(%u stale), total %ld ms; manifest loop %ld ms (%u recorded, %u read now), %u entries, fingerprint "
					"%016llx\n",
			readers, st.walk_ms, st.read_ms, st.recorded, (unsigned long long)st.bytes, st.check_ms, st.stale, prebuild_ms,
			ms(m), counts.recorded, counts.read_now, unsigned(made.size()), (unsigned long long)manifest_fingerprint(made));
		return made;
	};
	const auto run_old = [&] {
		const Clock::time_point s = Clock::now();
		const Manifest made = old_manifest(root, list);
		std::printf("[manifest tree] serial read: %ld ms, %u entries, fingerprint %016llx\n", ms(s), unsigned(made.size()),
			(unsigned long long)manifest_fingerprint(made));
		return made;
	};
	const char* order = std::getenv("COOP_MANIFEST_ORDER"); // "new" runs the prebuild first (the colder disk)
	Manifest first_new;
	if (order && std::strcmp(order, "new") == 0)
		first_new = run_new(4);
	const Manifest old = run_old();
	for (const unsigned readers : {1u, 2u, 4u, 8u})
	{
		const Manifest made = run_new(readers);
		CHECK(same_entries(old, made));
	}
	if (!first_new.empty())
		CHECK(same_entries(old, first_new));
	run_old();
}
