// rl-check and what the launcher reads from a game about joins: the check Hello and its answer, the tool's command line and
// output line (the launcher's fixtures, copied here byte for byte), the build id in the exe, the manifest of a game folder on
// disk, the registrations of the launcher's tunnels, the content fingerprint in hello/activity and the welcomed line. The
// handshake is run against a co-op host and against a world server separately.
#include "test_util.h"
#include "coop_build_stamp.h"
#include "coop_check.h"
#include "coop_disk_manifest.h"
#include "coop_game_link.h"
#include "coop_manifest.h"
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>

#include <atomic>
#include <filesystem>
#include <fstream>
#include <thread>

using namespace coop;
namespace fs = std::filesystem;

namespace
{
const std::string kAttempt = "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee";
const std::string kConnection = "abcdef0123456789abcdef0123456789";
const std::string kSession = "0123456789abcdef0123456789abcdef";

// A folder of the test beside the test exe (the run's own output folder, COOP_TEST_OUT of tools\build_tests.cmd).
fs::path out_dir(const char* name)
{
	wchar_t exe[MAX_PATH]{};
	GetModuleFileNameW(nullptr, exe, MAX_PATH);
	const fs::path out = fs::path(exe).parent_path() / name;
	std::error_code ec;
	fs::remove_all(out, ec);
	fs::create_directories(out);
	return out;
}

void write_file(const fs::path& file, const std::string& bytes)
{
	fs::create_directories(file.parent_path());
	std::ofstream out(file, std::ios::binary | std::ios::trunc);
	out.write(bytes.data(), std::streamsize(bytes.size()));
}

game_link::Binding binding(const std::string& connection, const std::string& purpose, uint16_t src, uint64_t generation = 1)
{
	game_link::Binding b;
	b.session_id = kSession;
	b.attempt_id = "123456789abcdef0123456789abcdef0";
	b.connection_id = connection;
	b.purpose = purpose;
	b.generation = generation;
	b.src_port = src;
	b.dst_port = 5445;
	b.ttl_ms = 1000;
	return b;
}

uint64_t g_now = 0;
uint64_t fake_now() { return g_now; }

// A check from `client` (a Node whose Hello says kHelloRoleCheck) against a host of the mode: its answer, and the host keeps no
// player for it.
check::Verdict handshake(bool world, uint16_t port, const std::function<void(t::Node& host, t::Node& client)>& setup)
{
	t::Node host(world ? "world" : "host", port), client("check", port);
	host.cfg.host_plays = !world;
	host.cfg.mode = session_mode_of_seat(!world);
	host.cfg.max_players = world ? 16 : 8;
	client.cfg.hello_role = kHelloRoleCheck;
	setup(host, client);
	REQUIRE(host.host());
	REQUIRE(client.connect(port));
	REQUIRE(t::pump_until({&host.s, &client.s}, 5000, [&] { return client.rejected || client.welcomed; }));
	CHECK(!client.welcomed);
	t::pump_for({&host.s, &client.s}, 100);
	CHECK(host.joined.empty());
	CHECK_EQ(host.s.joined_count(), size_t(0));
	return check::verdict_of(client.reject, client.diff, client.cfg.build_id);
}

struct Pipe
{
	std::wstring name = L"\\\\.\\pipe\\rl-check-" + std::to_wstring(GetCurrentProcessId());
	wchar_t old[512]{};
	HANDLE handle = INVALID_HANDLE_VALUE;
	std::string received;
	Pipe()
	{
		GetEnvironmentVariableW(L"RAYLINK_GAME_LINK", old, 512);
		SetEnvironmentVariableW(L"RAYLINK_GAME_LINK", name.c_str());
		handle = CreateNamedPipeW(name.c_str(), PIPE_ACCESS_DUPLEX, PIPE_TYPE_BYTE | PIPE_NOWAIT, 1, 32768, 32768, 0, nullptr);
	}
	~Pipe()
	{
		if (handle != INVALID_HANDLE_VALUE)
			CloseHandle(handle);
		SetEnvironmentVariableW(L"RAYLINK_GAME_LINK", *old ? old : nullptr);
	}
	bool send(const std::string& text)
	{
		DWORD n = 0;
		return WriteFile(handle, text.data(), DWORD(text.size()), &n, nullptr) && n == text.size();
	}
	bool wait_for(const std::string& what)
	{
		return t::pump_until({}, 3000, [&] {
			char b[1024];
			DWORD n = 0;
			if (ReadFile(handle, b, sizeof(b), &n, nullptr))
				received.append(b, n);
			return received.find(what) != std::string::npos;
		});
	}
};

std::string bind_line(const std::string& connection, const char* purpose, uint16_t src)
{
	return R"(@rl bind {"v":1,"op":"bind","session_id":")" + kSession + R"(","generation":7,"attempt_id":")" +
		"123456789abcdef0123456789abcdef0" + R"(","connection_id":")" + connection + R"(","purpose":")" + purpose +
		R"(","src_port":)" + std::to_string(src) + R"(,"dst_port":5445,"ttl_ms":10000})";
}
} // namespace

