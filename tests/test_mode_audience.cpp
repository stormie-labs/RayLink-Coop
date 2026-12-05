// Anomaly Coop unit tests: the audience of a world change before it is made (xrCoop/coop_mode.h Mode::delivers_to_anyone), and the
// costs of the session's frame in coop_status (xrCoop/coop_frame_costs.h).
//
// A co-op host should not build world-change packets (such as EntitySnapshot) that nobody receives. Its mode answers whether its
// deliver() reaches anybody by the rule deliver() itself uses (hostplay/coop_host_audience.h): a joined peer (loading or in the
// world) or the host player's link when its gate takes the type. Every other mode keeps Mode's "yes" (a world server, a map
// server and its bridges are not counted here).
#include "test_util.h"
#include "coop_frame_costs.h"
#include "coop_local_link.h"
#include "coop_mode.h"
#include "coop_protocol.h"
#include "coop_session.h"
#include "hostplay/coop_host_audience.h"

#include <cstdint>
#include <fstream>
#include <sstream>
#include <string>
#include <vector>

using namespace coop;

namespace
{
// engine/src next to this source file (tests\ -> ..\engine\src)
std::string audience_engine_src()
{
	std::string here = __FILE__;
	const size_t slash = here.find_last_of("\\/");
	if (slash == std::string::npos)
		return "engine/src";
	here.resize(slash);
	return here + "/../engine/src";
}

std::string audience_read(const std::string& rel)
{
	std::ifstream in(audience_engine_src() + "/" + rel, std::ios::binary);
	std::ostringstream s;
	s << in.rdbuf();
	return s.str();
}

// The text of the function whose definition starts with `head`, through its matching closing brace ("" when absent).
std::string audience_body(const std::string& src, const std::string& head)
{
	const size_t at = src.find(head);
	if (at == std::string::npos)
		return std::string();
	const size_t open = src.find('{', at);
	if (open == std::string::npos)
		return std::string();
	int depth = 0;
	for (size_t i = open; i < src.size(); ++i)
	{
		if (src[i] == '{')
			++depth;
		else if (src[i] == '}' && --depth == 0)
			return src.substr(at, i + 1 - at);
	}
	return std::string();
}

void audience_host(t::Node& host, LocalLink& link)
{
	host.cfg.mode = SessionMode::Coop;
	REQUIRE(host.host());
	link.set_gate(&link_enabled); // the game's gate (coop_manager.cpp)
	host.s.attach_local(&link);
}
} // namespace

// ============================================================================ the co-op host's audience

TEST(audience_host_alone_reaches_nobody_with_snapshots)
{
	// The host player alone: EntitySnapshot is not moved onto his link (kLinkMessages), so deliver() hands it to nobody.
	LocalLink link;
	t::Node host("Boss", t::port(37990));
	audience_host(host, link);
	CHECK(!link.admits(Msg::EntitySnapshot));
	CHECK(!hostplay::host_audience(host.s, Msg::EntitySnapshot, kInvalidPeer));
	// A message his link takes still reaches him (the LocalLink's filter, not "no clients", decides).
	CHECK(link.admits(Msg::RestState));
	CHECK(hostplay::host_audience(host.s, Msg::RestState, kInvalidPeer));
	// ... unless he is the one left out
	CHECK(!hostplay::host_audience(host.s, Msg::RestState, kHostPeer));
	// No link attached: nobody at all
	host.s.attach_local(nullptr);
	CHECK(!hostplay::host_audience(host.s, Msg::RestState, kInvalidPeer));
}

