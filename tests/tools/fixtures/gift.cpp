// Real admission, verdict, snapshot, apply and compensation. Only the game inventory and network are test doubles.
#include "coop_give.h"
#include "coop_give_plan.h"
#include "coop_hash.h"
#include <cassert>
#include <cmath>
#include <initializer_list>
#include <map>
#include <string>

using u8 = uint8_t;
using u16 = uint16_t;
using u32 = uint32_t;
void Msg(const char*, ...) {}
struct Position
{
	float x = 0;
	float distance_to(const Position& b) const { return std::abs(x - b.x); }
};
struct CSE_Abstract
{
	u16 ID = 0, ID_Parent = 0;
	std::string s_name = "cell", name = "source";
	u16 a_elapsed = 30, m_boxSize = 50;
	Position o_Position;
	const char* name_replace() const { return name.c_str(); }
};
using CSE_ALifeDynamicObject = CSE_Abstract;
using CSE_ALifeItemAmmo = CSE_Abstract;
struct Object
{
	u16 id = 0, m_boxCurr = 30;
	Object* owner = nullptr;
	::Position pos;
	const ::Position& Position() const { return pos; }
	u16 ID() const { return id; }
	Object* H_Parent() { return owner; }
	Object& inventory() { return *this; }
	bool CanTakeItem(Object*) { return true; }
};
using CWeaponAmmo = Object;
using CGameObject = Object;
using CInventoryOwner = Object;
using CInventoryItem = Object;
using xr_string = std::string;
template <typename T, typename U> T smart_cast(U* value) { return static_cast<T>(value); }

namespace coop
{
std::map<u16, CSE_Abstract> entities_by_id;
std::map<u16, Object> objects;
std::map<u16, itemtags::FieldVersions> revisions;
std::string fault;
u32 spawns, transfers, undos, snapshots, notifications, sends;
struct Mode
{
	bool map = false, server = false;
	Mode* level() { return map ? this : nullptr; }
	bool leads_level() const { return map || !server; }
	u16 level_character_of(PeerId p) { return u16(10 + p); }
} session;
Mode& mode() { return session; }
namespace world
{
Object* object_here(u16 id) { return objects.count(id) ? &objects.at(id) : nullptr; }
CSE_Abstract* server_entity(u16 id) { return entities_by_id.count(id) ? &entities_by_id.at(id) : nullptr; }
PeerId avatar_peer(u16 id) { return id - 10; }
}
namespace writing { bool writes(u16 id) { return id != 3 || fault != "writer"; } }
namespace join
{
u16 proxy_of_peer(PeerId peer) { return u16(peer + 10); }
u16 to_host(u16 id) { return id; }
u16 to_local(u16 id) { return id; }
}
namespace requests
{
enum { CatMove, GE_TRADE_SELL, GE_TRADE_BUY };
bool allow(PeerId, int) { return fault != "rate"; }
bool item_dying(u16) { return false; }
Object* valid_go(u16 id) { return world::object_here(id); }
namespace admission { struct Pending {}; enum class Answer { Admit, NoRule, Refuse }; }
admission::Answer ask_move_rules(u16 id, u16, u16, admission::Pending, xr_string&)
{
	return fault == "rule" && id == 3 ? admission::Answer::Refuse : admission::Answer::Admit;
}
enum class Reason { Ok, Failed };
Reason apply_move(u16 item, u16 from, u16 to, void*)
{
	assert(entities_by_id.at(item).ID_Parent == from);
	if (fault == "move" && item == 3) return Reason::Failed;
	++transfers;
	// The server changes first. H_Parent is still the old one until game events run.
	entities_by_id.at(item).ID_Parent = to;
	return Reason::Ok;
}
void inject_item_event(int kind, u16 dest, u16 item)
{
	auto& e = entities_by_id.at(item);
	if (kind == GE_TRADE_SELL)
	{
		assert(e.ID_Parent == dest);
		e.ID_Parent = kNoId;
	}
	else
	{
		assert(e.ID_Parent == kNoId);
		e.ID_Parent = dest;
		++undos;
	}
}
#include "root_moves.inc"
}
namespace items
{
itemtags::FieldVersions item_versions(u16 id) { return revisions[id]; }
void item_versions_arrive(u16 id, const itemtags::FieldVersions& versions, u32) { revisions[id] = versions; }
u16 create_counted_box(const char*, CSE_Abstract* parent, u16 amount)
{
	if (fault == "spawn") return kNoId;
	++spawns;
	auto& made = entities_by_id[4];
	made.ID = 4;
	made.ID_Parent = parent->ID;
	made.a_elapsed = amount;
	return 4;
}
void apply_box_count(u16 id, u16 count, u16 version)
{
	entities_by_id.at(id).a_elapsed = objects.at(id).m_boxCurr = count;
	revisions[id].set(itemtags::Box, version);
}
void client_resend_state(u16) {}
}
namespace entities { void send_subtree(PeerId, CSE_Abstract*) { ++snapshots; } }
namespace events { void host_send_parent(PeerId, CSE_Abstract*) { ++snapshots; } }
namespace net { void host_send(PeerId peer, Msg, const Writer&) { assert(peer == 2); ++sends; } }
namespace script
{
int cb_int(u32 i) { return int(i); }
int cb_str(const char*) { return 0; }
void queue_callback(const char*, std::initializer_list<int>) { ++notifications; }
}
}
#include "gift.inc"

