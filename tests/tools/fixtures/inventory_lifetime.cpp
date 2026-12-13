// Release slices. The level, network and renderer are doubles. Inventory callbacks
// cross into the same LuaJIT that executes the UI and supplies the request stack.
#include "support/fake_mode.h"
#include "coop_container_rules.h"
#include "coop_moves.h"
#include "coop_lua_errors.h"
#include "coop_id_lease.h"
#include <lua.hpp>
#include <cstdarg>
#include <cmath>
#include <chrono>
#include "coop_debug_rules.h"
#include <functional>
#include <stdexcept>

using u8 = uint8_t;
using u16 = uint16_t;
using u32 = uint32_t;
using u64 = uint64_t;
using DWORD = u32;
using ClientID = int;
using xr_string = std::string;
template<class T> using xr_vector = std::vector<T>;
template<class T, class U> T smart_cast(U* p) { return dynamic_cast<T>(p); }
#define VERIFY(...)
#define VERIFY2(...)
#define VERIFY3(...)
#define R_ASSERT(...)
#define R_ASSERT2(...)
#define MASTER_GOLD
#define NODEFAULT throw std::runtime_error("bad placement")
constexpr bool TRUE = true, FALSE = false;
#include "xrMessages.h"
constexpr u16 GRENADE_SLOT = 3, BACKPACK_SLOT = 4, HELMET_SLOT = 5;
bool OnServer();
#define SILENCE
#define todo(x)
constexpr u16 NO_ACTIVE_SLOT = 0, mmDeadBodySearch = 4;
constexpr float PI = 3.14159f;
constexpr int BroadcastCID = 0;
bool IsGameTypeSingle() { return true; }
int net_flags(...) { return 0; }
int xr_strcmp(const char* l, const char* r) { return std::strcmp(l, r); }
struct { u32 dwFrame = 17; } Device;
int failures = 0;
void check(bool ok, const char* why)
{
	if (!ok) { ++failures; std::fprintf(stderr, "FAIL: %s\n", why); }
}
std::string make_string(const char* fmt, ...)
{
	char line[2048];
	va_list args;
	va_start(args, fmt);
	std::vsnprintf(line, sizeof line, fmt, args);
	va_end(args);
	return line;
}
std::vector<std::string> lines;
void Msg(const char* fmt, ...)
{
	char line[2048];
	va_list args;
	va_start(args, fmt);
	std::vsnprintf(line, sizeof line, fmt, args);
	va_end(args);
	lines.emplace_back(line);
}
size_t matches(const char* needle)
{
	return std::count_if(lines.begin(), lines.end(), [=](const auto& line) { return line.find(needle) != line.npos; });
}
lua_State* L;
int stack_reads = 0;
struct CALifeSimulatorBase;
bool simulate_alife = false, graph_present = true, release_query = false;
constexpr u32 vertex_count = 16;
struct AI
{
	AI& script_engine() { return *this; }
	void script_log(int, const char*) { check(false, "invalid owner"); }
	void print_stack() { ++stack_reads; } // Release with Core.isDebug() false never reaches Msg
	lua_State* lua() { ++stack_reads; return L; }
	bool get_alife() { return simulate_alife; }
	bool get_game_graph() { return graph_present; }
	AI& game_graph() { check(graph_present, "game graph read while absent"); return *this; }
	bool valid_vertex_id(u32 id) { return id < vertex_count; }
	AI* vertex(u32 id) { check(id < vertex_count, "game vertex read outside the graph"); return this; }
	int level_id() { return 1; }
	CALifeSimulatorBase& alife();
};
AI& ai() { static AI a; return a; }
int collected = 0;
int read_frame(lua_State* state, int depth, lua_Debug* frame)
{
	++collected;
	return lua_getstack(state, depth, frame);
}
#define lua_getstack read_frame
#include "stack.inc"
#undef lua_getstack
namespace coop
{
t::FakeMode* active;
Mode& mode() { return *active; }
namespace debug
{
struct Session { bool live = false; bool active() const { return live; } } session;
Session& mgr() { return session; }
ServerState g_server;
StateMsg g_seen;
bool g_seen_any = false;
#include "switch.inc"
void enable(bool enabled)
{
	// The world console switches, the other processes receive its state.
	if (switch_allowed(session.live, true) == Operator::Ok)
	{
		if (enabled) g_server.switch_on(Source::Console);
		else g_server.switch_off();
		g_seen = g_server.message();
		g_seen_any = true;
	}
	check(on() == (session.live && enabled), "debug only in a live session");
}
}
namespace requests
{
enum class Phase { Off, Hosting, Live, LoadingWorld };
struct LocalSession
{
	Phase phase() const
	{
		if (!debug::session.live) return Phase::Off;
		return mode().decides_world() ? Phase::Hosting : Phase::Live;
	}
};
LocalSession mgr() { return {}; }
bool is_mirror() { return has(mode().roles(), ProcessRole::Mirror); }
#include "mirror.inc"
}
}
struct NET_Packet
{
	void write_start() { B.count = 0; }
	void read_start() { pos = 0; }
	struct { u8 data[256]{}; u32 count = 0; } B;
	void w_u8(u8 v) { B.data[B.count++] = v; }
	void w_u16(u16 v) { w_u8(u8(v)); w_u8(u8(v >> 8)); }
	void w_u32(u32 v) { w_u16(u16(v)); w_u16(u16(v >> 16)); }
	u32 pos = 0;
	u32 r_tell() const { return pos; }
	void r_seek(u32 offset) { pos = offset; }
	bool r_eof() const { return pos >= B.count; }
	u8 r_u8() { if (r_eof()) throw std::runtime_error("short event"); return B.data[pos++]; }
	u16 r_u16() { u16 lo = r_u8(); return lo | (u16(r_u8()) << 8); }
	void r_u16(u16& v) { v = r_u16(); }
	u32 r_u32() { u32 lo = r_u16(); return lo | (u32(r_u16()) << 16); }
	void r_vec3(struct Fvector&) { throw std::runtime_error("unexpected drop position"); }
	void w_begin(u16 v) { B.count = 0; w_u16(v); }
	void w(const void* p, u32 size) { std::memcpy(B.data + B.count, p, size); B.count += size; }
};
struct CInventoryBox;
struct CGameObject;
struct CInventory;
struct CInventoryOwner;
struct CObject
{
	virtual ~CObject() = default;
	virtual CInventoryBox* cast_inventory_box() { return nullptr; }
	virtual void net_Relcase(CObject*) {}
	bool visible = true, enabled = true;
	void setVisible(bool v) { visible = v; }
	void setEnabled(bool v) { enabled = v; }
	u16 id = 42;
	CObject* parent = nullptr;
	bool live = true;
	u16 ID() const { return id; }
	u16 object_id() const { return id; }
	bool getDestroy() const { return !live; }
	CObject* H_Parent() const { return parent; }
	void H_SetParent(CObject* p, bool = false) { parent = p; }
	void SetTmpPreDestroy(bool value) { pending = value; }
	bool pending = false;
	std::string cName() const { return "object"; }
	void u_EventGen(NET_Packet&, u16, u16) {}
	void u_EventSend(NET_Packet&) { check(false, "unexpected return REJECT"); }
	virtual CGameObject* cast_game_object() { return nullptr; }
	std::string cNameSect() const { return "item"; }
	const char* cNameSect_str() const { return "item"; }
	u8 activity = 1;
	int activations = 0, deactivations = 0;
	void processing_activate() { ++activations; ++activity; }
	void processing_deactivate() { ++deactivations; check(activity > 0, "activity underflow"); --activity; }
	CObject* lua_game_object() { return live ? this : nullptr; }
	virtual CInventoryOwner* cast_inventory_owner() { return nullptr; }
};
struct CGameObject : CObject
{
	bool m_bObjectRemoved = false;
	CGameObject* cast_game_object() override { return this; }
	virtual void OnEvent(NET_Packet&, u16);
	void MoveTo(const Fvector&) {}
	void setDestroy(bool value) { live = !value; }
	bool Local() const { return true; }
	bool object_removed() const { return m_bObjectRemoved; }
	static void u_EventGen(NET_Packet& P, u32 type, u32 dest);
	static void u_EventSend(NET_Packet& P, u32 dwFlags = 0);
	void DestroyObject();
};
struct CHudItem { void SendDeactivateItem() {} };
struct CPda : CGameObject {};
struct CCustomOutfit { bool bIsHelmetAvaliable = true, bIsBackpackAvaliable = true; };
enum Place { eItemPlaceUndefined, eItemPlaceRuck, eItemPlaceSlot, eItemPlaceBelt };
struct SInvItemPlace { Place type = eItemPlaceRuck; u16 slot_id = 1; };
struct Ivector2 { int x = 1, y = 1; };
struct CInventoryItem : CGameObject
{
	CInventory* m_pInventory = nullptr;
	SInvItemPlace m_ItemCurrPlace;
	Place CurrPlace() const { return m_ItemCurrPlace.type; }
	u16 CurrSlot() const { return m_ItemCurrPlace.slot_id; }
	u16 BaseSlot() const { return base; }
	CObject& object() { return *this; }
	bool CanTake() const { return true; }
	void SetDropManual(bool) {}
	void AllowTrade() {}
	bool ruck = true, belt = false;
	u16 base = 1;
	bool Belt() const { return belt; }
	bool RuckDefault() const { return ruck; }
	void OnMoveToSlot(SInvItemPlace) {}
	void OnMoveToBelt(SInvItemPlace) {}
	void DenyTrade() {}
	void ActivateItem() {}
	CHudItem* cast_hud_item() { return nullptr; }
	bool GetDropManual() { check(live, "UpdateDropTasks read dead item"); return false; }
	struct Rect { Ivector2 rb; };
	Rect GetInvGridRect() { check(live, "sort read dead item"); return {}; }
	float Weight() const { check(live, "weight read dead item"); return 2.f; }
	void OnMoveToRuck(SInvItemPlace) {}
	void net_Destroy();
};
using PIItem = CInventoryItem*;
int singles = 0;
struct TIItemContainer : std::vector<PIItem>
{
	using vector::vector;
	using vector::erase;
	iterator erase(iterator it) { ++singles; return vector::erase(it); }
};
struct CInventoryOwner : CGameObject
{
	CInventory* inv;
	bool notify = false, actor_callback = false;
	int drops = 0, takes = 0, after = 0, updates = 0;
	void OnEvent(NET_Packet&, u16) override {}
	void OnItemDropUpdate() { ++updates; }
	void OnItemSlot(PIItem, SInvItemPlace) {}
	void OnItemBelt(PIItem, SInvItemPlace) {}
	bool CanPutInSlot(PIItem, u16) { return true; }
	CCustomOutfit* GetOutfit() { return nullptr; }
	CInventoryOwner* cast_inventory_owner() override { return this; }
	CInventory& inventory() { return *inv; }
	float MaxCarryWeight() { return 100.f; }
	void OnItemTake(PIItem) { ++takes; }
	void OnItemRuck(PIItem, SInvItemPlace) {}
	void OnItemDrop(PIItem, bool)
	{
		++drops;
		if (notify)
			check(luaL_dostring(L, actor_callback ? "dropped(true)" : "dropped(false)") == 0, "UI drop callback");
	}
};
struct Fvector { float y; void normalize() {} Fvector& mul(int) { return *this; } };
struct CWeapon : CObject { void SetActivationSpeedOverride(Fvector) {} };
int box_callbacks = 0;
namespace GameObject { constexpr int eInvBoxItemTake = 1; }
struct CActor : CInventoryOwner
{
	using inherited = CGameObject;
	bool g_Alive() { return true; }
	const char* Name() { return "actor"; }
	Fvector Direction() { return {}; }
	struct Callback { void operator()(CObject*, CObject*) { ++box_callbacks; } };
	Callback callback(int) { return {}; }
	void SelectBestWeapon(CObject*) { ++after; }
	void OnEvent(NET_Packet&, u16) override;
};
struct CShootingObject : CObject {};
struct CObjectHandler { static void set_goal(int, CGameObject*) {} };
constexpr int eObjectActionIdle = 0;
struct CAI_Stalker : CInventoryOwner
{
	using inherited = CGameObject;
	struct Physics { void in_UpdateCL() {} } physics;
	Physics* m_pPhysics_support = &physics;
	void feel_touch_deny(CObject*, int) {}
	bool GetScriptControl() { return false; }
	void on_after_take(CGameObject*) { ++after; }
	void on_ownership_reject(CObject*, bool);
	void OnEvent(NET_Packet&, u16) override;
};
CActor* Actor() { static CActor actor; return &actor; }
namespace coop::trade { bool trader_local_logic() { return coop::mode().decides_here(); } }
struct CAI_Trader : CInventoryOwner
{
	using inherited = CGameObject;
	void OnEvent(NET_Packet&, u16) override;
};
struct CInventoryBox : CGameObject
{
	using inherited = CGameObject;
	CInventoryBox* cast_inventory_box() override { return this; }
	xr_vector<u16> m_items;
	bool m_in_use = false;
	void OnEvent(NET_Packet&, u16) override;
	void net_Relcase(CObject*) override;
	void AddAvailableItems(TIItemContainer&) const;
};
namespace InventoryUtilities { bool GreaterRoomInRuck(PIItem, PIItem); }
struct CInventory
{
	CInventoryOwner* m_pOwner;
	TIItemContainer m_all, m_ruck, m_belt, m_activ_last_items;
	struct SlotEntry { PIItem m_pIItem = nullptr; bool CanBeActivated() { return true; } };
	std::vector<SlotEntry> m_slots{6};
	bool m_bSlotsUseful = true, m_bBeltUseful = true;
	u16 m_iNextActiveSlot = NO_ACTIVE_SLOT;
	u16 m_iActiveSlot = NO_ACTIVE_SLOT;
	bool m_drop_last_frame = false;
	float weight = 0;
	void CalcTotalWeight() { weight = 0; for (auto* item : m_all) weight += item->Weight(); }
	float TotalWeight() const { return weight; }
	void InvalidateState() {}
	CInventoryOwner* GetOwner() const { return m_pOwner; }
	u16 FirstSlot() const { return 1; }
	u16 LastSlot() const { return 5; }
	PIItem ItemFromSlot(u16 slot) const { return m_slots.at(slot).m_pIItem; }
	u16 GetActiveSlot() { return m_iActiveSlot; }
	u16 GetNextActiveSlot() { return m_iNextActiveSlot; }
	PIItem ActiveItem() { return ItemFromSlot(m_iActiveSlot); }
	void SetPrevActiveSlot(u16) {}
	bool IsSlotBlocked(PIItem) { return false; }
	PIItem SameSlot(u16, PIItem, bool) { return nullptr; }
	void UpdateDropTasks();
	void UpdateDropItem(PIItem);
	void Activate(u16, bool = false);
	bool Slot(u16, PIItem, bool = false, bool = false);
	bool Belt(PIItem, bool);
	bool CanPutInSlot(PIItem, u16) const;
	bool CanPutInBelt(PIItem);
	bool InSlot(const CInventoryItem*) const;
	bool InBelt(PIItem p) { return std::find(m_belt.begin(), m_belt.end(), p) != m_belt.end(); }
	u32 BeltWidth() const { return 5; }
	bool InRuck(PIItem p) const { return std::find(m_ruck.begin(), m_ruck.end(), p) != m_ruck.end(); }
	bool CanPutInRuck(PIItem) const;
	bool CanTakeItem(PIItem) const;
	void Take(CGameObject*, bool, bool);
	bool Ruck(PIItem, bool);
	bool DropItem(CGameObject*, bool, bool);
};
struct UI
{
	int rejects = 0, takes = 0;
	UI& GetActorMenu() { return *this; }
	CInventoryBox* box = nullptr;
	CInventoryBox* GetInvBox() { return box; }
	int GetMenuMode() { return box ? mmDeadBodySearch : 0; }
	CInventoryOwner* GetPartner() { return nullptr; }
	void OnInventoryAction(PIItem, u16 type) { if (type == GE_OWNERSHIP_REJECT) ++rejects; else if (type == GE_OWNERSHIP_TAKE) ++takes; }
} ui;
UI* CurrentGameUI() { return coop::mode().actor_is_player() ? &ui : nullptr; }
struct GameState { void OnDestroy(CGameObject*) {} } game;
GameState& Game() { return game; }
struct CLevel
{
	struct Feel { void feel_touch_deny(CObject*, int) {} } m_feel_deny;
	bool Server = true, demo = false;
	bool IsServer();
	bool IsDemoPlayStarted() { return demo; }
	u32 timeServer() { return 0x12345678; }
	void cl_Process_Event(u16, u16, NET_Packet&);
	// The local server's dispatch of a client message (xrServer::Process_event).
	std::function<void(NET_Packet&)> send;
	void Send(NET_Packet& P, u32)
	{
		if (send) send(P);
		else check(false, "unexpected return REJECT");
	}
	struct
	{
		std::vector<CObject*> all;
		int finds = 0;
		u32 o_count() { return u32(all.size()); }
		CObject* o_get_by_iterator(u32 i) { return all.at(i); }
		void net_Unregister(CObject* obj)
		{
			all.erase(std::remove(all.begin(), all.end(), obj), all.end());
		}
		CObject* net_Find(u16 id) { ++finds; for (auto* o : all) if (o->ID() == id) return o; return nullptr; }
	} Objects;
	CObject* CurrentViewEntity() { return Objects.all.front(); }
	void RemoveObject_From_4CrPr(CObject*) {}
} level;
auto* g_pGameLevel = &level;
auto& Level() { return level; }
bool OnServer() { return Level().IsServer(); }
namespace ScriptStorage { constexpr int eLuaMessageTypeError = 1; }
namespace luabind
{
using object = int;
template<class T> using functor = std::function<T(object, CObject*)>;
}
struct CScriptGameObject
{
	CObject& object() { return *level.CurrentViewEntity(); }
	void IterateRuck(luabind::functor<bool>, luabind::object);
};
struct xrClientData {} client;
struct CSE_Abstract
{
	virtual ~CSE_Abstract() = default;
	u16 ID = 42, ID_Parent = 7;
	bool freed = false;
	int frees = 0;
	struct Children : std::vector<u16>
	{
		using vector::operator=;
		void erase_fast(iterator it) { erase(it); }
	} children;
	std::string s_name = "sample";
	const char* name() { return s_name.c_str(); }
	const char* name_replace() { return s_name.c_str(); }
	xrClientData* owner = &client;
	bool m_bALifeControl = false;
};
namespace ALife { using _OBJECT_ID = u16; using OBJECT_IT = std::vector<u16>::iterator; }
namespace GameGraph { using _GRAPH_ID = u16; }
#define IC inline
#define CopyMemory std::memcpy
struct CSE_ALifeInventoryItem;
struct CSE_ALifeDynamicObject : CSE_Abstract
{
	bool m_bOnline = true;
	int m_story_id = 0, o_Position = 0, m_tNodeID = 0, m_fDistance = 0;
	u16 m_tGraphID = 0;
	bool used_ai_locations() { return true; }
	void on_unregister() {}
	void detach(CSE_ALifeInventoryItem*, ALife::OBJECT_IT*, bool, bool);
} holder;
struct CSE_ALifeInventoryItem : CSE_ALifeDynamicObject
{
	CSE_Abstract* base() { return this; }
	bool attached() { return ID_Parent != 0xffff; }
} server_item, sibling, second_sibling;
struct Registry
{
	std::map<u16, CSE_ALifeDynamicObject*> entries;
	void add(u16 id, CSE_ALifeDynamicObject* obj) { check(entries.emplace(id, obj).second, "id still registered"); }
	void remove(u16 id, bool optional = false) { check(entries.erase(id) == 1 || optional, "missing registry entry"); }
	CSE_ALifeDynamicObject* object(u16 id, bool optional = false)
	{
		auto i = entries.find(id);
		check(optional || i != entries.end(), "missing ALife object");
		return i == entries.end() ? nullptr : i->second;
	}
};
struct CALifeLevelRegistry : Registry
{
	using inherited = Registry;
	int level_id() { return 1; }
	void add(CSE_ALifeDynamicObject*);
	void remove(CSE_ALifeDynamicObject*, bool);
};
struct CALifeGraphRegistry
{
	CALifeLevelRegistry current;
	CALifeLevelRegistry* m_level = &current;
	CALifeLevelRegistry& level() { return current; }
	// The per-vertex lists: only the index is checked, as the real array is indexed by vertex.
	struct Vertices
	{
		struct One { struct List { void remove(u16) {} } list; List& objects() { return list; } };
		One one[vertex_count];
		One& operator[](u32 id) { check(id < vertex_count, "vertex list read outside the graph"); return one[id]; }
	} m_objects;
	// As the guarded CALifeGraphRegistry::add: no level entry by an invalid vertex.
	void add(CSE_ALifeDynamicObject* obj, u16 vertex) { if (ai().game_graph().valid_vertex_id(vertex)) level().add(obj); }
	void remove(CSE_ALifeDynamicObject*, u16, bool = true);
	void detach(CSE_Abstract&, CSE_ALifeInventoryItem*, u16, bool, bool = true);
};
struct CALifeSimulatorBase
{
	Registry registry;
	CALifeGraphRegistry graph_registry;
	Registry& objects() { return registry; }
	CALifeGraphRegistry& graph() { return graph_registry; }
	struct Aux { void remove(int) {} void remove(CSE_ALifeDynamicObject*, bool = false) {} } aux;
	Aux& scheduled() { return aux; }
	Aux& story_objects() { return aux; }
	Aux& smart_terrains() { return aux; }
	Aux& groups() { return aux; }
	void unregister_object(CSE_ALifeDynamicObject*, bool);
	void release(CSE_Abstract*, bool);
	struct Local { void entity_Destroy(CSE_Abstract* e) { check(release_query, "unexpected ALife query"); e->freed = true; ++e->frees; } } local;
	Local& server() { return local; }
};
CALifeSimulatorBase& AI::alife() { static CALifeSimulatorBase a; return a; }
bool present = true, holder_present = true, sibling_present = false, second_present = false;
int holder_reads = 0, missing_reads = 0;
namespace coop::world
{
CSE_Abstract* server_entity(u16 id)
{
	if (id == holder.ID) { ++holder_reads; return holder_present ? &holder : nullptr; }
	if (id == sibling.ID && sibling_present) return &sibling;
	if (id == second_sibling.ID && (sibling_present || second_present)) return &second_sibling;
	if ((id == 99 || (id == 43 && !sibling_present)) && ++missing_reads > 12) throw std::runtime_error("destroy loop revisited missing child without progress");
	return id == server_item.ID && present ? &server_item : nullptr;
}
}
namespace coop::entities
{
void host_on_entity_released(u16) {}
}

