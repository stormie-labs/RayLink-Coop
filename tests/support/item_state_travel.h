// Stand-ins for the engine objects around the inventory pump and both travel handlers.
// The slice uses separate object registries for the player and the deciding process.
struct CSE_ALifeItemAmmo : CSE_Abstract { u16 a_elapsed{}, m_boxSize{}; };
struct CSE_ALifeItemWeapon : CSE_ALifeInventoryItem
{
	struct Flags { void assign(u8) {} } m_addon_flags;
	struct { u8 grenades_count{}, grenades_type{}; } a_elapsed_grenades;
	u16 a_elapsed{};
	u8 ammo_type{};
};
struct CSE_ALifeItemWeaponMagazined : CSE_ALifeItemWeapon { u8 m_u8CurFireMode{}; };
struct CSE_ALifeItemWeaponShotGun : CSE_ALifeItemWeapon { std::vector<u8> m_AmmoIDs; };
struct CSE_ALifeItemWeaponMagazinedWGL : CSE_ALifeItemWeapon
{
	bool m_bGrenadeMode{};
};
UpgradeList spawn_upgrade_list(const shared_str&, const UpgradeList& upgrades, bool) { return upgrades; }

struct CSE_ALifeSpaceRestrictor { Fvector o_Position; };
struct CSE_ALifeLevelChanger : CSE_ALifeSpaceRestrictor
{
	u16 m_tNextGraphID = 2;
	u32 m_dwNextNodeID = 3;
	Fvector m_tNextPosition, m_tAngles;
} exit_zone;
struct CSE_ALifeDynamicObject : CSE_Abstract { u16 ID = 500, m_tGraphID = 0; u32 m_tNodeID = 0; Fvector o_Position; } avatar;
CSE_ALifeDynamicObject second;
struct TestAI
{
	bool get_alife() const { return true; }
	TestAI& alife() { return *this; }
	TestAI& objects() { return *this; }
	TestAI& game_graph() { return *this; }
	CSE_ALifeDynamicObject* object(u16 id, bool) { return id == avatar.ID ? &avatar : id == second.ID ? &second : nullptr; }
	bool valid_vertex_id(u16) { return true; }
	TestAI* vertex(u16) { return this; }
	u32 level_vertex_id() const { return 3; }
	void teleport_object(u16, u16, u32, const Fvector&) {}
} test_ai;
TestAI& ai() { return test_ai; }
TestAI& alife_rw() { return test_ai; }
namespace GameGraph { using _GRAPH_ID = u16; }
#include "item_arrival.inc"
bool _valid(const Fvector&) { return true; }
using CObject = CActor;
CActor* g_actor = &actor;
struct { u32 dwPrecacheFrame = 0; } Device;
namespace join
{
struct Peer { u16 proxy; bool loading; bool prepared{}; u64 sent_at{}; };
using HostPeer = Peer;
u64 g_join_serial = 0;
xr_set<PeerId> g_guards;
std::array<u32, kMaxPeerSlots> g_completed_joins{};
struct { u32 epoch = 0, world_seen = 1, loaded_ignored{}, joins_refused{};
	bool reset_pending{}, load_issued{}, swap_done{};
	u16 my_proxy{};
	u64 receive_started{};
	JoinGate gate;
	xr_vector<PeerId> precache_wait;
	xr_map<PeerId, Peer> peers; } g_join;

void on_travel_scan(PeerId, Reader&);
u16 proxy_of_peer(PeerId);
bool host_player_in_world(u16);
bool host_serves_current_world();
u16 to_local(u16 id) { return id - 100; }
bool group_moves() { return false; }
void face_arrival(u16, const Fvector&) {}
bool host_rejoin_peer(PeerId, const char*);
float exit_distance(const CSE_ALifeSpaceRestrictor& r, const Fvector& p) { return &r == &exit_zone ? p.x : 0.f; }
}
namespace sync
{
xr_set<PeerId> g_joining;
void host_begin_join(PeerId);
bool host_peer_joining(PeerId);
}
namespace net
{
void host_flush(PeerId) {}
xr_set<PeerId> g_overflow;
u64 g_overflow_drops = 0;
void host_join_incomplete(PeerId);
bool host_queue_overflow(PeerId);
}
namespace money
{
void host_on_peer_in_world(PeerId) {}
// The decider's book: every change in order, a peer whose change fails.
std::map<PeerId, u32> balances;
std::vector<std::pair<PeerId, s64>> changes;
PeerId refuse = kInvalidPeer;
bool block_return = false;
u16 holder_of(PeerId peer) { return peer ? join::proxy_of_peer(peer) : 0; }
PeerId account(u16 holder) { return holder ? holder == avatar.ID ? 1 : 2 : 0; }
std::string character_key_of(u16 holder) { return std::to_string(holder); }
bool read_balance(u16 holder, u32& out)
{
	const auto found = balances.find(account(holder));
	if (found == balances.end()) return false;
	out = found->second;
	return true;
}
void write_balance(u16 holder, u32 value)
{
	const auto peer = account(holder);
	const s64 delta = s64(value) - balances.at(peer);
	if (peer == refuse || (delta > 0 && block_return)) return;
	balances[peer] = value;
	changes.emplace_back(peer, delta);
	trace += delta < 0 ? '$' : '+';
}
void send_balance(PeerId, u32) {}
#include "item_charges.inc"
}
namespace debug { void host_on_peer_in_world(PeerId) {} }
namespace events { bool dropped_before_live(coop::Msg, u64&) { return false; } }
namespace trade { void client_on_item_state(u16) {} }