// ---------------------------------------------------------------- the build id in the exe

TEST(rl_check_build_stamp)
{
	using namespace build_stamp;
	static const char stamp[] = COOP_BUILD_STAMP_OPEN "RayLink Engine b81 p41 Dec  3 2026 10:00:00" COOP_BUILD_STAMP_CLOSE;
	CHECK_EQ(std::string(id_of(stamp)), std::string("RayLink Engine b81 p41 Dec  3 2026 10:00:00"));
	CHECK(id_of(COOP_BUILD_STAMP_OPEN COOP_BUILD_STAMP_CLOSE).empty());
	CHECK(id_of(COOP_BUILD_STAMP_OPEN " id" COOP_BUILD_STAMP_CLOSE).empty());
	CHECK(id_of("<raylink-build-id>id</raylink-build-i").empty());
	std::string id;
	// The marks alone (the literals of this header in a binary) and junk between them do not count.
	std::string exe = std::string("MZ\0\0", 4) + COOP_BUILD_STAMP_OPEN + std::string("\0\x01", 2) + COOP_BUILD_STAMP_CLOSE +
		"pad" + stamp + std::string(1, '\0') + COOP_BUILD_STAMP_OPEN;
	CHECK(find(exe, id) && id == "RayLink Engine b81 p41 Dec  3 2026 10:00:00");
	CHECK(find(exe + stamp, id));
	CHECK(!find(exe + COOP_BUILD_STAMP_OPEN "another" COOP_BUILD_STAMP_CLOSE, id) && id.empty());
	CHECK(!find("MZ no stamp", id));
	CHECK(!find(COOP_BUILD_STAMP_OPEN + std::string(200, 'x') + COOP_BUILD_STAMP_CLOSE, id));
}

// ---------------------------------------------------------------- the command line and the output