#include "lifetime.inc"
#include "inventory.inc"
using string64 = char[64];
using LPCSTR = const char*;
#define xr_sprintf sprintf_s
struct CStringTable
{
	struct Unit { const char* c_str() { return "kg"; } };
	Unit translate(const char*) { return {}; }
};
struct Fvector2 { float x = 0, y = 0; };
struct CUIActorMenu
{
	struct WeightLabel
	{
		std::string text;
		void SetText(const char* value) { text = value; }
		void AdjustWidthToText() {}
		Fvector2 GetWndPos() { return {}; }
		Fvector2 GetWndSize() { return {}; }
		void SetWndPos(Fvector2) {}
	} label;
	WeightLabel* m_PartnerWeight = &label;
	WeightLabel* m_PartnerBottomInfo = &label;
	float m_PartnerWeight_end_x = 0;
	struct Partner
	{
		bool is_alive() { return true; }
		Partner& inventory() { return *this; }
		void AddAvailableItems(TIItemContainer&, bool, bool) { check(false, "search used partner instead of box"); }
	};
	Partner* m_pPartnerInvOwner = nullptr;
	CInventoryBox* m_pInvBox = nullptr;
	TIItemContainer* m_pDeadBodyBagList = nullptr;
	const char* m_sort_kinds[2] = {"s_all", "s_filtered"};
	int filter = 0;
	int current_sort_mode() { return filter; }
	float CalcItemsWeight(TIItemContainer* list)
	{
		float weight = 0;
		for (auto* item : *list) weight += item->Weight();
		return weight;
	}
	void UpdateDeadBodyBag();
};
#include "delivery.inc"
#include "game_object.inc"

