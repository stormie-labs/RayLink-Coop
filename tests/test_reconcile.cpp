// Anomaly Coop unit tests: a client catches up by itself (parity audit 2026-10-31, D1-D3, D5, F1-F3, F5).
// The host sends a digest of its roster of entities one bucket at a time; a client that differs twice in a row asks for
// the rows of that bucket and asks for a repair of each entity that differs. Every repair is a command of the host (an
// existing, idempotent world message to that client): the client never decides what the world is.
#include "test_util.h"

#include "coop_item_tags.h"
#include "coop_limits.h"
#include "coop_local_link.h" // R32 W5: the host player's link does not take a digest
#include "coop_protocol.h"
#include "coop_reconcile.h"
#include "coop_rules.h"
#include "srv/coop_scope.h"
#include "coop_world_gate.h"

#include <algorithm>
#include <filesystem>
#include <fstream>
#include <iterator>
#include <map>
#include <string>
#include <vector>

using namespace coop;
using namespace coop::reconcile;

namespace
{
// anomaly-coop/<rel>, the project root above this source file (tests\ -> ..), without '\r' (a checkout may have CRLF)
std::string project_file(const std::string& rel)
{
	std::string here = __FILE__;
	const size_t slash = here.find_last_of("\\/");
	here.resize(slash == std::string::npos ? 0 : slash);
	std::ifstream f(here + "/../" + rel, std::ios::binary);
	std::string text((std::istreambuf_iterator<char>(f)), std::istreambuf_iterator<char>());
	text.erase(std::remove(text.begin(), text.end(), '\r'), text.end());
	return text;
}

std::string game_source(const char* name) { return project_file(std::string("engine/src/xrGame/coop/") + name); }

// Every .cpp of the engine's co-op directory, in a stable order: a definition is found by its signature wherever it lives.
std::string entities_source()
{
	std::string here = __FILE__;
	here.resize(here.find_last_of("\\/") == std::string::npos ? 0 : here.find_last_of("\\/"));
	std::vector<std::string> files;
	for (const auto& f : std::filesystem::recursive_directory_iterator(here + "/../engine/src/xrGame/coop"))
		if (f.is_regular_file() && f.path().extension() == ".cpp") // definitions: a header's declaration would be found first
			files.push_back(std::filesystem::relative(f.path(), here + "/..").generic_string());
	std::sort(files.begin(), files.end());
	std::string all;
	for (const std::string& rel : files)
		all += project_file(rel) + "\n";
	return all;
}

// The text from `from` to the first `to` after it; "" if `from` is missing.
std::string between(const std::string& src, const std::string& from, const std::string& to)
{
	const size_t at = src.find(from);
	if (at == std::string::npos)
		return std::string();
	const size_t end = src.find(to, at + from.size());
	return src.substr(at, end == std::string::npos ? std::string::npos : end - at);
}

constexpr size_t npos = std::string::npos;

Row row(uint16_t id, uint16_t parent = xfer::kNoParent, bool online = false, bool alive = true, uint16_t kind = 7,
    uint32_t state = 0)
{
	Row r;
	r.id = id;
	r.parent = parent;
	r.online = online;
	r.alive = alive;
	r.kind = kind;
	r.state = state;
	return r;
}

bool same_hash(const std::vector<Row>& a, const std::vector<Row>& b)
{
	return hash_bucket(1, a) == hash_bucket(1, b);
}

uint8_t what_of(const std::vector<Action>& actions, uint16_t id)
{
	for (const Action& a : actions)
		if (a.id == id)
			return a.what;
	return 0;
}

struct ItemView
{
	bool has_cond = false;
	uint16_t cond = 0;
	bool has_box = false;
	uint16_t box = 0;
	bool has_addons = false;
	uint8_t addons = 0;
	bool has_main = false;
	uint16_t main_count = 0;
	uint8_t main_type = 0;
	bool has_uses = false;
	uint8_t uses = 0;
};
} // namespace

TEST(reconcile_a_full_round_of_buckets_takes_ten_seconds)
{
	static_assert(xfer::kBuckets == 32u, "the same 32 buckets as a level hash");
	static_assert(kStepMs * xfer::kBuckets <= kCycleMs, "a round fits its time");
	static_assert(kStepMs >= 250u, "a bucket at a time: the walk of a world never lands in one frame");
}

TEST(reconcile_hash_sees_every_field_of_a_row)
{
	const std::vector<Row> base = {row(32), row(64, 32, false, true, 9, 5), row(96, xfer::kNoParent, true)};
	CHECK(same_hash(base, base));
	std::vector<Row> other = base;
	other[1].parent = 96;
	CHECK(!same_hash(base, other));
	other = base;
	other[2].online = false;
	CHECK(!same_hash(base, other));
	other = base;
	other[1].alive = false;
	CHECK(!same_hash(base, other));
	other = base;
	other[0].kind = 8;
	CHECK(!same_hash(base, other));
	other = base;
	other[1].state = 6;
	CHECK(!same_hash(base, other));
	other = base;
	other.pop_back();
	CHECK(!same_hash(base, other));
}

TEST(reconcile_hash_does_not_depend_on_the_order)
{
	const std::vector<Row> a = {row(32), row(64), row(96)};
	const std::vector<Row> b = {row(96), row(32), row(64)};
	CHECK(same_hash(a, b));
}

TEST(reconcile_hash_keeps_the_bucket_and_the_count)
{
	const BucketHash h = hash_bucket(17, {row(17), row(49)});
	CHECK_EQ(h.bucket, uint8_t(17));
	CHECK_EQ(h.n, uint16_t(2));
}

TEST(reconcile_hash_round_trip)
{
	BucketHash h;
	h.bucket = 31;
	h.n = 1234;
	h.sum = 0xDEADBEEFu;
	Writer w(16);
	write(w, h);
	Reader r(w.ptr(), w.size());
	BucketHash back;
	CHECK(read(r, back));
	CHECK(back == h);
}

TEST(reconcile_hash_refuses_a_bucket_that_does_not_exist)
{
	Writer w(16);
	w.u8(32);
	w.u16(1);
	w.u32(1);
	Reader r(w.ptr(), w.size());
	BucketHash back;
	CHECK(!read(r, back));
}

TEST(reconcile_roster_round_trip)
{
	std::vector<Row> rows = {row(33, 65, true, false, 99, 0xCAFEF00Du), row(65)};
	Writer w(64);
	write_roster(w, 1, rows);
	CHECK_EQ(w.size(), size_t(3) + 2 * kRowBytes);
	Reader r(w.ptr(), w.size());
	uint8_t bucket = 0;
	std::vector<Row> back;
	CHECK(read_roster(r, bucket, back));
	CHECK_EQ(bucket, uint8_t(1));
	CHECK_EQ(back.size(), size_t(2));
	CHECK_EQ(back[0].id, uint16_t(33));
	CHECK_EQ(back[0].parent, uint16_t(65));
	CHECK(back[0].online);
	CHECK(!back[0].alive);
	CHECK_EQ(back[0].kind, uint16_t(99));
	CHECK_EQ(back[0].state, 0xCAFEF00Du);
	CHECK(back[1].alive);
}