TEST(rl_check_args)
{
	check::Args a;
	std::string error;
	// the launcher's own command line (lobby/checker.rs execute)
	const std::vector<std::string> launcher = {"--json-version", "1", "--attempt-id", kAttempt, "--root", "C:\\stand",
		"--connect", "127.0.0.1:50123", "--mtu", "1190", "--timeout-ms", "45000", "--host-protocol", "41", "--host-build-id",
		"RayLink Engine b81 p41 Dec  3 2026 10:00:00"};
	REQUIRE(check::parse_args(launcher, a, error));
	CHECK(a.attempt == kAttempt && a.root == "C:\\stand" && a.port == 50123 && a.mtu == 1190 && a.timeout_ms == 45000);
	CHECK(a.host_protocol == 41 && a.host_build == "RayLink Engine b81 p41 Dec  3 2026 10:00:00" && a.exe.empty());
	auto without = [&](size_t at) {
		auto v = launcher;
		v.erase(v.begin() + at, v.begin() + at + 2);
		return v;
	};
	auto with = [&](size_t at, const std::string& value) {
		auto v = launcher;
		v[at + 1] = value;
		return v;
	};
	for (const auto& bad : {without(0), without(2), without(4), without(6), without(10), with(0, "2"), with(2, "EEE"),
		with(6, "127.0.0.2:5"), with(6, "127.0.0.1:0"), with(10, "0"), with(10, "300001"), with(8, "100"), with(12, "0")})
	{
		check::Args b;
		CHECK(!check::parse_args(bad, b, error));
	}
	check::Args b;
	auto twice = launcher;
	twice.push_back("--attempt-id");
	twice.push_back(kAttempt);
	CHECK(!check::parse_args(twice, b, error));
	b = {};
	auto odd = launcher;
	odd.push_back("--exe");
	CHECK(!check::parse_args(odd, b, error));
	b = {};
	auto unknown = launcher;
	unknown.insert(unknown.end(), {"--verbose", "1"});
	CHECK(!check::parse_args(unknown, b, error) && b.attempt == kAttempt); // the error line still names the attempt
}

TEST(rl_check_json_matches_launcher_fixtures)
{
	// src-tauri/crates/rl-core/src/lobby/fixtures/rl-check/*.json of the launcher, without their line end
	check::Verdict v;
	v.local_protocol = 41;
	v.host_protocol = 41;
	v.local_build = "X";
	v.host_build = "X";
	v.result = "compatible";
	CHECK_EQ(check::json_line(kAttempt, v), std::string(R"({"attempt":"eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee","result":"compatible","details":[],"metadata":{"local_protocol":41,"host_protocol":41,"local_build":"X","host_build":"X"}})"));
	v.result = "build_mismatch";
	v.host_build = "Y";
	CHECK_EQ(check::json_line(kAttempt, v), std::string(R"({"attempt":"eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee","result":"build_mismatch","details":[],"metadata":{"local_protocol":41,"host_protocol":41,"local_build":"X","host_build":"Y"}})"));
	v.result = "content_mismatch";
	v.host_build = "X";
	v.details = {"gamedata\\scripts\\b.script", "gamedata\\configs\\a.ltx"};
	CHECK_EQ(check::json_line(kAttempt, v), std::string(R"({"attempt":"eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee","result":"content_mismatch","details":["gamedata\\scripts\\b.script","gamedata\\configs\\a.ltx"],"metadata":{"local_protocol":41,"host_protocol":41,"local_build":"X","host_build":"X"}})"));
	v.result = "protocol_mismatch";
	v.host_protocol = 40;
	v.host_build.clear();
	v.details = {"host protocol 40"};
	CHECK_EQ(check::json_line(kAttempt, v), std::string(R"({"attempt":"eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee","result":"protocol_mismatch","details":["host protocol 40"],"metadata":{"local_protocol":41,"host_protocol":40,"local_build":"X","host_build":null}})"));
	v = check::unavailable("host has no check interface", "X");
	v.local_protocol = 41;
	CHECK_EQ(check::json_line(kAttempt, v), std::string(R"({"attempt":"eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee","result":"check_unavailable","details":["host has no check interface"],"metadata":{"local_protocol":41,"host_protocol":null,"local_build":"X","host_build":null}})"));
	// no control character, no byte outside ASCII, no empty detail, and the line stays below the launcher's limit
	v.details = {"a\"b\\c", std::string("\x01\xd0\xb0\r", 4), ""};
	const auto line = check::json_line(kAttempt, v);
	const std::string escaped = R"(["a\"b\\c","????"])";
	CHECK(line.find(escaped) != std::string::npos);
	v.details.assign(5000, std::string(200, 'p'));
	const auto big = check::json_line(kAttempt, v);
	CHECK(big.size() <= check::kMaxLine && big.find("\"metadata\"") != std::string::npos);
	CHECK(big.find("\n") == std::string::npos && big.find("\r") == std::string::npos);
}

