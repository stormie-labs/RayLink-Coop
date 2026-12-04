// Anomaly Coop unit tests: the list of creature-type objects an EntitySnapshot round walks (xrCoop/coop_puppet_index.h, PERF-3).
//
// Before PERF-3 a round walked every object of the level, Level().Objects o_get_by_iterator(0 .. o_count()-1), and wrote the
// objects that pass  smart_cast<CGameObject*>, !getDestroy(), remote::is_puppet_type, !world::is_player_proxy  in that order.
// The list must give the same objects in the same order on every round.
//
// The engine's object list (xrEngine/xr_object_list.cpp) is modelled operation by operation: the walk is objects_active, then
// objects_sleeping. Create puts a new object at the end of objects_sleeping; o_activate takes it out of objects_sleeping (an
// erase that keeps the others' order, o_remove) and puts it at the end of objects_active; o_sleep the other way; Destroy erases
// it from the one that holds it. Each of the three puts gives the object its order, object_order::put, as CObjectList does.
// The hooks: CLevel::g_sv_Spawn calls Create, then net_Spawn (CObject::net_Spawn activates the object), then on success
// coop::remote::on_net_spawn, which adds a puppet-type object; CGameObject::net_Destroy removes it, before Destroy erases it
// (the destroy queue, Unload, a failed net_Spawn). The class of an object decides is_puppet_type, so it never changes while
// the object lives; a re-spawned pointer (the object pool) has the same class.
#include "test_util.h"
#include "coop_puppet_index.h"

#include <algorithm>
#include <chrono>
#include <cstdint>
#include <cstdio>
#include <map>
#include <memory>
#include <random>
#include <set>
#include <vector>

using namespace coop;

namespace
{
struct Obj
{
	uint16_t id = 0xffff;
	bool puppet = false; // remote::is_puppet_type: the class decides it
	bool destroy = false; // getDestroy()
	uint64_t coop_o_order = 0; // CObject::coop_o_order
	bool in_list = false;
	bool queued = false;
};

void erase_one(std::vector<Obj*>& v, Obj* o)
{
	auto it = std::find(v.begin(), v.end(), o);
	REQUIRE(it != v.end());
	v.erase(it);
}

struct World
{
	std::vector<Obj*> active, sleeping, destroy_queue;
	uint64_t serial = 0;
	std::set<uint16_t> proxies; // world::is_player_proxy
	puppet_index::Index<Obj> index;

	// CObjectList::Create
	void create(Obj* o)
	{
		REQUIRE(!o->in_list);
		sleeping.push_back(o);
		object_order::put(o, serial, true);
		o->in_list = true;
	}
	// CObjectList::o_activate / o_sleep
	void activate(Obj* o)
	{
		erase_one(sleeping, o);
		active.push_back(o);
		object_order::put(o, serial, false);
	}
	void sleep(Obj* o)
	{
		erase_one(active, o);
		sleeping.push_back(o);
		object_order::put(o, serial, true);
	}
	bool is_active(const Obj* o) const { return std::find(active.begin(), active.end(), o) != active.end(); }
	// CObjectList::Destroy
	void destroy_in_list(Obj* o)
	{
		if (is_active(o))
			erase_one(active, o);
		else
			erase_one(sleeping, o);
		o->in_list = false;
	}
	// CGameObject::net_Destroy (the coop hook)
	void net_destroy(Obj* o)
	{
		if (o->puppet)
			index.remove(o);
	}