TEST(reconcile_roster_refuses_a_truncated_or_impossible_list)
{
	Writer w(64);
	write_roster(w, 1, {row(33), row(65)});
	Reader cut(w.ptr(), w.size() - 1);
	uint8_t bucket = 0;
	std::vector<Row> back;
	CHECK(!read_roster(cut, bucket, back));

	Writer big(8);
	big.u8(1);
	big.u16(uint16_t(kMaxRows + 1));
	Reader r(big.ptr(), big.size());
	CHECK(!read_roster(r, bucket, back));

	Writer bad(8);
	bad.u8(32);
	bad.u16(0);
	Reader rb(bad.ptr(), bad.size());
	CHECK(!read_roster(rb, bucket, back));
}

TEST(reconcile_a_handler_that_misses_an_entity_gets_no_switch)
{
	// client_on_switch asks when the entity is missing: an answer with a switch would ask again for as long as its id
	// is taken here, once per round trip
	CHECK(!(kAskMissing & Switch));
	CHECK(kAskMissing & Spawn);
	CHECK(kAskMissing & Died);
}

TEST(reconcile_diff_equal_rosters_need_nothing)
{
	const std::vector<Row> rows = {row(1), row(33, 1), row(65, xfer::kNoParent, true, false, 3, 4)};
	CHECK(diff(rows, rows).empty());
}

TEST(reconcile_diff_asks_for_what_is_missing_and_for_what_should_be_gone)
{
	const std::vector<Action> a = diff({row(1), row(33)}, {row(33), row(65)});
	CHECK_EQ(a.size(), size_t(2));
	CHECK_EQ(what_of(a, 1), uint8_t(Spawn));
	CHECK_EQ(what_of(a, 65), uint8_t(Gone));
}

TEST(reconcile_diff_a_holder_comes_before_what_it_holds)
{
	const std::vector<Action> a = diff({row(1, 33), row(33)}, {});
	CHECK_EQ(a.size(), size_t(2));
	CHECK_EQ(a[0].id, uint16_t(33)); // free
	CHECK_EQ(a[1].id, uint16_t(1)); // held
}

TEST(reconcile_diff_parent)
{
	CHECK_EQ(what_of(diff({row(1, 33)}, {row(1, 65)}), 1), uint8_t(Parent));
	CHECK_EQ(what_of(diff({row(1)}, {row(1, 65)}), 1), uint8_t(Parent));
}

TEST(reconcile_diff_online_counts_for_free_objects_only)
{
	CHECK_EQ(what_of(diff({row(1, xfer::kNoParent, true)}, {row(1)}), 1), uint8_t(Switch));
	CHECK_EQ(what_of(diff({row(1)}, {row(1, xfer::kNoParent, true)}), 1), uint8_t(Switch));
	// A child goes with its holder; the host's flag of a child is its holder's state there
	CHECK(diff({row(1, 33, true)}, {row(1, 33, false)}).empty());
}

TEST(reconcile_diff_death)
{
	CHECK_EQ(what_of(diff({row(1, xfer::kNoParent, true, false)}, {row(1, xfer::kNoParent, true, true)}), 1),
	    uint8_t(Died));
	// A body here of something that lives on the host: another creature under the same id. Death cannot be undone: replaced
	CHECK_EQ(what_of(diff({row(1, xfer::kNoParent, true, true)}, {row(1, xfer::kNoParent, true, false)}), 1),
	    uint8_t(Replace));
}

TEST(reconcile_diff_another_section_under_the_same_id_is_replaced)
{
	CHECK_EQ(what_of(diff({row(1, xfer::kNoParent, false, true, 5)}, {row(1, xfer::kNoParent, false, true, 6)}), 1),
	    uint8_t(Replace));
}

TEST(reconcile_diff_state)
{
	CHECK_EQ(what_of(diff({row(1, xfer::kNoParent, false, true, 7, 1)}, {row(1, xfer::kNoParent, false, true, 7, 2)}), 1),
	    uint8_t(State));
}

TEST(reconcile_diff_combines_what_differs)
{
	const uint8_t what = what_of(diff({row(1, 33, false, false, 7, 1)}, {row(1, 65, false, true, 7, 2)}), 1);
	CHECK_EQ(what, uint8_t(Parent | Died | State));
}

TEST(reconcile_a_first_difference_may_be_in_flight)
{
	Watch w;
	CHECK(!w.on_hash(3, false, 1000));
	CHECK(w.on_hash(3, false, 11000)); // still there a round later
}

TEST(reconcile_a_match_clears_the_streak)
{
	Watch w;
	CHECK(!w.on_hash(3, false, 1000));
	CHECK(!w.on_hash(3, true, 11000));
	CHECK(!w.on_hash(3, false, 21000));
	CHECK(w.on_hash(3, false, 31000));
}

TEST(reconcile_buckets_are_watched_one_by_one)
{
	Watch w;
	CHECK(!w.on_hash(3, false, 1000));
	CHECK(!w.on_hash(4, false, 1300));
	CHECK(w.on_hash(3, false, 11000));
	CHECK(w.on_hash(4, false, 11300));
}

TEST(reconcile_a_difference_that_stays_is_asked_ever_less_often)
{
	Watch w;
	uint64_t t = 1000;
	w.on_hash(3, false, t);
	t += kCycleMs;
	CHECK(w.on_hash(3, false, t));
	std::vector<uint64_t> asked;
	for (int i = 0; i < 200; ++i)
	{
		t += kCycleMs;
		if (w.on_hash(3, false, t))
			asked.push_back(t);
	}
	CHECK(asked.size() >= 3);
	CHECK(asked.size() <= 10); // 2000 s: 20, 40, 80, 160, 320, 320...
	const uint64_t last_gap = asked[asked.size() - 1] - asked[asked.size() - 2];
	CHECK(last_gap <= kMaxWaitMs + kCycleMs);
	CHECK(last_gap >= kMaxWaitMs);
}

TEST(reconcile_a_repair_is_not_repeated_at_once)
{
	Watch w;
	CHECK(w.allow(33, 1000));
	CHECK(!w.allow(33, 1000 + kRepairWaitMs - 1));
	CHECK(w.allow(33, 1000 + kRepairWaitMs));
	// the wait doubles
	CHECK(!w.allow(33, 1000 + kRepairWaitMs + kRepairWaitMs));
	CHECK(w.allow(33, 1000 + kRepairWaitMs + 2 * kRepairWaitMs));
}

TEST(reconcile_a_match_forgets_the_repairs_of_its_bucket)
{
	Watch w;
	CHECK(w.allow(33, 1000)); // bucket 1
	CHECK(w.allow(34, 1000)); // bucket 2
	w.on_hash(1, true, 2000);
	CHECK(w.allow(33, 2000));
	CHECK(!w.allow(34, 2000));
}

TEST(reconcile_the_list_of_repairs_is_bounded)
{
	Watch w;
	for (uint32_t i = 0; i < kMaxRepairs; ++i)
		CHECK(w.allow(uint16_t(i), 1000));
	CHECK(!w.allow(uint16_t(kMaxRepairs), 1000));
}