int iterate(lua_State* state)
{
	CScriptGameObject{}.IterateRuck([&](int, CObject* obj) {
		lua_pushvalue(state, 2);
		lua_pushnil(state);
		lua_getglobal(state, obj ? "neighbor" : "missing");
		lua_call(state, 2, 0);
		return false;
	}, 0);
	return 0;
}
void run_lua(const char* code)
{
	if (luaL_dostring(L, code)) throw std::runtime_error(lua_tostring(L, -1));
}
struct game_sv_GameState { void u_EventGen(NET_Packet&, u16, u16); };
void deliver(u16 owner, u16 type, u16 id)
{
	NET_Packet p;
	game_sv_GameState{}.u_EventGen(p, type, owner);
	p.w_u16(id);
	if (type == GE_OWNERSHIP_REJECT) p.w_u8(1);
	check(p.r_u16() == 8 && p.r_u32() == level.timeServer(), "M_EVENT header");
	const u16 event = p.r_u16(), target = p.r_u16();
	level.cl_Process_Event(target, event, p);
}

void invalid_reject(u16 owner, u16 item)
{
	__try { deliver(owner, GE_OWNERSHIP_REJECT, item); }
	__except (1) { check(false, "access violation on non-actor parent"); }
}

void removal(const std::string& scenario)
{
	const bool invalid = scenario == "mismatch" || scenario == "other" || scenario == "absent" || scenario == "npc-parent";
	const bool plays = coop::mode().actor_is_player();
	const bool actor_path = invalid || scenario == "actor" || (plays && scenario != "npc");
	const bool slot = scenario == "active" || scenario == "inactive" || scenario == "damaged";
	const bool belt = scenario == "belt";
	const bool trade = scenario == "trade";
	CActor actor, other;
	CAI_Stalker npc;
	CInventoryOwner& owner = actor_path ? static_cast<CInventoryOwner&>(actor) : npc;
	owner.id = actor_path ? 0 : 7;
	other.id = 8;
	npc.id = 7;
	CInventory inv{&owner};
	owner.inv = &inv;
	CInventoryItem item, neighbor, next;
	neighbor.id = 43;
	next.id = 44;
	next.ruck = false;
	next.base = 2;
	next.m_ItemCurrPlace = {eItemPlaceSlot, 2};
	item.ruck = !slot && !belt;
	item.belt = belt;
	if (slot) item.m_ItemCurrPlace.type = eItemPlaceSlot;
	if (belt)
	{
		item.base = NO_ACTIVE_SLOT;
		item.m_ItemCurrPlace.type = eItemPlaceBelt;
	}
	level.Objects.all = {&owner, &item, &neighbor, &next};
	if (plays)
	{
		owner.notify = true;
		owner.actor_callback = actor_path;
		lua_register(L, "iterate", iterate);
		run_lua("dofile('tests/lua/support/mod_source.lua'); dofile('tests/lua/support/script_sets.lua'); "
			"neighbor={section=function() return 'neighbor' end}; "
			"dropped,refresh=dofile('tests/lua/support/inventory_window.lua')(build_script('gamma','ui_inventory'), iterate)");
	}
	auto take = [&](PIItem p) { deliver(owner.id, trade ? GE_TRADE_BUY : GE_OWNERSHIP_TAKE, p->id); };
	take(&item);
	check(item.parent == &owner && item.m_pInventory == &inv && inv.weight == 2, "first TAKE");
	check(item.CurrPlace() == (slot ? eItemPlaceSlot : belt ? eItemPlaceBelt : eItemPlaceRuck), "first placement");
	check(item.activity == int(slot || belt), "first activity");
	take(&neighbor);
	if (slot) take(&next);
	const int unique = slot ? 3 : 2;
	const bool active = slot && scenario != "inactive";
	inv.m_iActiveSlot = active ? 1 : slot ? 2 : NO_ACTIVE_SLOT;
	inv.m_iNextActiveSlot = slot ? 2 : NO_ACTIVE_SLOT;
	if (scenario == "reuse")
	{
		NET_Packet destroy;
		level.cl_Process_Event(item.id, GE_DESTROY, destroy);
		check(!item.getDestroy() && item.parent == &owner && inv.weight == 4 && !owner.drops,
			"surviving server id forbids speculative detach");
	}
	if (scenario == "quickswitch") inv.m_activ_last_items = {&item, &neighbor, &item};
	if (invalid)
	{
		CObject* parent = scenario == "absent" ? nullptr : scenario == "other" ? static_cast<CObject*>(&other) :
			scenario == "npc-parent" ? static_cast<CObject*>(&npc) : &neighbor;
		item.parent = parent;
		invalid_reject(owner.id, item.id);
		check(item.parent == parent && !item.pending && owner.drops == 0 && inv.weight == 4, "foreign reject untouched");
		check(matches("REJECT owner mismatch") == int(coop::debug::on()), "report mismatch before actor early return");
		item.parent = &owner;
	}
	const bool corrupt = scenario == "mixed" || scenario == "damaged";
	const bool repeat = !invalid && !corrupt && scenario != "clean";
	if (corrupt)
	{
		neighbor.id = item.id;
		inv.m_all.push_back(&item);
		inv.m_ruck.insert(inv.m_ruck.end(), {&item, &item});
		inv.m_belt = {&item, &item};
		if (slot) inv.m_slots[3].m_pIItem = &item;
		item.m_ItemCurrPlace.type = slot ? eItemPlaceRuck : eItemPlaceUndefined;
		inv.CalcTotalWeight();
	}
	if (repeat)
	{
		if (scenario == "direct") inv.Take(&item, !actor_path, actor_path);
		else take(&item);
		check(inv.m_all.size() == unique && inv.weight == unique * 2, "repeat weight and list");
		check(item.activity == int(slot || belt) && item.deactivations == 1, "repeat activity");
		check(item.parent == &owner && item.m_pInventory == &inv && inv.m_ruck.size() == (slot || belt ? 1 : 2),
			"repeat placement and parent");
		check(owner.takes == unique && owner.after == unique && ui.takes == (plays ? unique : 0), "callbacks once");
		check(matches("repeated TAKE") == int(coop::debug::on()), "diagnose duplicate only while enabled");
	}
	deliver(owner.id, trade ? GE_TRADE_SELL : GE_OWNERSHIP_REJECT, item.id);
	if (scenario == "combined")
	{
		deliver(owner.id, GE_DESTROY_REJECT, item.id);
		check(item.getDestroy() && owner.drops == 1, "combined event still destroys an already detached item");
	}
	if (scenario == "quickswitch")
		check(inv.m_activ_last_items == TIItemContainer{&neighbor}, "quick switch history releases the removed item");
	if (scenario == "retake")
	{
		take(&item);
		check(item.parent == &owner && inv.weight == 4 && owner.takes == 3 && item.activity == 0,
			"valid later TAKE after REJECT");
		deliver(owner.id, GE_OWNERSHIP_REJECT, item.id);
	}
	check(!item.parent && !item.m_pInventory && item.activity == 1, "REJECT detached and balanced");
	check(inv.m_belt.empty() && inv.m_ruck == TIItemContainer{&neighbor}, "no leftover placements");
	check(inv.m_all == (slot ? TIItemContainer{&neighbor, &next} : TIItemContainer{&neighbor}) &&
		inv.weight == (unique - 1) * 2, "neighbor and weight");
	if (slot)
	{
		check(!inv.ItemFromSlot(1) && inv.ItemFromSlot(2) == &next && !inv.ItemFromSlot(3), "released slots by address");
		check(inv.GetActiveSlot() == (active ? NO_ACTIVE_SLOT : 2), "stock active slot");
		check(inv.GetNextActiveSlot() == (active && !coop::has(coop::mode().roles(), coop::ProcessRole::Mirror) ? NO_ACTIVE_SLOT : 2), "next slot");
	}
	if (corrupt && coop::debug::on()) check(matches("incomplete drop") == 1, "report damaged lists");
	if (scenario == "clean" || scenario == "off") check(lines.empty(), "quiet ordinary drop");
	NET_Packet destroy;
	if (scenario != "combined") level.cl_Process_Event(item.id, GE_DESTROY, destroy);
	check(item.getDestroy(), "DESTROY applied");
	item.net_Destroy();
	inv.UpdateDropTasks();
	const int drops = scenario == "retake" ? 2 : 1;
	check(owner.drops == drops && owner.updates == 1 && ui.rejects == drops * int(plays), "one notification per drop");
	int visits = 0;
	CScriptGameObject{}.IterateRuck([&](int, CObject* obj) {
		check(obj == &neighbor, "IterateRuck read a dead item");
		++visits;
		return false;
	}, 0);
	check(visits == 1, "one ruck entry");
	if (plays) run_lua("refresh()");
}