	// CLevel::g_sv_Spawn: Create, net_Spawn (which activates), the coop hook on success; on failure net_Destroy and Destroy.
	void spawn(Obj* o, uint16_t id, bool succeeds = true)
	{
		create(o);
		o->id = id;
		o->destroy = false;
		activate(o);
		if (!succeeds)
		{
			o->destroy = true;
			net_destroy(o);
			destroy_in_list(o);
			return;
		}
		if (o->puppet)
			index.add(o);
	}
	// CObject::setDestroy(true) and CObjectList::register_object_to_destroy
	void set_destroy(Obj* o)
	{
		REQUIRE(o->in_list && !o->destroy);
		o->destroy = true;
		o->queued = true;
		destroy_queue.push_back(o);
	}
	// CObjectList::ProcessDestroyQueueImpl: from the back, net_Destroy then Destroy
	void process_destroy_queue()
	{
		for (size_t i = destroy_queue.size(); i-- > 0;)
		{
			Obj* o = destroy_queue[i];
			net_destroy(o);
			destroy_in_list(o);
			o->queued = false;
		}
		destroy_queue.clear();
	}
	// CObjectList::Unload: setDestroy, net_Destroy, Destroy from the back of objects_sleeping, then of objects_active
	void unload()
	{
		process_destroy_queue();
		while (!sleeping.empty())
		{
			Obj* o = sleeping.back();
			o->destroy = true;
			net_destroy(o);
			destroy_in_list(o);
		}
		while (!active.empty())
		{
			Obj* o = active.back();
			o->destroy = true;
			net_destroy(o);
			destroy_in_list(o);
		}
	}

	bool written(const Obj* o) const { return !o->destroy && !proxies.count(o->id); }

	// The round before PERF-3: every object of the level, in its walk order, with the round's filter.
	std::vector<Obj*> scan() const
	{
		std::vector<Obj*> out;
		for (size_t i = 0, n = active.size() + sleeping.size(); i < n; ++i)
		{
			Obj* o = i < active.size() ? active[i] : sleeping[i - active.size()];
			if (o->puppet && written(o))
				out.push_back(o);
		}
		return out;
	}
	// The round with the list: its entries in the list's order, then the filters the round keeps (getDestroy, proxies).
	std::vector<Obj*> round()
	{
		std::vector<Obj*> out;
		for (const auto& e : index.ordered([](const Obj& o) { return o.coop_o_order; }))
			if (written(e.object))
				out.push_back(e.object);
		return out;
	}
	// Every puppet-type object of the level, destroyed or not: what the list must hold.
	std::vector<Obj*> listed_puppets() const
	{
		std::vector<Obj*> out;
		for (Obj* o : active)
			if (o->puppet)
				out.push_back(o);
		for (Obj* o : sleeping)
			if (o->puppet)
				out.push_back(o);
		return out;
	}
	std::vector<Obj*> index_objects()
	{
		std::vector<Obj*> out;
		for (const auto& e : index.ordered([](const Obj& o) { return o.coop_o_order; }))
			out.push_back(e.object);
		return out;
	}
};

std::vector<uint16_t> ids_of(const std::vector<Obj*>& v)
{
	std::vector<uint16_t> out;
	for (const Obj* o : v)
		out.push_back(o->id);
	return out;
}

void check_round(World& w, int line)
{
	const auto want = w.scan();
	const auto got = w.round();
	if (want != got)
	{
		std::string what = "round differs from the full walk at line " + std::to_string(line) + ": walk";
		for (uint16_t id : ids_of(want))
			what += " " + std::to_string(id);
		what += " / list";
		for (uint16_t id : ids_of(got))
			what += " " + std::to_string(id);
		::t::report_failure(__FILE__, line, what);
	}
	CHECK(w.index_objects() == w.listed_puppets());
}
} // namespace

TEST(puppet_index_order_rule_puts_active_before_sleeping)
{
	uint64_t serial = 0;
	const uint64_t s1 = object_order::place(serial, true);
	const uint64_t a1 = object_order::place(serial, false);
	const uint64_t s2 = object_order::place(serial, true);
	const uint64_t a2 = object_order::place(serial, false);
	CHECK(a1 < a2); // later at the end of objects_active: later in the walk
	CHECK(s1 < s2);
	CHECK(a2 < s1); // all of objects_active before objects_sleeping
	CHECK((s1 & object_order::kSleeping) != 0);
	CHECK((a1 & object_order::kSleeping) == 0);
	CHECK_EQ(serial, uint64_t(4));
}