TEST(reconcile_a_full_list_of_repairs_makes_room_for_a_new_one)
{
	Watch w;
	for (uint32_t i = 0; i < kMaxRepairs; ++i)
		CHECK(w.allow(uint16_t(i), 1000));
	CHECK(w.allow(uint16_t(kMaxRepairs), 1000 + kRepairWaitMs));
	CHECK_EQ(w.repairing(), size_t(kMaxRepairs));
}

TEST(reconcile_queue_merges_repairs_of_one_entity)
{
	Queue q;
	q.push(33, Parent);
	q.push(65, Spawn);
	q.push(33, State);
	CHECK_EQ(q.size(), size_t(2));
	Action a;
	CHECK(q.pop(a));
	CHECK_EQ(a.id, uint16_t(33));
	CHECK_EQ(a.what, uint8_t(Parent | State));
	CHECK(q.pop(a));
	CHECK_EQ(a.id, uint16_t(65));
	CHECK(!q.pop(a));
}

TEST(reconcile_queue_is_bounded)
{
	Queue q;
	for (uint32_t i = 0; i < kMaxQueued + 10; ++i)
		q.push(uint16_t(i), Spawn);
	CHECK_EQ(q.size(), size_t(kMaxQueued));
	CHECK_EQ(q.refused(), uint64_t(10));
}

TEST(reconcile_retry_of_a_taken_id)
{
	Retry r;
	r.add(40, 1000);
	std::vector<uint16_t> due;
	r.due(1000 + kRetryGapMs - 1, due);
	CHECK(due.empty());
	r.due(1000 + kRetryGapMs, due);
	CHECK_EQ(due.size(), size_t(1));
	due.clear();
	r.due(1000 + kRetryGapMs, due);
	CHECK(due.empty()); // the next one waits its gap
	r.done(40);
	r.due(1000 + 2 * kRetryGapMs, due);
	CHECK(due.empty());
}

TEST(reconcile_retry_ends)
{
	Retry r;
	r.add(40, 1000);
	std::vector<uint16_t> due;
	uint32_t asked = 0;
	for (uint64_t t = 1000; t < 1000 + 3 * kRetryForMs; t += 500)
	{
		due.clear();
		r.due(t, due);
		asked += uint32_t(due.size());
	}
	CHECK_EQ(asked, kRetryForMs / kRetryGapMs);
	CHECK_EQ(r.size(), size_t(0));
}

TEST(reconcile_retry_a_second_skip_does_not_extend_it)
{
	Retry r;
	r.add(40, 1000);
	r.add(40, 1000 + kRetryForMs);
	std::vector<uint16_t> due;
	r.due(1000 + kRetryForMs + 1, due);
	CHECK_EQ(r.size(), size_t(0));
}

TEST(reconcile_kind_of_a_section)
{
	CHECK(kind_of("wpn_ak74") != 0);
	CHECK_EQ(kind_of("wpn_ak74"), kind_of("wpn_ak74"));
	CHECK(kind_of("wpn_ak74") != kind_of("wpn_ak74u"));
	CHECK(kind_of("") != 0); // 0 is a player's character: never compared
}

TEST(reconcile_traits_digest)
{
	CHECK_EQ(traits_digest(1, 2, 3), traits_digest(1, 2, 3));
	CHECK(traits_digest(1, 2, 3) != traits_digest(2, 2, 3));
	CHECK(traits_digest(1, 2, 3) != traits_digest(1, 3, 3));
	CHECK(traits_digest(1, 2, 3) != traits_digest(1, 2, 4));
	CHECK(traits_digest(0, 0, 0) != 0);
}

TEST(reconcile_traits_round_trip)
{
	TraitsMsg m;
	m.object = 4321;
	m.community = 7;
	m.rank = 3500;
	m.reputation = -250;
	Writer w(16);
	write(w, m);
	Reader r(w.ptr(), w.size());
	TraitsMsg back;
	CHECK(read(r, back));
	CHECK_EQ(back.object, uint16_t(4321));
	CHECK_EQ(back.community, 7);
	CHECK_EQ(back.rank, 3500);
	CHECK_EQ(back.reputation, -250);
}

TEST(reconcile_squad_digest_is_a_set)
{
	CHECK_EQ(members_digest({1, 2, 3}), members_digest({3, 1, 2}));
	CHECK(members_digest({1, 2, 3}) != members_digest({1, 2}));
	CHECK(members_digest({}) != 0);
}

TEST(reconcile_squad_round_trip_and_limit)
{
	SquadMsg m;
	m.squad = 900;
	m.members = {901, 902};
	Writer w(16);
	write(w, m);
	Reader r(w.ptr(), w.size());
	SquadMsg back;
	CHECK(read(r, back));
	CHECK_EQ(back.squad, uint16_t(900));
	CHECK_EQ(back.members.size(), size_t(2));
	CHECK_EQ(back.members[1], uint16_t(902));

	Writer big(8);
	big.u16(900);
	big.u16(uint16_t(SquadMsg::kMaxMembers + 1));
	Reader rb(big.ptr(), big.size());
	CHECK(!read(rb, back));
}

TEST(reconcile_item_digest_sees_the_state_of_an_item)
{
	ItemView a;
	a.has_cond = true;
	a.cond = 40000;
	a.has_box = true;
	a.box = 30;
	ItemView b = a;
	CHECK_EQ(itemtags::state_digest(a, false), itemtags::state_digest(b, false));
	b.box = 29;
	CHECK(itemtags::state_digest(a, false) != itemtags::state_digest(b, false));
	b = a;
	b.cond = 20000;
	CHECK(itemtags::state_digest(a, false) != itemtags::state_digest(b, false));
	b = a;
	b.has_main = true;
	b.main_count = 3;
	CHECK(itemtags::state_digest(a, false) != itemtags::state_digest(b, false));
	b = a;
	b.has_addons = true;
	b.addons = 2;
	CHECK(itemtags::state_digest(a, false) != itemtags::state_digest(b, false));
}

TEST(reconcile_item_digest_portions_count_only_where_both_can_see_them)
{
	ItemView a;
	a.has_cond = true;
	a.cond = 40000;
	a.has_uses = true;
	a.uses = 2;
	ItemView b = a;
	b.uses = 3;
	CHECK(itemtags::state_digest(a, true) != itemtags::state_digest(b, true));
	CHECK_EQ(itemtags::state_digest(a, false), itemtags::state_digest(b, false));
	ItemView c = a;
	c.has_uses = false; // an offline copy holds no portions
	CHECK_EQ(itemtags::state_digest(a, false), itemtags::state_digest(c, false));
}

TEST(reconcile_item_digest_ignores_a_drift_below_its_step)
{
	ItemView a;
	a.has_cond = true;
	a.cond = 40000;
	ItemView b = a;
	b.cond = 40001;
	CHECK_EQ(itemtags::state_digest(a, false), itemtags::state_digest(b, false));
}

namespace
{
// Two machines' rosters and the whole exchange between them, without the engine: the host's digests a bucket at a time,
// the client's Watch, the rows, diff, the Queue at a rate, and a repair that sets the client's row to the host's.
struct Exchange
{
	std::map<uint16_t, Row> host, client;
	Watch watch;
	Queue queue;
	uint64_t now = 1000;
	uint32_t rosters = 0, repairs = 0;
	bool frozen_id = false; // an entity whose repair never takes
	uint16_t stuck = 0;

