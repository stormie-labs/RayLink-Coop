// Anomaly Coop unit tests: the binder update counts of the frame probe (xrCoop/coop_binder_trace_rules.h). Per sampled frame and
// script_binding: the binder updates the router was asked for and what it answered (Run, HostOnly), the empty binding apart, the
// counts past the table in the overflow of the frame's total row, one lane per thread merged after the frame's workers joined.
#include "test_util.h"

#include "coop_binder_trace_rules.h"

#include <atomic>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

using namespace coop::binder_trace;
using coop::routes::BinderAction;

namespace
{
struct TestLock
{
	std::mutex m;
	void Enter() { m.lock(); }
	void Leave() { m.unlock(); }
};
using TestRecorder = Recorder<TestLock>;

constexpr uint64_t kCapture = 1000;

// One CSV line as fields; a quoted field loses its quotes and its doubled quotes.
std::vector<std::string> fields_of(const std::string& line)
{
	std::vector<std::string> out(1);
	bool quoted = false;
	for (size_t i = 0; i < line.size(); ++i)
	{
		const char c = line[i];
		if (quoted)
		{
			if (c == '"' && i + 1 < line.size() && line[i + 1] == '"')
			{
				out.back() += '"';
				++i;
			}
			else if (c == '"')
				quoted = false;
			else
				out.back() += c;
		}
		else if (c == '"')
			quoted = true;
		else if (c == ',')
			out.emplace_back();
		else
			out.back() += c;
	}
	return out;
}

struct Csv
{
	std::string text;
	std::vector<std::vector<std::string>> rows; // after the header

	// The rows of one frame with this binding_id ("-1": the frame's total row).
	std::vector<std::vector<std::string>> of(uint32_t frame, const std::string& id) const
	{
		std::vector<std::vector<std::string>> out;
		for (const auto& r : rows)
			if (r.size() > 3 && r[1] == std::to_string(frame) && r[3] == id)
				out.push_back(r);
		return out;
	}
	size_t frame_rows(uint32_t frame) const
	{
		size_t n = 0;
		for (const auto& r : rows)
			n += r.size() > 1 && r[1] == std::to_string(frame);
		return n;
	}
};

Csv csv_of(const TestRecorder& r)
{
	Csv c;
	r.write_csv([&](const char* data, size_t size) { c.text.append(data, size); });
	size_t at = c.text.find('\n');
	while (at != std::string::npos && at + 1 < c.text.size())
	{
		const size_t end = c.text.find('\n', at + 1);
		c.rows.push_back(fields_of(c.text.substr(at + 1, end - at - 1)));
		at = end;
	}
	return c;
}

uint64_t num(const std::vector<std::string>& row, size_t column) { return std::stoull(row.at(column)); }

// Columns: capture_start_qpc, frame, frame_start_qpc, binding_id, binding, update_attempts, update_run, update_host_only,
// overflow, update_attempts_main.
enum Column : size_t
{
	CaptureStart,
	Frame,
	FrameStart,
	Id,
	Binding,
	Attempts,
	Run,
	HostOnly,
	Overflow,
	Main
};

void update(TestRecorder& r, ThreadLane& lane, const char* binding, BinderAction a)
{
	const Mark m = r.attempt(lane, binding, kUpdate);
	r.decided(m, a);
}
} // namespace

TEST(binder_trace_counts_each_binding_by_name_per_frame)
{
	auto r = std::make_unique<TestRecorder>();
	ThreadLane lane;
	r->prepare_capture();
	r->begin_frame(kCapture, kCapture);
	CHECK(r->on());
	for (int i = 0; i < 3; ++i)
		update(*r, lane, "bind_stalker.bind", BinderAction::Run);
	update(*r, lane, "bind_camp.bind", BinderAction::Run);
	r->end_frame(7);
	CHECK(!r->on());
	const Csv c = csv_of(*r);
	CHECK(c.text.rfind(kCsvHeader, 0) == 0);
	REQUIRE(c.of(7, "-1").size() == 1);
	const auto total = c.of(7, "-1")[0];
	CHECK_EQ(num(total, CaptureStart), kCapture);
	CHECK_EQ(num(total, FrameStart), kCapture);
	CHECK_EQ(num(total, Attempts), uint64_t(4));
	CHECK_EQ(num(total, Run), uint64_t(4));
	CHECK_EQ(num(total, Overflow), uint64_t(0));
	REQUIRE(c.of(7, "1").size() == 1);
	CHECK_EQ(c.of(7, "1")[0][Binding], std::string("bind_stalker.bind"));
	CHECK_EQ(num(c.of(7, "1")[0], Attempts), uint64_t(3));
	REQUIRE(c.of(7, "2").size() == 1);
	CHECK_EQ(c.of(7, "2")[0][Binding], std::string("bind_camp.bind"));
	CHECK_EQ(num(c.of(7, "2")[0], Attempts), uint64_t(1));
	CHECK_EQ(c.frame_rows(7), size_t(3));
}

