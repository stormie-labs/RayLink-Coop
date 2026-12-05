// Engine slice: coop_events.cpp step_parent (with valid_go, step_end_of and parent_step_waits) and client_hold_event (with
// event_kind) over stubs of the level, its server and ALife (parent_step.inc, cut by tests/tools/test_parent_step_wait.py).
// The rules are the real xrCoop/coop_spawn_wait_rules.h. The server stub accepts an ownership event as
// xrServer::Process_event_ownership does: when some game object not marked for destruction stands under the holder's id
// (is_object_valid_on_svclient) and its entity is registered (online).
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <initializer_list>
#include <map>
#include <memory>
#include <string>
#include <vector>

#include "coop_spawn_wait_rules.h"

using u8 = uint8_t;
using u16 = uint16_t;
using u32 = uint32_t;
using u64 = uint64_t;
template <class T, class U> T smart_cast(U* value) { return dynamic_cast<T>(value); }
int g_lines = 0;
template <class... T> void Msg(const char*, T...) { ++g_lines; }
void require(bool ok, const char* reason)
{
	if (!ok)
	{
		std::fprintf(stderr, "%s\n", reason);
		std::exit(1);
	}
}

constexpr u16 GE_OWNERSHIP_TAKE = 1, GE_OWNERSHIP_TAKE_MP_FORCED = 2, GE_OWNERSHIP_REJECT = 3, GE_TRADE_SELL = 4,
              GE_TRADE_BUY = 5, GE_CHANGE_POS = 6, GE_HIT = 7;
struct Fvector
{
	float x = 0, y = 0, z = 0;
};
struct NET_Packet
{
	void w_vec3(const Fvector&) {}
};

