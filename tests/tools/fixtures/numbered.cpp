// A real dispatch loop with separate client, level and world endpoints. Only the ALife and session services are substituted.
#include "coop_numbered.h"
#include "coop_give_plan.h"
#include "srv/coop_levels_journal.h"
#include <cstdio>
#include <cstdlib>
#include <set>
#include <string>
#include <vector>

using u8 = uint8_t;
using u16 = uint16_t;
using u32 = uint32_t;
using u64 = uint64_t;
struct xrCriticalSectionGuard { explicit xrCriticalSectionGuard(int) {} };
struct { int dwPrecacheFrame = 0; } Device;
void Msg(const char*, ...) {}
class IWriter
{
public:
	std::vector<u8> data;
	void open_chunk(u32) {}
	void close_chunk() {}
	void w(const u8* p, u32 n) { data.assign(p, p + n); }
};
class IReader
{
public:
	const std::vector<u8>& bytes;
	size_t find_chunk(u32) { return bytes.size(); }
	int elapsed() { return int(bytes.size()); }
	const void* pointer() { return bytes.data(); }
};

namespace coop
{
using Bytes = std::vector<u8>;
enum class Role { Client, Level, World };
Role role;
bool separate, local;
u64 now;
std::vector<Bytes> up, downlink, mirrors;
PeerId bridge;
bool refuse;
std::vector<world_ops::Proof> proofs;
struct Mode
{
	bool decides_world() const { return local || role == Role::World; }
	bool leads_level() const { return local || (separate ? role == Role::Level : role == Role::World); }
	bool led_elsewhere(PeerId) const { return separate; }
	Mode* level() { return role == Role::Level ? this : nullptr; }
	bool level_operation(const world_ops::Proof& proof)
	{
		levels::journal::Entry row;
		if (!levels::journal::body_entry(levels::wire::LevelEntityHead::Operation, proof, row))
			std::abort();
		levels::journal::Batcher batch;
		batch.add(row);
		Writer w;
		if (!batch.take().front().write(w))
			std::abort();
		Reader r(w.ptr(), w.size());
		levels::wire::LevelJournalMsg m;
		if (!m.read(r))
			std::abort();
		auto& raw = m.entries.front().body;
		Reader reader(raw.data(), raw.size());
		proofs.emplace_back();
		return proofs.back().read(reader);
	}
	u64 now_ms() const { return now; }
} session;
Mode& mode() { return session; }
Mode& mgr() { return session; }
namespace requests { int g_out_lock; bool g_inventory_sealed; }
namespace sync { bool host_peer_joining(PeerId) { return false; } }
namespace join
{
u64 host_session_serial() { return 1; }
u64 join_generation(PeerId) { return 2; }
u16 proxy_of_peer(PeerId) { return 11; }
bool host_player_in_world(u16) { return true; }
bool leaving;
bool inventory_departing() { return leaving; }
u32 world_generation() { return 3; }
}
namespace world
{
struct Entity { std::string m_ini_string = "owner"; } player;
Entity* server_entity(u16) { return &player; }
}
namespace ledger { std::string character_key(const char* key) { return key; } }
namespace net
{
bool live() { return true; }
void host_send(PeerId to, Msg, const Writer& w)
{
	if (to == 1) downlink.push_back(w.data());
	else if (to == bridge) mirrors.push_back(w.data());
	else std::abort();
}
void client_send(Msg, const Writer& w) { up.push_back(w.data()); }
}
} // namespace coop

#include "numbered.inc"