// CObjectList::Create calls object_order::put after `if (O) push_back(O)`, also with a null O (a failed create).
TEST(puppet_index_put_gives_the_next_value_and_skips_a_null_object)
{
	uint64_t serial = 0;
	Obj a, b;
	object_order::put(&a, serial, true);
	object_order::put(static_cast<Obj*>(nullptr), serial, true);
	CHECK_EQ(serial, uint64_t(1)); // the null put moved nothing
	object_order::put(&b, serial, false);
	CHECK_EQ(a.coop_o_order, object_order::kSleeping | 1);
	CHECK_EQ(b.coop_o_order, uint64_t(2));
	CHECK(b.coop_o_order < a.coop_o_order); // objects_active before objects_sleeping
}

TEST(puppet_index_first_difference)
{
	const std::vector<int> a{1, 2, 3};
	CHECK_EQ(puppet_index::first_difference(a, std::vector<int>{1, 2, 3}), puppet_index::kSame);
	CHECK_EQ(puppet_index::first_difference(a, std::vector<int>{1, 2}), size_t(2));
	CHECK_EQ(puppet_index::first_difference(std::vector<int>{}, a), size_t(0));
	CHECK_EQ(puppet_index::first_difference(a, std::vector<int>{1, 5, 3}), size_t(1));
	CHECK_EQ(puppet_index::first_difference(std::vector<int>{}, std::vector<int>{}), puppet_index::kSame);
}

TEST(puppet_index_spawn_destroy_respawn_keeps_the_walk)
{
	World w;
	Obj stalker{0xffff, true}, item{0xffff, false}, monster{0xffff, true}, trader{0xffff, true}, lamp{0xffff, false};
	w.spawn(&item, 10);
	w.spawn(&stalker, 11);
	w.spawn(&lamp, 12);
	w.spawn(&monster, 13);
	w.spawn(&trader, 14);
	check_round(w, __LINE__);
	CHECK_EQ(ids_of(w.round()), (std::vector<uint16_t>{11, 13, 14}));

	// the monster goes: flagged first (still in the list, not written), then destroyed (out of the list)
	w.set_destroy(&monster);
	check_round(w, __LINE__);
	CHECK_EQ(ids_of(w.round()), (std::vector<uint16_t>{11, 14}));
	w.process_destroy_queue();
	check_round(w, __LINE__);
	CHECK_EQ(w.index.size(), size_t(2));

	// the same pointer comes back under another id (the object pool): at the end of the walk, written once
	w.spawn(&monster, 40);
	check_round(w, __LINE__);
	CHECK_EQ(ids_of(w.round()), (std::vector<uint16_t>{11, 14, 40}));

	// a spawn whose net_Spawn fails never enters the list
	Obj failed{0xffff, true};
	w.spawn(&failed, 41, false);
	check_round(w, __LINE__);
	CHECK_EQ(w.index.size(), size_t(3));

	// a player's character is in the list but never written
	w.proxies.insert(14);
	check_round(w, __LINE__);
	CHECK_EQ(ids_of(w.round()), (std::vector<uint16_t>{11, 40}));
	w.proxies.clear();
	check_round(w, __LINE__);
}