namespace coop
{
namespace events
{
constexpr u16 kNoId = 0xFFFF;
constexpr u16 kActor = 0;

struct Object // a game object of the level
{
	virtual ~Object() = default;
	u16 id = kNoId;
	std::string section;
	bool destroying = false, removed = false;
	bool getDestroy() const { return destroying; }
	bool object_removed() const { return removed; }
	const std::string& cNameSect() const { return section; }
	static void u_EventGen(NET_Packet&, u16, u16) {}
	static void u_EventSend(NET_Packet&) {}
};
using CObject = Object;
using CGameObject = Object;

struct CSE_Abstract
{
	virtual ~CSE_Abstract() = default;
	u16 ID = kNoId, ID_Parent = kNoId;
	std::string s_name;
};
struct CSE_ALifeDynamicObject : CSE_Abstract
{
	bool m_bOnline = true;
	u16 m_tGraphID = 0;
	Fvector o_Position;
	std::vector<u16> children;
};
struct CSE_ALifeInventoryItem
{
	virtual ~CSE_ALifeInventoryItem() = default;
};
struct ItemEntity : CSE_ALifeDynamicObject, CSE_ALifeInventoryItem
{
};

struct World
{
	std::map<u16, Object> objects; // the level
	std::map<u16, std::unique_ptr<CSE_ALifeDynamicObject>> entities; // ALife, online and offline
	bool mirror = true;
	bool evictable = true; // may_evict: false for the player's own character and what carries it
	std::vector<std::string> sent; // what reached the level's server or ALife, in order
} w;

struct ObjectList
{
	CObject* net_Find(u16 id) const
	{
		const auto it = w.objects.find(id);
		return it == w.objects.end() ? nullptr : &it->second;
	}
};
struct ServerStub
{
	CSE_Abstract* ID_to_entity(u16 id) const // registered: online
	{
		const auto it = w.entities.find(id);
		return it != w.entities.end() && it->second->m_bOnline ? it->second.get() : nullptr;
	}
} g_server;
struct LevelStub
{
	ObjectList Objects;
	ServerStub* Server = &g_server;
};
LevelStub& Level()
{
	static LevelStub level;
	return level;
}
bool g_pGameLevel = true;
struct DeviceStub
{
	u32 dwFrame = 1000;
} Device;

namespace world
{
CSE_Abstract* server_entity(u16 id)
{
	const auto it = w.entities.find(id);
	return it == w.entities.end() ? nullptr : it->second.get();
}
CGameObject* object_here(u16 id)
{
	CGameObject* o = id == kNoId ? nullptr : Level().Objects.net_Find(id);
	return o && !o->getDestroy() ? o : nullptr;
}
} // namespace world
namespace join
{
bool world_is_mirror() { return w.mirror; }
u16 to_host(u16 id) { return id; }
} // namespace join
namespace entities
{
struct ClientApply
{
};
} // namespace entities
namespace items
{
void client_before_take(u16) {}
} // namespace items

bool may_evict(const CObject*) { return w.evictable; }
const char* entity_name(u16) { return "item"; }

std::string said(const char* what, u16 a, u16 b) { return std::string(what) + " " + std::to_string(a) + " " + std::to_string(b); }

// xrServer::Process_event_ownership / Process_event_reject on this machine's server
void inject_item_event(u16 type, u16 dest, u16 item)
{
	const bool hand_over = type == GE_OWNERSHIP_TAKE || type == GE_TRADE_BUY;
	w.sent.push_back(said(type == GE_OWNERSHIP_TAKE ? "take" : type == GE_TRADE_BUY ? "buy" : type == GE_TRADE_SELL ? "sell" : "reject", dest, item));
	CSE_Abstract* e = world::server_entity(item);
	const CObject* o = Level().Objects.net_Find(dest);
	const bool valid = o && !o->getDestroy() && !o->object_removed();
	if (hand_over && valid && Level().Server->ID_to_entity(dest) && e->ID_Parent == kNoId)
		e->ID_Parent = dest;
	else if (!hand_over && e->ID_Parent == dest)
		e->ID_Parent = kNoId;
}

struct ObjectsStub
{
	CSE_ALifeDynamicObject* object(u16 id, bool) const
	{
		const auto it = w.entities.find(id);
		return it == w.entities.end() ? nullptr : it->second.get();
	}
};
struct ALifeStub
{
	ObjectsStub objects() const { return {}; }
};
struct AIStub
{
	ALifeStub alife() const { return {}; }
};
AIStub ai() { return {}; }
struct GraphStub
{
	void attach(CSE_ALifeDynamicObject& holder, CSE_ALifeInventoryItem* ii, u16, bool, bool)
	{
		CSE_Abstract* item = dynamic_cast<CSE_Abstract*>(ii);
		item->ID_Parent = holder.ID;
		holder.children.push_back(item->ID);
		w.sent.push_back(said("attach", holder.ID, item->ID));
	}
	void detach(CSE_ALifeDynamicObject& holder, CSE_ALifeInventoryItem* ii, u16, bool, bool)
	{
		CSE_Abstract* item = dynamic_cast<CSE_Abstract*>(ii);
		item->ID_Parent = kNoId;
		holder.children.erase(std::remove(holder.children.begin(), holder.children.end(), item->ID), holder.children.end());
		w.sent.push_back(said("detach", holder.ID, item->ID));
	}
};
struct AlifeRW
{
	GraphStub g;
	GraphStub& graph() { return g; }
	void switch_offline(CSE_ALifeDynamicObject* d)
	{
		d->m_bOnline = false;
		if (CObject* o = Level().Objects.net_Find(d->ID))
			o->destroying = true;
		w.sent.push_back("offline " + std::to_string(d->ID));
	}
	void switch_online(CSE_ALifeDynamicObject* d)
	{
		d->m_bOnline = true;
		w.sent.push_back("online " + std::to_string(d->ID));
	}
};
AlifeRW& alife_rw()
{
	static AlifeRW rw;
	return rw;
}

struct Counters
{
	u64 parents_waited = 0, events_held = 0;
} g_ic;
spawn_wait::WaitBook g_parent_wait, g_event_wait;
struct LogBudgetStub
{
	bool allow() { return true; }
} g_spawn_wait_log;

#include "parent_step.inc"

void object(u16 id, const char* section)
{
	Object& o = w.objects[id];
	o = Object();
	o.id = id;
	o.section = section;
}
CSE_ALifeDynamicObject& entity(u16 id, const char* section, bool online, bool item)
{
	std::unique_ptr<CSE_ALifeDynamicObject> e(item ? new ItemEntity : new CSE_ALifeDynamicObject);
	e->ID = id;
	e->s_name = section;
	e->m_bOnline = online;
	CSE_ALifeDynamicObject& ref = *e;
	w.entities[id] = std::move(e);
	return ref;
}
Step step(u16 item, u16 parent)
{
	ParentTarget t;
	t.parent = parent;
	return step_parent(item, t);
}
bool sent_only(std::initializer_list<std::string> what) { return w.sent == std::vector<std::string>(what); }

constexpr u16 kItem = 301, kHolder = 200, kOwner = 100;

void run_step(const std::string& mode)
{
	entity(kItem, "medkit", true, true);
	object(kItem, "medkit");
	if (mode == "copy-holder-online")
	{
		entity(kHolder, "stalker_new", true, false);
		object(kHolder, "stalker_old"); // the stale copy of the id's old entity
		require(step(kItem, kHolder) == Step::Wait && w.sent.empty(), "nothing goes to the server while a stale copy stands under the holder's id");
		require(step(kItem, kHolder) == Step::Wait, "a second try in the same frame waits too");
		++Device.dwFrame;
		require(step(kItem, kHolder) == Step::Wait && w.sent.empty(), "the copy still stands: the step waits");
		w.objects[kHolder].destroying = true; // evicted: on its way out
		++Device.dwFrame;
		require(step(kItem, kHolder) == Step::Wait && w.sent.empty(), "the copy is on its way out: the step waits");
		w.objects.erase(kHolder); // the destroy queue freed it; the new entity's spawn is still in the prefetch queue
		++Device.dwFrame;
		require(step(kItem, kHolder) == Step::Wait && w.sent.empty(), "the new object is still to come: nothing goes offline");
		object(kHolder, "stalker_new");
		++Device.dwFrame;
		require(step(kItem, kHolder) == Step::Done && sent_only({"take 200 301"}), "the item goes into the new object, once");
		require(g_ic.parents_waited == 1 && g_lines == 1, "one wait, one line");
		require(g_parent_wait.size() == 0, "the wait is over");
	}
	else if (mode == "copy-holder-offline")
	{
		entity(kHolder, "stalker_new", false, false); // offline here: no spawn of it comes, nothing evicts the copy
		object(kHolder, "stalker_old");
		require(step(kItem, kHolder) == Step::Wait && sent_only({"offline 301"}), "the item goes the offline way, not to the copy");
		require(step(kItem, kHolder) == Step::Done && sent_only({"offline 301", "attach 200 301"}), "and is attached in ALife");
	}
	else if (mode == "copy-item-online")
	{
		entity(kItem, "medkit", true, true);
		object(kItem, "bandage"); // a stale copy under the item's id; the new item's spawn waits for it
		entity(kHolder, "stalker", true, false);
		object(kHolder, "stalker");
		require(step(kItem, kHolder) == Step::Wait && w.sent.empty(), "the copy under the item's id is not moved");
		object(kItem, "medkit");
		++Device.dwFrame;
		require(step(kItem, kHolder) == Step::Done && sent_only({"take 200 301"}), "the new item is moved");
	}
	else if (mode == "copy-item-offline")
	{
		entity(kItem, "medkit", false, true);
		object(kItem, "bandage");
		entity(kHolder, "stalker", false, false);
		require(step(kItem, kHolder) == Step::Done && sent_only({"attach 200 301"}), "an offline item is attached in ALife; its id's copy is not moved");
	}
	else if (mode == "holder-to-come")
	{
		entity(kHolder, "stalker", true, false); // its M_SPAWN is in the level's queues
		require(step(kItem, kHolder) == Step::Wait && w.sent.empty(), "nothing goes offline while the holder's object is still to come");
		object(kHolder, "stalker");
		++Device.dwFrame;
		require(step(kItem, kHolder) == Step::Done && sent_only({"take 200 301"}), "then the item goes into it");
	}
	else if (mode == "transfer-after-wait")
	{
		entity(kOwner, "trader", true, false);
		object(kOwner, "trader");
		w.entities[kItem]->ID_Parent = kOwner;
		entity(kHolder, "stalker_new", true, false);
		object(kHolder, "stalker_old");
		require(step(kItem, kHolder) == Step::Wait && w.sent.empty(), "the item stays with its holder while the copy stands");
		object(kHolder, "stalker_new");
		++Device.dwFrame;
		require(step(kItem, kHolder) == Step::Done && sent_only({"sell 100 301", "buy 200 301"}), "then a transfer, as before");
	}
	else if (mode == "player-copy")
	{
		w.evictable = false;
		entity(kHolder, "actor_new", true, false);
		object(kHolder, "actor_old");
		require(step(kItem, kHolder) == Step::Done && sent_only({"take 200 301"}), "a copy that may not leave takes it as before");
		require(g_ic.parents_waited == 0, "no wait");
	}
	else if (mode == "live-holder")
	{
		entity(kHolder, "stalker", true, false);
		object(kHolder, "stalker");
		require(step(kItem, kHolder) == Step::Done && sent_only({"take 200 301"}), "a live holder takes it at once");
		require(g_ic.parents_waited == 0 && g_lines == 0, "no wait, no line");
	}
	else if (mode == "offline-holder")
	{
		entity(kHolder, "stalker", false, false);
		require(step(kItem, kHolder) == Step::Wait && sent_only({"offline 301"}), "an offline holder: the offline way, as before");
	}
	else if (mode == "not-a-mirror")
	{
		w.mirror = false;
		entity(kHolder, "stalker_new", true, false);
		object(kHolder, "stalker_old");
		require(step(kItem, kHolder) == Step::Done && sent_only({"take 200 301"}), "outside a mirror: stock");
	}
	else
		require(false, "unknown scenario");
}

void run_hold(const std::string& mode)
{
	if (mode == "hold-coming")
	{
		entity(kHolder, "stalker", true, false); // registered, no object: its M_SPAWN is postponed
		require(client_hold_event(kHolder, GE_OWNERSHIP_TAKE), "a hand-over waits for the object still to come");
		require(client_hold_event(kHolder, GE_OWNERSHIP_REJECT), "a take-out behind it keeps its place");
		require(!client_hold_event(kHolder, GE_HIT), "other events run");
		require(g_ic.events_held == 2 && g_lines == 1, "two held, one line");
		object(kHolder, "stalker");
		++Device.dwFrame;
		require(!client_hold_event(kHolder, GE_OWNERSHIP_TAKE), "then it runs on the new object");
	}
	else if (mode == "hold-gone")
	{
		entity(kHolder, "stalker", false, false); // offline: not registered, nothing comes
		require(!client_hold_event(kHolder, GE_OWNERSHIP_TAKE), "no object and nothing coming: as it comes");
		w.entities.clear();
		require(!client_hold_event(kHolder, GE_OWNERSHIP_TAKE), "no entity: as it comes");
	}
	else if (mode == "hold-copy")
	{
		entity(kHolder, "stalker_new", true, false);
		object(kHolder, "stalker_old");
		require(client_hold_event(kHolder, GE_OWNERSHIP_TAKE), "a hand-over to a stale copy waits");
	}
	else if (mode == "hold-bounded")
	{
		entity(kHolder, "stalker", true, false);
		for (u32 i = 0; i < spawn_wait::kMaxWaitFrames; ++i, ++Device.dwFrame)
			require(client_hold_event(kHolder, GE_OWNERSHIP_TAKE), "held within the bound");
		require(!client_hold_event(kHolder, GE_OWNERSHIP_TAKE), "then the stock way");
	}
	else if (mode == "hold-not-a-mirror")
	{
		w.mirror = false;
		entity(kHolder, "stalker", true, false);
		require(!client_hold_event(kHolder, GE_OWNERSHIP_TAKE), "outside a mirror: stock");
	}
	else
		require(false, "unknown scenario");
}
} // namespace events
} // namespace coop

int main(int argc, char** argv)
{
	require(argc == 2, "scenario required");
	const std::string mode = argv[1];
	if (mode.rfind("hold-", 0) == 0)
		coop::events::run_hold(mode);
	else
		coop::events::run_step(mode);
	return 0;
}
