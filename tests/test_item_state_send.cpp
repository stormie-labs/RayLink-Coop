#ifdef ITEM_STATE_SEND_SLICE

#include "coop_initial_rules.h"
#include "coop_owner_rules.h"
#include "coop_protocol.h"
#include "coop_wire.cpp"

#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <map>
#include <mutex>
#include <set>
#include <string>

using namespace coop;
using s16 = int16_t;
using u8 = uint8_t;
using u16 = uint16_t;
using u32 = uint32_t;
using u64 = uint64_t;
using shared_str = std::string;
template<class T> using xr_vector = std::vector<T>;
template<class T> using xr_set = std::set<T>;
template<class K, class V> using xr_map = std::map<K, V>;
using UpgradeList = xr_vector<shared_str>;

template<class T> T _min(T a, T b) { return std::min(a, b); }
template<class T> T _max(T a, T b) { return std::max(a, b); }

#include "item_state_types.inc"

struct CInventoryItem
{
	u16 id;
	ItemData state;
	owner::Holder by_object = owner::Holder::Nobody;
	owner::Holder by_entity = owner::Holder::Nobody;
	bool getDestroy() const { return false; }
	u16 object_id() const { return id; }
	const CInventoryItem& object() const { return *this; }
	shared_str cNameSect() const { return state.has_uses ? "kit" : "gun"; }
	CInventoryItem* cast_eatable_item() { return state.has_uses ? this : nullptr; }
	u8 GetRemainingUses() const { return state.uses; }
	u8 GetMaxUses() const { return 5; }
	void SetRemainingUses(u8 uses) { state.uses = uses; }
};
using CEatableItem = CInventoryItem;
using PIItem = CInventoryItem*;

struct CWeapon : CInventoryItem
{
	std::vector<shared_str> m_ammoTypes = {"rounds"};
	u16 ID() const { return id; }
	const CWeapon* H_Parent() const { return nullptr; }
};
// The unload supplies a count directly; the section lookup only serves unspecified counts.
#define READ_IF_EXISTS(settings, getter, section, key, fallback) (fallback)

struct CActor
{
	struct Inventory { u32 ModifyFrame() const { return 0; } xr_vector<PIItem> m_all; } inv;
	bool getDestroy() const { return false; }
	Inventory& inventory() { return inv; }
} actor;
CActor* Actor() { return &actor; }

struct Mode
{
	bool decides = false;
	bool decides_here() const { return decides; }
} process;
const Mode& mode() { return process; }
bool is_live_mirror() { return !mode().decides_here(); }
struct Manager {
	bool is_live_client() const { return true; }
	u64 now_ms() const { return 50; }
	u32 self() const { return 2; }
	bool get_alife() const { return true; }
	bool active() const { return true; } } manager;
const Manager& mgr() { return manager; }

xr_map<u16, CInventoryItem*> objects;
CInventoryItem* find_item(u16 id)
{
	auto it = objects.find(id);
	return it == objects.end() ? nullptr : it->second;
}
void capture_object(CInventoryItem* item, ItemData& d) { d = item->state; }
owner::Holder holder_by_object(CInventoryItem* item, const CActor*) { return item->by_object; }
owner::Holder holder_by_entity(u16 id, const CActor*) { return objects.at(id)->by_entity; }

namespace writing { bool writes(u16) { return mode().decides_here(); } }
namespace requests { bool client_lease_waiting(u16) { return false; } }
namespace join { u16 to_host(u16 id) { return id + 100; } }
u32 take_changes(u16 id, const ItemData&) { return id == 12 ? itemtags::Uses : 0; }
void Msg(const char*, ...) {}

std::vector<Blob> outgoing;
namespace net
{
void client_send(coop::Msg, const Writer& w) { outgoing.push_back(w.data()); }
void host_broadcast(coop::Msg, const Writer&) {}
}

constexpr u8 kFactsDecider = 1;
std::map<u16, u8> facts;
void note_facts(u16 id, u8 source) { facts[id] = source; }
void decider_wrote(CInventoryItem*, owner::Setter) {}

std::mutex g_lock;
struct Stats { unsigned sent = 0, foreign_sent = 0, take_kept = 0, spawns_sent = 0; } g_stats;
xr_map<u16, int> g_take_base;
u32 g_stream = 1, g_seq = 0;

#define PROF_EVENT(x)
const Manager& ai() { return manager; }
bool g_pGameLevel = true, g_was_live = true, g_host_precaching = false, g_resync = false;
u64 g_last_scan = 0, g_last_modify_scan = 0, g_last_modify = 0, g_last_enforce = 0;
constexpr u64 kModifyScanMs = 100, kScanMs = 250, kEnforceMs = 1000;
struct { bool dwPrecacheFrame = false; } Device;
std::vector<int> g_detached_silencers, g_left, g_proxy_items, g_unload_used, g_releasing, g_facts_source;
void drain_forgotten() {}
void host_track_proxies(u64) {}
void host_enforce(u64) {}
void process_pending(u64) {}
#include "item_state_methods.inc"