TEST(puppet_index_follows_activate_and_sleep)
{
	World w;
	Obj a{0xffff, true}, b{0xffff, true}, c{0xffff, true}, x{0xffff, false};
	w.spawn(&a, 1);
	w.spawn(&x, 2);
	w.spawn(&b, 3);
	w.spawn(&c, 4);
	CHECK_EQ(ids_of(w.round()), (std::vector<uint16_t>{1, 3, 4}));
	// a sleeps: it goes to objects_sleeping, after every active object
	w.sleep(&a);
	check_round(w, __LINE__);
	CHECK_EQ(ids_of(w.round()), (std::vector<uint16_t>{3, 4, 1}));
	// a wakes: the end of objects_active, after b and c, no longer before them
	w.activate(&a);
	check_round(w, __LINE__);
	CHECK_EQ(ids_of(w.round()), (std::vector<uint16_t>{3, 4, 1}));
	// b and c sleep in the order c, b: objects_sleeping is c then b
	w.sleep(&c);
	w.sleep(&b);
	check_round(w, __LINE__);
	CHECK_EQ(ids_of(w.round()), (std::vector<uint16_t>{1, 4, 3}));
	// x moves around them: the puppets keep their places
	w.sleep(&x);
	w.activate(&x);
	check_round(w, __LINE__);
	w.activate(&b);
	check_round(w, __LINE__);
	CHECK_EQ(ids_of(w.round()), (std::vector<uint16_t>{1, 3, 4}));
}

TEST(puppet_index_destroyed_object_never_stays)
{
	World w;
	std::vector<std::unique_ptr<Obj>> pool;
	for (uint16_t i = 0; i < 20; ++i)
	{
		pool.push_back(std::make_unique<Obj>());
		pool.back()->puppet = i % 2 == 0;
		w.spawn(pool.back().get(), uint16_t(100 + i));
	}
	CHECK_EQ(w.index.size(), size_t(10));
	for (auto& o : pool)
		w.set_destroy(o.get());
	CHECK(w.round().empty()); // flagged: not written while they wait for the queue
	w.process_destroy_queue();
	CHECK_EQ(w.index.size(), size_t(0));
	CHECK(w.round().empty());
	for (auto& o : pool)
		CHECK(!w.index.remove(o.get())); // nothing left to remove

	// the level unloads with puppets in both vectors and in the queue
	for (uint16_t i = 0; i < 20; ++i)
		w.spawn(pool[i].get(), uint16_t(200 + i));
	w.sleep(pool[2].get());
	w.set_destroy(pool[4].get());
	w.unload();
	CHECK_EQ(w.index.size(), size_t(0));
	CHECK(w.active.empty() && w.sleeping.empty());
}

TEST(puppet_index_add_twice_is_one_entry)
{
	World w;
	Obj a{0xffff, true}, b{0xffff, true};
	w.spawn(&a, 1);
	w.spawn(&b, 2);
	w.index.add(&a);
	CHECK_EQ(w.index.size(), size_t(2));
	check_round(w, __LINE__);
	CHECK(w.index.remove(&a));
	CHECK(!w.index.remove(&a));
	CHECK_EQ(w.index.size(), size_t(1));
}

TEST(puppet_index_random_sequences_match_the_walk)
{
	for (uint32_t seed : {1u, 7u, 2026u, 31337u})
	{
		World w;
		std::mt19937 rng(seed);
		std::vector<std::unique_ptr<Obj>> pool;
		for (int i = 0; i < 600; ++i)
		{
			pool.push_back(std::make_unique<Obj>());
			pool.back()->puppet = rng() % 10 < 3;
		}
		uint16_t next_id = 1;
		const auto pick = [&](auto pred) -> Obj* {
			for (int tries = 0; tries < 50; ++tries)
			{
				Obj* o = pool[rng() % pool.size()].get();
				if (pred(o))
					return o;
			}
			return nullptr;
		};
		size_t rounds = 0, max_listed = 0;
		for (int step = 0; step < 40000; ++step)
		{
			const uint32_t op = rng() % 100;
			if (op < 22)
			{
				if (Obj* o = pick([](Obj* o) { return !o->in_list; }))
					w.spawn(o, next_id++, rng() % 50 != 0);
			}
			else if (op < 32)
			{
				if (Obj* o = pick([](Obj* o) { return o->in_list && !o->destroy; }))
					w.set_destroy(o);
			}
			else if (op < 36)
				w.process_destroy_queue();
			else if (op < 55)
			{
				if (Obj* o = pick([&](Obj* o) { return o->in_list && !w.is_active(o); }))
					w.activate(o);
			}
			else if (op < 74)
			{
				if (Obj* o = pick([&](Obj* o) { return o->in_list && w.is_active(o); }))
					w.sleep(o);
			}
			else if (op < 78)
			{
				if (Obj* o = pick([](Obj* o) { return o->in_list && o->puppet; }))
				{
					if (w.proxies.count(o->id))
						w.proxies.erase(o->id);
					else
						w.proxies.insert(o->id);
				}
			}
			else
			{
				++rounds;
				const auto want = w.scan();
				const auto got = w.round();
				if (want != got)
				{
					::t::report_failure(__FILE__, __LINE__,
						"seed " + std::to_string(seed) + " step " + std::to_string(step) + ": the list's round differs from the walk");
					return;
				}
				max_listed = std::max(max_listed, w.index.size());
			}
		}
		CHECK(rounds > 5000);
		CHECK(max_listed > 20);
		check_round(w, __LINE__);
		w.unload();
		CHECK_EQ(w.index.size(), size_t(0));
	}
}