void measure_bulk(CInventoryOwner& owner, bool forward, bool history)
{
	singles = 0;
	constexpr int count = 2048;
	CInventory inv{&owner};
	owner.inv = &inv;
	std::vector<CInventoryItem> items(count);
	level.Objects.all = {&owner};
	for (auto& item : items)
	{
		item.parent = &owner;
		item.m_pInventory = &inv;
		item.activity = 0;
		inv.m_all.push_back(&item);
		inv.m_ruck.push_back(&item);
		if (history && inv.m_activ_last_items.size() < 32) inv.m_activ_last_items.push_back(&item);
	}
	const auto begin = std::chrono::steady_clock::now();
	for (int i = 0; i < count; ++i)
		inv.DropItem(&items[forward ? i : count - i - 1], true, true);
	const auto elapsed = std::chrono::steady_clock::now() - begin;
	std::printf("%d drops: %lld us, %d single erases\n", count,
		std::chrono::duration_cast<std::chrono::microseconds>(elapsed).count(), singles);
	check(!singles && inv.m_activ_last_items.empty() && inv.m_ruck.empty() && inv.m_all.empty() && !inv.weight && owner.drops == count,
		"no redundant placement erase before compaction");
}

void bulk()
{
	for (bool npc : {false, true})
		for (bool history : {false, true})
			for (bool forward : {false, true})
			{
				CActor actor;
				CAI_Stalker stalker;
				std::printf("%s history=%d %s ", npc ? "npc" : "actor", history ? 32 : 0, forward ? "front" : "back");
				measure_bulk(npc ? static_cast<CInventoryOwner&>(stalker) : actor, forward, history);
			}
}

namespace coop::events
{
struct xrCriticalSectionGuard { explicit xrCriticalSectionGuard(int) {} };
int g_lock;
#include "destroy_log.inc"
DestroyLog g_destroys;
std::set<u16> g_parent_changes, g_drop_positions, g_deaths, g_visuals, g_last_holder, g_local_relayed,
	g_death_targets, g_death_asked;
std::vector<u16> g_local_destroyed;
void host_on_parent_changed(u16, u16, u16) {}
#include "events.inc"
}
struct game_sv_Single : AI, game_sv_GameState
{
	virtual ~game_sv_Single() = default;
	CSE_Abstract* get_entity_from_eid(u16 id) { return coop::world::server_entity(id); }
	void OnDestroyObject(u16) {}
	void OnDetach(u16 parent, u16 id)
	{
		if (simulate_alife && alife().objects().object(id, true))
			alife().graph().detach(*get_entity_from_eid(parent), dynamic_cast<CSE_ALifeInventoryItem*>(get_entity_from_eid(id)), 0, false, false);
	}
};
struct xrServer
{
	game_sv_Single state;
	game_sv_Single* game = &state;
	std::vector<std::vector<u8>> sent;
	xrClientData* ID_to_client(int) { return &client; }
	void SendBroadcast(int, NET_Packet& p, u32) { sent.emplace_back(p.B.data, p.B.data + p.B.count); }
	CSE_Abstract* ID_to_entity(u16 id) { return game->get_entity_from_eid(id); }
	void entity_Destroy(CSE_Abstract* obj)
	{
		if (obj == &holder) holder_present = false;
		else if (obj == &sibling) sibling_present = false;
		else if (obj == &second_sibling) second_present = false;
		else present = false;
		obj->freed = true;
		++obj->frees;
	}
	xr_string ent_name_safe(u16);
	bool Process_event_reject(NET_Packet&, ClientID, u32, u16, u16, bool);
	void Process_event_destroy(NET_Packet&, ClientID, u32, u16, NET_Packet*);
};
using string1024 = char[1024];
namespace coop
{
CALifeSimulatorBase& alife_rw() { return ai().alife(); }
namespace entities
{
#include "entity_hooks.inc"
}
}
#include "alife.inc"
#include "destroy.inc"

void destroy_leaf(xrServer& server, NET_Packet& p)
{
	__try { server.Process_event_destroy(p, 0, 0, 42, nullptr); }
	__except (1) { check(false, "access violation after failed REJECT on a leaf with no event pack"); }
}

// Consume server bytes at the level boundary. Keep each receiver assertion
// between events so a later destroy cannot mask an incorrect reject.
template<class Verify> void receive(xrServer& server, Verify verify)
{
	check(server.sent.size() == 1, "single server broadcast");
	if (server.sent.empty()) return;
	NET_Packet pack;
	pack.w(server.sent.front().data(), u32(server.sent.front().size()));
	check(pack.r_u16() == M_EVENT_PACK, "destroy pack");
	while (!pack.r_eof())
	{
		NET_Packet p;
		const u8 len = pack.r_u8();
		for (u8 i = 0; i < len; ++i) p.w_u8(pack.r_u8());
		check(p.r_u16() == M_EVENT && p.r_u32() == level.timeServer(), "timestamp");
		const u16 type = p.r_u16(), target = p.r_u16();
		level.cl_Process_Event(target, type, p);
		verify(type, target);
	}
}

// A script release asks ALife itself. The ALife link is released even when the
// parent has no valid game vertex or no graph is loaded, and no vertex is read.
void alife_query_detach(const std::string& scenario)
{
	CSE_ALifeInventoryItem held;
	held.ID = 45;
	held.ID_Parent = 7;
	holder.children = {45};
	if (scenario == "alife-vertex") holder.m_tGraphID = vertex_count;
	else graph_present = false;
	coop::entities::detach_on_release(ai().alife().graph(), &holder, &held, true);
	graph_present = true;
	holder.m_tGraphID = 0;
	check(held.ID_Parent == 0xffff && holder.children.empty() && !ai().alife().graph().level().object(45, true),
		"ALife link released without a vertex read");
}