namespace
{
void expect(bool condition, const char* message)
{
	if (!condition)
	{
		std::fprintf(stderr, "%s\n", message);
		std::exit(1);
	}
}

void add_kit(CInventoryItem& kit, bool in_box)
{
	objects.emplace(kit.id, &kit);
	kit.by_entity = in_box ? owner::Holder::Other : owner::Holder::Nobody;
	kit.state.has_uses = kit.state.has_cond = true;
	kit.state.uses = 5;
	kit.state.cond = 60000;
}

void replay(CInventoryItem& kit, u16 uses_version, u16 condition_version = 0)
{
	if (uses_version || condition_version)
	{
		itemtags::FieldVersions arriving;
		arriving.set(itemtags::Uses, uses_version);
		arriving.set(itemtags::Cond, condition_version);
		item_versions_arrive(kit.id, arriving, owner::versions_mask(arriving));
	}
	stage_uses(kit.id, 2);
	apply_staged_uses();
	expect(kit.state.uses == 2 && g_staged_uses.empty(), "the authoritative Uses did not reach the object");
}

void next_foreign_scan()
{
	xr_vector<u16> touched;
	touched.swap(g_touched);
	send_foreign(touched);
}

ItemData received_state(size_t packet, u16 host_id)
{
	expect(packet < outgoing.size(), "expected an outgoing ItemState packet");
	const auto& bytes = outgoing[packet];
	Reader r(bytes.data(), bytes.size());
	expect(r.u8() == u8(Op::State) && r.u16() == host_id, "unexpected ItemState operation or item");
	r.str();
	r.u8();
	const auto size = r.varu();
	ItemData state;
	expect(r.ok() && size == r.remaining() && read_data(r.cursor(), size_t(size), state), "invalid ItemState blob");
	return state;
}

void mirror_reports(bool server, bool tracked)
{
	CInventoryItem kit{1};
	add_kit(kit, server);
	if (tracked)
	{
		itemtags::FieldVersions prior;
		prior.set(itemtags::Cond, 3);
		item_versions_arrive(kit.id, prior, itemtags::Cond);
		actor.inv.m_all.push_back(&kit);
		scan_local(false);
		actor.inv.m_all.clear();
	}
	replay(kit, server ? 7 : 0, server && tracked ? 3 : 0);
	expect(g_sent.count(kit.id) == unsigned(tracked), "replay changed which items are tracked");
	scan_local(false);
	expect(outgoing.empty(), "replay was sent from a former owner's snapshot");
	next_foreign_scan();
	expect(outgoing.empty(), "replay was sent as a foreign touch");
}

void local_changes(bool server)
{
	CInventoryItem kit{1}, other_kit{2}, held_kit{3};
	for (auto* item : {&kit, &other_kit, &held_kit})
		add_kit(*item, server);
	actor.inv.m_all = {&kit, &other_kit, &held_kit};
	scan_local(false);
	actor.inv.m_all = {&held_kit};

	// A repeat spawn can restage an entity with deltas still pending in its former owner's snapshot.
	kit.state.cond = 41000;
	other_kit.state.uses = 4;
	held_kit.state.uses = 3;
	replay(kit, 7, 9);
	replay(other_kit, 8);
	const auto& baseline = g_sent.at(kit.id);
	ItemData cached;
	expect(read_data(baseline.data(), baseline.size(), cached) && cached.has_versions && cached.versions_mask == itemtags::Uses &&
	    cached.versions.get(itemtags::Uses) == 7 && cached.cond == 60000, "replay must advance only Uses in the cached report");
	scan_local(false);
	expect(outgoing.size() == 3, "a real change was lost or reported twice");
	const auto held = received_state(0, 103);
	const auto wear = received_state(1, 101);
	const auto doses = received_state(2, 102);
	expect(held.has_uses && held.uses == 3, "the owner's dose change was lost");
	expect(wear.has_cond && wear.cond == 41000 && wear.uses == 2, "the former owner's condition change was lost");
	expect(doses.has_uses && doses.uses == 2, "a different pre-replay Uses baseline was overwritten");

	CWeapon gun;
	gun.id = 4;
	gun.by_entity = owner::Holder::Other;
	gun.state.has_main = true;
	gun.state.main_count = 0;
	objects.emplace(gun.id, &gun);
	outgoing.clear();
	expect(client_spawn_ammo(&gun, 6, "rounds", 9), "the foreign unload was refused locally");
	send_spawns(g_spawns);
	next_foreign_scan();
	expect(outgoing.size() == 2, "the unload did not send ammo and the emptied gun state exactly once");
	Reader ammo(outgoing[0].data(), outgoing[0].size());
	expect(ammo.u8() == u8(Op::SpawnAmmo), "the unload did not send SpawnAmmo first");
	ammo.u32();
	ammo.u32();
	const auto weapon = ammo.u16();
	const auto parent = ammo.u16();
	const auto section = ammo.str();
	const auto rounds = ammo.u16();
	expect(ammo.ok() && weapon == 104 && parent == 109 && section == "rounds" && rounds == 6, "wrong unload payload");
	const auto empty = received_state(1, 104);
	expect(empty.has_main && empty.main_count == 0, "the foreign report lacks the unloaded magazine's count");
}
}