	std::vector<Row> rows_of(const std::map<uint16_t, Row>& world, uint8_t bucket) const
	{
		std::vector<Row> out;
		for (const auto& it : world)
			if (xfer::bucket_of(it.first) == bucket)
				out.push_back(it.second);
		return out;
	}
	void apply(const Action& a)
	{
		++repairs;
		if (frozen_id && a.id == stuck)
			return;
		const auto found = host.find(a.id);
		if (found == host.end())
			client.erase(a.id);
		else
			client[a.id] = found->second;
	}
	void round()
	{
		for (uint32_t b = 0; b < xfer::kBuckets; ++b)
		{
			now += kStepMs;
			const uint8_t bucket = uint8_t(b);
			const bool same = hash_bucket(bucket, rows_of(host, bucket)) == hash_bucket(bucket, rows_of(client, bucket));
			if (watch.on_hash(bucket, same, now))
			{
				++rosters;
				for (const Action& a : diff(rows_of(host, bucket), rows_of(client, bucket)))
					if (watch.allow(a.id, now))
						queue.push(a.id, a.what);
			}
			Action a;
			for (int i = 0; i < 8 && queue.pop(a); ++i)
				apply(a);
		}
	}
	bool equal() const
	{
		for (uint32_t b = 0; b < xfer::kBuckets; ++b)
			if (!(hash_bucket(uint8_t(b), rows_of(host, uint8_t(b))) == hash_bucket(uint8_t(b), rows_of(client, uint8_t(b)))))
				return false;
		return true;
	}
};

Exchange a_world()
{
	Exchange x;
	for (uint16_t id = 100; id < 400; ++id)
		x.host[id] = row(id, id % 3 ? xfer::kNoParent : uint16_t(100), id % 3 && id % 2 == 0, true, uint16_t(id % 5 + 1), id % 7);
	x.client = x.host;
	return x;
}
} // namespace

TEST(reconcile_equal_worlds_cost_digests_only)
{
	Exchange x = a_world();
	x.round();
	x.round();
	CHECK_EQ(x.rosters, 0u);
	CHECK_EQ(x.repairs, 0u);
}

TEST(reconcile_a_client_that_missed_things_heals_by_itself)
{
	Exchange x = a_world();
	x.client.erase(150); // a spawn lost
	x.client[9999] = row(9999); // a destroy lost
	x.client[200].parent = 300; // a move lost
	x.client[202].online = !x.client[202].online; // a switch lost
	x.host[203].alive = false; // a death lost
	x.client[204].state = 77; // an item's state nobody sent
	CHECK(!x.equal());
	x.round();
	CHECK(!x.equal()); // the first round only notes it: it may be in flight
	CHECK_EQ(x.rosters, 0u);
	x.round();
	CHECK(x.equal());
	CHECK(x.rosters <= 6u); // the buckets that differed, no others
	CHECK_EQ(x.repairs, 6u);
	x.round();
	CHECK_EQ(x.repairs, 6u); // healed: quiet again
}

TEST(reconcile_a_change_in_flight_costs_nothing)
{
	Exchange x = a_world();
	x.client[150].parent = 300;
	x.round(); // the difference is seen
	x.client[150] = x.host[150]; // the host's own message arrives
	x.round();
	CHECK_EQ(x.rosters, 0u);
	CHECK_EQ(x.repairs, 0u);
}

TEST(reconcile_what_cannot_heal_stays_cheap)
{
	Exchange x = a_world();
	x.frozen_id = true;
	x.stuck = 150;
	x.client[150].state = 77;
	for (int i = 0; i < 60; ++i) // ten minutes
		x.round();
	CHECK(x.rosters <= 7u); // 20 s, 40, 80, 160, 320
	CHECK(x.repairs <= 7u);
}

TEST(reconcile_new_messages_are_in_every_table)
{
	CHECK_EQ(std::string(msg_name(Msg::EntityHash)), std::string("EntityHash"));
	CHECK_EQ(std::string(msg_name(Msg::EntityRoster)), std::string("EntityRoster"));
	CHECK_EQ(std::string(msg_name(Msg::EntityResync)), std::string("EntityResync"));
	CHECK_EQ(std::string(msg_name(Msg::EntityTraits)), std::string("EntityTraits"));
	CHECK_EQ(std::string(msg_name(Msg::EntitySquad)), std::string("EntitySquad"));
	CHECK(msg_sender(Msg::EntityHash) == MsgSender::HostOnly);
	CHECK(msg_sender(Msg::EntityRoster) == MsgSender::HostOnly);
	CHECK(msg_sender(Msg::EntityTraits) == MsgSender::HostOnly);
	CHECK(msg_sender(Msg::EntitySquad) == MsgSender::HostOnly);
	CHECK(msg_sender(Msg::EntityResync) == MsgSender::ClientOnly);
	// a digest comes again in 10 s, the answers of a world that is gone are void
	CHECK(wgate::need_of(Msg::EntityHash) == wgate::Need::Drop);
	CHECK(wgate::need_of(Msg::EntityRoster) == wgate::Need::Drop);
	CHECK(wgate::need_of(Msg::EntityResync) == wgate::Need::Drop);
	CHECK(wgate::need_of(Msg::EntityTraits) == wgate::Need::Drop);
	CHECK(wgate::need_of(Msg::EntitySquad) == wgate::Need::Drop);
	CHECK(rules::live_only(Msg::EntityHash));
	CHECK(rules::live_only(Msg::EntityRoster));
	CHECK(rules::live_only(Msg::EntityTraits));
	CHECK(rules::live_only(Msg::EntitySquad));
	CHECK(limits::client_rule(Msg::EntityResync) != nullptr);
}

TEST(reconcile_a_request_of_a_client_stays_cheap)
{
	const limits::RateRule* rule = limits::client_rule(Msg::EntityResync);
	CHECK(rule != nullptr);
	// the whole world at the worst, a bucket per round each: 32 in a row, then a few a second
	CHECK(rule->burst >= xfer::kBuckets);
	CHECK(rule->refill_ms >= 100u);
}

TEST(reconcile_host_runs_after_the_events_went_out)
{
	const std::string src = game_source("coop_sync.cpp");
	const std::string body = between(src, "kFrame[] = {", "};"); // the frame pass of the module table
	// a row is {gate, step, timed part} (xrCoop/coop_frame_costs.h)
	const size_t events = body.find("&events::frame,");
	const size_t reconcile = body.find("&entities::reconcile_frame,");
	CHECK(events != npos);
	CHECK(reconcile != npos);
	CHECK(events < reconcile); // a hash counts what the frame's flush has told the clients
}