void server_failure(const std::string& scenario)
{
	xrServer server;
	NET_Packet p;
	CActor owner;
	owner.id = 7;
	CInventory inv{&owner};
	owner.inv = &inv;
	CInventoryItem item;
	level.Objects.all = {&owner, &item};
	deliver(7, GE_OWNERSHIP_TAKE, 42);
	check(inv.weight == 2 && item.parent == &owner, "held before server failure");
	simulate_alife = true;
	holder.m_bALifeControl = server_item.m_bALifeControl = true;
	auto& objects = ai().alife().objects();
	auto& current = ai().alife().graph().level();
	objects.add(7, &holder);
	objects.add(42, &server_item);
	current.add(&holder);
	const bool lost = scenario == "lost";
	if (lost) holder.children = {99, 42};
	if (scenario == "stale")
	{
		sibling_present = true;
		objects.add(43, &sibling);
		holder.children = {99, 43};
	}
	// The parent's game vertex is read only through the graph that owns it.
	if (scenario == "alife-vertex") holder.m_tGraphID = vertex_count;
	if (scenario == "alife-graph") graph_present = false;
	server.state.u_EventGen(p, GE_DESTROY, lost ? 7 : 42);
	if (lost) server.Process_event_destroy(p, 0, 0, 7, nullptr);
	else destroy_leaf(server, p);
	graph_present = true;
	holder.m_tGraphID = 0;
	check(!present && !objects.object(42, true) && !current.object(42, true), "freed id in server/object/level registry");
	for (const auto& entry : current.entries) check(!entry.second->freed, "level update visited freed item");
	if (lost)
		check(!holder_present && holder.children.empty() && current.entries.empty() && objects.entries.empty(),
			"destroy progressed past absent first child and released real child before holder");
	else
		check(holder_present && current.object(7) == &holder && objects.object(7) == &holder, "holder survives");
	if (scenario == "stale")
		check(sibling_present && sibling.ID_Parent == 7 && objects.object(43) == &sibling &&
			holder.children == std::vector<u16>{99,43} && matches("neighbor"), "diagnostic preserves valid neighbor");
	if (present) return;
	int seen = 0;
	receive(server, [&](u16 type, u16 dest) {
		++seen;
		check(!item.parent && !inv.weight && owner.drops == 1, "local item detached");
		if (type == GE_OWNERSHIP_REJECT) check(lost && !item.getDestroy(), "reject before destroy");
		else check(item.getDestroy() && owner.getDestroy() == (dest == 7), "child before owner");
	});
	check(seen == (lost ? 3 : 1), "complete destroy sequence");
	CSE_ALifeInventoryItem replacement;
	objects.add(42, &replacement);
	current.add(&replacement);
	check(current.object(42) == &replacement && objects.object(42) == &replacement, "ALife id reused");
	if (scenario == "alife-vertex" || scenario == "alife-graph") alife_query_detach(scenario);
}

// A script releases an offline item that still sits in its parent: release(item, true) runs the real
// unregister_object and the real CALifeGraphRegistry::remove, then destroys the server entity. The graph may
// be absent (ALife starts before it is read) or the parent's vertex outside it; neither is read.
void alife_release(const std::string& scenario)
{
	simulate_alife = true;
	release_query = true;
	holder.m_bALifeControl = true;
	CSE_ALifeInventoryItem held;
	held.ID = 45;
	held.ID_Parent = 7;
	held.m_bOnline = false;
	held.m_bALifeControl = true;
	auto& objects = ai().alife().objects();
	auto& current = ai().alife().graph().level();
	objects.add(7, &holder);
	objects.add(45, &held);
	current.add(&holder);
	holder.children = {45};
	const bool absent = scenario == "alife-release-graph", outside = scenario == "alife-release-vertex";
	if (outside) holder.m_tGraphID = vertex_count;
	graph_present = !absent;
	ai().alife().release(&held, true);
	graph_present = true;
	holder.m_tGraphID = 0;
	check(held.freed && held.frees == 1 && !held.m_bALifeControl, "release finished and destroyed the entity");
	check(!objects.object(45, true) && !current.object(45, true), "item left both registries");
	check(held.ID_Parent == 0xffff && holder.children.empty(), "parent lost the child");
	check(holder_present && !holder.freed && objects.object(7) == &holder && current.object(7) == &holder, "parent intact");
	CSE_ALifeInventoryItem replacement;
	replacement.ID = 45;
	objects.add(45, &replacement);
	current.add(&replacement);
	check(current.object(45) == &replacement && objects.object(45) == &replacement, "ALife id reused");
	release_query = false;
}

// Many stale ids in a holder's list: each is released, the repeating line stays within its budget.
void stale_budget()
{
	xrServer server;
	NET_Packet p;
	simulate_alife = true;
	holder.m_bALifeControl = true;
	auto& objects = ai().alife().objects();
	objects.add(7, &holder);
	ai().alife().graph().level().add(&holder);
	holder.children = {91, 92, 93, 94, 95, 96};
	server.state.u_EventGen(p, GE_DESTROY, 7);
	server.Process_event_destroy(p, 0, 0, 7, nullptr);
	check(!holder_present && holder.children.empty(), "every stale id released, the holder destroyed");
	check(matches("released stale child") == int(coop::InventoryLifetime::kLogBurst), "stale child lines within the log budget");
	check(matches("x3") == 1, "the line carries its count");
}

void missing_child(const std::string& scenario)
{
	xrServer server;
	NET_Packet p;
	simulate_alife = true;
	holder.m_bALifeControl = true;
	auto& objects = ai().alife().objects();
	auto& current = ai().alife().graph().level();
	objects.add(7, &holder);
	objects.add(43, &sibling);
	current.add(&holder);
	holder.children = {43};
	sibling.m_bOnline = scenario != "offline-child";
	if (scenario == "reused-child")
	{
		sibling_present = true;
		sibling.ID_Parent = 9;
	}
	server.state.u_EventGen(p, GE_DESTROY, 7);
	server.Process_event_destroy(p, 0, 0, 7, nullptr);
	check(objects.object(43, true) == &sibling && !sibling.freed, "unrelated or offline child survives");
	if (scenario == "blocked-child")
		check(holder_present && server.sent.empty() && holder.children.size() == 1 && sibling.ID_Parent == 7,
			"unresolved ALife attachment stops parent destroy");
	else
		check(!holder_present && holder.children.empty() &&
			(scenario == "offline-child" ? sibling.ID_Parent == 0xffff && current.object(43, true) == &sibling :
				sibling_present && sibling.ID_Parent == 9), "only detach an actual offline child");
}

// Count GE_DESTROY per id while the level applies every broadcast in order.
struct Broadcasts
{
	xrServer& server;
	size_t delivered = 0;
	std::map<u16, int> destroys;

	void apply()
	{
		for (; delivered < server.sent.size(); ++delivered)
		{
			NET_Packet pack;
			pack.w(server.sent[delivered].data(), u32(server.sent[delivered].size()));
			check(pack.r_u16() == M_EVENT_PACK, "destroy pack");
			while (!pack.r_eof())
			{
				NET_Packet p;
				const u8 len = pack.r_u8();
				for (u8 i = 0; i < len; ++i) p.w_u8(pack.r_u8());
				check(p.r_u16() == M_EVENT && p.r_u32() == level.timeServer(), "timestamp");
				const u16 type = p.r_u16(), target = p.r_u16();
				destroys[target] += type == GE_DESTROY;
				level.cl_Process_Event(target, type, p);
			}
		}
	}
};

// The real DestroyObject latches its request. A refused parent destroy must hand
// the refusal back so the same initiator completes it once the child resolves.
void retry_destroy()
{
	xrServer server;
	simulate_alife = true;
	holder.m_bALifeControl = second_sibling.m_bALifeControl = true;
	auto& objects = ai().alife().objects();
	objects.add(7, &holder);
	objects.add(43, &sibling);
	objects.add(44, &second_sibling);
	ai().alife().graph().level().add(&holder);
	second_present = true;
	sibling.ID_Parent = second_sibling.ID_Parent = 7;
	holder.children = {44, 43};
	CInventoryBox box;
	box.id = 7;
	CInventoryItem neighbor;
	neighbor.id = 44;
	level.Objects.all = {&box, &neighbor};
	deliver(7, GE_OWNERSHIP_TAKE, 44);
	check(neighbor.parent == &box && box.m_items == std::vector<u16>{44}, "box holds the live neighbor");
	level.send = [&](NET_Packet& p) {
		p.read_start();
		check(p.r_u16() == M_EVENT, "initiator sends M_EVENT");
		const u32 time = p.r_u32();
		const u16 type = p.r_u16(), dest = p.r_u16();
		check(type == GE_DESTROY && dest == 7, "initiator asks for its own destroy");
		server.Process_event_destroy(p, 0, time, dest, nullptr);
	};
	Broadcasts received{server};
	for (int attempt = 0; attempt < 5; ++attempt)
	{
		box.DestroyObject();
		received.apply();
		check(holder_present && holder.children == std::vector<u16>{43}, "parent kept while its child is unresolved");
		check(!box.object_removed() && !box.getDestroy(), "refusal reopens the initiator's latch");
	}
	check(server.sent.size() == 1 && received.destroys[44] == 1 && second_sibling.frees == 1,
		"neighbor destroyed and broadcast once before the refusal");
	check(neighbor.getDestroy() && !neighbor.parent && box.m_items.empty(), "neighbor left the box");
	check(matches("destroy stopped") == 3, "each refusal counted, lines within the log budget");
	sibling.m_bOnline = false;
	box.DestroyObject();
	received.apply();
	check(!holder_present && holder.frees == 1 && received.destroys[7] == 1 && box.getDestroy(),
		"resolved child lets the same initiator finish once");
	check(sibling.ID_Parent == 0xffff && !sibling.freed && objects.object(43) == &sibling, "offline child detached, kept");
	box.DestroyObject();
	check(server.sent.size() == 2 && received.destroys[44] == 1 && second_sibling.frees == 1, "no second completion");
	level.send = nullptr;
}

// A client's DestroyObject: the real latch, the client filter's queue (RemovalBook, as client_destroy fills it),
// the shared pacer, the host's answer and the real handling of that answer. The host is another process: it runs
// with no object of ours, so its own latch reopen finds nothing. Its broadcasts reach the client's level.
struct RemoteInitiator
{
	enum class Host { Process, NotOwner };
	xrServer server;
	coop::lease::RemovalBook<const CSE_Abstract*> book;
	coop::lease::DestroyPacer pacer;
	CInventoryBox box;
	std::vector<CObject*> mine;
	Broadcasts received{server};
	Host host = Host::Process;
	u64 now = 1000;
	u32 seq = 0;
	int asks = 0, answered_busy = 0;