TEST(binder_trace_same_name_at_another_address_is_one_binding)
{
	auto r = std::make_unique<TestRecorder>();
	ThreadLane lane;
	const std::string first = "bind_physic_object.bind";
	const std::string second = first; // another buffer, the same text
	REQUIRE(first.c_str() != second.c_str());
	r->prepare_capture();
	r->begin_frame(kCapture, kCapture);
	update(*r, lane, first.c_str(), BinderAction::Run);
	update(*r, lane, second.c_str(), BinderAction::Run);
	r->end_frame(1);
	const Csv c = csv_of(*r);
	REQUIRE(c.of(1, "1").size() == 1);
	CHECK_EQ(num(c.of(1, "1")[0], Attempts), uint64_t(2));
	CHECK(c.of(1, "2").empty());
}

TEST(binder_trace_empty_and_missing_bindings_share_the_empty_row)
{
	auto r = std::make_unique<TestRecorder>();
	ThreadLane lane;
	r->prepare_capture();
	r->begin_frame(kCapture, kCapture);
	update(*r, lane, nullptr, BinderAction::Run);
	update(*r, lane, "", BinderAction::Run);
	update(*r, lane, "bind_crow.bind", BinderAction::Run);
	r->end_frame(2);
	const Csv c = csv_of(*r);
	REQUIRE(c.of(2, "0").size() == 1);
	CHECK_EQ(c.of(2, "0")[0][Binding], std::string());
	CHECK_EQ(num(c.of(2, "0")[0], Attempts), uint64_t(2));
	REQUIRE(c.of(2, "1").size() == 1);
	CHECK_EQ(c.of(2, "1")[0][Binding], std::string("bind_crow.bind"));
	CHECK_EQ(num(c.of(2, "-1")[0], Attempts), uint64_t(3));
}

TEST(binder_trace_colliding_hashes_keep_names_apart)
{
	auto b = std::make_unique<Bindings>();
	const uint32_t last = kSlots - 1; // the probe wraps to the first slot
	CHECK_EQ(b->add(last, "a.bind", 6), uint16_t(1));
	CHECK_EQ(b->add(last, "b.bind", 6), uint16_t(2));
	CHECK_EQ(b->add(last, "a.bind", 6), uint16_t(1)); // known: the same id
	CHECK_EQ(b->find(last, "a.bind", 6), uint16_t(1));
	CHECK_EQ(b->find(last, "b.bind", 6), uint16_t(2));
	CHECK_EQ(b->find(last, "c.bind", 6), uint16_t(0));
	CHECK_EQ(b->find(last + kSlots, "a.bind", 6), uint16_t(0)); // the same slot, another hash
	CHECK_EQ(std::string(b->name(2)), std::string("b.bind"));
	b->clear();
	CHECK_EQ(b->find(last, "a.bind", 6), uint16_t(0));
	CHECK_EQ(b->count(), uint16_t(0));
}

TEST(binder_trace_full_table_keeps_the_totals_in_overflow)
{
	auto b = std::make_unique<Bindings>();
	for (uint16_t i = 0; i < kMaxBindings; ++i)
	{
		const std::string name = "b" + std::to_string(i);
		CHECK_EQ(b->add(coop::fnv1a32(name), name.c_str(), name.size()), uint16_t(i + 1));
	}
	CHECK_EQ(b->add(coop::fnv1a32("late"), "late", 4), kOverflowCell);
	CHECK_EQ(b->find(coop::fnv1a32("late"), "late", 4), uint16_t(0));
	const std::string long_name(kNameMax, 'x');
	auto fresh = std::make_unique<Bindings>();
	CHECK_EQ(fresh->add(coop::fnv1a32(long_name), long_name.c_str(), long_name.size()), kOverflowCell);

	// Through the recorder: the frame keeps every decision, the bindings past the table only in its overflow.
	auto r = std::make_unique<TestRecorder>();
	ThreadLane lane;
	r->prepare_capture();
	r->begin_frame(kCapture, kCapture);
	for (uint16_t i = 0; i < kMaxBindings + 3; ++i)
		update(*r, lane, ("b" + std::to_string(i)).c_str(), i % 2 ? BinderAction::HostOnly : BinderAction::Run);
	update(*r, lane, long_name.c_str(), BinderAction::Run);
	r->end_frame(3);
	const Csv c = csv_of(*r);
	const auto total = c.of(3, "-1").at(0);
	CHECK_EQ(num(total, Attempts), uint64_t(kMaxBindings + 4));
	CHECK_EQ(num(total, Overflow), uint64_t(4));
	CHECK_EQ(c.frame_rows(3), size_t(kMaxBindings + 1));
}