TEST(reconcile_host_answers_a_repair_with_its_world_messages)
{
	const std::string src = entities_source();
	const std::string body = between(src, "void host_on_entity_request(PeerId from, Reader& r)", "\n}\n");
	const std::string copy = between(src, "bool host_answer_copy(", "\n}\n");
	CHECK(copy.find("Msg::EntityDestroy") != npos); // a removal or a replacement, naming the asker's copy
	CHECK(copy.find("send_subtree(from, e, ticket)") != npos); // R32 W5: the EntitySpawn with what is below it
	CHECK(body.find("host_answer_copy(from, id, what, birth, e)") != npos);
	const auto send = between(src, "bool host_send_spawn_to(PeerId to, CSE_ALifeDynamicObject* e, const lifetime::Ticket& ticket)", "\n}\n");
	CHECK(send.find("Msg::EntitySpawn") != npos);
	CHECK(send.find("write_spawn(w, e, spawn, update, ticket)") < send.find("Msg::EntitySpawn"));
	CHECK(body.find("write_switch") != npos);
	CHECK(body.find("events::host_send_parent") != npos);
	CHECK(body.find("events::host_send_death") != npos);
	CHECK(body.find("items::host_send_state") != npos);
	CHECK(body.find("Msg::EntityTraits") != npos);
	CHECK(body.find("Msg::EntitySquad") != npos);
}

TEST(reconcile_a_client_never_gives_up_its_own_waiting_create)
{
	const std::string src = entities_source();
	const std::string body = between(src, "void client_on_roster(", "\n}\n");
	CHECK(body.find("requests::client_lease_waiting") != npos);
	CHECK(body.find("events::client_parent_pending") != npos);
}

TEST(reconcile_expired_death_is_counted_and_asked_again_once)
{
	const std::string src = game_source("coop_events.cpp");
	const std::string body = between(src, "void client_step_deaths()", "void client_on_entity_parent");
	CHECK(body.find("deaths_expired") != npos);
	const size_t once = body.find("g_death_asked.insert");
	const size_t ask = body.find("Msg::StateDumpRequest");
	CHECK(once != npos); // the answer brings an EntityDied: asked every time, a creature that cannot be made here never ends
	CHECK(ask != npos);
	CHECK(once < ask);
}

TEST(reconcile_a_member_is_switched_with_its_squad)
{
	const std::string src = entities_source();
	const std::string body = between(src, "void host_on_entity_request(PeerId from, Reader& r)", "\n}\n");
	const size_t squad = body.find("m->m_group_id");
	const size_t send = body.find("write_switch(w, who,");
	CHECK(squad != npos); // client_on_switch takes a switch of its own as "it left its squad"
	CHECK(send != npos);
	CHECK(squad < send);
}

TEST(reconcile_an_entity_here_but_off_our_roster_is_not_spawned)
{
	const std::string src = entities_source();
	const std::string body = between(src, "void client_on_roster(", "\n}\n");
	CHECK(body.find("reconcile::State | reconcile::Switch") != npos); // a squad emptied here is redundant: no row of ours
}

TEST(reconcile_a_squad_is_judged_before_its_list_changes)
{
	const std::string src = entities_source();
	const std::string body = between(src, "void client_on_squad(", "\n}\n");
	const size_t bound = body.find("const bool bound");
	const size_t leaving = body.find("unregister_member");
	CHECK(bound != npos);
	CHECK(leaving != npos);
	CHECK(bound < leaving);
	CHECK(body.find("!g->squad_members().empty()") != npos);
}

TEST(reconcile_the_engine_queue_is_as_patient_as_the_inbox)
{
	const std::string src = game_source("coop_script.cpp");
	const std::string engine = between(src, "void deliver_engine()", "bool ok = false;");
	CHECK(engine.find("limits::event_stale") != npos);
	CHECK(engine.find("g_lost_events") != npos);
}

TEST(reconcile_a_window_follows_its_own_container_only)
{
	const std::string src = game_source("coop_trade_views.cpp");
	const std::string body = between(src, "void client_on_item_state(u16 holder)", "\n}\n");
	CHECK(body.find("g_view.id == holder") != npos);
}

TEST(reconcile_a_repair_to_free_keeps_the_hosts_position)
{
	const std::string src = game_source("coop_events.cpp");
	const std::string body = between(src, "void host_send_parent(PeerId to, CSE_Abstract* e)", "\n}\n");
	CHECK(body.find("e->ID_Parent == kNoId ? 1 : 0") != npos);
}

TEST(reconcile_a_parent_timeout_asks_for_item_and_holder)
{
	const std::string src = game_source("coop_events.cpp");
	const std::string body = between(src, "void client_step_parents()", "bool step_death");
	CHECK(body.find("t.extended") != npos);
	CHECK(body.find("kExtendMs") != npos);
}

TEST(reconcile_a_skipped_spawn_is_tried_again)
{
	const std::string src = entities_source();
	const std::string body = between(src, "void client_on_spawn(PeerId, Reader& r)", "void client_on_destroy");
	size_t adds = 0;
	for (size_t at = body.find("g_id_retry.add"); at != npos; at = body.find("g_id_retry.add", at + 1))
		++adds;
	// deferred initial metadata, another object's game object still going (R32 W3 Replace), a local object, or a reserved
	// generator id
	CHECK_EQ(adds, size_t(4));
	const std::string staged = between(body, "!requests::stage_clone_initial", "g_id_retry.done");
	CHECK(staged.find("g_id_retry.add") != npos);
	CHECK(body.find("g_id_retry.done") != npos);
}

TEST(reconcile_a_body_at_rest_is_not_lost_to_a_failed_capture)
{
	const std::string src = game_source("coop_objects.cpp");
	const std::string body = between(src, "else if (it != g_host_bodies.end() && it->second.moving)", "rests.add(w);");
	const size_t capture = body.find("capture(sh, poses)");
	const size_t still = body.find("moving = false");
	CHECK(capture != npos);
	CHECK(still != npos);
	CHECK(capture < still);
}

// ---------------------------------------------------------------- R32 W3 receive, W5 repair (temp/r30/design/R32-final.md §1, §6)

// npc-cleanup F5: the same id, another section -> Replace, at once (a Coop client too: Core); the same section is a repeat.
TEST(reconcile_r32_same_id_another_section_is_replaced_at_its_spawn)
{
	CHECK(spawn_of_known(kind_of("wpn_ak74"), kind_of("wpn_ak74"), false) == Known::Repeat); // P6: a repeat is harmless
	CHECK(spawn_of_known(kind_of("wpn_ak74"), kind_of("medkit"), false) == Known::Replace); // another object under the id now
	CHECK(spawn_of_known(0, kind_of("stalker"), false) == Known::Repeat); // a player's character here: its section is not the host's
	CHECK(spawn_of_known(kind_of("actor"), 0, false) == Known::Repeat);
	// the rule of the roster's rows is the same: another kind is Replace there too
	CHECK(compare(row(5, xfer::kNoParent, false, true, kind_of("medkit")), row(5, xfer::kNoParent, false, true, kind_of("wpn_ak74"))) ==
	    Replace);
}