// --------------------------------------------------------------------------------------------- micro-benchmark
// The round's selection on a level like the player's (the player's FPS report: ~2 530 online objects), ~300 of them creatures:
// the walk over every object with the filter of the old round against the list. The per-object work is modelled on the
// engine's: smart_cast<CGameObject*> is a virtual cast_game_object, is_puppet_type three virtual casts and, for a living
// entity that is neither, a dynamic_cast (smart_cast<CAI_Trader*>), is_player_proxy a find in a map (xr_map g_avatars).
// A game object is large (its fields spread over many cache lines); "cold" trashes the caches before each run, as the
// 66 ms between two rounds of a real frame do. Capture is the same for both and not part of it.
namespace
{
struct BStalker;
struct BMonster;
struct BGame;
struct BObject
{
	virtual ~BObject() = default;
	virtual BGame* cast_game_object() { return nullptr; }
	uint32_t props = 0; // bit 0: getDestroy
	uint16_t id = 0;
	uint64_t coop_o_order = 0;
	bool destroyed() const { return (props & 1) != 0; }
};
struct BGame : BObject
{
	BGame* cast_game_object() override { return this; }
	virtual BStalker* cast_stalker() { return nullptr; }
	virtual BMonster* cast_base_monster() { return nullptr; }
	virtual BGame* cast_entity_alive() { return nullptr; }
	char body[1500] = {};
};
struct BStalker : BGame
{
	BStalker* cast_stalker() override { return this; }
	BGame* cast_entity_alive() override { return this; }
};
struct BMonster : BGame
{
	BMonster* cast_base_monster() override { return this; }
	BGame* cast_entity_alive() override { return this; }
};
struct BTrader : BGame
{
	BGame* cast_entity_alive() override { return this; }
};
struct BLiving : BGame // a living entity that is no creature here (the actor, a rat)
{
	BGame* cast_entity_alive() override { return this; }
};
struct BItem : BGame
{
};
struct BPlain : BObject // not a game object
{
	char body[200] = {};
};

bool bench_is_puppet(BGame* g)
{
	if (g->cast_stalker() || g->cast_base_monster())
		return true;
	return g->cast_entity_alive() && dynamic_cast<BTrader*>(g);
}

void bench_walk(const std::vector<BObject*>& level, const std::map<uint16_t, int>& proxies, std::vector<BGame*>& out)
{
	out.clear();
	for (size_t i = 0, n = level.size(); i < n; ++i)
	{
		BGame* g = level[i]->cast_game_object();
		if (!g || g->destroyed() || !bench_is_puppet(g) || proxies.find(g->id) != proxies.end())
			continue;
		out.push_back(g);
	}
}

void bench_list(puppet_index::Index<BGame>& index, const std::map<uint16_t, int>& proxies, std::vector<BGame*>& out)
{
	out.clear();
	for (const auto& e : index.ordered([](const BGame& g) { return g.coop_o_order; }))
	{
		BGame* g = e.object;
		if (g->destroyed() || proxies.find(g->id) != proxies.end())
			continue;
		out.push_back(g);
	}
}

double median(std::vector<double> v)
{
	std::sort(v.begin(), v.end());
	return v[v.size() / 2];
}
} // namespace