int main(int argc, char** argv)
{
	expect(argc == 3, "expected a mode and a scenario");
	const bool server = std::string(argv[1]) == "server";
	const std::string scenario = argv[2];
	if (scenario == "split-pickup")
	{
		CInventoryItem split{11}, pickup{12};
		add_kit(pickup, server);
		split.state.has_box = true;
		split.state.box = 30;
		actor.inv.m_all = {&split};
		scan_local(false);
		split.state.box = 20;
		actor.inv.m_all.push_back(&pickup);
		g_scan_now = true;
		frame();
		expect(!g_scan_now && outgoing.size() == 2, "one scan must report split and take");
		expect(received_state(0, 111).box == 20, "reserved count missing");
		const auto taken = received_state(1, 112);
		expect(taken.has_uses && !taken.has_cond, "split published stale condition of simultaneous pickup");
	}
	else if (scenario == "ground-or-box")
		mirror_reports(server, false);
	else if (scenario == "formerly-held")
		mirror_reports(server, true);
	else if (scenario == "local-changes")
		local_changes(server);
	else
	{
		expect(server && scenario == "map-writer", "unknown scenario");
		process.decides = true;
		CInventoryItem kit{1};
		add_kit(kit, false);
		replay(kit, 0);
		expect(g_versions.at(1).get(itemtags::Uses) == 1 && facts.at(1) == kFactsDecider,
		    "the map writer did not advance the Uses version and notify the world");
	}
}

#else

#include "test_util.h"

#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iterator>

namespace
{
namespace fs = std::filesystem;

fs::path build_item_state_slice()
{
	const fs::path source_test = fs::absolute(__FILE__);
	const fs::path root = source_test.parent_path().parent_path();
	const fs::path engine = root / "engine/src";
	std::ifstream input(engine / "xrGame/coop/coop_items.cpp");
	REQUIRE(input.good());
	const std::string source{std::istreambuf_iterator<char>(input), std::istreambuf_iterator<char>()};
	const auto cut = [&](const char* start, const char* end) {
		const size_t first = source.find(start);
		REQUIRE(first != std::string::npos);
		const size_t last = source.find(end, first);
		REQUIRE(last != std::string::npos);
		return source.substr(first, last - first);
	};
	const char* output = std::getenv("COOP_TEST_OUT");
	const auto out = (output && *output ? fs::absolute(output) : root / "temp/tests") / "item_state_send";
	fs::create_directories(out);
	{
		std::ofstream types(out / "item_state_types.inc");
		types << cut("constexpr u8 kBlobVersion", "\n") << '\n'
		      << cut("enum class Op : u8", "\nconstexpr u8 kFlagAuthority") << '\n'
		      << cut("enum Tag : u8", "\nenum class Reason") << '\n'
		      << cut("struct SpawnReq\n", "\nstd::mutex g_lock;") << '\n'
		      << cut("struct Owned\n", "\nxr_map<u16, PeerId> g_detached_silencers") << '\n';
		for (const char* start : {"xr_vector<u16> g_touched", "xr_vector<SpawnReq> g_spawns", "bool g_scan_now",
		         "xr_map<u16, Blob> g_sent", "xr_map<u16, itemtags::FieldVersions> g_versions", "xr_map<u16, itemtags::FieldVersions> g_applied",
		         "xr_map<u16, u8> g_staged_uses", "xr_map<u16, owner::CounterHistory> g_uses_history"})
			types << cut(start, ";") << ";\n";
		REQUIRE(types.good());
	}
	const auto extractor = root / "tests/tools/item_state_slice.py";
	const std::string extract = "python -I -B \"" + extractor.string() + "\" \"" + out.string() + "\"";
	REQUIRE(std::system(extract.c_str()) == 0);
	const fs::path exe = out / "item_state_send.exe";
	const std::string compile = "cl /nologo /std:c++17 /EHsc /utf-8 /DITEM_STATE_SEND_SLICE /I\"" + (engine / "xrCoop").string() +
	    "\" /I\"" + out.string() + "\" /Fo\"" + (out / "item_state_send.obj").string() + "\" /Fe\"" + exe.string() + "\" \"" +
	    source_test.string() + "\"";
	REQUIRE(std::system(compile.c_str()) == 0);
	return exe;
}

void run_scenario(const char* mode, const char* scenario)
{
	static const auto exe = build_item_state_slice();
	const auto command = "call \"" + exe.string() + "\" " + mode + " " + scenario;
	const int status = std::system(command.c_str());
	if (status != 0)
		t::report_failure(__FILE__, __LINE__, std::string(mode) + " " + scenario + " exited " + std::to_string(status));
}
}

TEST(item_state_send_coop_mirror)
{
	run_scenario("coop", "ground-or-box");
	run_scenario("coop", "formerly-held");
	run_scenario("coop", "local-changes");
	run_scenario("coop", "split-pickup");
}

TEST(item_state_send_server_mirror_and_map_writer)
{
	run_scenario("server", "ground-or-box");
	run_scenario("server", "formerly-held");
	run_scenario("server", "local-changes");
	run_scenario("server", "split-pickup");
	run_scenario("server", "map-writer");
}

#endif