TEST(reconcile_r32_client_on_spawn_compares_the_section_of_a_known_id)
{
	const std::string src = entities_source();
	const std::string body = between(src, "void client_on_spawn(PeerId, Reader& r)", "void client_on_destroy");
	const size_t section = body.find("spawn.r_stringZ(section);");
	const size_t known = body.find("ai().alife().objects().object(id, true)");
	const size_t rule = body.find("reconcile::spawn_of_known(kind_here, reconcile::kind_of(section), writing::writes(id))");
	const size_t remove = body.find("client_remove(id);");
	const size_t create = body.find("F_entity_Create(section)");
	CHECK(section != npos && known != npos && rule != npos && remove != npos && create != npos);
	CHECK(section < rule); // the section is read before the "already have it" look
	CHECK(rule < remove);
	CHECK(remove < create); // replaced: the world's object is made in the same call when its id is free
	CHECK(body.find("world::is_player_character(known)") != npos); // kind 0: never replaced
	// the copy's object goes the way an EntityDestroy takes it
	const std::string destroy = between(src, "void client_on_destroy(PeerId, Reader& r)", "\n}\n");
	CHECK(destroy.find("client_apply_mirror_remove(id);") != npos);
	const std::string apply = between(src, "void client_apply_mirror_remove(u16 id)", "\n}\n");
	CHECK(apply.find("client_remove(id);") != npos);
}

// npc-alife F4: a squad from the wire is whole when every listed id is here.
TEST(reconcile_r32_a_squad_is_whole_when_every_listed_member_is_here)
{
	std::vector<uint16_t> here = {10, 11};
	const auto is_here = [&here](uint16_t id) { return std::find(here.begin(), here.end(), id) != here.end(); };
	CHECK(!squad_whole(std::vector<uint16_t>{}, is_here)); // an empty squad has nobody to put in a smart
	CHECK(!squad_whole(std::vector<uint16_t>{10, 11, 12}, is_here)); // its last member is still on the way
	here.push_back(12);
	CHECK(squad_whole(std::vector<uint16_t>{10, 11, 12}, is_here)); // its spawn made it whole
}

TEST(reconcile_r32_a_squad_made_whole_raises_coop_squad_complete_once)
{
	const std::string src = entities_source();
	const std::string whole = between(src, "void squads_made_whole(const CSE_ALifeDynamicObject* e)", "\n}\n");
	CHECK(whole.find("reconcile::squad_whole(") != npos);
	CHECK(whole.find("script::queue_callback(\"coop_squad_complete\"") != npos);
	CHECK(whole.find("!listed->second") != npos); // a squad from the wire: its members are ids, a bound squad is whole already
	// verify-D finding 4: only where its smart is written (the process that leads the squad's map apart from its world)
	CHECK(whole.find("if (!squad_complete_here(g))") != npos);
	const std::string spawn = between(src, "void client_on_spawn(PeerId, Reader& r)", "void client_on_destroy");
	const size_t registered = spawn.find("alife_rw().register_object(e, true);");
	const size_t raised = spawn.find("if (mode().level())\n\t\tsquads_made_whole(e);");
	const std::string repeat = between(spawn, "case reconcile::Known::Repeat:", "case reconcile::Known::Keep:");
	CHECK(registered != npos && raised != npos);
	CHECK(registered < raised); // after it is here
	CHECK(repeat.find("return;", repeat.find("g_id_retry.done(id_host);")) != npos);
	CHECK(repeat.find("squads_made_whole(") == npos);
}

// W5: the world answers a squad with its members and a holder with its children.
TEST(reconcile_r32_a_spawn_answer_brings_the_members_and_the_children)
{
	const std::string src = entities_source();
	const std::string request = between(src, "bool host_answer_copy(", "\n}\n");
	CHECK(request.find("|| send_subtree(from, e, ticket)") != npos); // nothing else goes when the spawn could not be written, as before
	const std::string subtree = between(src, "bool send_subtree(PeerId to, CSE_ALifeDynamicObject* root, const lifetime::Ticket& ticket)", "\n}\n");
	CHECK(subtree.find("host_send_spawn_to(to, root, ticket)") != npos); // the holder first: client_on_spawn needs it
	const std::string below = between(src, "void send_below(PeerId to, const CSE_ALifeDynamicObject* e, u32 depth, const lifetime::Ticket& ticket)", "\n}\n");
	CHECK(below.find("squad_members()") != npos);
	CHECK(below.find("e->children") != npos);
	CHECK(below.find("depth") != npos); // bounded as root_of
}

TEST(reconcile_r32_a_listed_member_that_is_missing_is_asked_for)
{
	const std::string src = entities_source();
	const std::string body = between(src, "void client_on_squad(", "\n}\n");
	const size_t missing = body.find("if (!c)");
	const size_t ask = body.find("g_rc_repairs.push(member_host, reconcile::kAskMissing);");
	CHECK(missing != npos && ask != npos);
	CHECK(missing < ask);
	CHECK(body.find("g_rc_watch.allow(member_host") != npos); // asked again ever less often, as a repair of the roster
}

// W5.1: every copy of a world repairs towards its writer: a client, and a map server for what its world writes (the Core's client
// part runs on every live client; mode().reconcile_world() is the mode's own extra).
TEST(reconcile_r32_a_map_server_repairs_only_what_it_does_not_write)
{
	const std::string src = entities_source();
	const std::string frame = between(src, "void reconcile_frame()", "\n}\n");
	const size_t host = frame.find("host_reconcile();");
	const size_t client = frame.find("if (mgr().is_live_client())\n\t\tclient_reconcile();");
	const size_t extra = frame.find("mode().reconcile_world();");
	CHECK(host != npos && client != npos && extra != npos);
	CHECK(frame.find("else if (mgr().is_live_client())") == npos); // a map server is a host of its level and a client of its world
	const std::string roster = between(src, "void client_on_roster(", "\n}\n");
	const size_t own = roster.find("if (writing::writes(id))");
	const size_t queued = roster.find("g_rc_repairs.push(a.id, what, ");
	CHECK(own != npos && queued != npos);
	CHECK(own < queued);
}

// W5.1: the world's digest reaches its map servers (bridge_takes(EntityHash), WP1): the mode's links, as StoryHash does.
TEST(reconcile_r32_the_digest_reaches_the_links_too)
{
	const std::string src = entities_source();
	const std::string host = between(src, "void host_reconcile()", "\n}\n");
	const size_t players = host.find("net::host_send(p.id, Msg::EntityHash, w);");
	const size_t links = host.find("mode().deliver_links(Msg::EntityHash, links, Lane::Reliable);");
	CHECK(players != npos && links != npos);
	CHECK(players < links);
	// Coop: the host player's link does not take it (it is no link message), nothing reaches him
	CHECK(!link_enabled(Msg::EntityHash));
}

// ---------------------------------------------------------------- R32 WP5 fix round (the verify-D findings)

// Finding 2: a holder change that did not finish in time (D5) asks for the item and its holder. An EntitySpawn answer is a whole
// subtree now (a player's character: all he carries), so Spawn is asked only for an id this copy lacks: for what is here it would be a
// burst of repeats (a client's own character, his whole inventory) and no repair.
TEST(reconcile_r32_a_stalled_move_asks_spawn_only_for_what_is_missing)
{
	CHECK_EQ(stalled_ask(true), uint8_t(Parent | State)); // here: its holder and its state
	CHECK_EQ(stalled_ask(false), uint8_t(Spawn | Parent | State | Gone)); // missing: ask for its spawn or destruction
	const std::string src = entities_source();
	const std::string body = between(src, "void client_step_parents()", "\n}\n");
	// the repair goes through the one request writer, which names the copy a Gone is about (kCopyNow)
	CHECK(body.find("client_ask_entity(join::to_host(id), reconcile::stalled_ask(world::server_entity(id) != nullptr));") != npos);
	CHECK(between(src, "void client_ask_entity(u16 id_host, u8 what, u64 birth)", "\n}\n").find("write_ask(") != npos);
	CHECK(body.find("w.u8(reconcile::Spawn | reconcile::Parent | reconcile::State);") == npos);
}