TEST(puppet_index_walk_benchmark)
{
	constexpr int kObjects = 2530;
	std::mt19937 rng(73);
	std::vector<std::unique_ptr<BObject>> owned;
	std::vector<BObject*> level;
	puppet_index::Index<BGame> index;
	uint64_t serial = 0;
	int puppets = 0;
	for (int i = 0; i < kObjects; ++i)
	{
		const uint32_t r = rng() % 1000;
		BObject* o;
		if (r < 104) o = new BStalker; // ~12 % creatures: ~300 of 2 530
		else if (r < 118) o = new BMonster;
		else if (r < 122) o = new BTrader;
		else if (r < 124) o = new BLiving;
		else if (r < 150) o = new BPlain;
		else o = new BItem;
		owned.emplace_back(o);
		o->id = uint16_t(i + 1);
		object_order::put(o, serial, false);
		level.push_back(o);
		if (BGame* g = o->cast_game_object(); g && bench_is_puppet(g))
		{
			++puppets;
			index.add(g);
		}
	}
	// two players' characters and a few creatures waiting for the destroy queue
	std::map<uint16_t, int> proxies;
	int marked = 0;
	for (BObject* o : level)
		if (BGame* g = o->cast_game_object(); g && g->cast_stalker())
		{
			if (marked < 2)
				proxies[g->id] = 0;
			else if (marked < 5)
				g->props |= 1;
			if (++marked >= 5)
				break;
		}

	std::vector<BGame*> walked, listed;
	walked.reserve(kObjects);
	listed.reserve(kObjects);
	bench_walk(level, proxies, walked);
	bench_list(index, proxies, listed);
	CHECK(walked == listed);
	CHECK(walked.size() + 5 == size_t(puppets));

	std::vector<uint8_t> trash(64u << 20);
	const auto run_cold = [&](auto&& f) {
		for (size_t i = 0; i < trash.size(); i += 64)
			trash[i] = uint8_t(trash[i] + 1);
		const auto t0 = std::chrono::steady_clock::now();
		f();
		return std::chrono::duration<double, std::micro>(std::chrono::steady_clock::now() - t0).count();
	};
	const auto run_warm = [&](auto&& f) {
		constexpr int kTimes = 200;
		f();
		const auto t0 = std::chrono::steady_clock::now();
		for (int i = 0; i < kTimes; ++i)
			f();
		return std::chrono::duration<double, std::micro>(std::chrono::steady_clock::now() - t0).count() / kTimes;
	};
	std::vector<double> walk_cold, list_cold, walk_warm, list_warm;
	for (int rep = 0; rep < 7; ++rep)
	{
		walk_cold.push_back(run_cold([&] { bench_walk(level, proxies, walked); }));
		list_cold.push_back(run_cold([&] { bench_list(index, proxies, listed); }));
		walk_warm.push_back(run_warm([&] { bench_walk(level, proxies, walked); }));
		list_warm.push_back(run_warm([&] { bench_list(index, proxies, listed); }));
	}
	CHECK(walked == listed);
	std::printf("puppet_index walk (%d objects, %d creatures, median of 7): every object %.1f us cold / %.1f us warm; "
	            "the list %.1f us cold / %.1f us warm (per round, capture not included)\n",
	    kObjects, puppets, median(walk_cold), median(walk_warm), median(list_cold), median(list_warm));
	CHECK(median(list_warm) < median(walk_warm));
}