	RemoteInitiator()
	{
		box.id = 7;
		level.send = [&](NET_Packet& p) {
			p.read_start();
			check(p.r_u16() == M_EVENT, "initiator sends M_EVENT");
			p.r_u32();
			const u16 type = p.r_u16(), dest = p.r_u16();
			check(type == GE_DESTROY && dest == 7, "initiator asks for its own destroy");
			book.begin(dest, coop::Msg::ReqDestroy, coop::world::server_entity(dest)); // client_destroy
		};
	}
	~RemoteInitiator() { level.send = nullptr; }

	// One scheduler step: the item asks again if it may, the flush sends what is ready.
	void frame()
	{
		now += 50;
		box.DestroyObject();
		const u16 item = 7;
		const CSE_Abstract* entity = coop::world::server_entity(item);
		if (!entity || !book.ready(item, entity, now) || !pacer.take(now)) return;
		++asks;
		book.sent(item, ++seq);
		NET_Packet p;
		server.state.u_EventGen(p, GE_DESTROY, item);
		level.Objects.all.swap(mine);
		const bool refused = host == Host::NotOwner;
		if (!refused) server.Process_event_destroy(p, 0, 0, item, nullptr);
		level.Objects.all.swap(mine);
		const bool kept = refused || coop::world::server_entity(item);
		received.apply();
		coop::lease::RemovalBook<const CSE_Abstract*>::Verdict verdict;
		// client_on_result: Engine is the answer for an entity that outlived the host's destroy
		book.answer(item, seq, !kept, false, now, kept && !refused, &verdict);
		answered_busy += verdict.reopen;
		coop::InventoryLifetime::destroy_busy(item, verdict, coop::world::server_entity(item));
	}
};

// Hold a parent whose child the host cannot resolve yet: the same world as retry_destroy, remote initiator.
void remote_world(RemoteInitiator& remote, CInventoryItem& neighbor)
{
	simulate_alife = true;
	holder.m_bALifeControl = second_sibling.m_bALifeControl = true;
	auto& objects = ai().alife().objects();
	objects.add(7, &holder);
	objects.add(43, &sibling);
	objects.add(44, &second_sibling);
	ai().alife().graph().level().add(&holder);
	second_present = true;
	sibling.ID_Parent = second_sibling.ID_Parent = 7;
	holder.children = {44, 43};
	neighbor.id = 44;
	level.Objects.all = {&remote.box, &neighbor};
	deliver(7, GE_OWNERSHIP_TAKE, 44);
	check(neighbor.parent == &remote.box, "box holds the live neighbor");
	remote.mine = {};
}

bool remote_role(const char* role) { return !std::strcmp(role, "coop_client") || !std::strcmp(role, "server_client"); }

// Transient refusal, then success. The two remote roles run the client path; the others have their own
// destroy (retry_destroy) and no host to ask.
void remote_destroy(const char* role, const std::string& scenario)
{
	if (!remote_role(role)) return;
	RemoteInitiator remote;
	CInventoryItem neighbor;
	remote_world(remote, neighbor);
	auto& objects = ai().alife().objects();
	check(!remote.box.object_removed(), "latch open before the first ask");
	remote.frame();
	check(remote.asks == 1 && remote.answered_busy == 1 && !remote.box.object_removed() && !remote.box.getDestroy(),
		"Engine answer reopens the remote initiator's latch");
	check(holder_present && neighbor.getDestroy() && remote.received.destroys[44] == 1, "partial pack delivered once");
	if (scenario == "remote-permanent")
	{
		remote.host = RemoteInitiator::Host::NotOwner;
		remote.frame(); // the pause of the first retry has not passed
		remote.box.DestroyObject();
		for (int i = 0; i < 40; ++i) remote.frame();
		check(remote.asks <= 2, "a permanent answer ends the asking");
		check(remote.box.object_removed() || remote.asks == 2, "latch stays closed after a permanent answer");
		const int asks = remote.asks;
		for (int i = 0; i < 40; ++i) remote.frame();
		check(remote.asks == asks && holder_present && matches("destroy of 7") == 0, "no request loop");
		return;
	}
	remote.frame(); // 50 ms after the answer: inside the pause
	check(remote.asks == 1, "a retry waits for its pause");
	int waited = 1;
	while (remote.asks == 1 && waited < 10) { remote.frame(); ++waited; }
	check(remote.asks == 2 && waited >= 2, "asked again after the pause");
	sibling.m_bOnline = false;
	for (int i = 0; i < 12; ++i) remote.frame();
	check(remote.asks == 3 && !holder_present && remote.box.getDestroy() && remote.received.destroys[7] == 1,
		"destroy completes once");
	check(sibling.ID_Parent == 0xffff && objects.object(43) == &sibling, "offline child detached, kept");
	for (int i = 0; i < 20; ++i) remote.frame();
	check(remote.asks == 3 && remote.received.destroys[7] == 1 && remote.received.destroys[44] == 1, "no second completion");
}

// A child that never frees: the asks stop at the bound with one log line, a new world starts the count again.
void remote_exhausted(const char* role)
{
	if (!remote_role(role)) return;
	RemoteInitiator remote;
	CInventoryItem neighbor;
	remote_world(remote, neighbor);
	for (int i = 0; i < 400; ++i) remote.frame();
	check(remote.asks == int(1 + coop::lease::kDestroyReopens) && holder_present, "bounded asks");
	check(remote.box.object_removed() && matches("still busy on the host") == 1, "one line for the exhausted asks");
	remote.book.clear(); // a new world
	remote.box.m_bObjectRemoved = false;
	for (int i = 0; i < 400; ++i) remote.frame();
	check(remote.asks == 2 * int(1 + coop::lease::kDestroyReopens), "asks again in the next world");
}

// The refusal comes from a child's child: one partial pack, one completion of the root.
void remote_nested(const char* role)
{
	if (!remote_role(role)) return;
	RemoteInitiator remote;
	simulate_alife = true;
	holder.m_bALifeControl = second_sibling.m_bALifeControl = server_item.m_bALifeControl = true;
	auto& objects = ai().alife().objects();
	objects.add(7, &holder);
	objects.add(42, &server_item);
	objects.add(43, &sibling);
	objects.add(44, &second_sibling);
	ai().alife().graph().level().add(&holder);
	present = second_present = true;
	server_item.ID_Parent = second_sibling.ID_Parent = 7;
	sibling.ID_Parent = 44;
	holder.children = {42, 44};
	second_sibling.children = {43};
	CInventoryItem neighbor;
	neighbor.id = 42;
	level.Objects.all = {&remote.box, &neighbor};
	deliver(7, GE_OWNERSHIP_TAKE, 42);
	remote.frame();
	check(remote.asks == 1 && remote.server.sent.size() == 1 && remote.received.destroys[42] == 1 && holder_present &&
		second_present && second_sibling.children == std::vector<u16>{43}, "partial pack sent once by the root");
	check(!remote.box.object_removed(), "root latch reopened");
	sibling.m_bOnline = false;
	for (int i = 0; i < 20; ++i) remote.frame();
	check(!holder_present && !second_present && remote.asks == 2 && remote.server.sent.size() == 2 &&
		remote.received.destroys[7] == 1 && remote.received.destroys[44] == 1 && remote.received.destroys[42] == 1,
		"root completes once");
	check(sibling.ID_Parent == 0xffff && sibling_present == false && objects.object(43) == &sibling, "grandchild detached, kept");
}

// Boxes hold only inventory items. Another object's destroy must not search
// box lists, and a listed item leaves every box that still names it.
void box_relcase_cost()
{
	constexpr int boxes = 8, listed = 64;
	std::vector<CInventoryBox> all(boxes);
	CAI_Stalker npc;
	npc.id = 900;
	CInventoryItem item;
	item.id = 1000;
	level.Objects.all = {&npc, &item};
	for (int b = 0; b < boxes; ++b)
	{
		all[b].id = u16(100 + b);
		for (int i = 0; i < listed; ++i) all[b].m_items.push_back(u16(2000 + i));
		level.Objects.all.push_back(&all[b]);
	}
	all[0].m_items.push_back(1000);
	all[3].m_items.insert(all[3].m_items.begin(), 1000);
	level.Objects.finds = 0;
	for (auto& box : all) box.net_Relcase(&npc);
	check(level.Objects.finds == 0, "a non-item destroy reads no box list");
	for (auto& box : all) box.net_Relcase(&item);
	check(all[0].m_items.size() == listed && all[3].m_items.size() == listed && all[3].m_items.front() == 2000,
		"destroyed item leaves every box that listed it, the rest keep order");
	for (auto& box : all) check(box.m_items.size() == listed, "other ids untouched");

	// Release timings are machine dependent. Print each branch apart (a non-item, an item no box lists, a listed
	// item that really leaves), best of several passes, for the lead's HOT record.
	enum class Dying { NonItem, Absent, Listed };
	const char* names[] = {"non-item", "absent id", "listed id"};
	for (int count : {16, 64})
		for (int size : {32, 128})
		{
			std::vector<CInventoryBox> set(count);
			for (int b = 0; b < count; ++b) set[b].id = u16(100 + b);
			std::vector<CInventoryItem> items(1024);
			std::vector<CAI_Stalker> npcs(1024);
			for (size_t i = 0; i < items.size(); ++i) items[i].id = u16(3000 + i), npcs[i].id = u16(5000 + i);
			for (Dying kind : {Dying::NonItem, Dying::Absent, Dying::Listed})
			{
				double best = 1e18;
				for (int repeat = 0; repeat < 7; ++repeat)
				{
					for (auto& box : set)
					{
						box.m_items.clear();
						for (int i = 0; i < size; ++i) box.m_items.push_back(u16(2000 + i));
						if (kind == Dying::Listed) box.m_items.push_back(3000);
					}
					level.Objects.all = {nullptr};
					const auto begin = std::chrono::steady_clock::now();
					for (size_t i = 0; i < items.size(); ++i)
					{
						CObject* one = kind == Dying::NonItem ? static_cast<CObject*>(&npcs[i]) : &items[i];
						if (kind == Dying::Listed && i >= 1) break; // the one listed id leaves each box once
						level.Objects.all[0] = one; // the dying object is still registered
						for (auto& box : set) box.net_Relcase(one);
					}
					const double ns = std::chrono::duration<double, std::nano>(std::chrono::steady_clock::now() - begin).count();
					best = std::min(best, ns / (kind == Dying::Listed ? 1.0 : double(items.size())) / count);
				}
				std::printf("relcase boxes=%d ids=%d %s: %.1f ns per box (best of 7)\n", count, size, names[int(kind)], best);
			}
		}
	for (int size : {128, 512, 2048})
	{
		double best = 1e18;
		for (int repeat = 0; repeat < 7; ++repeat)
		{
			xr_vector<u16> ids;
			const auto begin = std::chrono::steady_clock::now();
			for (int i = 0; i < size; ++i) coop::container::register_box_item(ids, u16(i), false);
			best = std::min(best, std::chrono::duration<double, std::micro>(std::chrono::steady_clock::now() - begin).count());
			check(ids.size() == size_t(size), "every TAKE listed once");
		}
		std::printf("box fill %d TAKE: %.1f us (best of 7)\n", size, best);
	}
}