namespace numbered { constexpr u8 kOperation = 0xF0; void incoming(PeerId, Reader&) {} void left(PeerId) {} }
namespace items
{
constexpr size_t kMaxBlob = 4096;
constexpr u8 kFactsOwner = 2;
xr_map<u16, Pending> g_pending;
xr_map<PeerId, xr_vector<HeldState>> g_join_held;
void client_before_travel();
void send_travel_scan(PeerId, u32);
bool g_was_live = true, g_resync = false;
u64 g_last_modify_scan = 0, g_last_scan = 0, g_last_enforce = 0;
u32 g_last_modify = 0;
xr_set<u16> g_detached_silencers, g_left, g_proxy_items, g_releasing, g_facts_source;
xr_set<u16> g_spawn_states, g_made_here, g_forgotten, g_clear_pending, g_logged_tags;
xr_map<u16, u32> g_unload_used;
xr_map<PeerId, Stream> g_streams;
struct Applying {};
void drain_forgotten() {}
void drain_made_here() {}
void host_track_proxies(u64) {}
void host_enforce(u64) {}
u16 entity_root(CSE_Abstract* entity) { return entity->ID_Parent; }
u32 push_keeps(u16, const ItemData&) { return 0; }
int section_max_uses(const shared_str&) { return 5; }
int max_uses_here(CSE_Abstract*, CInventoryItem*) { return 5; }
void apply_object(CInventoryItem* item, const ItemData& state, bool ammo_only)
{
	if (!ammo_only && state.has_cond)
	{
		item->state.cond = state.cond;
		item->condition = float(state.cond) / 65535.f;
	}
}
Access host_access(PeerId, u16 proxy, CSE_Abstract* e)
{
	return entity_root(e) == proxy ? Access::Owned : Access::Denied;
}
void reject(Reason why, PeerId, u16, const char*) { ++g_stats.rejected[u32(why)]; }
bool late_report_of_gift(PeerId, u16, u16) { return false; }
bool host_validate_counts(CSE_Abstract*, CInventoryItem*, const ItemData& d, const char*&) { return d.uses <= 5; }
void host_sanitize(CSE_Abstract*, CInventoryItem*, ItemData&) {}
void filter_detached_silencer(u16, PeerId, ItemData&) {}
void host_push_decider(u16, PeerId, u32) {}
void host_release_box(u16, CSE_Abstract*) {}
void host_send_view(u16, CSE_Abstract*, CInventoryItem*, const Blob*, u8, PeerId) {}
bool weapon_takes(CSE_ALifeItemWeapon*, CInventoryItem*, const char* s) { return std::string(s) == "rounds"; }
bool is_ammo_section(const char* s) { return std::string(s) == "rounds"; }
void weapon_caps(CSE_ALifeItemWeapon*, CInventoryItem*, Caps& c) { c.main_cap = 6; }
using string256 = char[256];
template<class... Args> void xr_sprintf(char*, const char*, Args...) {}
struct TestSettings { int r_s32(const char*, const char*) { return 4; } } settings, *pSettings = &settings;
u32 boxed = 0;
bool spawn_box(const char*, CSE_ALifeDynamicObject* parent, u16 count)
{
	if (parent != &avatar) return false;
	boxed += count;
	return true;
}
#define PROF_EVENT(name) ((void)0)
#include "item_receive.inc"
#undef PROF_EVENT
}