// REP-RECON (#804): either destroy message cancels pending work even if the entity never arrived.
TEST(reconcile_destroy_forgets_pending_parent_and_death)
{
	const std::string entities = entities_source();
	const std::string destroy = between(entities, "void client_on_destroy(PeerId, Reader& r)", "\n}\n");
	CHECK(destroy.find("client_apply_mirror_remove(id);") != npos);
	const std::string apply = between(entities, "void client_apply_mirror_remove(u16 id)", "\n}\n");
	const size_t forget = apply.find("events::client_forget(id);");
	const size_t remove = apply.find("client_remove(id);");
	CHECK(forget != npos && remove != npos && forget < remove);

	const std::string events = game_source("coop_events.cpp");
	const std::string body = between(events, "void client_forget(u16 local_id)\n{", "\n}\n");
	CHECK(body.find("g_parent_targets.erase(local_id);") != npos);
	CHECK(body.find("g_death_targets.erase(local_id);") != npos);
}

TEST(reconcile_local_destroy_forgets_pending_work_before_looking_for_the_object)
{
	const std::string src = game_source("coop_events.cpp");
	const std::string handler = between(src, "void client_on_entity_local(PeerId, Reader& r)", "\n}\n");
	const std::string destroy = between(handler, "if (op == 1)", "if (op != 0)");
	const size_t forget = destroy.find("client_forget(id);");
	const size_t find = destroy.find("world::object_here(id)");
	CHECK(forget != npos && find != npos && forget < find);
}

TEST(reconcile_gone_checks_for_live_non_alife_entities_before_replying_with_destroy)
{
	const std::string src = entities_source();
	const std::string handler = between(src, "bool host_answer_copy(", "\n}\n");
	const std::string missing = between(handler, "if (!e)", "\n\t}\n");
	CHECK(missing.find("(what & reconcile::Gone) && !world::server_entity(id)") != npos);
	CHECK(missing.find("send_destroy();") != npos);
	const std::string live = between(handler, "what &= reconcile::Spawn", "// R32 W5:");
	CHECK(live.find("if (what & reconcile::Replace)\n\t\tsend_destroy();") != npos);
}

TEST(reconcile_parent_timeout_marks_an_error_only_when_the_item_exists)
{
	const std::string src = game_source("coop_events.cpp");
	const std::string handler = between(src, "void client_step_parents()", "\n}\n");
	const std::string timeout = between(handler, "++g_c.parent_timeouts;", "// RL-UGYE-3WGE:");
	CHECK(timeout.find("const bool item_here = world::server_entity(item) != nullptr;") != npos);
	CHECK(timeout.find("::Msg(\"%s[coop] item %u [%s]: could not move it to %u in time\", item_here ? \"! \" : \"\",") != npos);
}

// Finding 3: a map server compares its world's digest. What is online on its map is its own (the world holds such an object offline:
// online_here is false there), and an online item's uses are read from its game object only (row_of: state_digest with_uses). Both
// made every bucket with anything online on the map differ for ever, and the repair of what the world writes backed off to one roster
// in 320 s. Both ends leave them out: the world's digest to its links and the map server's own rows are mapless.
TEST(reconcile_r32_mapless_rows_of_a_map_server_match_its_world)
{
	Row player; // a player's character: kind 0, online at both ends (row_of)
	player.id = 40;
	player.online = true;
	// the world: a squad the map server holds online there, a free item of the map, a player's character
	const std::vector<Row> world = {row(10, xfer::kNoParent, false), row(11, xfer::kNoParent, false, true, 9, 0x51), player};
	const std::vector<Row> map = {row(10, xfer::kNoParent, true), row(11, xfer::kNoParent, true, true, 9, 0x51), player};
	CHECK(!(hash_bucket(8, world) == hash_bucket(8, map))); // as built: never the same while anything is online there
	std::vector<Row> world_mapless, map_mapless;
	for (const Row& r : world)
		world_mapless.push_back(mapless(r));
	for (const Row& r : map)
		map_mapless.push_back(mapless(r));
	CHECK(hash_bucket(8, world_mapless) == hash_bucket(8, map_mapless));
	CHECK(diff(world_mapless, map_mapless).empty()); // and its roster asks no switch of what the map server has online
	CHECK(mapless(player).online); // a player's character stays as row_of makes it
	// a real difference still shows: a death the world has and the map server has not heard of
	std::vector<Row> dead = world_mapless;
	dead[0].alive = false;
	CHECK(!(hash_bucket(8, dead) == hash_bucket(8, map_mapless)));
	// the Watch never asks for a bucket that is the same
	Watch watch;
	for (uint64_t t = 0; t < 100000; t += kCycleMs)
		CHECK(!watch.on_hash(8, hash_bucket(8, world_mapless) == hash_bucket(8, map_mapless), t));
}

TEST(reconcile_r32_the_links_get_the_mapless_digest_and_a_map_server_compares_it)
{
	const std::string src = entities_source();
	// the mapless row: no online flag, an item's state without the uses only its game object shows
	const std::string mapless_row =
	    between(src, "reconcile::Row mapless_row(CSE_ALifeDynamicObject* e, const reconcile::Row& here)", "\n}\n");
	CHECK(mapless_row.find("reconcile::mapless(here)") != npos);
	CHECK(mapless_row.find("items::state_digest(e, false)") != npos);
	const std::string collect = between(src,
	    "void collect_rows(", "\n}\n");
	CHECK(collect.find("mapless->push_back(mapless_row(e, r));") != npos);
	// the world: its players get today's digest, its links the mapless one
	const std::string host = between(src, "void host_reconcile()", "\n}\n");
	CHECK(host.find("collect_rows(bucket, rows, &mapless);") != npos);
	CHECK(host.find("reconcile::write(w, reconcile::hash_bucket(bucket, rows));") != npos);
	CHECK(host.find("reconcile::write(links, reconcile::hash_bucket(bucket, mapless));") != npos);
	// a copy with a map of its own compares the mapless view, its roster too; a mirror compares every fact as before
	const std::string hash = between(src, "void client_on_hash(PeerId, Reader& r)", "\n}\n");
	CHECK(hash.find("const bool own_map = mode().leads_level();") != npos);
	CHECK(hash.find("reconcile::hash_bucket(host.bucket, own_map ? mapless : rows) == host") != npos);
	const std::string roster = between(src, "void client_on_roster(PeerId, Reader& r)", "\n}\n");
	const size_t own = roster.find("const bool own_map = mode().leads_level();");
	const size_t host_rows = roster.find("h = reconcile::mapless(h);");
	const size_t diffed = roster.find("reconcile::diff(host, own_map ? mapless : local)");
	CHECK(own != npos && host_rows != npos && diffed != npos);
	CHECK(own < host_rows && host_rows < diffed);
}

