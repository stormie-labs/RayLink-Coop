// Run the production transition and item-frame handlers against a controlled transport and clock.
#include "coop_transition.h"
#include "coop_limits.h"
#include "coop_ledger.h"
#include "coop_reconcile.h"
#include "coop_ui_rules.h"
#include "coop_lua_errors.h"
#include "srv/coop_levels_wire.h"
#include "srv/coop_srv_departure_rules.h"
#include "srv/coop_levels_journal.h"
#include "coop_id_lease.h"
#include "coop_spawn.h"
#include "coop_rebuild_rules.h"
#include <algorithm>
#include <cmath>
#include <set>
#include "srv/coop_levels_accept.h"
#include <mutex>
#include <cstdio>
#include <cstdarg>
#include <cstring>
#define PROF_EVENT(x)
int lines;
char message[1024];
void Msg(const char* fmt, ...) {
 ++lines;
 va_list args;
 va_start(args,fmt);
 std::vsnprintf(message,sizeof(message),fmt,args);
 va_end(args);
}
#define mode() test_mode()
namespace coop {
const char* msg_name(Msg){return "request";}
using u8=uint8_t; using u16=uint16_t; using u32=uint32_t; using u64=uint64_t;
template<class T> using xr_vector=std::vector<T>;
template<class K,class V> using xr_map=std::map<K,V>;
namespace GameGraph { using _GRAPH_ID=u32; }
struct Fvector {
 float x=0,y=0,z=0;
 float distance_to(Fvector) const { return 0; }
 void set(float,float,float){}
};
struct CCameraBase {float pitch,yaw;};
struct CObject {
 u32 cash=100; u32 get_money(){return cash;} void set_money(u32 v,bool){cash=v;}
 CObject* cast_monster_abstract(){return nullptr;}
 CObject* cast_trader_abstract(){return nullptr;}
 u16 m_group_id=kNoId,m_community_index=0,m_rank=0,m_reputation=0;
 std::map<u16,CObject*> members;
 const auto& squad_members()const{return members;}
 bool g_Alive(){return true;} bool getDestroy(){return false;}
 CCameraBase* cam_Active(){return nullptr;}
 Fvector Position() const {return {};} void MoveActor(Fvector,Fvector){}
 CObject& inventory(){return *this;} u32 ModifyFrame(){return 0;}
 u16 ID=1, ID_Parent=kNoId, m_tNextGraphID=2;
 u32 m_dwNextNodeID=4;
 Fvector o_Position,m_tNextPosition,m_tAngles;
} actor, *g_actor=&actor;
using CActor=CObject; using CSE_ALifeLevelChanger=CObject;
using CSE_ALifeDynamicObject=CObject; using CSE_ALifeSpaceRestrictor=CObject;
CActor* Actor(){return g_actor;}
bool g_pGameLevel=true,group=false,host=false;
u64 clock_ms=100;
std::vector<u8> flush_packet,board_packet;
CObject map_ring,world_ring;
bool replaced=false;
bool verifying_map=false;
struct Environment {
 Environment& game_graph(){return *this;} bool valid_vertex_id(u32){return true;}
 Environment* vertex(u32){return this;} u32 level_vertex_id(){return 1;}
 void teleport_object(u16,u32,u32,Fvector){}
 bool group_travels(){return group;} bool decides_world(){return host;} bool decides_here(){return host;}
 bool is_host(){return host;}
 void broadcast(Lane,Msg type,Writer& w){if(type==Msg::TransitionState) board_packet=w.data();}
 void send(PeerId,Lane,Msg type,Writer& w){if(type==Msg::LevelFlush) flush_packet=w.data();if(type==Msg::TransitionState) board_packet=w.data();}
 bool is_live_client(){return !host;} bool active(){return true;}
 u64 now_ms(){return clock_ms;} u32 self(){return 1;} int phase(){return 1;}
 Environment& server(){return *this;}
 bool IsFreeID(u16){return true;}void PerformIDgen(u16){}
 u32 world_epoch(){return 9;}
 Environment& session(){return *this;} bool joined(PeerId){return true;}
 std::vector<PeerInfo> players(){return {{1,PeerState::Joined},{2,PeerState::Joined}};}
 Environment& alife(){return *this;} Environment& objects(){return *this;}
 bool get_alife(){return true;} CObject* object(u16 id,bool){return id==77?(verifying_map?&map_ring:&world_ring):&actor;}
 CObject* net_Find(u16){return &actor;}
} env;
Environment& mgr(){return env;} Environment& mode(){return env;} Environment& ai(){return env;}
struct GameLevel {Environment Objects;} level;
GameLevel& Level(){return level;}
bool _valid(Fvector){return true;}
bool world_up(){return true;}
Environment& alife_rw(){return env;}
namespace net {
std::vector<u8> journal_reply;
void host_send(PeerId peer,Msg type,Writer& w){
 if(peer==10 && type==Msg::LevelJournalAck) journal_reply=w.data();
 if(peer==10 && type==Msg::EntityDestroy){
   Reader r(w.data().data(),w.data().size());
   replaced=r.u16()==77 && r.ok();
 }
}
std::vector<Msg> sent;
std::vector<std::vector<u8>> packets;
void client_send(Msg type, Writer& w){sent.push_back(type); packets.push_back(w.data());}
}
namespace sync {bool host_peer_joining(u32){return false;}}
namespace hud_text {void say(const char*,const char*){}}
namespace survival {enum class Life {Alive}; const char* life_name(Life){return "alive";} Life life_of(int){return Life::Alive;}}
namespace ground {bool under(float,float,float,float&,u32&){return true;}}
namespace vehicles {bool seated=false; bool local_seat_attached(){return seated;}}
struct lua_State {bool b; double id=0; int amount=0; std::map<int,int> receipts; bool number=true;};
constexpr int LUA_TNUMBER=3;
int lua_type(lua_State* l,int){return l->number?LUA_TNUMBER:4;}
double lua_tonumber(lua_State* l,int){return l->id;}
int lua_tointeger(lua_State* l,int){return int(l->id);}
namespace lua_api {
#include "ids.inc"
}
namespace items {int resent=0; void client_resend_state(u16){++resent;}}
void lua_newtable(lua_State* l){l->receipts.clear();}
void lua_pushinteger(lua_State* l,int n){l->amount=n;}
void lua_rawseti(lua_State* l,int,int id){l->receipts[id]=l->amount;}
bool lua_toboolean(lua_State* l,int){return l->b;} void lua_pushboolean(lua_State* l,bool b){l->b=b;}
namespace numbered {
bool waiting=false;
bool pending_locked(){return waiting;}
bool held_locked(u16){return waiting;}
void approve(PeerId,const world_ops::Proof&){}
}
using s64=int64_t;
namespace script {
struct CallbackArg {enum {Str} kind; std::string s;};
CallbackArg cb_int(s64){return {};}
void queue_callback(const char*,std::initializer_list<CallbackArg>){}

void keep_instance(u16){} void unkeep_instance(u16){}
enum class CallResult { Done, NotReady, Failed };
int attempts=0;
CallResult status=CallResult::Done;
template<class... T> CallResult call_now(T...){++attempts;return status;}
}
namespace travel {
void board_left_going(){} void going(u32){}
void request(u32,const char*,bool=false){} void stop(const char*,bool=false){}
void left(u32){} void board_go(u32){} void withdraw(const char*){} void local_refusal(const char*){}
bool take_move(){return true;} void accept(const char*){}
}
namespace join {u32 host_world_epoch(){return 9;} u16 to_host(u16);u16 to_local(u16);u32 generation_id=1; u32 world_generation(){return generation_id;}}
namespace events {u16 root_of(u16 id){return id==17?0:id;}}
namespace riders {bool carries(bool,bool,bool,bool){return false;}}
struct CWeapon {};
template<class T> T smart_cast(CObject*){return nullptr;}
namespace requests {
constexpr u16 kActor=0;
CObject* valid_go(u16){return &actor;}
std::string client_carry(u16){return "";}
u32 g_seq=0;
int g_out_lock;
bool g_inventory_sealed=false;
struct xrCriticalSectionGuard {explicit xrCriticalSectionGuard(int){}};
enum class Act { Move, Spawn, ItemEvent };
struct Action {
 Act kind=Act::Move;
 u32 item_world=0;
 u16 item=0,from=0,to=0,lease=kNoId,source=kNoId;
 u16 ge_type=0,mechanic=kNoId; u32 paid=0,hold=0; u8 flags=0;
 bool open=false;
 Fvector pos;
 std::string section; std::vector<u8> bytes; Action(int=0){}
};
std::vector<Action> g_outbox;
struct Held {size_t size(){return pending.size();} std::vector<int> pending;
 void push_back(int i){pending.push_back(i);} void clear(){pending.clear();}
 std::vector<Action> release(u16){return {};}
} g_held;
std::vector<int> g_spawn_backlog;
lease::SpecBook g_specs;
bool is_live_mirror(){return !host;}
void lease_sync_world_locked(){}
bool replacement_fenced_locked(u16){return false;}
u32 g_pool_world=1;
constexpr u8 kMoveLocal=1,kMovePos=2;
struct CSE_Abstract;
using xr_string=std::string;
#include "inflight.inc"
#include "payment.inc"
std::map<u16,Rebuild> g_rebuilds;
rebuild::Book g_rebuild_book;
u64 g_rebuilt=0,g_rebuild_refused=0;
void client_reset_rebuilds();
void client_pump_rebuilds();
struct {u64 accepted=0,rejected=0,child_dups=0,timeouts=0,not_live=0,foreign_moves=0,sent[16]={};} g_cl;
std::map<u32,Inflight> g_inflight;
struct CSE_Abstract {std::vector<u16> children; template<class T> void Spawn_Read(T&){} u16 ID=0,a_elapsed=0,m_boxSize=15,ID_Parent=0; Fvector o_Position; std::string s_name="box";} box;
using CSE_ALifeItemAmmo=CSE_Abstract;
template<class T> T smart_cast(CSE_Abstract* e){return e;}
template<class T> T _min(T a,T b){return std::min(a,b);}
void temps_sync_world(){}
bool local_zone(const char*){return false;}
bool personal_zone(const char*,u16){return false;}
CSE_Abstract* local_zone_create(const char*,Fvector,u32,u16){return nullptr;}
CSE_Abstract* make_temp(const char*,Fvector,u32,u16,u16){return &box;}
u16 lease_id=kNoId;
u16 take_lease(const char*,u16){return lease_id;}
struct LeasedTemp {u16 id,source;};
struct {int temps=0,queued=0,retried=0,confirmed=0,bad_leases=0,stale_leases=0;} g_lc;
std::vector<CSE_Abstract*> g_lua_temps;
std::map<CSE_Abstract*,LeasedTemp> g_temp_leases;
void name_with_id(CSE_Abstract*){}
bool create_leased(CSE_Abstract*,u16 id,u16){g_specs.add(id);return true;}
void return_unused_lease(u16){}
int forwarded=0;
void lua_forward(CSE_Abstract*,const char*){++forwarded;}
void F_entity_Destroy(CSE_Abstract*){}
using xr_string=std::string;
using string32=char[32];
#define xr_sprintf sprintf_s
struct CSE_ALifeTraderAbstract {};
struct CSE_ALifeInventoryBox {};
template<> CSE_ALifeTraderAbstract* smart_cast(CSE_Abstract*){return nullptr;}
template<> CSE_ALifeInventoryBox* smart_cast(CSE_Abstract*){return nullptr;}
bool is_mirror(){return true;}
std::map<std::string,u64> g_child_spawns;
namespace world {
CSE_Abstract other; CSE_Abstract* current=&box;
CSE_Abstract* server_entity(u16 id){return id==17?current:nullptr;}
CObject* object_here(u16 id){return id==17 && current?&actor:nullptr;}
}
}
namespace items {bool capture_spawn_state(requests::CSE_Abstract*,std::vector<u8>&){return false;}}
namespace requests {
#include "spawn.inc"
enum class Reason : u8 {Ok,Queued,RateLimited,Offline,NoProxy,NotAllowed,Count};
std::map<u16,Action> g_spec_actions;
struct {void confirmed(u16){}} g_clone_slots;
void mark_lease_rollback_locked(u16,std::vector<u32>&){}
}
namespace money {
using requests::xrCriticalSectionGuard;
int g_cl_lock;
u32 g_hold_seq=9;
struct ClientState {
 bool anchored=false,has_balance=false;
 u32 host_balance=0,acked=0,last=0;
 std::vector<ledger::Pending> pending;
 ledger::UpgradeHolds holds;
} g_cl;
struct {u32 holds=0,malformed=0,resent=0,balances=0,set_by_host=0;} g_c;
namespace entities {struct ClientApply {};}
lua_errors::LogBudget g_log{5};
int _max(int a,int b){return std::max(a,b);}
void queue_change(int,ledger::Cause,u32){}
bool note_allowed(ledger::MoneyNote){return false;}
void tell_note(ledger::MoneyNote,bool){}
const char* cause_name(ledger::Cause){return "";}
const char* verdict_name(ledger::Verdict){return "";}
ledger::Policy policy(){return {};}
struct {void reset(){}} g_book;
std::vector<int> g_debts;
#include "money_holds.inc"
}
namespace requests {
auto& held_money=money::g_cl.holds;
void after_clone_register(u16,bool){}
void rollback_leased(u16,const char*){}
const char* reason_name(Reason){return "";}
bool is_removal(Msg){return false;}
struct {std::optional<int> answer(u16,u32,bool,bool,u64){return {};}} g_removals;
Action removal_action(int){return {};}
std::set<u16> g_detaching_silencers;
struct CWeaponMagazined {u16 ID(){return 17;} void Detach(const char*,bool){}};
namespace entities {bool client_applying(){return false;} struct ClientApply {};}
float silencer_state(CWeaponMagazined*,bool){return 1.f;}
namespace trade {void invalidate_views(){}}
lua_errors::LogBudget g_log{5};
using CGameObject=CObject;
constexpr u32 kMaxRebuildChildren=16;
constexpr u16 M_EVENT=1,GE_DESTROY=2;
struct NET_Packet {
 u16 target=kNoId;
 void w_begin(u16){} void w_u32(u32){} void w_u16(u16 v){target=v;}
};
struct LocalLevel {
 u32 timeServer(){return 0;}
 void Send(NET_Packet& p,int){if(p.target==17) world::current=nullptr;}
} local_level;
LocalLevel& Level(){return local_level;}
int net_flags(bool,bool){return 0;}
#ifndef TRUE
#define TRUE 1
#endif
#include "rebuild.inc"
}
namespace items {int sends=0;void client_send_state_now(u16){++sends;}}
namespace requests {
constexpr u32 kResultTimeoutMs=10000;
void expire(u64 now){
#include "expire.inc"
}
#include "result.inc"
void deliver_result(u32 seq,Reason reason){
 Writer w; w.u32(seq); w.boolean(reason==Reason::Ok); w.u8(u8(reason)); w.u16(42);
 Reader r(w.data().data(),w.data().size()); client_on_result(0,r);
}
lease::HostLeases g_leases;
spawn::SpawnQueue<spawn::QueuedRequest> g_spawn_queue;
struct Req {u32 seq; u16 proxy;};
void host_sync_leases(){}
std::string spawn_budget_key(u16){return group?"host":"map";}
void reply(Req q,Reason reason,u16){deliver_result(q.seq,reason);}
void notify_queued(Req q,u16){deliver_result(q.seq,Reason::Queued);}
int new_creates=0;
void ask_again(u32 seq){
 PeerId from=1;
 Req q{seq,501};
 const auto key=spawn_budget_key(q.proxy);
 spawn::Request s; s.id=42; s.parent=q.proxy;
#include "lease_reply.inc"
 ++new_creates;
}
CSE_Abstract* lua_refuse(const char*,const char*){return nullptr;}
#include "refund.inc"
int refund(bool empty,bool timeout){
 lua_State l{true};
 lease_id=empty?kNoId:42;
 auto made=lua_create("box",{},1,1,0,true,17);
 l.b=false;
 if(empty){
   if(made || forwarded!=1 || !l.receipts.empty()) return 1;
   lua_create("box",{},1,1,0,true,17);
   return forwarded==2?0:2;
 }
 if(!made) return 3;
 g_specs.require_answer(42);
 if(timeout){
   lease::HostLeases authority;
   authority.set_epoch(1);
   std::vector<u16> bad;
   auto pick=[]()->u16{return 42;};
   authority.grant(1,1,pick,bad);
   if(!authority.spend(1,42,11) || authority.spend(1,42) || !authority.spent_by(1,42,11) || authority.spent_by(2,42,11)) return 8;
   authority.grant(2,1,pick,bad);
   if(!authority.spent_by(1,42,11) || authority.spent_by(1,42,12) || !authority.owns(2,42)) return 9;
   g_specs.sent(42,1,100);
   for(u32 n=1;n<80;n++){
     auto due=g_specs.due(100+n*lease::kAnswerTimeoutMs);
     if(!due.rollback.empty() || due.resend.size()!=(n<=lease::kMaxResends?1:0)) return 6;
     if(!due.resend.empty()) g_specs.sent(42,1,100+n*lease::kAnswerTimeoutMs);
   }
   g_specs.resume();
   if(g_specs.due(800100).resend.size()!=1) return 11;
   return g_specs.find(42)->seqs.size()<=lease::kMaxRetries+lease::kMaxResends?0:7;
 }
 g_specs.sent(42,1,100); deliver_result(1,Reason::Ok);
 if(g_specs.pending(42)) return 5;
 return 0;
}
using xrServer=Environment;
lease::ClientPool g_pool;
u32 g_lease_epoch_was=0;
bool lease_world_ready(){return true;}
std::vector<u16> g_give_back;
#include "grant.inc"
#include "queues.inc"
constexpr u8 kSpawnRiderFailed=64;
void send_create(const Action& a){
 switch(a.kind){
#include "leased_send.inc"
 }
}
u32 send_number(u64 now){
 clock_ms=now;
 Action a;a.kind=Act::Spawn;a.lease=42;a.item=501;a.section="box";
 send_create(a);
 if(net::sent.empty() || net::sent.back()!=Msg::ReqSpawn) return 0;
 auto packet=net::packets.back();net::packets.pop_back();net::sent.pop_back();
 Reader r(packet.data(),packet.size());
 u32 seq=r.u32();spawn::Request req;
 if(!spawn::read_body(r,spawn::detect(packet.data(),packet.size()),req) || req.id!=42) return 0;
 return seq;
}
#include "admit.inc"
void push(Action&& a){g_outbox.push_back(std::move(a));}
bool client_lease_waiting(u16 id){return g_specs.waiting(id);}
bool _valid(float f){return std::isfinite(f);}
constexpr u16 GE_ADDON_DETACH=3;
#include "event_gate.inc"
#include "detach.inc"
void send_transfer(const Action& a){
 switch(a.kind){
#include "transfer.inc"
 }
}
}
namespace items {
std::string order;
struct SpawnReq {};
std::mutex g_lock;
xr_vector<u16> g_touched;
xr_vector<SpawnReq> g_spawns;
bool g_split_flush=false,g_scan_now=true,g_was_live=true,g_host_precaching=false,g_resync=false;
u64 g_last_scan=0,g_last_modify_scan=0,g_last_modify=0,g_last_enforce=0;
constexpr u64 kModifyScanMs=100,kScanMs=250,kEnforceMs=1000;
u32 g_stream,g_seq;
struct {bool dwPrecacheFrame=false;} Device;
std::vector<int> g_owned,g_detached_silencers,g_left,g_proxy_items,g_unload_used,g_releasing,g_versions,
 g_uses_history,g_staged_uses,g_facts_source,g_sent;
void drain_forgotten(){} void apply_staged_uses(){} void host_track_proxies(u64){} void host_enforce(u64){}
void send_spawns(const xr_vector<SpawnReq>&){order+="S";}
void process_pending(u64){order+="P";} void scan_local(bool){order+="I";}
void send_foreign(const xr_vector<u16>&){order+="F";}
bool is_live_mirror(){return !host;}
#include "items.inc"
}
namespace levels {u16 level_of_player(PeerId);}
namespace join {
constexpr u32 kRefusalsLogged=5;
#include "states.inc"
BoardState g_board;
LoadState g_load;
struct {u32 world_seen=1; std::map<PeerId,int> peers{{1,0},{2,0}};} g_join;
u32 g_world_generation=1;
u64 generation=7;
u64 join_generation(u32 id){return id==1 || id==2 ? generation : 0;}
PeerId peer_of_proxy(u16 id){return id<=2?PeerId(id):kInvalidPeer;}
constexpr u64 kAfterReleaseMs=4000,kTripAnswerMs=10000,kInventoryWaitMs=8000;
struct NET_Packet {};
u16 level_changer_of(NET_Packet&){return 33;}
u16 to_host(u16 id){return id;} u16 to_local(u16 id){return id;}
void client_level_trip(NET_Packet&){} void client_stays_on_level(){}
void client_load_world(std::vector<u8>&){} bool prepared_save_awaited(){return false;}
const char* phase_name(int){return "";}
constexpr float kVoteReachM=5.f;
CObject* player_body_here(u32){return &actor;}
CObject* level_changer_of_goal(u16){return &actor;}
CObject* restrictor_of_level(u16,u16){return &actor;}
bool group_waits_here(){return true;} bool host_has_company(){return true;}
bool host_player_in_world(u16){return true;} bool host_player_alive(const PeerInfo&){return true;}
u16 proxy_of_peer(u32 id){return u16(id);}
u16 touched_exit=33;
u16 exit_touched(CActor*){return touched_exit;} u16 route_touched(CActor*,u16&){return kNoId;}
bool on_map(Fvector){return true;} bool stands(CActor*){return true;}
CObject* exit_here(u16){return &actor;} CObject* restrictor_here(u16){return &actor;}
float exit_distance(const CObject&,Fvector){return 1.f;}
std::string goal_level_name(u32){return "";} std::string nick_of_peer(u32){return "";}
int saves=0;
bool host_release(u32){++saves; return true;}
bool inventory_ready(u64, bool=false);
bool group_moves(){return false;}
void host_rejoin_peer(u32,const char*){}
int facing=0;
void face_arrival(u16,Fvector){++facing;}
#include "handlers.inc"
}
namespace mapserver {
PeerId bridge_of(u16){return 10;}
u16 level_of_bridge(PeerId){return 1;}
u32 bridge_index(PeerId){return 1;}
}
namespace levels {
using LevelId=u16;
struct {
 Table table;
 bool map_due=false;
 journal::Flight flight;
 journal::Batcher batch;
 journal::done::Waits done_waits;
 journal::done::SpawnFence spawn_fence;
 std::vector<int> up;
 journal::Receiver received;
 journal::done::Store done;
 std::map<u16,u64> done_at;
 u32 done_refused=0,done_kept=0,done_repeats=0;
 struct {bool connected(PeerId){return true;} struct {std::vector<int> blocks_of(u32){return {};}} grants;} keeper;
 decltype(keeper.grants) id_grants;
 u32 journal_bad=0,journal_batches=0,journal_entries=0,batches_malformed=0,batches_late=0,batches_starting=0,
     batches_in=0,batches_repeated=0,batches_gap=0,entries_in=0,carry_in=0,done_in=0,flushed_in=0,id_asks_in=0,entries_refused=0;
} g;
auto& outbox = g; auto& registry = g; auto& inbox = g; auto& leaseState = g;
LevelId level_of_vertex(u32 v){return u16(v);}
MoveVerdict host_judge_move(PeerId,LevelId){return decide_move(Gate::Free,false,1,2);}
struct {void bump(){}} g_mode_stamp;
bool split(){return true;} LevelId my_level(){return 1;}
u16 level_of_player(PeerId id){
 const auto* seat=g.table.find(id);
 return seat?seat->level:1;
}
#include "seats.inc"
}
namespace spawn_log {
using namespace requests;
using string256=char[256];
struct NET_Packet {
 int r_pos=0;
 void r_begin(u16&){}
 void r_stringZ_s(char* text){std::strcpy(text,"box");}
};
namespace rules {enum class Echo {Drop,Send};Echo client_echo(bool,bool,bool){return Echo::Send;}}
namespace story {bool applying(){return false;}}
struct {u64 spawns_forwarded=0,spawns_refused=0,echo_dropped=0;} g_c;
bool swallow(u64& n){++n;return true;}
CSE_Abstract* F_entity_Create(const char*){return &box;}
#include "diagnostic.inc"
}
namespace upgrade_test {
using shared_str=std::string;
int g_upgrades_log=0,balance=100,effects=0,local=0,committed=0,notified=0;
struct CInventoryItem;
}
namespace money {
u32 spent=0;
struct ClientSpendScope {
 u32 start=money::spent;
 u32 spent()const{return money::spent-start;}
};
void client_spend(u32 paid){upgrade_test::balance-=paid;}
}
namespace items {
using upgrade_test::CInventoryItem;
#include "upgrade_gate.inc"
#include "purchase_type.inc"
UpgradePurchase* g_purchase=nullptr;
bool claim_upgrade_payment(u16,u16&,u32&,u32&);
void touch(void*){}
u16 actor_talk_partner(){return 35;}
}
namespace requests {
constexpr u16 GE_INSTALL_UPGRADE=2;
void send_purchase(const Action& a){
 switch(a.kind){
#include "event_send.inc"
 }
}
#include "buy_event.inc"
}
namespace upgrade_test {
struct CInventoryItem {
 shared_str m_section_id="test";
 u16 object_id(){return 17;}
 u16 ID(){return 35;}
 void pre_install_upgrade(){}
 bool install_upgrade(shared_str){return true;}
 CInventoryItem* cast_game_object(){return this;}
 void* lua_game_object(){return nullptr;}
 shared_str cNameSect(){return "test";}
 void add_upgrade(shared_str name,bool loading){
   ++local;
   if(!loading) requests::client_item_event(17,requests::GE_INSTALL_UPGRADE,name.c_str(),u32(name.size()+1));
 }
};
}
namespace items {
#include "purchase.inc"
}
namespace upgrade_test {
enum UpgradeStateResult {result_ok};
struct Upgrade {
 UpgradeStateResult can_install(CInventoryItem&,bool){return result_ok;}
 shared_str section(){return "up";}
 void run_effects(bool loading){if(!loading){money::spent+=10;++effects;}}
} upgrade;
Upgrade* upgrade_verify(shared_str,shared_str){return &upgrade;}
struct Manager {bool upgrade_install(CInventoryItem&,shared_str const&,bool);};
using ::Msg;
#define FATAL(x) return false
#include "upgrade.inc"
#undef FATAL
using LPCSTR=const char*;
using CGameObject=CInventoryItem;
namespace luabind { template<class> struct functor {
 operator bool()const{return true;}
 void operator()(void*,shared_str){++notified;}
}; }
}
}
namespace luabind=coop::upgrade_test::luabind;
namespace coop {
namespace upgrade_test {
struct CUIActorMenu {
 CGameObject mechanic;
 CGameObject* GetPartner(){return &mechanic;}
 void UpdateActor(){}void SeparateUpgradeItem(){}
};
struct API {
 Manager manager;
 API& script_engine(){return *this;} API& alife(){return *this;}
 Manager& inventory_upgrade_manager(){return manager;}
 void functor(const char*,luabind::functor<void>&){}
 bool section_exist(LPCSTR){return true;}
 void script_log(int,const char*){}
} api,*pSettings=&api;
API& ai(){return api;}
namespace ScriptStorage {constexpr int eLuaMessageTypeError=0;}
template<class T,class U>T smart_cast(U* item){return static_cast<T>(item);}
struct CUIInventoryUpgradeWnd {
 CInventoryItem* m_inv_item;
 CUIActorMenu* m_pParentWnd;
 shared_str m_cur_upgrade_id="up";
 Manager& get_manager(){return api.manager;}
 void UpdateAllUpgrades(){}
 void OnMesBoxYes();
};
struct CScriptGameObject {
 CInventoryItem* target;
 CInventoryItem& object(){return *target;}
 bool InstallUpgrade(LPCSTR);
};
#define VERIFY(x) if(!(x)) return
std::string make_string(const char*,const char*){return "error";}
#include "entries.inc"
#undef VERIFY
int delayed_purchase(const std::string& name){
 using namespace requests;
 CInventoryItem item;
 CScriptGameObject obj{&item};
 auto send=[&](){
   if(!obj.InstallUpgrade("up") || g_outbox.size()!=1) return u32(0);
   send_purchase(g_outbox.front());
   g_outbox.clear();
   const auto& bytes=net::packets.back();
   Reader r(bytes.data(),bytes.size());
   u32 seq=r.u32(); ItemEventBody b;
   if(!read_item_event(r,b) || b.pay.paid!=10 || b.type!=GE_INSTALL_UPGRADE || r.remaining()) return u32(0);
   return seq;
 };
 auto view=[](u32 balance){return ledger::client_view(balance,0,{},1000,held_money.sum());};
 const auto seq=send();
 if(!seq || view(100)!=90 || local!=1 || held_money.size()!=1) return 1;
 const bool early=name.find("balance-first")!=name.npos;
 const bool accepted=early || name.find("late-yes")!=name.npos;
 auto balance_packet=[](u32 balance){
   ledger::MoneyBalanceMsg sent;
   sent.balance=balance;
   Writer w;
   ledger::write(w,sent);
   Reader update(w.ptr(),w.size());
   money::client_on_balance(kHostPeer,update);
 };
 if(early) balance_packet(90);
 const bool recycled=name.find("recycled")!=name.npos;
 const bool new_world=name.find("other-world")!=name.npos;
 const bool lost=name.find("lost-buy")!=name.npos;
 if(name.find("exit-buy")!=name.npos){
   money::reset();
   return held_money.sum()==0 && view(100)==100?0:9;
 }
 // recycled: the bought instance left this world and a new object took its id, at the very same address
 if(recycled) requests::client_object_destroyed(17);
 if(new_world) ++join::generation_id;
 expire(clock_ms+10001);
 const bool rebuilds=!recycled && !new_world;
 // the purchase's hold stays with its rebuild until the host's copy is here: the balance shown never drops the purchase
 // on the timeout's word alone
 if(held_money.sum()!=(rebuilds?10u:0u) || !g_inflight.empty()) return 2;
 if(!lost && !early) deliver_result(seq,accepted?Reason::Ok:Reason::NotAllowed);
 u64 timeouts=0;
 if(!rebuilds) return g_rebuilt?3:0;
 if(g_rebuilt!=1 || world::current || !inventory_pending(timeouts) || seal_inventory()) return 4;
 // The authoritative subtree and MoneyBalance are independent of ReqResult.
 client_pump_rebuilds();
 if(net::sent.back()!=Msg::StateDumpRequest) return 10;
 const auto& request=net::packets.back();
 Reader dump(request.data(),request.size());
 if(dump.u16()!=17 || dump.u8()!=(reconcile::Spawn|reconcile::Gone|reconcile::Died) || !dump.ok() || dump.remaining()) return 11;
 world::current=&world::other;
 local=0;
 if(accepted && !api.manager.upgrade_install(item,"up",true)) return 12;
 client_pump_rebuilds();
 if(held_money.sum()) return 13;
 if(!early) balance_packet(accepted?90:100);
 if(actor.get_money()!=(accepted?90:100) || local!=int(accepted) ||
    !g_outbox.empty() || inventory_pending(timeouts)) return 5;
 const auto next=send();
 if(!next || next==seq || held_money.size()!=1) return 6;
 deliver_result(seq,Reason::NotAllowed);
 if(g_rebuilt!=1 || held_money.sum()!=10) return 7;
 deliver_result(next,Reason::Ok);
 return !held_money.sum() && view(90)==90 && !inventory_pending(timeouts) && seal_inventory() && inventory_sealed()?0:8;
}
int purchase(bool script){
 CInventoryItem item;
 CUIActorMenu menu;
 CUIInventoryUpgradeWnd ui{&item,&menu};
 CScriptGameObject obj{&item};
 auto buy=[&](){
   if(script) return obj.InstallUpgrade("up");
   ui.OnMesBoxYes();
   return notified==1;
 };
 if(buy() || effects || balance!=100 || local || notified || !requests::g_outbox.empty()) return 1;
 if(!api.manager.upgrade_install(item,"saved",true) || local!=1 || balance!=100) return 2;
 requests::reopen_inventory();
 if(!buy() || requests::g_outbox.size()!=1) return 3;
 const auto& a=requests::g_outbox.front();
 if(a.kind!=requests::Act::ItemEvent || a.ge_type!=requests::GE_INSTALL_UPGRADE || a.item!=17 ||
    a.mechanic!=35 || a.paid!=10 || a.hold!=10 || a.bytes!=std::vector<u8>{'u','p',0}) return 4;
 // Controlled authority accepts this single valid event and charges its attached payment.
 ++committed;balance-=a.paid;
 return local==2 && balance==90 && committed==1 && effects==1?0:5;
}
}
namespace srv {
constexpr u32 kRefusalsLogged=5;
#include "world.inc"
WorldJoin g_world;
int refused;
struct {u32 dwFrame=1;} Device;
departure::MapFlushes g_flushes;
void serve_bridge(PeerId){}
std::string nick_of(PeerId){return "";}
constexpr float kMoveReachM=10,kMoveReachFarM=40;
CObject* level_changer_on(u16 id,u16){actor.m_tNextGraphID=id==33?2:1;return &actor;}
std::string level_name_of(u32){return "";}
std::string level_name_by_id(u16){return "";}
std::vector<u8> result;
void send_move_result(PeerId,u32 seq,u8 verdict,u8 reason,u16 level){
 using Result=levels::wire::LevelMoveResultMsg;
 if(verdict==Result::Refused) ++refused;
 Result msg{seq,verdict,reason,level};
 Writer w; msg.write(w); result=w.data();
}
#include "world_frame.inc"
// the real installs of a world server's and a map server's join part (their handlers are only recorded here)
struct Session {std::vector<Msg> handlers; template<class F> void on(Msg m,F){handlers.push_back(m);}};
using Endpoint=Session;
void world_on_join_request(PeerId,Reader&){}
void world_on_world_loaded(PeerId,Reader&){}
void map_on_session_reset(PeerId,Reader&){}
#include "installs.inc"
}
namespace levels {
struct IdBlock {u16 first=0,count=0;};
bool host_give_id_block(PeerId,IdBlock&){return false;}
constexpr u32 kLogBurst=5;
void journal_refused_locally(u8,u16){++g.journal_bad;}
void host_count_entry(PeerId,u8,bool){}
enum class ApplyVerdict {Applied,Refused};
constexpr u16 ring=77,body=88;
struct Registry {
 std::vector<u16> corpse{ring},player;
 void take(){
   corpse.erase(std::remove(corpse.begin(),corpse.end(),ring),corpse.end());
   player.push_back(ring);
 }
 bool unique() const {return corpse.empty() && player.size()==1 && player.front()==ring;}
} map_items,world_items;
bool reject_parent=false,skip_apply=false;
CObject& item_obj=world_ring;
struct Seen {bool move=false;u16 to=0;};
struct RootSeen {writer::Writer writer;bool ghost;};
CObject* object_of(u16 id){return id==ring?&item_obj:&actor;}
RootSeen root_seen(u16){return {writer::other(10),false};}
ApplyVerdict refuse(PeerId,u8,u16,u8 code,u8& why,const char*,Seen){why=code;return ApplyVerdict::Refused;}
ApplyVerdict refused_by(PeerId,u8,u16,accept::Verdict v,u8& why,Seen){why=v.why;return ApplyVerdict::Refused;}
ApplyVerdict applied(u8){return ApplyVerdict::Applied;}
ApplyVerdict parent_unchanged(PeerId,u16,u16,bool){return ApplyVerdict::Applied;}
void host_apply_parent(u16,u16 parent,Fvector){if(skip_apply) return;item_obj.ID_Parent=parent;world_items.take();}
namespace events {void host_on_parent_changed(u16,u16,u16){}}
ApplyVerdict host_apply_fact(PeerId author,const journal::Entry& e,u8& why,u32 epoch){
  using H=wire::LevelEntityHead;
  journal::ObjectHead h;
  if(!journal::object_of(e,h)) return ApplyVerdict::Refused;
  Reader lr=journal::layout_of(e);
  Seen seen;
  CObject* obj=object_of(h.id);
  accept::Facts f;
  f.sender=author; f.sender_level=1; f.epoch=epoch; f.exists=true; f.op=e.op;
  if(g.table.observes(1,1) && !reject_parent) f.writer=writer::other(author);
  switch(e.op){
#include "parent.inc"
  default:return ApplyVerdict::Refused;
  }
}
namespace admission {
using requests::xrCriticalSectionGuard;
struct State {
 struct Up {
   wire::LevelEntityHead::Op op;
   u16 a,b;
   journal::ObjectHead head;
   std::string info;
   u32 origin=0,seq=0;
 };
 int lock=0;
 bool logic_over=false;
 u32 done_queued=0;
 std::vector<Up> up;
 journal::done::Waits done_waits;
} g;
using JournalSender = State;
auto& outbox = g;
bool is_map_server(){return !group;}
bool holder=false;
bool holder_writes(){return holder;}
bool journal_done(uint32_t origin, uint32_t seq, const std::string& answer, bool probe, uint16_t effect = wire::kNoObject);
#include "map_done.inc"
int check(){
 if(journal_done(501,37,"",true) || journal_done(501,37,"ok",false)) return 1;
 holder=true;
 if(journal_done(501,0,"",true) || !journal_done(501,37,"",true) || !g.up.empty()) return 2;
 g.logic_over=true;
 if(journal_done(501,37,"ok",false) || journal_done(501,37,"",true) || !g.up.empty()) return 3;
 g.logic_over=false;
 if(!journal_done(501,37,"ok",false) || g.up.size()!=1 || g.done_queued!=1) return 4;
 using S=journal::done::Waits::State;
 if(g.done_waits.state(501,37)!=S::Queued) return 6;
 // the box of op 38 never reached the world: the record is refused at once, nothing goes up
 g.done_waits.effect_failed(0x9010);
 if(!journal_done(501,38,"ok",false,0x9010) || g.up.size()!=1 || g.done_waits.state(501,38)!=S::Refused) return 7;
 if(!journal_done(501,39,"ok",false,0x9011) || g.up.size()!=2 || g.up.back().a!=0x9011) return 8;
 const auto& row=g.up.front();
 return row.op==wire::LevelEntityHead::Done && row.origin==501 && row.seq==37 && row.info=="ok"?0:5;
}
}
#include "journal.inc"
void receive(const std::vector<u8>& packet){
 Reader r(packet.data(),packet.size());
 net::journal_reply.clear();
 host_on_level_journal(10,r);
 if(!net::journal_reply.empty()){
   Reader result(net::journal_reply.data(),net::journal_reply.size());
   wire::LevelJournalAckMsg ack;
   if(ack.read(result)) outbox.flight.accept(ack);
 }
}
}
namespace repair {
using CSE_ALifeMonsterAbstract=CObject;using CSE_ALifeOnlineOfflineGroup=CObject;
using CSE_ALifeTraderAbstract=CObject;using s32=int;
namespace mirror_repair {constexpr u8 kProbe=128;}
struct {int repairs_in=0,repairs_gone=0;} g_rc;
void host_answer_mirror_probe(PeerId,Reader){}
namespace world {bool server_entity(u16){return true;}bool is_player_character(CObject*){return false;}}
namespace items {void host_send_state(PeerId,u16){}}
namespace events {void host_send_parent(PeerId,CObject*){}void host_send_death(PeerId,CObject*){}}
bool online_here(CObject*){return false;}void write_switch(Writer&,CObject*,bool){}
bool send_subtree(PeerId from,CObject* e){
 if(!replaced || from!=10 || e!=&world_ring) return false;
 map_ring.ID_Parent=e->ID_Parent;
 levels::map_items=levels::world_items;
 return true;
}
#include "roster.inc"
}
int scenario(std::string name) {
 using namespace join;
 group=name.find("coop-")==0;
 auto acks=[](){
   int count=0;
   for(const auto& bytes:net::packets){
     Reader r(bytes.data(),bytes.size());
     transition::VoteMsg ack;
     if(ack.read(r) && ack.op==transition::VoteDrained && ack.barrier==712) ++count;
   }
   return count;
 };
 auto depart=[](){
   if(group){
     g_board.view.state=transition::State::Going; g_board.view.countdown_ms=712;
     transition_step(clock_ms);
   } else if(!g_load.move_held) client_level_move(33,clock_ms);
   else client_seat_holds(clock_ms);
 };
 if(name.find("-diagnostic")!=name.npos){
   depart();
   spawn_log::NET_Packet p;
   requests::box.ID_Parent=0;
   spawn_log::filter_spawn(p);
   if(!std::strstr(message,"inventory closed") || !requests::g_outbox.empty()) return 1;
   requests::reopen_inventory();
   requests::box.ID_Parent=kNoId;
   spawn_log::filter_spawn(p);
   return std::strstr(message,"host's job")?0:2;
 }
 if(name.find("-grant")!=name.npos){
   using namespace requests;
   g_specs.add(42);g_specs.add(43);
   Writer w;lease::IdsMsg{9,{42,43,44}}.write(w); Reader r(w.data().data(),w.data().size());
   client_on_lease(kHostPeer,r);
   return g_pool.take()==44 && g_pool.size()==0 && g_give_back==std::vector<u16>{42,43}?0:1;
 }
 if(name.find("-balance-first")!=name.npos || name.find("-exit-buy")!=name.npos || name.find("-late-")!=name.npos || name.find("-lost-buy")!=name.npos || name.find("-recycled")!=name.npos || name.find("-other-world")!=name.npos)
   return upgrade_test::delayed_purchase(name);
 if(name.find("-upgrade")!=name.npos){depart();return upgrade_test::purchase(name.find("script-upgrade")!=name.npos);}
 if(name.find("-addon")!=name.npos){
   using namespace requests;
   CWeaponMagazined item;
   depart();
   if(!client_detach_silencer(&item,"test") || items::sends || !g_outbox.empty() || !g_detaching_silencers.empty()) return 1;
   reopen_inventory();
   client_detach_silencer(&item,"test");client_detach_silencer(&item,"test");
   return items::sends==1 && g_outbox.size()==1 && g_outbox[0].kind==Act::ItemEvent?0:2;
 }
 if(name.find("-replacement")!=name.npos){
   using namespace requests;
   g_specs.add(42,17);
   for(u32 n=0;n<=lease::kMaxRetries;++n){
     g_specs.sent(42,1,n*lease::kAnswerTimeoutMs);
     auto d=g_specs.due((n+1)*lease::kAnswerTimeoutMs);
     if(!g_specs.is_source(17) || !d.rollback.empty() || !d.query.empty()) return 1;
     if(d.resend.size()!=(n<lease::kMaxRetries?1:0) || d.paused!=(n==lease::kMaxRetries)) return 2;
   }
   depart();
   if(g_specs.due(clock_ms).resend.size()!=1) return 3;
   deliver_result(1,Reason::Ok);
   return !g_specs.is_source(17) && !g_specs.pending(42)?0:4;
 }
 if(name.find("-probe")!=name.npos){
   using namespace requests;
   g_specs.add(42);g_specs.sent(42,1,1);g_specs.queued(1);
   for(u32 n=1;n<80;++n){
     auto d=g_specs.due(1+n*lease::kAnswerTimeoutMs);
     if(!d.rollback.empty() || !d.resend.empty() || d.query.size()!=(n<=lease::kMaxResends?1:0)) return 1;
   }
   g_specs.resume();
   if(g_specs.due(800100).query.size()!=1) return 2;
   deliver_result(1,Reason::Ok);
   return !g_specs.pending(42)?0:3;
 }
 if(name=="server-done") return levels::admission::check();
 if(name=="coop-idle-all"){
   host=true;touched_exit=kNoId;g_board.board.claim(1,33,1);g_board.board.force(33);
   host_board_step(200);host=false;
   Reader state(board_packet.data(),board_packet.size());client_on_transition_state(kHostPeer,state);
   transition_step(300);
   host=true;
   for(u64 now:{8300,10400,12500,14600}){
     board_packet.clear();host_board_step(now);if(board_packet.empty()) return 1;
   }
   board_packet.clear();host_board_step(17000);if(!board_packet.empty()) return 2;
   host=false;net::packets.clear();clock_ms=24000;transition_step(clock_ms);
   if(!requests::g_inventory_sealed || net::packets.empty()) return 3;
   host=true;const auto& query=net::packets.back();Reader r(query.data(),query.size());
   host_on_transition_vote(1,r);
   if(board_packet.empty()) return 4;
   host=false;Reader idle(board_packet.data(),board_packet.size());client_on_transition_state(kHostPeer,idle);
   if(requests::g_inventory_sealed || saves) return 5;
   depart();return requests::g_inventory_sealed?0:6;
 }
 if(name=="coop-idle-silence"){
   // the host's Idle after the Going never comes: a bounded series of questions, each the acknowledgement of that Going's
   // barrier (never a cancel, which the next board would take as a withdrawal); a spent budget keeps the seal
   host=true;touched_exit=kNoId;g_board.board.claim(1,33,1);g_board.board.force(33);
   host_board_step(200);host=false;
   Reader state(board_packet.data(),board_packet.size());client_on_transition_state(kHostPeer,state);
   transition_step(300);if(!requests::g_inventory_sealed) return 1;
   const u32 serial=g_board.view.countdown_ms;
   g_board.aborted=serial; // its own deadline passed too: the old code asked with VoteCancel then
   net::sent.clear();net::packets.clear();
   for(u64 t=1000;t<400000;t+=500) transition_step(t);
   int queries=0;
   for(size_t i=0;i<net::sent.size();++i){
     if(net::sent[i]!=Msg::TransitionVote) continue;
     Reader r(net::packets[i].data(),net::packets[i].size());
     transition::VoteMsg v;
     if(!v.read(r) || v.op!=transition::VoteDrained || v.barrier!=serial) return 2;
     ++queries;
   }
   if(queries<1 || queries>3) return 3;
   if(!requests::g_inventory_sealed) return 4; // the spent budget opens nothing
   // the board comes: the seal goes, and the budget is back for the next Going
   host=true;g_board.board.clear();host_board_step(400500);
   host=false;
   if(board_packet.empty()) return 5;
   Reader idle(board_packet.data(),board_packet.size());client_on_transition_state(kHostPeer,idle);
   return !requests::g_inventory_sealed && g_board.refreshes==0?0:6;
 }
 if(name=="coop-idle-loss"){
   host=true;touched_exit=kNoId;g_board.board.claim(1,33,1);g_board.board.force(33);
   host_board_step(200);host=false;
   Reader state(board_packet.data(),board_packet.size());client_on_transition_state(kHostPeer,state);
   transition_step(300);if(!requests::g_inventory_sealed) return 1;
   host=true;host_board_step(8300);board_packet.clear();
   host=false;transition_step(9000);if(!requests::g_inventory_sealed) return 2;
   host=true;host_board_step(10400);if(board_packet.empty()) return 3;
   host=false;Reader idle(board_packet.data(),board_packet.size());client_on_transition_state(kHostPeer,idle);
   return !requests::g_inventory_sealed && !saves?0:4;
 }
 if(name.find("-spawn")!=name.npos || name.find("-child")!=name.npos){
   depart();
   if(!requests::g_inventory_sealed) return 1;
   lua_State gate{true,7};
   requests::lua_can_give_item(&gate);
   if(gate.b || requests::client_move(7,0,2,nullptr,0) || requests::lua_create("box",{},1,1,0,false,12)) return 4;
   auto& e=requests::box;
   e.ID_Parent=name.find("-child")!=name.npos?17:0;
   if(requests::client_forward_spawn(&e) || !requests::g_child_spawns.empty() || !requests::g_outbox.empty()) return 2;
   Writer w;
   if(group){
     transition::StateMsg idle; idle.write(w);
     Reader r(w.data().data(),w.data().size()); client_on_transition_state(kHostPeer,r);
   } else {
     using Result=levels::wire::LevelMoveResultMsg;
     Result refused{g_load.move_seq,Result::Refused,Result::Invalid,4}; refused.write(w);
     Reader r(w.data().data(),w.data().size()); client_on_level_move_result(kHostPeer,r);
   }
   requests::lua_can_give_item(&gate);
   return gate.b && requests::client_forward_spawn(&e) && requests::g_outbox.size()==1?0:3;
 }
 if(name.find("-failed")!=name.npos || name.find("-not-ready")!=name.npos){
   numbered::waiting=true;
   for(clock_ms=100;clock_ms<1900;clock_ms+=10) depart();
   if(script::attempts || !net::sent.empty()) return 1;
   numbered::waiting=false; depart();
   return group? (acks()==1?0:3) : (net::sent.size()==1 && net::sent.front()==Msg::LevelMove?0:4);
 }
 if(name.find("-reuse")!=name.npos || name.find("-invalid-id")!=name.npos || name.find("-denied")!=name.npos || name.find("-queued")!=name.npos || name.find("-intermediate")!=name.npos){
   using namespace requests;
   lua_State l{true}; lease_id=42;
   if(!lua_create("box",{},1,1,0,true,12)) return 1;
   g_specs.require_answer(42);
   if(send_number(100)!=1) return 14;
   if(name.find("-invalid-id")!=name.npos){
     deliver_result(1,Reason::Ok);
     for(double value:{42.5,-1.,0.,65535.,4294967338.,42.}){
       l.id=value; l.number=value!=42.;
       u16 id=0; if(lua_api::arg_object_id(&l,1,id) && id) return 2;
     }
     l.number=true; l.id=42;
     u16 id=0; if(!lua_api::arg_object_id(&l,1,id) || id!=42) return 3;
   } else {
     bool lost=name.find("-intermediate")!=name.npos;
     const bool denied=name.find("-denied")!=name.npos;
     const auto key=spawn_budget_key(501);
     g_leases.set_epoch(9);
     std::vector<u16> bad;
     g_leases.grant(1,1,[]()->u16{return 42;},bad);
     float pos[3]{};
     if(!g_spawn_queue.push(key,spawn::queued_request(1,1,501,501,pos,"box",nullptr,0,9,false,42))) return 9;
     if(!lost) ask_again(1);
     auto d=g_specs.due(100+lease::kAnswerTimeoutMs);
     if((lost?d.resend:d.query)!=std::vector<u16>{42} || !d.rollback.empty()) return 4;
     if(send_number(10100)!=1) return 15;
     ask_again(1);
     if(new_creates || g_spawn_queue.size(key)!=1) return 10;
     int turns=0;
     g_spawn_queue.pump(key,[&](spawn::QueuedRequest& row){
       if(row.seq!=1 || row.id!=42) return spawn::Turn::Wait;
       ++turns;
       if(denied){g_leases.refuse_queued(1,row.id);return spawn::Turn::Refused;}
       return g_leases.spend(1,row.id,row.seq)?spawn::Turn::Created:spawn::Turn::Wait;
     }); // drop the final ReqResult
     if(name.find("-reuse")!=name.npos) g_leases.grant(2,1,[]()->u16{return 42;},bad);
     if(turns!=1 || g_spawn_queue.total()) return 11;
     d=g_specs.due(10100+lease::kAnswerTimeoutMs);
     if(d.query!=std::vector<u16>{42} || !d.resend.empty() || !d.rollback.empty()) return 5;
     if(send_number(20100)!=1) return 16;
     ask_again(1);
     if(new_creates) return 12;
     deliver_result(1,Reason::Offline);
     l.id=42;
     if(g_specs.pending(42)) return 6;
   }
   depart();
   return group? (acks()==1?0:7) : (net::sent.size()==1 && net::sent.front()==Msg::LevelMove?0:8);
 }
 if(name.find("-receipt")!=name.npos || name.find("-empty")!=name.npos || name.find("-lease-timeout")!=name.npos){
   const bool waiting=name.find("-lease-timeout")!=name.npos;
   const int result=requests::refund(name.find("-empty")!=name.npos,waiting);
   if(result) return result;
   depart();
   if(waiting) return net::sent.empty() && (group?g_board.acknowledged==0:g_load.move_held)?0:10;
   return group? (acks()==1?0:11) : (net::sent.size()==1 && net::sent.front()==Msg::LevelMove?0:12);
 }
 if(name=="coop-expired"){
   g_board.view.state=transition::State::Going;
   g_board.view.countdown_ms=712;
   requests::g_inflight[5]={Msg::ReqTransfer};
   transition_step(100);
   requests::g_inflight.clear();
   ++requests::g_cl.timeouts;
   transition_step(200); transition_step(300); transition_step(2400);
   if(acks()) return 1;
   g_board.view.countdown_ms=713;
   transition_step(3000);
   return g_board.acknowledged==713?0:2;
 }
 if(name=="coop-manual"){
   touched_exit=kNoId;
   numbered::waiting=true;
   NET_Packet packet;
   client_request_level_change(packet);
   if(!transition_cancel()) return 1;
   numbered::waiting=false;
   transition_step(200); transition_step(300);
   return net::sent.empty()?0:2;
 }
 if(name=="coop-retry" || name=="coop-paced"){
   touched_exit=kNoId;
   g_board.view.state=transition::State::Going;
   g_board.view.countdown_ms=712;
   const bool paced=name=="coop-paced";
   if(paced) while(g_board.vote_pacer.take(Msg::TransitionVote,100)) {}
   transition_step(100); transition_step(200);
   if(acks()!=(paced?0:1)) return 1;
   for(u64 now=300;now<15000;now+=100) transition_step(now);
   return acks()>=2 && acks()<=4?0:2;
 }
 if(name=="coop-seal" || name=="server-seal" || name=="server-unseal"){
   touched_exit=kNoId;
   if(group){
     g_board.view.state=transition::State::Going;
     g_board.view.countdown_ms=712;
     transition_step(100);
     if(acks()!=1) return 1;
   } else client_level_move(33,100);
   if(net::sent.empty()) return 2;
   if(name=="server-unseal"){
     using Result=levels::wire::LevelMoveResultMsg;
     Result m{g_load.move_seq,Result::Refused,Result::Invalid,4};
     Writer w; m.write(w); Reader r(w.data().data(),w.data().size());
     client_on_level_move_result(kHostPeer,r);
   }
   requests::client_move(7,8,0,nullptr,0);
   return requests::g_outbox.size()==size_t(name=="server-unseal")?0:3;
 }
 if(name=="coop-log" || name=="server-log"){
   for(u32 n=0;n<100;n++){g_load.inventory_deadline=1; inventory_expired(2);}
   return lines==6?0:1;
 }
 if(name=="coop-board-log"){
   host=true;
   for(u32 n=0;n<100;n++){g_board.going=true; host_board_step(10000+200*n);}
   return lines==6?0:1;
 }
 if(name=="server-map-log"){
   for(u32 n=1;n<=levels::wire::kMaxMapPlayers+100;n++){
     levels::wire::LevelFlushMsg flush{n,levels::wire::LevelFlushMsg::Move};
     Writer w; if(!flush.write(w)) return 3; Reader r(w.data().data(),w.data().size());
     srv::map_on_move_flush(kHostPeer,r);
   }
   if(lines!=6 || srv::flush_refused().count()!=100) return 1;
   srv::print_move_status();
   return lines==7?0:2;
 }
 if(name=="server-parent-ground" || name=="server-parent-player" || name=="server-parent-box" || name=="server-parent-left"){
   using namespace levels;
   host=true;host_seat(1,1,true);host_seat(2,1,true);
   const u16 to=name=="server-parent-ground"?kNoId:name=="server-parent-box"?88:2;
   world_ring.ID_Parent=1;
   Writer w;w.u16(ring);w.u16(to);Reader layout(w.data().data(),w.data().size());
   srv::move_parent_refused(10,layout);
   if(name=="server-parent-left"){
     generation=0;srv::join_world_frame();return srv::g_world.refused.empty()?0:2;
   }
   return srv::g_world.refused.count(1) && srv::g_world.refused.count(2)==(to==2)?0:1;
 }
 if(name=="server-parent-snapshot" || name=="server-parent-noop" || name=="server-parent-early" || name=="server-parent-repair" || name=="server-parent-fetched" || name=="server-parent-rejoin" || name=="server-parent-reinstall"){
   using namespace levels;
   host=true;
   host_seat(1,1,true);
   map_items.take(); map_ring.ID_Parent=1; item_obj.ID_Parent=body;
   auto parent=[](){
     Writer layout; layout.u16(ring); layout.u16(1); layout.u32(0); layout.u32(0); layout.u32(0);
     journal_object(wire::LevelEntityHead::Parent,{ring,1,0},layout);
     client_send_journal(); receive(net::packets.back());
   };
   auto request=[](u32 seq){
     wire::LevelMoveMsg m; m.seq=seq; m.kind=wire::LevelMoveMsg::Exit; m.changer=seq==4?34:33;
     Writer w; m.write(w); Reader r(w.data().data(),w.data().size()); srv::request_move(1,r);
     if(!flush_packet.empty()){
       Reader flush(flush_packet.data(),flush_packet.size()); srv::map_on_move_flush(kHostPeer,flush);
       flush_packet.clear();
     }
   };
   auto finish=[](){
     ++srv::Device.dwFrame;
     auto count=net::packets.size(); verifying_map=true; client_send_markers(); verifying_map=false;
     if(net::packets.size()!=count && net::sent.back()==Msg::LevelJournal) receive(net::packets.back());
     srv::join_world_frame(); clock_ms+=5000; srv::join_world_frame();
   };
   skip_apply=name=="server-parent-noop";
   reject_parent=!skip_apply;
   if(name=="server-parent-early"){parent();request(1);} else {request(1);parent();}
   finish();
   if(srv::refused!=1 || !g.table.observes(1,1) || facing) return 1;
   if(name=="server-parent-snapshot"){
     // Capture the authoritative registry while Replace is outstanding. A map's local tree is not in this save.
     using Flush=wire::LevelFlushMsg;
     Flush save{7,Flush::VerifyMove};
     save.checks.push_back(srv::move_parent_state(ring));
     Writer w;
     if(!save.write(w)) return 10;
     world_items.take();world_ring.ID_Parent=1;
     if(srv::move_parent_matches(save.checks.front())) return 11;
     Reader r(w.ptr(),w.size());
     Flush restored;
     if(!restored.read(r) || restored.checks.size()!=1) return 12;
     const auto& link=restored.checks.front();
     if(!link.exists || link.item!=ring || link.holder!=body) return 13;
     world_ring.ID_Parent=link.holder;
     world_items.player.clear();world_items.corpse={link.item};
     if(!srv::move_parent_matches(link) || srv::g_world.refused.empty()) return 14;
     name="server-parent-fetched";
   }
   request(2); finish();
   if(srv::refused!=2 || !g.table.observes(1,1) || facing) return 2;
   if(name=="server-parent-rejoin"){
     ++generation;
     request(3); finish(); levels::host_player_in_world(1);
     return g.table.observes(1,2)?0:5;
   }
   if(name=="server-parent-reinstall"){
     // the world server's and the map server's join parts start anew while the reconciliation is open: the old move never
     // runs, the old debt is gone with its world, and the player's next join moves without it
     if(srv::g_world.refused.empty()) return 20;
     srv::Session world_session; srv::Endpoint map_world;
     srv::join_install_world(world_session);
     srv::join_install_map(map_world);
     if(!srv::g_world.refused.empty() || !srv::g_world.moves.empty() || srv::g_world.round!=0) return 21;
     if(world_session.handlers.size()!=3 || map_world.handlers.size()!=2) return 22;
     const auto sent=net::sent.size();
     finish();
     if(g.table.observes(1,2) || facing || net::sent.size()!=sent) return 23; // nothing of the old move runs or is asked for
     ++generation; // the player joins the new world: his move goes as the rejoin's does, with no debt behind it
     request(6); finish(); levels::host_player_in_world(1);
     return g.table.observes(1,2) && srv::g_world.refused.empty()?0:24;
   }
   if(name=="server-parent-fetched"){
     auto fetch=[](){
       if(net::sent.empty() || net::sent.back()!=Msg::StateDumpRequest) return false;
       const auto& packet=net::packets.back();
       Reader r(packet.data(),packet.size());
       return r.u16()==ring && r.u8()==reconcile::Replace && r.ok() && !r.remaining();
     };
     if(!fetch()) return 7;
     auto count=net::sent.size(); // drop the first Replace
     request(5);finish();
     if(!g.table.observes(1,1) || facing || net::sent.size()!=count+1 || !fetch()) return 8;
     const auto& packet=net::packets.back();
     Reader r(packet.data(),packet.size());
     repair::host_on_entity_request(10,r);
     if(!replaced || map_ring.ID_Parent!=body) return 9;
   } else {reject_parent=false;skip_apply=false; parent(); parent();}
   request(3); finish(); levels::host_player_in_world(1);
   if(!g.table.observes(1,2)) return 3;
   request(4); finish(); levels::host_player_in_world(1);
   if(name=="server-parent-fetched")
     return g.table.observes(1,1) && facing==2 && map_items.player.empty() && world_items.player.empty() &&
            map_items.corpse==std::vector<u16>{ring} && map_items.corpse==world_items.corpse?0:6;
   return g.table.observes(1,1) && world_items.unique() && map_items.unique() && facing==2?0:4;
 }
 if(name=="server-return" || name=="server-parent-refused" || name=="server-parent-gap"){
   using namespace levels;
   using Head=wire::LevelEntityHead;
   reject_parent=name=="server-parent-refused";
   host_seat(1,1,true);
   auto& seats=g.table;
   for(u16 target:{2,1}){
     const u16 source=3-target;
     host=false;
     net::packets.clear(); net::sent.clear();
     flush_packet.clear(); srv::result.clear();
     if(source==1){
       requests::client_move(ring,body,0,nullptr,0);
       client_level_move(33,clock_ms);
       if(requests::g_outbox.size()!=1 || !net::sent.empty()) return 1;
       requests::send_transfer(requests::g_outbox.front());
       requests::g_outbox.clear();
       client_seat_holds(++clock_ms);
       if(net::sent.size()!=1 || net::sent.front()!=Msg::ReqTransfer) return 2;
       auto& transfer=net::packets.front();
       Reader r(transfer.data(),transfer.size());
       const auto seq=r.u32();
       if(r.u16()!=ring || r.u16()!=body || r.u16()!=0 || !r.ok()) return 3;
       map_items.take();
       if(!requests::g_inflight.erase(seq)) return 4;
       client_seat_holds(++clock_ms);
     } else client_level_move(34,++clock_ms);
     if(net::sent.empty() || net::sent.back()!=Msg::LevelMove) return 5;
     host=true;
     auto& packet=net::packets.back();
     Reader move(packet.data(),packet.size());
     srv::request_move(1,move);
     if(flush_packet.empty()) return 6;
     Reader flush(flush_packet.data(),flush_packet.size());
     srv::map_on_move_flush(kHostPeer,flush);
     if(srv::next_move_flush()) return 7;
     srv::join_world_frame();
     if(!seats.observes(1,source) || !srv::result.empty()) return 8;
     if(source==1){
       Writer layout;
       layout.u16(ring); layout.u16(1); layout.u32(0); layout.u32(0); layout.u32(0);
       journal_object(Head::Parent,{ring,1,0},layout);
       client_send_journal();
       if(net::sent.back()!=Msg::LevelJournal) return 9;
       if(name!="server-parent-gap"){
         receive(net::packets.back());
         Reader response(net::journal_reply.data(),net::journal_reply.size());
         wire::LevelJournalAckMsg ack;
         if(!ack.read(response) || ack.refusals.size()!=size_t(reject_parent)) return 20;
         if(reject_parent){
           const auto& row=ack.refusals.front();
           if(row.id!=ring || row.op!=Head::Parent || row.seq!=ack.upto || !row.why) return 21;
         }
         receive(net::packets.back());
       }
       srv::join_world_frame();
       if(!seats.observes(1,source) || (!reject_parent && !srv::result.empty())) return 10;
     }
     ++srv::Device.dwFrame;
     const auto before=net::packets.size();
     g.up.push_back(1);
     client_send_markers();
     if(net::packets.size()!=before) return 11;
     g.up.clear();
     client_send_markers();
     if(net::packets.size()!=before+1 || net::sent.back()!=Msg::LevelJournal) return 18;
     srv::join_world_frame();
     if(!seats.observes(1,source) || (!reject_parent && !srv::result.empty())) return 12;
     receive(net::packets.back());
     srv::join_world_frame();
     if(name!="server-return"){
       clock_ms+=5000;
       srv::join_world_frame();
       return seats.observes(1,source) && srv::refused==1 && facing==0?0:13;
     }
     if(seats.observes(1,source) || seats.observes(1,target) || srv::result.empty()) return 14;
     host=false;
     Reader result(srv::result.data(),srv::result.size());
     client_on_level_move_result(kHostPeer,result);
     if(!g_load.moving) return 15;
     transition_world_replaced();
     host=true;
     levels::host_player_in_world(1);
     if(!seats.observes(1,target) || seats.players()!=1) return 16;
   }
   return map_items.unique() && world_items.unique() && facing==2 && g.batches_repeated==1?0:17;
 }
 if(name=="server-budget"){
   for(int i=0;i<50;i++){
     srv::g_world.moves[1]={{10,1,7,1},{}};
     srv::join_world_frame();
   }
   return srv::refused==50 && lines>0 && lines<=5 ? 0:1;
 }
 if(name=="coop-wire"){
   host=true;
   touched_exit=kNoId;
   g_board.board.claim(1,33,1);
   g_board.board.force(33);
   host_board_step(200);
   if(board_packet.empty()) return 1;
   host=false;
   Reader state(board_packet.data(),board_packet.size());
   client_on_transition_state(kHostPeer,state);
   if(g_board.view.countdown_ms!=g_board.barrier || !g_board.barrier) return 2;
   transition_step(300);
   if(net::sent.size()!=1) return 3;
   host=true;
   host_board_step(1800);
   if(saves) return 4;
   host=false;
   transition_step(3000);
   if(net::sent.size()!=2 || net::packets[0]!=net::packets[1]) return 5;
   host=true;
   for(u32 peer:{1,2,2}){
     const auto& bytes=net::packets.back();
     Reader r(bytes.data(),bytes.size());
     host_on_transition_vote(peer,r);
   }
   host_board_step(3200);
   if(saves!=1) return 6;
   host=false;
   transition::StateMsg idle;
   Writer w; idle.write(w); Reader r(w.data().data(),w.data().size());
   client_on_transition_state(kHostPeer,r);
   requests::client_move(7,8,0,nullptr,0);
   return requests::g_outbox.size()==1?0:7;
 }
 if(name=="coop-ack"){
   host=true;
   g_board.board.claim(1,33,1);
   g_board.board.force(33);
   host_board_step(200);
   if(!g_board.going || !g_board.barrier) return 1;
   auto send=[](u32 peer,u32 serial){
     transition::VoteMsg ack;
     ack.op=transition::VoteDrained; ack.barrier=serial;
     Writer w; ack.write(w); Reader r(w.data().data(),w.data().size());
     host_on_transition_vote(peer,r);
   };
   send(1,g_board.barrier); send(2,g_board.barrier+1);
   host_board_step(1400);
   if(saves) return 2;
   send(2,g_board.barrier);
   host_board_step(1600);
   return saves==1 ? 0:3;
 }
 if(name=="coop-force"){
   host=true;
   g_board.board.claim(1,33,1);
   g_board.board.force(33);
   host_board_step(200);
   if(!g_board.going) return 2;
   host_board_step(1300);
   if(saves) return 1;
   host_board_step(14000);
   return !saves && !g_board.going ? 0:3;
 }
 if(name=="coop-direct"){
   numbered::waiting=true;
   NET_Packet packet;
   client_request_level_change(packet);
   return net::sent.empty()?0:1;
 }
 if(name=="coop-edge"){
   numbered::waiting=true;
   transition_step(500);
   return !g_board.want && g_board.hold.armed()?0:1;
 }
 if(name=="server-go"){
   using Result=levels::wire::LevelMoveResultMsg;
   g_load.move_seq=9; g_load.move_sent_at=50;
   Result m{g_load.move_seq,Result::Go,Result::None,4};
   Writer w; m.write(w); Reader r(w.data().data(),w.data().size());
   client_on_level_move_result(kHostPeer,r);
   return !g_load.moving || g_load.move_sent_at ? 1:0;
 }
 if(name.find("frame")!=std::string::npos){
   numbered::waiting=true;
   items::g_spawns.push_back({}); items::g_touched.push_back(9);
   if(group) transition_step(100); else client_level_move(33,100);
   client_seat_holds(100);
   if(!net::sent.empty()) return 2;
   items::frame(); numbered::waiting=false; client_seat_holds(200);
   if(group) transition_step(200);
   if(net::sent.size()!=1) return 3;
   return items::order=="SPIF" && !numbered::waiting?0:1;
 }
 if(name=="coop-guest"){
   g_board.view.state=transition::State::Going;
   g_board.view.countdown_ms=712;
   requests::g_inflight[5]={Msg::ReqTransfer};
   transition_step(100);
   if(!net::sent.empty()) return 1;
   requests::g_inflight.clear();
   transition_step(300);
   for(const auto& bytes:net::packets){
     Reader r(bytes.data(),bytes.size());
     transition::VoteMsg ack;
     if(ack.read(r) && ack.op==transition::VoteDrained && ack.barrier==712) return 0;
   }
   return 2;
 }
 if(name=="server-detach"){
   vehicles::seated=true;
   client_level_move(33,100);
   client_seat_holds(200);
   if(!g_load.move_held || requests::g_inventory_sealed || !net::sent.empty()) return 1;
   requests::g_inflight[5]={Msg::ReqTransfer};
   vehicles::seated=false;
   client_seat_holds(300);
   if(!g_load.move_held || !net::sent.empty()) return 2;
   requests::g_inflight.clear();
   client_seat_holds(400);
   client_seat_holds(500);
   return !g_load.move_held && requests::g_inventory_sealed && net::sent.size()==1 && net::sent[0]==Msg::LevelMove?0:3;
 }
 if(name=="server-late" || name=="server-lost"){
   requests::g_inflight[5]={Msg::ReqTransfer};
   client_level_move(33,100);
   requests::g_inflight.clear();
   if(name=="server-lost") ++requests::g_cl.timeouts;
   client_seat_holds(name=="server-late"?12000:1200);
   return net::sent.empty() && !g_load.move_held && g_load.move_refused==33?0:1;
 }
 if(name=="server-limit"){
   numbered::waiting=true;
   client_level_move(33,100); client_seat_holds(14000);
   return !g_load.move_held && net::sent.empty()?0:1;
 }
 requests::g_outbox.push_back(1);
 if(group) transition_step(100); else client_level_move(33,100);
 if(!net::sent.empty()) return 1;
 requests::g_outbox.clear();
 requests::g_held.push_back(2); requests::g_spawn_backlog.push_back(3);
 client_seat_holds(200); transition_step(200);
 if(!net::sent.empty()) return 2;
 requests::g_held.clear(); requests::g_spawn_backlog.clear();
 requests::g_inflight[7]={Msg::ReqTransfer};
 client_seat_holds(300); transition_step(300);
 if(!net::sent.empty()) return 3;
 requests::g_inflight.clear();
 client_seat_holds(400); transition_step(400);
 return net::sent.size()==1 && net::sent[0]==(group?Msg::TransitionVote:Msg::LevelMove)?0:4;
}
}
int main(int argc,char** argv){return argc==2?coop::scenario(argv[1]):99;}