void orphan(bool reset)
{
	CAI_Stalker npc;
	npc.id = 7;
	CInventory inv{&npc};
	npc.inv = &inv;
	auto* item = new CInventoryItem;
	CInventoryItem next;
	next.id = 43;
	item->ruck = next.ruck = false;
	next.base = 2;
	level.Objects.all = {&npc, item, &next};
	deliver(7, GE_OWNERSHIP_TAKE, 42);
	deliver(7, GE_OWNERSHIP_TAKE, 43);
	check(inv.ItemFromSlot(1) == item && inv.ItemFromSlot(2) == &next, "two occupied physical slots");
	inv.m_iActiveSlot = 1;
	inv.m_iNextActiveSlot = 2;
	inv.m_activ_last_items = {item, &next, item};
	item->H_SetParent(nullptr);
	if (reset) item->m_ItemCurrPlace = {eItemPlaceUndefined, 0};
	deliver(7, GE_OWNERSHIP_REJECT, 42);
	check(!npc.drops && !item->parent, "no callback for stale reject");
	present = false;
	NET_Packet p;
	level.cl_Process_Event(42, GE_DESTROY, p);
	check(item->getDestroy(), "orphan accepted destroy");
	item->net_Destroy();
	level.Objects.net_Unregister(item);
	check(!inv.ItemFromSlot(1) && inv.ItemFromSlot(2) == &next, "physical orphan slot cleared");
	check(inv.GetActiveSlot() == NO_ACTIVE_SLOT && inv.GetNextActiveSlot() == 2, "orphan preserves pending neighbor");
	check(inv.m_all == TIItemContainer{&next} && inv.weight == 2 &&
		inv.m_activ_last_items == TIItemContainer{&next} && !npc.drops, "no teardown callbacks or history");
	delete item;
	if (!inv.ItemFromSlot(1)) inv.UpdateDropTasks();
}

void box_case(const std::string& scenario)
{
	CInventoryBox box;
	box.id = 7;
	box.m_in_use = coop::mode().actor_is_player();
	ui.box = &box;
	CInventoryItem item, neighbor, other, replacement;
	neighbor.id = 43;
	other.id = 44;
	level.Objects.all = {&box, &item, &neighbor, &other};
	deliver(7, GE_OWNERSHIP_TAKE, 43);
	deliver(7, GE_OWNERSHIP_TAKE, 42);
	deliver(7, GE_TRADE_BUY, 44);
	check(item.parent == &box && !item.visible && !item.enabled, "box took child");
	if (scenario == "box-release")
	{
		box.m_items.push_back(42);
		item.H_SetParent(nullptr);
		item.setDestroy(true);
		box.net_Relcase(&item);
		level.Objects.net_Unregister(&item);
		level.Objects.all.push_back(&replacement);
		TIItemContainer remaining;
		box.AddAvailableItems(remaining);
		check(box.m_items == std::vector<u16>{43,44} && remaining == TIItemContainer{&neighbor,&other},
			"release without reject cannot expose reused id");
		return;
	}
	if (scenario == "box") deliver(7, GE_OWNERSHIP_TAKE, 42);
	check(box.m_items == std::vector<u16>{43,42,44} && ui.takes == 3 * int(box.m_in_use), "box TAKE and UI once");
	if (scenario == "box-legacy") box.m_items.insert(box.m_items.end(), {42,42});
	const bool listed = scenario != "box-failed";
	sibling_present = true;
	holder.children = {43,44};
	if (listed) holder.children.push_back(42);
	xrServer server;
	NET_Packet p;
	server.state.u_EventGen(p, GE_DESTROY, 42);
	destroy_leaf(server, p);
	check(!present && holder.children == std::vector<u16>{43,44}, "server box cleared");
	int events = 0;
	receive(server, [&](u16 type, u16 dest) {
		++events;
		check(!item.parent && box.m_items == std::vector<u16>{43,44}, "box released every occurrence before callbacks");
		check(item.getDestroy() == (type == GE_DESTROY) && dest == (type == GE_DESTROY ? 42 : 7), "box event applied");
	});
	check(events == 1 + listed && item.getDestroy() && box_callbacks == int(box.m_in_use), "one detach and final destroy");
	item.net_Destroy();
	box.net_Relcase(&item);
	level.Objects.net_Unregister(&item);
	for (bool reuse : {false,true})
	{
		if (reuse) level.Objects.all.push_back(&replacement);
		TIItemContainer items;
		box.AddAvailableItems(items);
		check(items == TIItemContainer{&neighbor,&other}, "search excludes missing or reassigned id");
		if (items != TIItemContainer{&neighbor,&other}) continue;
		std::sort(items.begin(), items.end(), InventoryUtilities::GreaterRoomInRuck);
		check(items == TIItemContainer{&other,&neighbor}, "search sort order");
		CUIActorMenu menu;
		menu.m_pInvBox = &box;
		menu.m_pDeadBodyBagList = &items;
		for (int filter : {0, 1})
		{
			menu.filter = filter;
			menu.label.text.clear();
			menu.UpdateDeadBodyBag();
			check(menu.label.text == "4.0 kg", "s_all and filtered search weight");
		}
	}
}

void transfer(const std::string& scenario)
{
	CActor a;
	CAI_Trader b;
	a.id = 7;
	b.id = 8;
	CInventory first{&a}, second{&b};
	a.inv = &first;
	b.inv = &second;
	CInventoryItem item;
	level.Objects.all = {&a, &b, &item};
	deliver(7, GE_OWNERSHIP_TAKE, 42);
	check(item.parent == &a && first.weight == 2 && first.m_all.size() == 1, "initial owner");
	if (scenario == "pure")
	{
		const auto before = coop::InventoryLifetime::takes.count();
		check(coop::InventoryLifetime::repeated(first, &item) && !coop::InventoryLifetime::repeated(second, &item),
			"query observes ownership");
		check(before == coop::InventoryLifetime::takes.count() && !matches("repeated TAKE"), "query consumed diagnostic budget");
		return;
	}
	if (scenario == "direct-foreign" || scenario == "foreign")
	{
		if (scenario == "foreign") deliver(8, GE_OWNERSHIP_TAKE, 42);
		else second.Take(&item, false, false);
		check(item.parent == &a && item.m_pInventory == &first && second.m_all.empty() && !b.takes,
			"unconfirmed foreign take must not change holder");
		return;
	}
	if (scenario == "ordered" || scenario == "trader")
	{
		deliver(7, GE_TRADE_SELL, 42);
		check(!item.parent && !item.m_pInventory && first.m_all.empty() && a.drops == 1, "SELL first");
	}
	server_item.ID_Parent = 8;
	deliver(8, scenario == "handover" ? GE_OWNERSHIP_TAKE : GE_TRADE_BUY, 42);
	check(first.m_all.empty() && first.m_ruck.empty() && !first.weight && a.drops == 1, "first released before second took");
	check(item.parent == &b && item.m_pInventory == &second && second.weight == 2 && b.takes == 1, "new owner alone holds item");
	if (scenario == "handover") deliver(7, GE_OWNERSHIP_REJECT, 42);
	check(item.parent == &b && item.m_pInventory == &second && !b.drops && !first.weight, "late reject cannot undo transfer");
	holder.ID = 8;
	if (scenario != "trader") holder.children = {42};
	xrServer server;
	NET_Packet p;
	server.state.u_EventGen(p, GE_DESTROY, 42);
	destroy_leaf(server, p);
	receive(server, [&](u16 type, u16) {
		check(!item.parent && !item.m_pInventory && second.m_all.empty() && b.drops == 1, "trader detached once");
		check(item.getDestroy() == (type == GE_DESTROY), "trader delivery order");
	});
	check(!present && item.getDestroy() && !first.weight && !second.weight, "both copies gone");
}

void check_wire()
{
	check(GE_OWNERSHIP_TAKE == 1 && GE_OWNERSHIP_REJECT == 3 && GE_DESTROY == 8 &&
		GE_DESTROY_REJECT == 9 && GE_TRADE_SELL == 16 && GE_TRADE_BUY == 17, "stock game event codes");
	NET_Packet p;
	xrServer server;
	holder.children = {42};
	server.state.u_EventGen(p, GE_DESTROY, 42);
	destroy_leaf(server, p);
	const std::vector<u8> expected = {
		20,0, 13, 8,0, 0x78,0x56,0x34,0x12, 3,0, 7,0, 42,0, 1,
		10, 8,0, 0x78,0x56,0x34,0x12, 8,0, 42,0};
	check(server.sent.size() == 1 && server.sent[0] == expected, "golden reject and destroy bytes");
}