TEST(rl_check_verdict_of_each_answer)
{
	RejectMsg r;
	ManifestDiff d;
	r.reason = RejectReason::Checked;
	auto v = check::verdict_of(r, d, "B");
	CHECK(v.result == "compatible" && v.details.empty() && v.host_build == "B" && v.host_protocol == kProtocolVersion);
	r.reason = RejectReason::ProtocolMismatch;
	r.text = check::protocol_mismatch_text(40, kProtocolVersion);
	v = check::verdict_of(r, d, "B");
	CHECK(v.result == "protocol_mismatch" && v.host_protocol == 40 && v.host_build.empty() && v.details.front() == "host protocol 40");
	r.text = "garbled";
	v = check::verdict_of(r, d, "B");
	CHECK(v.host_protocol == 0 && v.details.front() == "host protocol unknown");
	r.reason = RejectReason::BuildMismatch;
	r.text = check::build_mismatch_text("RayLink Engine b80 p41 Dec  1 2026 09:00:00", "B");
	v = check::verdict_of(r, d, "B");
	CHECK(v.result == "build_mismatch" && v.host_build == "RayLink Engine b80 p41 Dec  1 2026 09:00:00" && v.details.empty());
	r.reason = RejectReason::ContentMismatch;
	d.missing_here = {"gamedata\\b"};
	d.extra_here = {"gamedata\\a"};
	d.differ = {"gamedata\\b", "gamedata\\c"};
	v = check::verdict_of(r, d, "B");
	CHECK(v.result == "content_mismatch" && v.details == std::vector<std::string>({"gamedata\\a", "gamedata\\b", "gamedata\\c"}));
	r.text = "too many content patterns";
	v = check::verdict_of(r, {}, "B");
	CHECK(v.details == std::vector<std::string>({"too many content patterns"}));
	r.reason = RejectReason::Malformed;
	CHECK(check::verdict_of(r, d, "B").details.front() == "host has no check interface");
	r.reason = RejectReason::SessionFull;
	CHECK(check::verdict_of(r, d, "B").result == "check_unavailable");
}

// ---------------------------------------------------------------- the check Hello against each mode's host

TEST(rl_check_coop_host_compatible)
{
	const auto v = handshake(false, t::port(38990), [](t::Node&, t::Node&) {});
	CHECK(v.result == "compatible" && v.host_build == "test-build-1");
}

TEST(rl_check_srv_world_compatible)
{
	const auto v = handshake(true, t::port(38991), [](t::Node&, t::Node&) {});
	CHECK(v.result == "compatible" && v.host_build == "test-build-1");
}

TEST(rl_check_coop_host_build_and_content)
{
	auto v = handshake(false, t::port(38992), [](t::Node&, t::Node& c) { c.cfg.build_id = "other"; });
	CHECK(v.result == "build_mismatch" && v.host_build == "test-build-1" && v.local_build == "other");
	v = handshake(false, t::port(38992), [](t::Node&, t::Node& c) { c.cfg.manifest.push_back({"gamedata\\scripts\\extra.script", 7}); });
	CHECK(v.result == "content_mismatch" && v.details == std::vector<std::string>({"gamedata\\scripts\\extra.script"}));
}

TEST(rl_check_srv_world_build_and_content)
{
	auto v = handshake(true, t::port(38993), [](t::Node&, t::Node& c) { c.cfg.build_id = "other"; });
	CHECK(v.result == "build_mismatch" && v.host_build == "test-build-1");
	// the host's declarations offer wider rules first: the check answers the ContentRules like a player
	v = handshake(true, t::port(38993), [](t::Node& h, t::Node& c) {
		h.cfg.content_rules.local.push_back("shaders\\");
		c.cfg.manifest.push_back({"gamedata\\shaders\\mine.ps", 1});
		c.cfg.manifest.push_back({"gamedata\\scripts\\more.script", 2});
	});
	CHECK(v.result == "content_mismatch" && v.details == std::vector<std::string>({"gamedata\\scripts\\more.script"}));
}