struct
{
	bool load_world_pending = false;
	u64 move_sent_at = 0, load_pumped_at = 0;
	u16 move_changer = kNoId, move_refused = kNoId;
	bool move_board = false, load_pumping = false;
	xr_set<PeerId> held;
	transition::PreparedLoad load;
	u64 inventory_deadline{};
	u32 move_seq{};
	bool move_held{};
} g_load;
struct
{
	unsigned trips_refused{}, votes_sent{}, votes_refused{}, holds_applied{};
	bool zone_in{}, want{}, consent{}, guide_yes{}, held_note{}, exit_known{}, going{};
	bool board_sent_idle = true, sealing = false;
	Arrival destination;
	u32 board_sent_sig{}, view_bad{};
	u64 view_at{}, scan_hold_until{};
	u16 zone_changer{}, zone_route{}, withdrawn_from = kNoId;
	u32 want_goal{}, consent_goal{};
	u64 zone_scanned{}, released_at{}, board_ticked{};
	float my_dist{};
	Fvector exit_pos;
	transition::StateMsg view;
	transition::Board board;
	transition::Intent intent;
	transition::Hold hold;
	struct
	{
		bool set = false;
		u16 graph{};
		u32 node{};
		Fvector position, angles, from_position;
		std::string level;
		PeerId by{};
	} guide;
	u32 next_scan{};
	xr_map<PeerId, TravelScan> scans;
	bool releasing{}, board_lead_known{};
	u32 going_goal{}, board_lead{};
	u64 going_at{}, scan_started_at{}, board_sent_at{};
	transition::Status going_status;
	transition::StateMsg board_view;
	u32 attempt = 0, fare_quote = 0, departure_world = 0;
	bool awaiting_world = false;
	bool roster_left{};
	u32 fares_taken{}, fares_short{}, fares_refused{}, fares_unpriced{}, fares_poor{}, fares_differ{}, fare{}, fare_attempt{};
	u64 fares_ru{};
	Writer board_packet{256}, vote_packet{16};
	u16 direct = kNoId;
	u32 acknowledged{}, aborted{}, refreshes{}, refresh_serial{}, idle_repeats{};
	u64 ack_first{}, ack_last{};
	std::map<PeerId, u64> drained;
	struct { bool take(coop::Msg, u64) { return true; } } vote_pacer;
} g_board;
constexpr u64 kInventoryWaitMs = 8000;
bool inventory_ready(u64, bool = false) { return true; }
bool inventory_expired(u64) { return false; }
bool group_drained() { return true; }
u64 join_generation(PeerId) { return 1; }
namespace requests { void reopen_inventory() {} }
constexpr u32 kTripAnswerMs = 5000, kAfterReleaseMs = 1000, kRefusalsLogged = 5;
constexpr float kVoteReachM = transition::kReachM, kMoveReachM = 10.f, kMoveReachFarM = 50.f;
namespace travel
{
void going(u32) {}
void board_left_going() {}
void left(u32) {}
void host_started() {}
void withdraw(const char*) {}
void reset_world(u32) {}
void board_go(u32) {}
bool take_move() { return false; }
void stop(const char*) {}
}
namespace ground { bool under(float, float, float, float&, u32&) { return false; } }
bool on_map(const Fvector&) { return false; }
bool stands(CActor*) { return true; }
bool group_waits_here() { return true; }
u16 touched_exit = 105;
u16 exit_touched(CActor*) { return touched_exit; }
u16 route_touched(CActor*, u16&) { return kNoId; }
CSE_ALifeLevelChanger* exit_here(u16) { return &exit_zone; }
CSE_ALifeLevelChanger* level_changer_of_goal(u16 id) { return id == touched_exit && id != kNoId ? &exit_zone : nullptr; }
CSE_ALifeLevelChanger* level_changer_on(u16 id, int) { return level_changer_of_goal(id); }
CSE_ALifeSpaceRestrictor zone;
CSE_ALifeSpaceRestrictor* restrictor_of_level(u16 id, int) { return id == 701 || id == 702 ? &zone : nullptr; }
bool host_radius(float& r) { r = 20.f; return true; }
bool host_route_matches(u16 route, u32 goal) { return route == 701 && goal == 105; }
bool world_up() { return true; }
bool arrived_at_destination() { return true; }
void host_load_void(const char*) {}
void host_cancel_attempt(const char*, const char*);
std::string nick_of_peer(PeerId) { return {}; }
std::string nick_of(PeerId) { return {}; }
std::string level_name_of(int) { return {}; }
std::string level_name_by_id(int) { return {}; }
void send_move_result(PeerId, u32, u8, u8, int) {}
struct { u32 moves_refused = 0; } g_world;
namespace coop::levels
{
bool split() { return true; }
MoveVerdict host_judge_move(PeerId, int) { return decide_move(Gate::Free, false, 1, 2); }
bool moved = false;
void host_player_moves(PeerId, int) { moved = true; }
}