void packet()
{
	xrServer server;
	for (const bool listed : {false, true})
	{
		for (const bool external : {false, true})
		{
			present = true;
			server_item.ID_Parent = 7;
			if (listed) holder.children.push_back(42);
			CActor actor;
			CAI_Stalker npc;
			CInventoryOwner& owner = coop::mode().actor_is_player() ? static_cast<CInventoryOwner&>(actor) : npc;
			owner.id = 7;
			CInventory inv{&owner};
			owner.inv = &inv;
			CInventoryItem item;
			level.Objects.all = {&owner, &item};
			deliver(7, GE_OWNERSHIP_TAKE, 42);
			check(item.parent == &owner && inv.weight == 2, "game copy held");
			NET_Packet p, outer;
			server.state.u_EventGen(p, GE_DESTROY, 42);
			outer.w_begin(M_EVENT_PACK);
			server.sent.clear();
			if (external) server.Process_event_destroy(p, 0, 0, 42, &outer);
			else destroy_leaf(server, p);
			check(!present && holder.children.empty() && server.sent.size() == size_t(!external), "server removal and send");
			if (!external)
			{
				if (server.sent.empty()) return;
				outer.B.count = 0;
				outer.w(server.sent.front().data(), u32(server.sent.front().size()));
			}
			check(outer.r_u16() == M_EVENT_PACK, "packet envelope");
			for (int index = listed ? 0 : 1; index < 2; ++index)
			{
				NET_Packet event;
				const u8 size = outer.r_u8();
				check(size == (index ? 10 : 13), "event length");
				for (int i = 0; i < size; ++i) event.w_u8(outer.r_u8());
				check(event.r_u16() == M_EVENT && event.r_u32() == level.timeServer(), "M_EVENT with time");
				const u16 type = event.r_u16(), dest = event.r_u16();
				check(type == (index ? GE_DESTROY : GE_OWNERSHIP_REJECT) && dest == (index ? 42 : 7), "event order");
				level.cl_Process_Event(dest, type, event);
				check(event.r_eof() && item.getDestroy() == bool(index) && !item.parent && !item.m_pInventory,
					"receiver detached and applied each event");
			}
			check(outer.r_eof() && inv.m_all.empty() && inv.weight == 0 && owner.drops == 1, "both copies gone");
			check(coop::events::last_destroy(42).found == (coop::debug::on() && coop::mode().decides_here()),
				"only authority keeps history");
		}
	}
	present = true;
	server.sent.clear();
	NET_Packet p;
	server.state.u_EventGen(p, GE_DESTROY, 42);
	server.Process_event_destroy(p, 0, 0, 42, nullptr);
	check(server.sent.size() == 1 && server.sent.front() == std::vector<u8>(p.B.data, p.B.data + p.B.count),
		"unparented broadcast unchanged");
}

namespace coop::requests
{
lua_errors::LogBudget g_log{2};
enum class Reason { Ok, Missing, Moved };
#include "counters.inc"
ScriptMoveCounters g_script_moves;
const char* reason_name(Reason reason) { return reason == Reason::Missing ? "missing" : "moved"; }
Reason admitted_move(u16, u16, u16, void*, xr_string&) { throw std::runtime_error("unexpected move"); }
namespace numbered { u16 reserved(u16) { return 0; } }
#include "moves.inc"
}

void diagnostic(const std::string& scenario)
{
	using namespace coop;
	const bool decides = mode().decides_here();
	CObject item, npc;
	npc.id = 7;
	item.parent = &npc;
	level.Objects.all = {&item, &npc};
	debug::enable(false);
	events::host_on_destroy(&server_item);
	debug::enable(true);
	check(!events::last_destroy(42).found, "debug off stored a destroy");
	if (scenario == "history")
	{
		for (u16 i = 0; i < container::DestroyHistory::capacity + 3; ++i)
		{
			server_item.ID = i;
			events::host_on_destroy(&server_item);
		}
		check(!events::last_destroy(2).found && events::last_destroy(3).found == decides, "oldest entries displaced");
		check(matches("first eviction") == int(decides), "report the first history eviction once");
		if (decides)
		{
			events::g_destroys.print_status();
			check(matches("3 evicted") == 1, "status reports losses");
		}
		events::host_discard();
		if (decides)
		{
			events::g_destroys.print_status();
			check(matches("0 evicted") == 1, "world change resets status");
		}
		check(!events::last_destroy(3).found, "clear history on world change");
		return;
	}
	check(!requests::host_transfer_item(42, 7, 7), "legal self transfer still uses stock");
	server_item.ID_Parent = 65535;
	events::host_on_destroy(&server_item);
	present = false;
	if (scenario == "budget" && decides)
	{
		present = true;
		for (int i = 0; i < 5; ++i)
		{
			requests::g_log.allow();
			requests::host_transfer_item(42, 7, 9);
		}
		check(matches("refused: moved") == 3, "other budget");
		lines.clear();
		present = false;
	}
	debug::enable(scenario != "quiet");
	lua_register(L, "transfer", [](lua_State* state) -> int {
		lua_pushboolean(state, coop::requests::host_transfer_item(42, 7, 7));
		return 1;
	});
	run_lua("function keep_item_hook(n) local ok; if n>0 then ok=keep_item_hook(n-1) else ok=transfer() end; "
		"return ok end; result=keep_item_hook(20)");
	lua_getglobal(L, "result");
	check(bool(lua_toboolean(L, -1)) == decides, "authority refuses, others pass through");
	if (!decides || !debug::on())
	{
		check(stack_reads == 0 && holder_reads == 0 && !collected, "no lookup or stack while off");
		check(lines.size() == size_t(decides) && matches("item 42") == int(decides) &&
			matches("refused: missing") == int(decides), "first basic refusal with reason and id");
	}
	else
	{
		check(matches("script transfer") == 1 && matches("frame 17, parent after reject 65535") == 1, "first refusal and history");
		check(matches("keep_item_hook") > 0 && lines.size() <= 10 && !matches("! [LUA]"), "bounded Release Lua frames");
		check(collected == 8, "collect only eight frames of a deep stack");
	}
	for (int i = 2; i <= 100; ++i)
	{
		const auto before = matches("script transfer");
		requests::host_transfer_item(42, 7, 7);
		const bool logged = decides && (i <= 3 || i == 100);
		check(matches("script transfer") == before + int(logged), "sample exactly 1, 2, 3 and 100");
	}
	check(matches("script transfer") == (decides ? 4 : 0) && matches("x100") == int(decides) &&
		stack_reads == (decides && debug::on() ? 4 : 0), "exact repeat budget");
	if (scenario == "release" && decides)
	{
		present = true;
		requests::host_transfer_item(42, 7, 9);
		check(matches("refused: moved") == 1, "missing budget does not suppress other refusals");
	}
}

int main(int argc, char** argv)
{
	if (argc != 3) return 2;
	const auto& role = t::mode_case(argv[2]);
	if (std::strcmp(role.name, argv[2])) return 2;
	t::FakeMode mode(role);
	coop::active = &mode;
	holder.ID = 7;
	holder.ID_Parent = 0xffff;
	sibling.ID = 43;
	second_sibling.ID = 44;
	sibling.s_name = "neighbor";
	L = luaL_newstate();
	luaL_openlibs(L);
	const std::string scenario = argv[1];
	coop::debug::session.live = std::strcmp(argv[2], "none") != 0;
	coop::debug::enable(scenario != "off");
	try
	{
		if (scenario == "wire") check_wire();
		else if (scenario == "lost" || scenario == "stale" || scenario == "alife" || scenario == "alife-vertex" ||
			scenario == "alife-graph") server_failure(scenario);
		else if (scenario == "retry-destroy") retry_destroy();
		else if (scenario == "stale-budget") stale_budget();
		else if (scenario == "alife-release" || scenario == "alife-release-vertex" || scenario == "alife-release-graph") alife_release(scenario);
		else if (scenario == "remote-destroy" || scenario == "remote-permanent") remote_destroy(argv[2], scenario);
		else if (scenario == "remote-exhausted") remote_exhausted(argv[2]);
		else if (scenario == "remote-nested") remote_nested(argv[2]);
		else if (scenario == "box-cost") box_relcase_cost();
		else if (scenario == "offline-child" || scenario == "reused-child" || scenario == "blocked-child") missing_child(scenario);
		else if (scenario == "orphan" || scenario == "undefined") orphan(scenario == "undefined");
		else if (scenario == "box" || scenario == "box-failed" || scenario == "box-legacy" || scenario == "box-release") box_case(scenario);
		else if (scenario == "handover" || scenario == "ordered" || scenario == "trader" || scenario == "foreign" ||
			scenario == "direct-foreign" || scenario == "pure") transfer(scenario);
		else if (scenario == "demo")
		{
			level.demo = true;
			check(!OnServer(), "demo playback");
			removal("clean");
			level.demo = false;
			level.Server = false;
			check(!OnServer(), "no local server");
		}
		else if (scenario == "bulk") bulk();
		else if (scenario == "combined" || scenario == "retake" || scenario == "quickswitch" || scenario == "reuse" ||
			scenario == "absent" || scenario == "other" || scenario == "npc-parent" || scenario == "active" ||
			scenario == "inactive" || scenario == "damaged" || scenario == "belt" || scenario == "direct" ||
			scenario == "actor" || scenario == "npc" || scenario == "trade" || scenario == "drop" || scenario == "mismatch" ||
			scenario == "off" || scenario == "clean" || scenario == "mixed")
			removal(scenario);
		else if (scenario == "pack") packet();
		else if (scenario == "history" || scenario == "release" || scenario == "budget" || scenario == "quiet") diagnostic(scenario);
		else { lua_close(L); return 2; }
	}
	catch (const std::exception& error) { check(false, error.what()); }
	lua_close(L);
	if (failures) for (const auto& line : lines) std::fprintf(stderr, "%s\n", line.c_str());
	return failures ? 1 : 0;
}