TEST(rl_check_probe_with_cancel)
{
	const uint16_t port = t::port(38994);
	t::Node host("host", port);
	host.cfg.mode = SessionMode::Coop;
	REQUIRE(host.host());
	SessionConfig cfg = host.cfg;
	cfg.key = generate_player_key();
	std::atomic<bool> done{false};
	check::Verdict verdict;
	bool stopped = true;
	std::thread worker([&] {
		verdict = check::probe(cfg, "127.0.0.1", port, 5000, nullptr, stopped);
		done = true;
	});
	t::pump_until({&host.s}, 6000, [&] { return done.load(); });
	worker.join();
	CHECK(!stopped && verdict.result == "compatible");
	CHECK(host.joined.empty());
	// nothing listens: the deadline answers; a cancel ends it without a verdict
	verdict = check::probe(cfg, "127.0.0.1", t::port(38995), 300, nullptr, stopped);
	CHECK(!stopped && verdict.result == "check_unavailable");
	verdict = check::probe(cfg, "127.0.0.1", t::port(38995), 5000, [] { return true; }, stopped);
	CHECK(stopped);
}

// ---------------------------------------------------------------- the manifest of a game folder on disk

TEST(rl_check_disk_manifest)
{
	const fs::path root = out_dir("rl_check_disk");
	write_file(root / "fsgame.ltx",
		"; comment\r\n$arch_dir$ = false| false| $fs_root$| db\\\r\n$arch_dir_resource$ = false| false| $arch_dir$| mods\\\r\n"
		"$game_data$ = true| true| $fs_root$| gamedata\\\r\n$game_config$ = true| false| $game_data$| configs\\\r\n"
		"$level$ = false| false| $game_data$\r\n\r\n");
	write_file(root / "db/configs.db", std::string(1000, 'a'));
	write_file(root / "db/mods/Mod.DB0", std::string(10, 'b'));
	write_file(root / "db/deep/never.db", "c"); // db\ is walked without recursion
	write_file(root / "gamedata/scripts/a.script", "x\r\ny\r\n");
	write_file(root / "gamedata/configs/system.ltx", "[s]\n");
	write_file(root / "gamedata/configs/coop_content_test.ltx", "[local]\r\nshaders/\r\n");
	write_file(root / "gamedata/textures/t.dds", "dds"); // visual only
	write_file(root / "gamedata/configs/axr_options.ltx", "x"); // written by the game
	write_file(root / "gamedata/packed/inner.xdb1", "zz"); // an archive inside gamedata
	write_file(root / "gamedata/skipped/.xrignore", "");
	write_file(root / "gamedata/skipped/x.script", "x");
	write_file(root / "gamedata/hidden.script", "h");
	SetFileAttributesW((root / "gamedata/hidden.script").c_str(), FILE_ATTRIBUTE_HIDDEN);

	std::string game_data;
	const auto folders = disk::fs_folders(
		"$fs_root$ = false|false|C:\\Game\\\n$a$ = true|false|$fs_root$|Data\\\n$b$ = no|x|$a$\n$c$ = 1|0|D:/abs/|x", "c:\\ignored",
		game_data);
	REQUIRE(folders.size() == 4);
	CHECK(folders[1].path == "c:\\game\\data\\" && folders[1].recurse && !folders[2].recurse && folders[2].path == "c:\\game\\data\\");
	CHECK(folders[3].path == "d:\\abs\\x\\" && folders[3].recurse && game_data.empty());

	const auto built = disk::manifest_of(root.string());
	REQUIRE(built.error.empty());
	std::map<std::string, uint64_t> got;
	for (const auto& e : built.manifest)
		got[e.path] = e.hash;
	const std::map<std::string, uint64_t> expected = {
		{"db\\configs.db", content::size_hash(uint32_t(1000))},
		{"db\\mods\\mod.db0", content::size_hash(uint32_t(10))},
		{"gamedata\\packed\\inner.xdb1", content::size_hash(uint32_t(2))},
		{"gamedata\\scripts\\a.script", content::size_hash(long(4))}, // the size without CR
		{"gamedata\\configs\\system.ltx", content::size_hash(long(4))},
		{"gamedata\\configs\\coop_content_test.ltx", content::size_hash(long(17))},
	};
	CHECK(got == expected);
	CHECK(built.declarations == std::vector<std::string>({"configs\\coop_content_test.ltx"}));
	CHECK(built.rules.local == std::vector<std::string>({"shaders\\"}));
	CHECK(disk::manifest_of((root / "nothing").string()).error == "no fsgame.ltx in the game folder");
}