TEST(audience_join_disconnect_and_rejoin)
{
	LocalLink link;
	t::Node host("Boss", t::port(37991)), cl("Alice", t::port(37991));
	audience_host(host, link);
	std::string err;
	REQUIRE(cl.connect(t::port(37991), &err));
	// Connecting, before the host welcomed him: deliver() skips him (state Connecting), so does the audience.
	CHECK(!hostplay::host_audience(host.s, Msg::EntitySnapshot, kInvalidPeer));

	// First join: Joined from the Welcome on, while he still loads the world too (the game's join queue keeps his copy).
	REQUIRE(t::pump_until({&host.s, &cl.s}, 5000, [&] { return cl.s.is_active() && host.s.peers().size() == 1; }));
	const PeerId alice = cl.s.self();
	CHECK(hostplay::host_audience(host.s, Msg::EntitySnapshot, kInvalidPeer));
	CHECK(!hostplay::host_audience(host.s, Msg::EntitySnapshot, alice)); // he alone, and left out
	bool counted = false;
	host.s.for_each_joined([&](const PeerInfo& p) { counted = counted || hostplay::host_receives(p, kInvalidPeer); });
	CHECK(counted); // deliver()'s own per-peer rule says the same

	// He leaves: nobody again.
	cl.s.shutdown("left the session");
	REQUIRE(t::pump_until({&host.s}, 5000, [&] { return host.s.peers().empty(); }));
	CHECK(!hostplay::host_audience(host.s, Msg::EntitySnapshot, kInvalidPeer));

	// He comes back: the stream is due again at once.
	t::Node again("Alice", t::port(37991));
	REQUIRE(again.connect(t::port(37991), &err));
	REQUIRE(t::pump_until({&host.s, &again.s}, 5000, [&] { return again.s.is_active() && host.s.peers().size() == 1; }));
	CHECK(hostplay::host_audience(host.s, Msg::EntitySnapshot, kInvalidPeer));
	host.s.attach_local(nullptr);
}

TEST(audience_other_modes_keep_yes)
{
	// Mode's default (a world server, a map server, a server's player, none): no answer of the mode's, the caller builds as before.
	NoneMode none;
	const Mode& m = none;
	CHECK(m.delivers_to_anyone(Msg::EntitySnapshot, kInvalidPeer));
	// The server layer does not answer it: its deliver() also goes to bridges and levels this rule does not count.
	CHECK(audience_read("xrGame/coop/srv/coop_srv_mode.cpp").find("delivers_to_anyone") == std::string::npos);
}

TEST(audience_wiring)
{
	// The co-op host answers by the helper, and its deliver() uses the same per-peer rule.
	const std::string hostplay = audience_read("xrGame/coop/hostplay/coop_hostplay_mode.cpp");
	REQUIRE(!hostplay.empty());
	const std::string answer = audience_body(hostplay, "bool delivers_to_anyone(");
	CHECK(answer.find("host_audience(") != std::string::npos);
	const std::string deliver = audience_body(hostplay, "void deliver(Msg type, const Writer& payload, Lane lane, PeerId except) override");
	CHECK(deliver.find("host_receives(") != std::string::npos);

	// The snapshots ask before anything of a creature is read, after the round's clock moved on (no busy retry every frame).
	const std::string snaps = audience_read("xrGame/coop/coop_snapshots.cpp");
	REQUIRE(!snaps.empty());
	const std::string send = audience_body(snaps, "void host_send_snapshots()");
	REQUIRE(!send.empty());
	const size_t clock = send.find("g_last_snapshot = now");
	const size_t ask = send.find("mode().delivers_to_anyone(Msg::EntitySnapshot");
	const size_t capture = send.find("capture_anims(");
	REQUIRE(clock != std::string::npos);
	REQUIRE(ask != std::string::npos);
	REQUIRE(capture != std::string::npos);
	CHECK(clock < ask);
	CHECK(ask < capture);
	CHECK(send.find("snapshot_skips") != std::string::npos); // a skipped round is counted
}

// ============================================================================ the frame's costs

TEST(frame_costs_tally)
{
	frame_costs::Tally t;
	CHECK_EQ(t.samples, uint64_t(0));
	CHECK(t.avg_ms() == 0.0);
	t.add(1000);
	t.add(3000);
	t.add(2000);
	CHECK_EQ(t.samples, uint64_t(3));
	CHECK_EQ(t.total_us, uint64_t(6000));
	CHECK_EQ(t.peak_us, uint32_t(3000));
	CHECK(t.avg_ms() > 1.999 && t.avg_ms() < 2.001);
	t.add(uint64_t(1) << 40); // a clock read out of order or a stall longer than u32 us: the peak saturates
	CHECK_EQ(t.peak_us, UINT32_MAX);
}