TEST(binder_trace_counts_update_only)
{
	CHECK(coop::routes::kBinderMethodNames[kUpdate] == "update");
	auto r = std::make_unique<TestRecorder>();
	ThreadLane lane;
	r->prepare_capture();
	r->begin_frame(kCapture, kCapture);
	for (size_t m = 0; m < coop::routes::kBinderMethodCount; ++m)
		r->decided(r->attempt(lane, "bind_heli.bind", m), BinderAction::Run);
	r->end_frame(4);
	const Csv c = csv_of(*r);
	CHECK_EQ(num(c.of(4, "-1").at(0), Attempts), uint64_t(1));
	CHECK_EQ(num(c.of(4, "1").at(0), Attempts), uint64_t(1));
}

TEST(binder_trace_run_and_host_only_are_separate)
{
	auto r = std::make_unique<TestRecorder>();
	ThreadLane lane;
	r->prepare_capture();
	r->begin_frame(kCapture, kCapture);
	update(*r, lane, "bind_camp.bind", BinderAction::HostOnly);
	update(*r, lane, "bind_camp.bind", BinderAction::HostOnly);
	update(*r, lane, "bind_camp.bind", BinderAction::Run);
	update(*r, lane, "bind_stalker.bind", BinderAction::Run);
	r->end_frame(5);
	const Csv c = csv_of(*r);
	const auto camp = c.of(5, "1").at(0);
	CHECK_EQ(num(camp, Attempts), uint64_t(3));
	CHECK_EQ(num(camp, Run), uint64_t(1));
	CHECK_EQ(num(camp, HostOnly), uint64_t(2));
	const auto total = c.of(5, "-1").at(0);
	CHECK_EQ(num(total, Run), uint64_t(2));
	CHECK_EQ(num(total, HostOnly), uint64_t(2));
	CHECK_EQ(num(total, Attempts), num(total, Run) + num(total, HostOnly));
	// an attempt whose decision never came stays an attempt only: the invariant shows it
	r->begin_frame(kCapture, kCapture + 10);
	(void)r->attempt(lane, "bind_camp.bind", kUpdate);
	r->end_frame(6);
	const auto open = csv_of(*r).of(6, "-1").at(0);
	CHECK_EQ(num(open, Attempts), uint64_t(1));
	CHECK_EQ(num(open, Run) + num(open, HostOnly), uint64_t(0));
}

TEST(binder_trace_rows_and_overflow_sum_to_the_decisions)
{
	// More rows than a capture keeps: the frames past the store keep their totals, their rows go to the overflow.
	auto r = std::make_unique<TestRecorder>();
	ThreadLane lane;
	constexpr uint32_t kBindingsPerFrame = kRowsPerFrame + 1;
	std::vector<std::string> names;
	for (uint32_t i = 0; i < kBindingsPerFrame; ++i)
		names.push_back("bind_" + std::to_string(i) + ".bind");
	uint64_t decisions = 0;
	r->prepare_capture();
	for (uint32_t f = 0; f < kFrames; ++f)
	{
		r->begin_frame(kCapture, kCapture + f);
		for (const std::string& n : names)
			update(*r, lane, n.c_str(), f % 3 ? BinderAction::Run : BinderAction::HostOnly);
		decisions += names.size();
		r->end_frame(f + 1);
	}
	const Csv c = csv_of(*r);
	uint64_t listed = 0, overflow = 0, total = 0, frames = 0;
	for (const auto& row : c.rows)
	{
		if (row[Id] == "-1")
		{
			++frames;
			total += num(row, Attempts);
			overflow += num(row, Overflow);
			CHECK_EQ(num(row, Attempts), num(row, Run) + num(row, HostOnly));
		}
		else
			listed += num(row, Attempts);
	}
	CHECK_EQ(frames, uint64_t(kFrames));
	CHECK_EQ(total, decisions);
	CHECK(overflow > 0);
	CHECK_EQ(listed + overflow, decisions);
	CHECK_EQ(c.rows.size(), size_t(kFrames) + kRows);
	// a frame past the capture is not counted, and the next capture starts empty
	r->begin_frame(kCapture, kCapture + kFrames);
	CHECK(!r->on());
	CHECK_EQ(r->frames_lost(), uint32_t(1));
}