// ---------------------------------------------------------------- the launcher's registrations

TEST(rl_check_bindings)
{
	using namespace game_link;
	g_now = 1000;
	Bindings b(&fake_now);
	const auto other = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", third = "cccccccccccccccccccccccccccccccc";
	CHECK(b.bind(binding(kConnection, "check", 50001)) == Bound::Ok);
	CHECK(b.bind(binding(kConnection, "check", 50001)) == Bound::Ok); // the same again renews
	CHECK(b.bind(binding(kConnection, "join", 50001)) == Bound::Conflict); // another registration under the id
	CHECK(b.bind(binding(other, "check", 50002)) == Bound::Busy); // one check at a time
	CHECK(b.bind(binding(other, "join", 50001)) == Bound::Conflict); // the same tunnel port
	CHECK(b.bind(binding(other, "join", 50002)) == Bound::Ok);
	CHECK(b.bind(binding(third, "join", 50003, 0)) == Bound::Expired); // an older generation of the session
	std::string id;
	CHECK(b.admitted("127.0.0.2:50002", id) && id == other);
	CHECK(!b.admitted("127.0.0.2:50001", id)); // a check gets no Welcome
	CHECK(!b.admitted("192.168.1.5:50002", id) && !b.admitted("127.0.0.2", id) && !b.admitted("127.0.0.2:x", id));
	g_now += 1000; // the check's ttl ran out: the next check may come; the join stays while its guest plays
	CHECK(b.bind(binding(third, "check", 50003)) == Bound::Ok);
	CHECK(b.admitted("127.0.0.1:50002", id) && id == other);
	b.unbind(other);
	CHECK(!b.admitted("127.0.0.1:50002", id));
	b.cancel_all();
	CHECK_EQ(b.size(), size_t(0));
	CHECK(b.bind(binding(third, "join", 50003, 0)) == Bound::Ok); // a new pipe forgets the generations
	for (int i = 0; i < 80; ++i)
	{
		char cid[33];
		std::snprintf(cid, sizeof(cid), "%032x", i + 100);
		b.bind(binding(cid, "join", uint16_t(51000 + i)));
	}
	CHECK_EQ(b.size(), Bindings::kMax);
}

// ---------------------------------------------------------------- hello, activity and welcomed on the pipe

TEST(rl_check_content_in_hello_and_activity)
{
	using namespace game_link;
	CHECK_EQ(content_hex(0x0123456789abcdefull), std::string("0123456789abcdef"));
	CHECK_EQ(content_hex(0), std::string("0000000000000000"));
	Event e;
	REQUIRE(parse("@rl hello v=1 run=5 content=00000000000000ff", e));
	CHECK(e.content.known && e.content.fingerprint == 255 && format(e) == "@rl hello v=1 run=5 content=00000000000000ff");
	const std::string host = "@rl activity v=1 seq=3 state=coop_host port=5445 players=1 max=8 link=0 content=fedcba9876543210";
	REQUIRE(parse(host, e));
	CHECK(format(e) == host && e.content.fingerprint == 0xfedcba9876543210ull);
	REQUIRE(parse("@rl hello v=1 run=5", e));
	CHECK(!e.content.known);
	for (const char* bad : {"@rl hello v=1 run=5 content=00000000000000FF", "@rl hello v=1 run=5 content=ff",
		"@rl hello v=1 run=5 content=00000000000000ff content=00000000000000ff"})
		CHECK(!parse(bad, e));
	CHECK_EQ(welcomed_line(kConnection),
		std::string(R"(@rl welcomed {"v":1,"op":"welcomed","connection_id":"abcdef0123456789abcdef0123456789"})"));
}