namespace sync
{
using PeerStep = void (*)(PeerId);
template<class Pass> void run(const Pass& steps, PeerId id)
{
	for (auto step : steps) step(id);
}
}
namespace players { void on_peer_left(PeerId) {} }
namespace entities { void on_peer_left(PeerId) {} }
namespace dialog { void on_peer_left(PeerId) {} }
namespace trade { void on_peer_left(PeerId) {} }
namespace money { void on_peer_left(PeerId) {} }
namespace requests { void on_peer_left(PeerId) {} }
namespace syncapi { void on_peer_left(PeerId) {} }
namespace coop::levels { void on_peer_left(PeerId) {} }
namespace debug { void on_peer_left(PeerId) {} }
namespace voice { void on_peer_left(PeerId) {} }
namespace net { xr_set<PeerId> g_queues; void host_drop(PeerId); }
struct CUIGameCustom { void HideShownDialogs() {} };
CUIGameCustom* CurrentGameUI() { return nullptr; }
namespace debug { void keep_own_flags_through_next_reset() {} }
namespace voice { void keep_choices_through_next_reset() {} void keep_session_state_through_next_reset() {} }
namespace players { void condition_carry_drop() {} }
namespace sync { void reset() {} } // The host and the client share the fixture, never clear the host's world.
namespace diag { void arm_destroyed_object_stacks() {} }
namespace world { void host_park_proxy(u16) {} void host_mark_proxy(u16, PeerId) {} }
namespace players { void arrival_host_entered(PeerId) {} void equip_resend() {} }
namespace entities { void host_send_online_to(PeerId) {} }
namespace objects { void host_on_peer_ready(PeerId) {} }
namespace script { int cb_int(u64) { return 0; } void queue_callback(const char*, std::initializer_list<int>) {} }
namespace join
{
void host_load_forget(PeerId, const char*) {}
void world_leaving(u32 epoch) { condition_carry_take(epoch); }
void transition_world_replaced() {} // client's screen only
void load_screen_off() {}
constexpr const char* kRejoinNewCharacter = "new character";
void host_send_owners() {}
void take_offline(u16) {}
void bring_online(u16) {}
void guard_begin(PeerId, u16) {}
bool host_precaching() { return false; }
u16 snapshot_proxy = 500;
bool host_send_world(PeerId peer)
{
	g_join.peers[peer] = {snapshot_proxy, true};
	sync::host_begin_join(peer);
	return true;
}
}
namespace coop::levels
{
void host_player_in_world(PeerId) {}
bool is_map_server() { return !mode().decides_world(); }
bool world_up() { return true; }
bool holder_writes() { return true; }
namespace mapserver { PeerId bridge_of(u16 level) { return level == 42 ? 3 : kInvalidPeer; } }
void host_send_map_now() {}
bool applied(u8) { return true; }
bool refuse(PeerId, u8, u16, u8, u8&) { return false; }
void client_flush_up() {}
struct xrCriticalSectionGuard { explicit xrCriticalSectionGuard(int) {} };
struct { int lock{}; bool logic_over{}; journal::Batcher batch; } g;
struct { journal::Batcher batch; } outbox;
}
struct
{
	struct { xr_map<PeerId, u16> seats; const auto& on() const { return seats; } } peers;
	struct { u16 level = 42; } args;
	std::bitset<kMaxPeerSlots> overflow_reported;
} me;

struct CharState { enum class CharStep { None }; };
struct { CharState::CharStep char_step{}; struct {
	bool in_choice(PeerId) { return false; }
	void forget(PeerId) {}
	void world_replaced() {}
	xr_vector<PeerId> expired(u64) { return {}; }
} choosers; } g_char;
struct Arrival;
struct Mover;
struct FILETIME {};
void GetSystemTimeAsFileTime(FILETIME*) {}
constexpr int M_CHANGE_LEVEL = 1, TRUE = 1;
int net_flags(int flags) { return flags; }
bool host_has_company() { return !mgr().session().peers().empty(); }
size_t placed = 0;
void host_place_movers(const xr_vector<Mover>&, const Arrival&);
bool host_prepare(const xr_vector<Mover>&, u16, const FILETIME&, u64) { return true; }
void arrival_begin(const char*, int) {}
u16 level_id_of(u16 graph) { return graph; }
PeerId fallen = kInvalidPeer;
bool host_player_alive(const PeerInfo& p) { return p.id != fallen; }
CSE_ALifeSpaceRestrictor* restrictor_here(u16 id) { return restrictor_of_level(id, 0); }
unsigned view_builds = 0;
std::string goal_level_name(u32) { ++view_builds; return {}; }
bool held_input = false;
void load_screen_input(bool held) { held_input = held; }