TEST(binder_trace_new_frame_and_new_capture_start_empty)
{
	auto r = std::make_unique<TestRecorder>();
	ThreadLane lane;
	r->prepare_capture();
	r->begin_frame(kCapture, kCapture);
	update(*r, lane, "bind_camp.bind", BinderAction::Run);
	r->end_frame(10);
	r->begin_frame(kCapture, kCapture + 5); // a frame with no update: a total row of zeros
	r->end_frame(12);
	Csv c = csv_of(*r);
	CHECK_EQ(num(c.of(12, "-1").at(0), Attempts), uint64_t(0));
	CHECK_EQ(num(c.of(12, "-1").at(0), FrameStart), kCapture + 5);
	CHECK_EQ(c.frame_rows(12), size_t(1));
	CHECK_EQ(c.frame_rows(11), size_t(0)); // a frame not sampled has no row at all

	r->release();
	CHECK(csv_of(*r).rows.empty());
	r->prepare_capture();
	r->begin_frame(kCapture + 100, kCapture + 100); // another capture: new ids, no rows of the old one
	update(*r, lane, "bind_stalker.bind", BinderAction::Run);
	r->end_frame(20);
	c = csv_of(*r);
	CHECK_EQ(r->capture_start(), kCapture + 100);
	CHECK_EQ(c.rows.size(), size_t(2));
	CHECK_EQ(c.of(20, "1").at(0)[Binding], std::string("bind_stalker.bind"));
	CHECK_EQ(num(c.of(20, "1").at(0), CaptureStart), kCapture + 100);
	CHECK(c.of(10, "-1").empty());
}

TEST(binder_trace_threads_merge_without_loss)
{
	auto r = std::make_unique<TestRecorder>();
	ThreadLane owner;
	constexpr int kWorkers = kLanes + 2; // two past the lanes: their counts go to the overflow
	constexpr int kEach = 5000;
	r->prepare_capture();
	r->begin_frame(kCapture, kCapture);
	for (int i = 0; i < kEach; ++i)
		update(*r, owner, "bind_stalker.bind", BinderAction::Run);
	std::vector<std::thread> workers;
	std::atomic<int> started{0};
	for (int w = 0; w < kWorkers; ++w)
		workers.emplace_back([&, w] {
			thread_local ThreadLane lane;
			++started;
			while (started.load() < kWorkers)
				std::this_thread::yield();
			for (int i = 0; i < kEach; ++i)
				update(*r, lane, w % 2 ? "bind_camp.bind" : "bind_stalker.bind",
					i % 2 ? BinderAction::HostOnly : BinderAction::Run);
		});
	for (std::thread& t : workers)
		t.join();
	r->end_frame(30);
	const Csv c = csv_of(*r);
	const auto total = c.of(30, "-1").at(0);
	CHECK_EQ(num(total, Attempts), uint64_t(kEach) * (kWorkers + 1));
	CHECK_EQ(num(total, Attempts), num(total, Run) + num(total, HostOnly));
	CHECK_EQ(num(total, Main), uint64_t(kEach));
	CHECK_EQ(num(total, Overflow), uint64_t(kEach) * (kWorkers + 1 - kLanes)); // lane 0 is the owner's
	uint64_t listed = 0;
	for (const auto& row : c.rows)
		if (row[Id] != "-1")
			listed += num(row, Attempts);
	CHECK_EQ(listed + num(total, Overflow), num(total, Attempts));
	CHECK_EQ(num(c.of(30, "1").at(0), Main), uint64_t(kEach));

	// the next frame: lanes are claimed again, the owner's lane is still 0
	r->begin_frame(kCapture, kCapture + 1);
	std::thread([&] {
		ThreadLane lane;
		update(*r, lane, "bind_camp.bind", BinderAction::Run);
	}).join();
	update(*r, owner, "bind_camp.bind", BinderAction::Run);
	r->end_frame(31);
	const auto next = csv_of(*r).of(31, "-1").at(0);
	CHECK_EQ(num(next, Attempts), uint64_t(2));
	CHECK_EQ(num(next, Main), uint64_t(1));
	CHECK_EQ(num(next, Overflow), uint64_t(0));
}