// Finding 4: coop_squad_complete makes the srv Lua put a squad in its smart (a write to the smart). Only the process that writes the
// smart raises it: the one that leads the squad's map apart from its world (Mode::level(): a map server), for a squad on that map. The
// world server takes a map server's squads whole from its journal and runs no level logic; a map server hears of squads of every map.
TEST(reconcile_r32_coop_squad_complete_only_where_the_squads_map_is_led)
{
	constexpr uint16_t kMine = 3, kOther = 4;
	CHECK(squad_complete_here(true, kMine, kMine)); // a map server, a squad of its map
	CHECK(!squad_complete_here(true, kOther, kMine)); // a squad of another map: that map's server writes its smart
	CHECK(!squad_complete_here(false, kMine, kMine)); // no level side: the world server, the co-op host and client, a server player
	CHECK(!squad_complete_here(true, kNoEcho, kNoEcho)); // no level known (no game vertex, a level not up): nobody's map
	const std::string src = entities_source();
	const std::string here = between(src, "bool squad_complete_here(const CSE_ALifeOnlineOfflineGroup& g)", "\n}\n");
	CHECK(here.find("mode().level() != nullptr") != npos);
	CHECK(here.find("levels::level_of_vertex(g.m_tGraphID)") != npos);
	CHECK(here.find("levels::my_level()") != npos);
}

// Finding 6: on a repeated spawn the item's state and the decider's versions travel together. An offline copy takes both into its
// entity; a game object here keeps its own state, so it takes no versions either (they would claim a write it has not applied, and
// the decider's push of that write would be dropped as known); the writer keeps its own.
TEST(reconcile_r32_a_repeat_takes_state_and_versions_only_into_an_offline_copy)
{
	CHECK(repeat_takes_state(false, false)); // a copy, offline here: the entity takes the writer's state and versions
	CHECK(!repeat_takes_state(false, true)); // a copy with a game object: its own state stands, no versions without it
	CHECK(!repeat_takes_state(true, false)); // the writer's own object
	CHECK(!repeat_takes_state(true, true));
	const std::string src = entities_source();
	const std::string body = between(src, "void client_on_spawn(PeerId, Reader& r)", "void client_on_destroy");
	CHECK(body.find("reconcile::repeat_takes_state(writing::writes(id), world::object_here(id) != nullptr)") != npos);
}

// Finding 7: another kind under an id this process writes is the world's word on an object this process released and made again (the
// echo of its own spawn from before, an answer to an old ask): the writer's object stands, the stale spawn goes nowhere. A copy that
// does not write the id takes the writer's object (Replace) as before; a mirror writes nothing.
TEST(reconcile_r32_a_stale_spawn_never_replaces_the_writers_own_object)
{
	CHECK(spawn_of_known(kind_of("wpn_ak74"), kind_of("medkit"), true) == Known::Keep);
	CHECK(spawn_of_known(kind_of("wpn_ak74"), kind_of("wpn_ak74"), true) == Known::Repeat);
	CHECK(spawn_of_known(0, kind_of("medkit"), true) == Known::Repeat);
	const std::string src = entities_source();
	const std::string body = between(src, "void client_on_spawn(PeerId, Reader& r)", "void client_on_destroy");
	const size_t keep = body.find("case reconcile::Known::Keep:");
	const size_t remove = body.find("client_remove(id);");
	CHECK(keep != npos && remove != npos);
	CHECK(keep < remove);
	CHECK(between(body, "case reconcile::Known::Keep:", "case reconcile::Known::Replace:").find("return;") != npos);
}

// A map server's repair of an item row its world writes is answered with the world's ItemState on the map server's link to its world.
// That answer is the writer's word, taken as a copy takes it; it is no player's report: taken as one (host_on_state) it was refused
// "no character" with an error line (peer 0, the world, has no character on a map server). An item the map server has come to write
// meanwhile keeps its own state; an ammo spawn on that link is nobody's.
TEST(reconcile_a_map_servers_item_repair_is_taken_as_its_copy_not_as_a_players_report)
{
	CHECK(link_state_mirrors(true, false)); // the world's item: the map server's copy takes it
	CHECK(!link_state_mirrors(true, true)); // the map server's own by now: its state stands
	CHECK(!link_state_mirrors(false, false)); // an ammo spawn on the link: no player's
	CHECK(!link_state_mirrors(false, true));
	const std::string items = game_source("coop_items.cpp");
	// the link's handler is its own: a deciding process never takes the link's ItemState as a player's report
	CHECK(items.find("void install_client(Endpoint& e) { e.on(Msg::ItemState, &on_link_item_state); }") != npos);
	const std::string link = between(items, "void on_link_item_state(PeerId from, Reader& r)", "\n}\n");
	CHECK(link.find("on_link_item_state_deciding(r, op)") != npos);
	// a process that decides nothing (a player's game, in both modes) is the host's client as before
	CHECK(link.find("if (!mode().decides_here())\n\t{\n\t\ton_item_state(from, r);\n\t\treturn;") != npos);
	CHECK(link.find("host_on_state") == npos);
	const std::string deciding = between(items, "void on_link_item_state_deciding(Reader& r, Op op)", "\n}\n");
	CHECK(deciding.find("reconcile::link_state_mirrors(op == Op::State, writes_here)") != npos);
	CHECK(deciding.find("writing::writes(id)") != npos);
	CHECK(deciding.find("client_on_state(r)") != npos);
	CHECK(deciding.find("host_on_state") == npos);
	// the world answers a State repair of an item with that ItemState (the message the map server's link now takes)
	CHECK(between(entities_source(), "void host_on_entity_request(PeerId from, Reader& r)", "\nvoid on_peer_left")
	          .find("items::host_send_state(from, id)") != npos);
}

TEST(reconcile_missing_body_recovery_receives_only_current_positive_snapshots)
{
	const auto body = between(game_source("coop_snapshots.cpp"), "void client_on_snapshot(", "\n}\n");
	const auto stale = body.find("continue; // latest wins");
	const auto repair = body.find("spawn_commit::repair_mirror(");
	CHECK(stale != npos && repair != npos && stale < repair);
	const auto last_track_write = body.find("t.samples.pop_front();");
	CHECK(last_track_write != npos && last_track_write < repair);
	const auto health = body.find("const bool alive = s.health > 0.f;", stale);
	const auto live = body.find("if (alive)", last_track_write);
	const auto lookup = body.find("obj = world::object_here(id);", live);
	const auto missing = body.find("if (!obj)", lookup);
	CHECK(health < last_track_write && missing < repair);
	const auto present = body.find("else", repair);
	CHECK(body.find("schedule_motion(obj, t);", present) != npos);
}

TEST(reconcile_mirror_body_receipts_are_drained_in_the_existing_frame)
{
	const auto body = between(game_source("coop_entities.cpp"), "void frame()", "\n}\n");
	const auto mirror = body.find("if (is_mirror() && world_up())");
	const auto drain = body.find("spawn_commit::frame();", mirror);
	const auto authority = body.find("if (mode().decides_here())");
	CHECK(mirror != npos && drain != npos && mirror < drain && drain < authority);
}