TEST(frame_costs_book_and_reset)
{
	frame_costs::Book b;
	b[frame_costs::Part::Frame].add(4000);
	b[frame_costs::Part::Frame].add(6000);
	b[frame_costs::Part::Items].add(1000); // items ran in one frame of the two
	b[frame_costs::Part::Snapshots].add(500);
	b.snapshot_skips = 7;
	CHECK(b.per_frame_ms(frame_costs::Part::Items) > 0.499 && b.per_frame_ms(frame_costs::Part::Items) < 0.501);
	CHECK(b[frame_costs::Part::Items].avg_ms() > 0.999 && b[frame_costs::Part::Items].avg_ms() < 1.001);
	CHECK(b.per_frame_ms(frame_costs::Part::Frame) > 4.999 && b.per_frame_ms(frame_costs::Part::Frame) < 5.001);
	b.reset();
	for (size_t i = 0; i < size_t(frame_costs::Part::Count); ++i)
	{
		const frame_costs::Tally& t = b[frame_costs::Part(i)];
		CHECK(t.samples == 0 && t.total_us == 0 && t.peak_us == 0);
	}
	CHECK_EQ(b.snapshot_skips, uint64_t(0));
	CHECK(b.per_frame_ms(frame_costs::Part::Items) == 0.0); // no frame: no division
	for (size_t i = 0; i < size_t(frame_costs::Part::Count); ++i)
		CHECK(frame_costs::part_name(frame_costs::Part(i))[0] != '\0');
}

TEST(frame_costs_scope)
{
	frame_costs::Book b;
	{
		frame_costs::Scope s(b, frame_costs::Part::Objects);
	}
	CHECK_EQ(b[frame_costs::Part::Objects].samples, uint64_t(1));
	{
		frame_costs::Scope s(b, frame_costs::Part::None); // an untimed step reads no clock, adds nothing
	}
	uint64_t all = 0;
	for (size_t i = 0; i < size_t(frame_costs::Part::Count); ++i)
		all += b[frame_costs::Part(i)].samples;
	CHECK_EQ(all, uint64_t(1));
}

namespace
{
void audience_spin_us(uint64_t us)
{
	const uint64_t until = frame_costs::now_us() + us;
	while (frame_costs::now_us() < until)
	{
	}
}
} // namespace

TEST(frame_costs_step_clock_times_every_row_by_its_index)
{
	// A pass of four rows timed as sync::frame times its own: one clock read after each row that ran. The slow row is the one
	// listed; a row that did not run has no sample; a row of a timed part also fills that part.
	struct Row
	{
		const char* name;
		frame_costs::Part part;
		uint64_t spin_us;
		bool runs;
	};
	const Row rows[] = {
		{"quick", frame_costs::Part::None, 0, true},
		{"slow", frame_costs::Part::None, 3000, true},
		{"closed", frame_costs::Part::None, 5000, false},
		{"objects", frame_costs::Part::Objects, 50, true},
	};
	const size_t n = sizeof(rows) / sizeof(rows[0]);
	frame_costs::Book b;
	for (int frame = 0; frame < 2; ++frame)
	{
		frame_costs::StepClock clock(b);
		for (size_t i = 0; i < n; ++i)
		{
			if (!rows[i].runs)
				continue;
			audience_spin_us(rows[i].spin_us);
			clock.done(i, rows[i].part);
		}
	}
	CHECK_EQ(b.steps[0].samples, uint64_t(2));
	CHECK_EQ(b.steps[1].samples, uint64_t(2));
	CHECK_EQ(b.steps[2].samples, uint64_t(0)); // gated off: no sample
	CHECK_EQ(b.steps[3].samples, uint64_t(2));
	CHECK(b.steps[1].peak_us >= 3000);
	CHECK(b.steps[1].total_us >= 6000);
	CHECK_EQ(b[frame_costs::Part::Objects].samples, uint64_t(2)); // the timed part gets the row's own time
	CHECK_EQ(b[frame_costs::Part::Objects].total_us, b.steps[3].total_us);
	CHECK_EQ(b[frame_costs::Part::Frame].samples, uint64_t(0)); // the whole frame is timed by its own scope
	std::string listed;
	const size_t over = frame_costs::peak_steps(b, n,
	    [&](size_t row, const frame_costs::Tally& t)
	    {
		    listed += rows[row].name;
		    listed += ';';
		    CHECK(t.peak_us > frame_costs::kStepPeakPrintUs);
	    });
	CHECK_EQ(over, size_t(1));
	CHECK(listed == "slow;");
	b[frame_costs::Part::Frame].add(10000);
	b[frame_costs::Part::Frame].add(10000);
	CHECK(b.per_frame_ms(b.steps[1]) >= 3.0); // two frames, 3 ms or more in each
	b.reset();
	for (size_t i = 0; i < frame_costs::kMaxSteps; ++i)
		CHECK(b.steps[i].samples == 0 && b.steps[i].total_us == 0 && b.steps[i].peak_us == 0);
}