TEST(binder_trace_off_adds_no_binding_and_no_count)
{
	auto r = std::make_unique<TestRecorder>();
	ThreadLane lane;
	CHECK(!r->on());
	update(*r, lane, "bind_camp.bind", BinderAction::Run); // before any frame
	r->prepare_capture();
	r->begin_frame(kCapture, kCapture);
	r->end_frame(1);
	update(*r, lane, "bind_stalker.bind", BinderAction::HostOnly); // between frames (a GPU drain, an unsampled frame)
	r->begin_frame(kCapture, kCapture + 1);
	update(*r, lane, "bind_heli.bind", BinderAction::Run);
	r->end_frame(2);
	const Csv c = csv_of(*r);
	CHECK_EQ(num(c.of(1, "-1").at(0), Attempts), uint64_t(0));
	CHECK_EQ(c.frame_rows(1), size_t(1));
	REQUIRE(c.of(2, "1").size() == 1); // the first binding of the capture is the one counted in a frame
	CHECK_EQ(c.of(2, "1")[0][Binding], std::string("bind_heli.bind"));
	CHECK_EQ(c.rows.size(), size_t(3));
}

TEST(binder_trace_csv_quotes_names_and_says_the_capture)
{
	auto r = std::make_unique<TestRecorder>();
	ThreadLane lane;
	r->prepare_capture();
	r->begin_frame(kCapture, kCapture + 3);
	update(*r, lane, "odd,\"name\".bind", BinderAction::Run);
	r->end_frame(40);
	const Csv c = csv_of(*r);
	CHECK(c.text.find("\"odd,\"\"name\"\".bind\"") != std::string::npos);
	const auto row = c.of(40, "1").at(0);
	CHECK_EQ(row.size(), size_t(10));
	CHECK_EQ(row[Binding], std::string("odd,\"name\".bind"));
	CHECK_EQ(num(row, FrameStart), kCapture + 3);
	CHECK_EQ(r->capture_start(), kCapture);
}

TEST(binder_trace_threads_registering_the_last_binding_all_find_it)
{
	// The table holds kMaxBindings - 1 bindings; several threads ask for the last one at once. Whoever adds it, the others find it:
	// none of them counts it as past the table.
	auto r = std::make_unique<TestRecorder>();
	ThreadLane owner;
	constexpr int kThreads = kLanes - 1;
	constexpr int kRounds = 100; // the unguarded table lost the binding in about one round of eight
	std::vector<std::string> names;
	for (uint16_t i = 0; i + 1 < kMaxBindings; ++i)
		names.push_back("bind_" + std::to_string(i) + ".bind");
	uint64_t overflow = 0;
	for (int round = 0; round < kRounds; ++round)
	{
		r->prepare_capture();
		r->begin_frame(kCapture + uint64_t(round) * kFrames, kCapture + uint64_t(round) * kFrames); // a new capture each round
		for (const std::string& n : names)
			update(*r, owner, n.c_str(), BinderAction::Run);
		std::atomic<int> ready{0};
		std::vector<std::thread> threads;
		for (int t = 0; t < kThreads; ++t)
			threads.emplace_back([&] {
				ThreadLane lane;
				++ready;
				while (ready.load() < kThreads)
				{
				}
				update(*r, lane, "bind_last.bind", BinderAction::Run);
			});
		for (std::thread& t : threads)
			t.join();
		r->end_frame(uint32_t(round + 1));
		const Csv c = csv_of(*r);
		overflow += num(c.of(uint32_t(round + 1), "-1").at(0), Overflow);
		const auto last = c.of(uint32_t(round + 1), std::to_string(kMaxBindings));
		CHECK(last.size() == 1 && num(last.at(0), Attempts) == uint64_t(kThreads));
	}
	CHECK_EQ(overflow, uint64_t(0));
}

TEST(binder_trace_says_what_detail_the_capture_lost)
{
	auto r = std::make_unique<TestRecorder>();
	ThreadLane lane;
	r->prepare_capture();
	r->begin_frame(kCapture, kCapture);
	update(*r, lane, "bind_camp.bind", BinderAction::Run);
	r->end_frame(50);
	CHECK_EQ(r->overflow(), uint64_t(0));
	r->begin_frame(kCapture, kCapture + 1);
	const std::string long_name(kNameMax, 'x'); // kNameMax bytes: already too long for a row
	update(*r, lane, long_name.c_str(), BinderAction::Run);
	update(*r, lane, long_name.c_str(), BinderAction::HostOnly);
	r->end_frame(57);
	r->begin_frame(kCapture, kCapture + 2);
	update(*r, lane, long_name.c_str(), BinderAction::Run);
	r->end_frame(60);
	CHECK_EQ(r->overflow(), uint64_t(3));
	CHECK_EQ(r->first_overflow_frame(), uint32_t(57));
	r->release();
	CHECK_EQ(r->overflow(), uint64_t(0));
}