// The co-op host: its activity carries the content as soon as the manifest says it, and its guest's Welcome is reported.
TEST(rl_check_coop_host_pipe)
{
	using namespace game_link;
	Pipe pipe;
	Bindings registry;
	Link link;
	link.start(Audience::Player, &registry);
	link.listener(5445);
	const auto run = std::to_string(GetCurrentProcessId());
	REQUIRE(pipe.wait_for("@rl hello v=1 run=" + run + "\n")); // no manifest yet: no content
	const Activity hosting{State::CoopHost, 5445, 1, 8};
	link.publish(hosting);
	REQUIRE(pipe.wait_for("link=0\n"));
	link.content(0xabc);
	REQUIRE(pipe.wait_for("@rl activity v=1 seq=2 state=coop_host port=5445 players=1 max=8 link=0 content=0000000000000abc\n"));
	REQUIRE(pipe.send(bind_line(kConnection, "join", 50077) + "\n"));
	REQUIRE(pipe.wait_for(R"("ok":true,"reason":null})"));
	std::string id;
	REQUIRE(registry.admitted("127.0.0.2:50077", id));
	link.welcomed(id);
	REQUIRE(pipe.wait_for(welcomed_line(kConnection) + "\n"));
	link.publish({State::CoopHost, 5445, 2, 8});
	REQUIRE(pipe.wait_for("players=2 max=8 link=0 content=0000000000000abc\n"));
	link.stop();
}

// The world server: a commands-only pipe, so the content must be in its hello (the launcher reads no activity of a world).
TEST(rl_check_srv_world_pipe)
{
	using namespace game_link;
	Link link;
	link.content(0x1234); // the manifest is made before the pipe opens (the server layer's boot)
	Pipe pipe;
	Bindings registry;
	link.start(Audience::CommandsOnly, &registry);
	link.listener(5445);
	REQUIRE(pipe.wait_for("@rl hello v=1 run=" + std::to_string(GetCurrentProcessId()) + " content=0000000000001234\n"));
	link.publish({State::WorldPlayer, 0, 1, 16}); // a world says no activity
	REQUIRE(pipe.send(bind_line(kConnection, "check", 50078) + "\n" + bind_line("bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", "check", 50079) + "\n"));
	REQUIRE(pipe.wait_for(R"("connection_id":"bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb","ok":false,"reason":"CHECK_BUSY"})"));
	REQUIRE(pipe.send(bind_line("cccccccccccccccccccccccccccccccc", "join", 50080) + "\n"));
	REQUIRE(pipe.wait_for(R"("connection_id":"cccccccccccccccccccccccccccccccc","ok":true,"reason":null})"));
	std::string id;
	REQUIRE(registry.admitted("127.0.0.2:50080", id));
	link.welcomed(id);
	REQUIRE(pipe.wait_for(welcomed_line(id) + "\n"));
	CHECK(pipe.received.find("@rl activity") == std::string::npos);
	link.stop();
	CHECK_EQ(registry.size(), size_t(0)); // the end of the pipe releases every registration
}

// A co-op or world client: its listener is closed, so nothing is bound and no peer of it is ever reported as welcomed.
TEST(rl_check_client_binds_nothing)
{
	using namespace game_link;
	Pipe pipe;
	Bindings registry;
	Link link;
	link.start(Audience::Player, &registry);
	REQUIRE(pipe.wait_for("@rl hello"));
	REQUIRE(pipe.send(bind_line(kConnection, "join", 50081) + "\n"));
	REQUIRE(pipe.wait_for(R"("ok":false,"reason":"CONFLICT"})"));
	std::string id;
	CHECK(!registry.admitted("127.0.0.2:50081", id));
	link.stop();
}