int main(int argc, char** argv)
{
	using namespace coop;
	assert(argc == 3);
	session.server = std::string(argv[1]) == "server";
	session.map = session.server;
	fault = argv[2];
	for (u16 id : {11, 12, 1, 2, 3})
	{
		entities_by_id[id].ID = objects[id].id = id;
		if (id < 4)
		{
			entities_by_id[id].ID_Parent = 11;
			objects[id].owner = &objects.at(11);
		}
	}
	give_plan::Plan plan;
	plan.section = "cell";
	plan.sender = 11;
	plan.receiver = 12;
	plan.recipient = 2;
	plan.amount = 20;
	for (u16 id : {1, 2, 3})
		plan.boxes.push_back({id, 30, 0, fnv1a32("source")});
	const auto intent = plan.encode();
	if (fault == "far") objects.at(12).pos.x = 100;
	if (fault == "reuse") entities_by_id.at(1).name = "replacement";
	if (fault == "version") revisions[1].set(itemtags::Box, 7);
	world_ops::Book book;
	const auto number = book.issue("character", 1);
	assert(book.admit("character", number, intent));
	const u8 reason = gifts::validate(1, intent, true);
	session.map = false;
	if (fault == "changed") objects.at(3).m_boxCurr = 25;
	auto decide = [&]() {
		return book.decide("character", number, intent, [&](world_ops::Answer& a) {
			a.reason = reason;
			if (!reason) gifts::commit(1, intent, a);
		});
	};
	auto* result = decide();
	assert(result && result == decide());
	if (fault != "ok")
	{
		assert(result->reason && result->effects.empty());
		assert(!spawns && transfers == undos && objects.at(1).m_boxCurr == 30);
		assert(entities_by_id.at(2).ID_Parent == 11 && entities_by_id.at(3).ID_Parent == 11);
		assert(transfers == (fault == "move" ? 1u : fault == "spawn" ? 2u : 0u));
		return 0;
	}
	assert(!result->reason && result->effects.size() == 4 && spawns == 1 && transfers == 2 && !undos);
	assert(objects.at(1).m_boxCurr == 10 && entities_by_id.at(4).a_elapsed == 20);
	for (u16 id : {2, 3, 4}) assert(entities_by_id.at(id).ID_Parent == 12);
	for (u16 id : {1, 2, 3, 4}) assert(revisions.at(id).get(itemtags::Box) == 1);
	gifts::announce(1, intent, *result);
	assert(sends == 1 && snapshots == 3);
	if (session.server)
	{
		session.map = true;
		objects.at(1).m_boxCurr = 30;
		revisions[1] = {};
		assert(gifts::apply(intent, *result, false, false));
		assert(objects.at(1).m_boxCurr == 10 && notifications == 0);
		session.map = false;
	}
	objects.at(1).m_boxCurr = 26;
	revisions[1] = {};
	assert(gifts::apply(intent, *result, true, true));
	assert(gifts::apply(intent, *result, true, false));
	assert(objects.at(1).m_boxCurr == 6 && notifications == 1);
	return 0;
}