namespace coop
{
namespace numbered
{
struct Cell
{
	u16 left = 30, given = 0;
	bool matches(const give_plan::Box& b) const { return b.count == left; }
	bool move(const give_plan::Box&, bool) { return false; }
	u16 create(u16 units) { given += units; return 999; }
	void debit(const give_plan::Box&, u16 units, u16) { left -= units; }
};
std::map<u16, Cell> cells;
std::set<u16> received, notices;
std::map<u16, u16> level_counts;
u32 checks, commits, messages, receipts, requests_sent, results;

const Consumer* consumer(uint8_t kind)
{
	static const Consumer service{
	    [](PeerId, const std::string&, bool) -> u8 { ++checks; return refuse ? give_plan::Far : give_plan::Ok; },
	    [](PeerId, const std::string& raw, Answer& result) {
		    give_plan::Plan plan;
		    if (!plan.decode(raw)) std::abort();
		    ++commits;
		    give_plan::commit(plan, cells.at(plan.boxes.front().id), result);
	    },
	    [](const std::string& raw, const Answer& result, bool, bool notify) {
		    give_plan::Plan p;
		    if (!p.decode(raw)) std::abort();
		    const u16 id = p.boxes.front().id;
		    if (role == Role::Level)
		    {
			    if (!result.reason) level_counts[id] = u16(result.effects.at(0).value);
			    return true;
		    }
		    if (notify && !notices.insert(id).second) std::abort();
		    received.insert(id);
		    return result.reason || result.effects.size() == 2;
	    },
	    [](PeerId, const std::string&, const Answer&) { ++messages; },
	    [](PeerId, const std::string&, const Answer&) {}};
	return kind == give_plan::kKind ? &service : nullptr;
}

void pump(const std::string& loss, bool first)
{
	role = Role::Client;
	frame();
	auto sent = std::move(up);
	up.clear();
	for (const auto& packet : sent)
	{
		const auto kind = Kind(packet[1]);
		if (kind == Kind::Intent) ++requests_sent;
		if (kind == Kind::Receipt) ++receipts;
		if (first && ((kind == Kind::Intent && loss == "request") ||
		    (kind == Kind::Receipt && (loss == "receipt" || loss == "refuse_receipt"))))
			continue;
		role = Role::World;
		Reader w(packet.data() + 1, packet.size() - 1);
		incoming(1, w);
		if (separate)
		{
			role = Role::Level;
			Reader l(packet.data() + 1, packet.size() - 1);
			incoming(1, l);
		}
	}
	role = Role::World;
	for (const auto& proof : proofs)
	{
		if (first && (loss == "proof" || loss == "registered" || loss == "pause"))
			continue;
		approve(bridge, proof);
		if (first && loss != "cost")
			approve(bridge, proof);
	}
	proofs.clear();
	role = Role::Level;
	for (const auto& packet : mirrors)
	{
		Reader r(packet.data() + 1, packet.size() - 1);
		answer(r);
	}
	mirrors.clear();
	role = Role::Client;
	for (const auto& packet : downlink)
	{
		const auto kind = Kind(packet[1]);
		if (first && ((kind == Kind::Decision && (loss == "verdict" || loss == "restart")) ||
		    (kind == Kind::Closed && loss == "closed")))
			continue;
		if (kind == Kind::Decision) ++results;
		Reader r(packet.data() + 1, packet.size() - 1);
		answer(r);
	}
	downlink.clear();
	now += 250;
}

int run(const std::string& loss, u32 n, int percent)
{
	now = checks = commits = messages = receipts = requests_sent = results = 0;
	cells.clear();
	notices.clear();
	level_counts.clear();
	bridge = 21;
	refuse = loss == "refuse_receipt";
	received.clear();
	book = {};
	reset();
	pump("", false);
	for (u16 i = 1; i <= n; ++i)
	{
		cells.emplace(i, Cell{});
		give_plan::Plan p;
		p.sender = 11;
		p.receiver = 12;
		p.section = "cell";
		p.amount = 20;
		p.boxes.push_back({i, 30, 0, i});
		requests::g_inventory_sealed = true;
		if (submit_locked(p.encode(), {{i, 20}})) return 1;
		requests::g_inventory_sealed = false;
		join::leaving = true;
		if (submit_locked(p.encode(), {{i, 20}})) return 8;
		join::leaving = false;
		if (!submit_locked(p.encode(), {{i, 20}}) || reserved(i) != 20) return 2;
		if (submit_locked(p.encode(), {{i, 20}})) return 3;
	}
	if (n == kWindow && submit_locked("extra", {{900, 1}})) return 4;
	if (loss == "cost")
	{
		const u32 initial = percent < 0 ? 0 : n * percent / 100;
		for (auto& pair : client.waiting)
			if (pair.first > initial)
				client.arm(pair.first, pair.second, now + (percent < 0 ? 10000 : 250));
		pump(loss, false);
		if (received.size() != initial) return 12;
	}
	else
		for (u32 tick = 0; tick < (loss == "pause" ? 45u : 1u); ++tick)
			pump(loss, true);
	if (loss == "receipt" || loss == "closed" || loss == "refuse_receipt")
	{
		pump(loss, true);
		if (!pending_locked() || receipts != n) return 13;
		for (u64 number = 1; number <= n; ++number)
		{
			const auto* row = book.find("owner", number);
			if (loss == "closed" ? row != nullptr : (!row || row->phase != Phase::Decided)) return 14;
		}
	}
	if (separate && (loss == "pause" || loss == "proof" || loss == "registered"))
		if (commits || messages || !received.empty() || !level_counts.empty()) return 15;
	if (separate)
	{
		// The new map starts with the world's copy. No queue survives the bridge replacement.
		++bridge;
		level_counts.clear();
		for (const auto& pair : cells) level_counts[pair.first] = pair.second.left;
	}
	if (loss == "after_closed") pump("", false);
	if ((loss == "restart" || loss == "registered" || loss == "after_apply" || loss == "after_closed" || loss == "refuse_receipt"))
	{
		role = Role::World;
		IWriter out;
		save(out);
		IReader in{out.data};
		load(in);
	}
	for (u32 tick = 0; tick < 160; ++tick)
		pump("", false);
	if ((loss == "registered" && separate) || refuse)
	{
		if (pending_locked() || commits || messages || received.size() != n) return 9;
		for (const auto& pair : cells)
			if (pair.second.left != 30 || pair.second.given != 0) return 10;
		return 0;
	}
	if (pending_locked() || !client.held.empty() || received.size() != n || commits != n || messages != n) return 5;
	for (const auto& pair : cells)
		if (pair.second.left != 10 || pair.second.given != 20 || (separate && level_counts.at(pair.first) != 10)) return 6;
	if (loss == "pause" && requests_sent < 41 * n) return 16;
	if ((loss == "receipt" || loss == "closed") && receipts != 2 * n) return 17;
	if (!local && n == kWindow)
	{
		if (!submit_locked("extra", {{900, 1}})) return 11;
		reset();
	}
	if (loss == "cost")
	{
		if (notices.size() != n || checks != n || !client.schedule.empty() || (!local && (receipts != n || requests_sent != n || results != n))) return 7;
		std::printf("n=%u initial=%d requests=%u checks=%u commits=%u results=%u receipts=%u delivered=%zu\n",
		    n, percent, requests_sent, checks, commits, results, receipts, received.size());
	}
	return 0;
}
} // namespace numbered
} // namespace coop

int main(int argc, char** argv)
{
	if (argc != 3) return 20;
	coop::separate = std::string(argv[1]) == "server";
	coop::local = std::string(argv[1]) == "host";
	const std::string loss = argv[2];
	if (loss != "cost")
		return coop::numbered::run(loss, 64, 100);
	for (u32 n : {1u, 8u, 32u, 64u})
		for (int share : {0, 50, 100, -1})
		{
			const int code = coop::numbered::run(loss, n, share);
			if (code) return code;
		}
	return 0;
}