TEST(frame_costs_peak_steps_lists_only_a_peak_over_the_line)
{
	frame_costs::Book b;
	b.steps[0].add(frame_costs::kStepPeakPrintUs); // exactly 1 ms: not over
	b.steps[1].add(frame_costs::kStepPeakPrintUs + 1);
	b.steps[2].add(200);
	b.steps[2].add(32200); // one stall among quick runs: its peak names the row
	b.steps[frame_costs::kMaxSteps - 1].add(90000); // past the rows asked about: not read
	std::vector<size_t> rows;
	const size_t over = frame_costs::peak_steps(b, 3, [&](size_t row, const frame_costs::Tally&) { rows.push_back(row); });
	CHECK_EQ(over, size_t(2));
	REQUIRE(rows.size() == 2);
	CHECK_EQ(rows[0], size_t(1));
	CHECK_EQ(rows[1], size_t(2));
	// more rows asked about than the book holds: only the book's
	CHECK_EQ(frame_costs::peak_steps(b, frame_costs::kMaxSteps + 10, [](size_t, const frame_costs::Tally&) {}), size_t(3));
	CHECK(frame_costs::kStepPeakPrintUs == 1000);
}

TEST(frame_costs_wiring)
{
	// The session's frame times itself and every row of its pass (a costly row also into its part); the book is the session's
	// (start and reset clear it); coop_status prints it once per call, no periodic line, a row only when its peak passed 1 ms.
	const std::string sync = audience_read("xrGame/coop/coop_sync.cpp");
	REQUIRE(!sync.empty());
	for (const char* row : {"&items::frame, frame_costs::Part::Items", "&entities::frame, frame_costs::Part::Entities",
		     "&events::frame, frame_costs::Part::Events", "&entities::reconcile_frame, frame_costs::Part::Reconcile",
		     "&objects::frame, frame_costs::Part::Objects", "&players::frame, frame_costs::Part::Players"})
		CHECK(sync.find(row) != std::string::npos);
	CHECK(sync.find("frame_costs::Part::Mode") != std::string::npos);
	const std::string frame = audience_body(sync, "void frame()");
	CHECK(frame.find("frame_costs::Part::Frame") != std::string::npos);
	CHECK(frame.find("::Msg") == std::string::npos); // no line per frame
	CHECK(frame.find("frame_costs::StepClock") != std::string::npos); // every row that ran is timed by its index
	CHECK(frame.find(".done(row, step.part)") != std::string::npos);
	CHECK(frame.find("open(step.gate, up, gap)") != std::string::npos); // the gates are the same
	CHECK(sync.find("static_assert(std::size(kFrame) <= frame_costs::kMaxSteps") != std::string::npos);
	// every row carries its name; a row that calls a function is named after it
	const size_t table = sync.find("const FrameStep kFrame[] = {");
	REQUIRE(table != std::string::npos);
	const std::string rows = sync.substr(table, sync.find("};", table) - table);
	size_t named = 0, at = 0;
	while ((at = rows.find("\n\t{", at)) != std::string::npos)
	{
		at += 3;
		const std::string row = rows.substr(at, rows.find('\n', at) - at);
		REQUIRE(row.size() > 2 && row[0] == '"');
		const std::string name = row.substr(1, row.find('"', 1) - 1);
		CHECK(!name.empty());
		const size_t fn = row.find(", &");
		if (fn != std::string::npos)
		{
			CHECK(row.compare(fn + 3, name.size(), name) == 0);
			CHECK(row[fn + 3 + name.size()] == ',' || row[fn + 3 + name.size()] == '}');
		}
		else
			CHECK(row.find("[] {") != std::string::npos); // a lambda row: its name says what it calls
		++named;
	}
	CHECK(named >= 30);
	const std::string print = audience_body(sync, "void print_frame_costs()");
	CHECK(print.find("frame_costs::peak_steps(") != std::string::npos);
	CHECK(print.find("kFrame[row].name") != std::string::npos);
	const std::string start = audience_body(sync, "const Step kSessionStart[]");
	const std::string reset = audience_body(sync, "const Step kReset[]");
	CHECK(start.find("&reset_frame_costs") != std::string::npos);
	CHECK(reset.find("&reset_frame_costs") != std::string::npos);
	const std::string status = audience_body(sync, "const Step kPrintStatus[]");
	CHECK(status.find("&print_frame_costs") != std::string::npos);
	// The snapshots' own time is measured where they are built.
	const std::string send = audience_body(audience_read("xrGame/coop/coop_snapshots.cpp"), "void host_send_snapshots()");
	CHECK(send.find("frame_costs::Part::Snapshots") != std::string::npos);
}
