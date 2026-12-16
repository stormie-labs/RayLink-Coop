"""Run the actual voice module (capture, listener, playback; the relay of a level; the radio in the hands; the world server's
walkie pass) and mode delivery bodies against deterministic WinMM/input/sound adapters: each process kind, the counted refusals,
configs/coop_voice.ltx, a change of the world in each mode, the reach by loudness, and the radios of each mode."""
import re
import subprocess
from pathlib import Path
from native_slice import ROOT, build, definition, scratch

# The voice module's files, in the order they are compiled as one unit (the world server's pass is coop/srv's).
MODULE_FILES = ("coop_voice.cpp", "coop_voice_relay.cpp", "coop_voice_radio.cpp", "srv/coop_voice_radio_srv.cpp")

STUB = r'''
#define NOMINMAX
#include <windows.h>
#include <mmsystem.h>
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdarg>
#include <cstring>
#include <functional>
#include <iostream>
#include <map>
#include <new>
#include <string>
#include <vector>
#include "coop_voice_rules.h"
#include "coop_voice_acoustic_rules.h"
#include "coop_lua_errors.h"
#include "coop_hash.h"
using u8=uint8_t;using u16=uint16_t;using u32=uint32_t;using u64=uint64_t;
#define CHECK(x) do { if(!(x)) {std::cerr<<"line "<<__LINE__<<": " #x "\n";return 1;} } while(0)
int logged=0;std::string last_line; // every line of the log, the text of the last
void Msg(const char* f,...){++logged;char b[1024];va_list a;va_start(a,f);vsnprintf(b,sizeof(b),f,a);va_end(a);last_line=b;}
// The cost of the relay, counted while `counting`: the allocations of the module (not those of these stubs' delivery), the reads of
// the ini and the look-ups of an entity.
bool counting=false;long long allocations=0,ini_reads=0,entity_lookups=0;
void* operator new(size_t n){if(counting)++allocations;if(void* p=malloc(n?n:1))return p;throw std::bad_alloc();}
void operator delete(void* p)noexcept{free(p);}
void operator delete(void* p,size_t)noexcept{free(p);}
struct NotCounted {bool was=counting;NotCounted(){counting=false;}~NotCounted(){counting=was;}};
void xr_strcpy(char* out,size_t n,const char* in) {strncpy_s(out,n,in,_TRUNCATE);}
void xr_sprintf(char* out,size_t n,const char* f,...){va_list a;va_start(a,f);vsnprintf(out,n,f,a);va_end(a);}
typedef const char* LPCSTR;template<class T> using xr_vector=std::vector<T>;
float clampr(float v,float lo,float hi){return v<lo?lo:(v>hi?hi:v);}
std::map<std::string,double> ini_values; // "section/key"
template<class T> T ini_read(const char* s,const char* k,T def){if(counting)++ini_reads;NotCounted c;auto i=ini_values.find(std::string(s)+"/"+k);return i==ini_values.end()?def:T(i->second);}
#define READ_IF_EXISTS(ini,method,section,key,def) ini_read(section,key,def)
typedef char string_path[260];
struct FileSystem {bool present=false;void update_path(string_path& out,const char*,const char* name){strcpy_s(out,name);}bool exist(const char*){return present;}} FS;
struct IniText {std::string v;const char* c_str()const{return v.c_str();}};
struct CInifile {struct Item {IniText first,second;};struct Sect {std::vector<Item> Data;};static Sect lines;
 CInifile(const char*,BOOL,BOOL,BOOL){}bool section_exist(const char* s){return std::string(s)=="coop_voice";}Sect& r_section(const char*){return lines;}};
CInifile::Sect CInifile::lines;
#define CMD4(...) (void)0
int input_opens=0,output_writes=0,input_count=1,output_count=1,fail_input=0,fail_output=0;
DWORD input_rate=0;
MMRESULT fake_in_open(HWAVEIN* p,UINT,const WAVEFORMATEX* f,DWORD_PTR,DWORD_PTR,DWORD) {++input_opens;if(fail_input)return 1;input_rate=f->nSamplesPerSec;*p=(HWAVEIN)1;return 0;}
MMRESULT fake_out_open(HWAVEOUT* p,UINT,const WAVEFORMATEX*,DWORD_PTR,DWORD_PTR,DWORD) {if(fail_output)return 1;*p=(HWAVEOUT)1;return 0;}
MMRESULT fake_prepare(HWAVEIN,WAVEHDR* p,UINT){p->dwFlags=WHDR_PREPARED;return 0;}
MMRESULT fake_out_prepare(HWAVEOUT,WAVEHDR* p,UINT){p->dwFlags=WHDR_PREPARED;return 0;}
MMRESULT fake_add(HWAVEIN,WAVEHDR* p,UINT){p->dwFlags=WHDR_PREPARED;return 0;}
MMRESULT fake_write(HWAVEOUT,WAVEHDR* p,UINT){++output_writes;p->dwFlags=WHDR_PREPARED|WHDR_DONE;return 0;}
template<class... A> MMRESULT fake_ok(A...){return 0;}
UINT fake_in_count(){return UINT(input_count);}UINT fake_out_count(){return UINT(output_count);}
MMRESULT fake_in_caps(UINT_PTR,WAVEINCAPSW* p,UINT){wcscpy_s(p->szPname,L"synthetic input");return 0;}
MMRESULT fake_out_caps(UINT_PTR,WAVEOUTCAPSW* p,UINT){wcscpy_s(p->szPname,L"synthetic output");return 0;}
#define waveInOpen fake_in_open
#define waveOutOpen fake_out_open
#define waveInStop fake_ok
#define waveInReset fake_ok
#define waveInUnprepareHeader fake_ok
#define waveInClose fake_ok
int resets=0,releases=0,closes=0;
MMRESULT reset_result=0,release_result=0,close_result=0;
MMRESULT out_reset(HWAVEOUT){++resets;return reset_result;}
MMRESULT out_release(HWAVEOUT,WAVEHDR*,UINT){++releases;return release_result;}
MMRESULT out_close(HWAVEOUT){++closes;return close_result;}
#define waveOutReset out_reset
#define waveOutUnprepareHeader out_release
#define waveOutClose out_close
#define waveInPrepareHeader fake_prepare
#define waveOutPrepareHeader fake_out_prepare
#define waveInAddBuffer fake_add
#define waveOutWrite fake_write
#define waveInStart fake_ok
#define waveInGetNumDevs fake_in_count
#define waveOutGetNumDevs fake_out_count
#define waveInGetDevCapsW fake_in_caps
#define waveOutGetDevCapsW fake_out_caps
struct Fvector {float x=0,y=0,z=0;float distance_to(const Fvector& o)const{const float a=x-o.x,b=y-o.y,c=z-o.z;return std::sqrt(a*a+b*b+c*c);}};
bool _valid(const Fvector& p){return std::isfinite(p.x)&&std::isfinite(p.y)&&std::isfinite(p.z);}
namespace CHUDState {enum {eIdle=1};}
constexpr int DIK_LSHIFT=42,DIK_RSHIFT=54,DIK_INSERT=210,DIK_HOME=199,DETECTOR_SLOT=8;
struct CCustomDevice {enum {eIdleZoom=2};bool shown=true;u16 id=100;u16 ID()const{return id;}
 bool IsWorking(){return true;}bool IsAttachedToHUD(){return shown;}int GetState(){return CHUDState::eIdle;}CCustomDevice* cast_custom_device(){return this;}};
struct CActor {Fvector pos;Fvector Position(){return pos;}bool g_Alive(){return true;}
 CCustomDevice* held=nullptr;CActor& inventory(){return *this;}CCustomDevice* ItemFromSlot(int){return held;}};
template<class T,class U> T smart_cast(U* p){return static_cast<T>(p);}
struct SharedName {std::string value="test-map";const char* c_str()const{return value.c_str();}};
struct CObject {SharedName sect;SharedName cNameSect(){return sect;}virtual ~CObject(){}};
struct CCustomZone:CObject {enum EZoneState{eZoneStateIdle,eZoneStateBlowout};bool IsEnabled(){return true;}int GetHitType(){return 0;}
 void CalcDistanceTo(const Fvector&,float&,float&){}float effective_radius(float){return 1.f;}float Power(float,float){return 0.f;}
 EZoneState ZoneState(){return eZoneStateIdle;}Fvector Position(){return {};}};
namespace ALife {enum {eHitTypeShock=0,eHitTypeRadiation};}
namespace collide {struct rq_result {void* O=nullptr;int element=0;float range=1;};enum {rqtStatic};}
struct SGameMtl {enum {flPassable=1};struct FlagsT{bool test(int)const{return false;}} Flags;float fSndOcclusionFactor=0.1f;};
struct MaterialLibrary {SGameMtl material;const SGameMtl* GetMaterialByIdx(u16){return &material;}} GMLib;
struct FakeSpace {bool wall=false;struct Tri {int material=0;} tri;Tri* GetStaticTris(){return &tri;}
 bool RayPick(const Fvector&,const Fvector&,float,int,collide::rq_result&,void*){return wall;}
 void GetNearest(xr_vector<CObject*>& q,const Fvector&,float,CObject*){q.clear();}};
struct FakeObjects {std::map<u16,CObject> all;CObject* net_Find(u16 id){auto i=all.find(id);return i==all.end()?nullptr:&i->second;}};
struct FakeLevel {CActor actor;SharedName title;FakeSpace ObjectSpace;FakeObjects Objects;CActor* CurrentEntity(){return &actor;}SharedName name(){return title;}} level;
struct CSE_Abstract {u16 ID_Parent=0xffff;SharedName s_name;virtual ~CSE_Abstract(){}};
using shared_str=std::string;
struct CSE_ALifeInventoryItem:CSE_Abstract {float m_fCondition=1.f;std::vector<shared_str> m_upgrades;};
namespace coop {struct SoundEnvironmentSample {uint32_t environment=0;const char* name=nullptr;float room=1,room_hf=1,decay_time=1,decay_hf_ratio=1,reflections=0,
 reflections_delay=0,reverb=1,reverb_delay=0,diffusion=1,density=1;};}
struct SoundStub {float occlusion=1.f;bool has_env=false;coop::SoundEnvironmentSample env;bool is_ready(){return true;}
 float get_occlusion_to(const Fvector&,const Fvector&){return occlusion;}} sound_render;
SoundStub* Sound=&sound_render;
namespace coop {bool sound_environment_at(const Fvector&,SoundEnvironmentSample& out){if(!sound_render.has_env)return false;
 out=sound_render.env;return true;}}
FakeLevel& Level(){return level;}void* g_pGameLevel=&level;
struct Input {std::map<int,bool> keys;bool iGetAsyncKeyState(int k){return keys[k];}} input;
Input* pInput=&input;
struct ConsoleType {bool bVisible=false;void AddCommand(void*){}} console;
ConsoleType* Console=&console;
struct Menu {bool on=false;bool IsActive(){return on;}} menu;
Menu* MainMenu(){return &menu;}
struct DeviceType {HWND m_hWnd=(HWND)1;Fvector vCameraPosition;Fvector vCameraRight{1,0,0};} Device;
bool focus=true;HWND fake_foreground(){return focus?Device.m_hWnd:nullptr;}
#define GetForegroundWindow fake_foreground
using EGameActions=int;constexpr int kCOOP_VOICE=1,kCOOP_RADIO_TALK=2,kCOOP_RADIO_PANEL=3;
int binds[2]={42,0},radio_binds[2]={0,0},panel_binds[2]={0,0};
int get_action_dik(int a,int i){return a==kCOOP_VOICE?binds[i]:(a==kCOOP_RADIO_TALK?radio_binds[i]:panel_binds[i]);}
namespace coop {
namespace voice {namespace denoise {int opened=0;bool refuse=false;bool open(){++opened;return !refuse;}void close(){}
 bool run(const int16_t* in,Pcm& out){Decimator d;std::vector<float> f(in,in+kDenoiseCapture);d.run(f.data(),out);return true;}}}
enum class Where{Here,Away,Joining};
class Endpoint {public:template<class F> void on(Msg,F){}};
class Session:public Endpoint {
public:std::map<PeerId,PeerInfo> peers;
 const PeerInfo* peer(PeerId p){auto i=peers.find(p);return i==peers.end()?nullptr:&i->second;}
 template<class F> void for_each_joined(F fn){for(auto& x:peers)if(x.second.state==PeerState::Joined)fn(x.second);}
 void send(PeerId,Lane,Msg,const Writer&);
 bool local(){return own_link;}
 bool own_link=true;
 u32 epoch=1;u32 world_epoch()const{return epoch;}
};
struct Manager {u64 now=1000;PeerId self_id=0;Session s;bool active(){return true;}PeerId self(){return self_id;}u64 now_ms(){return now;}Session& session(){return s;}} manager;
Manager& mgr(){return manager;}
bool up=true;bool world_up(){return up;}
struct Mode {bool player=true,leads=true;std::map<PeerId,Where> places;
 bool actor_is_player(){return player;}bool leads_level(){return leads;}
 Where where(PeerId p){auto i=places.find(p);return i==places.end()?Where::Away:i->second;}
 void deliver_filtered(Msg,const Writer&,Lane,PeerId,const std::function<bool(PeerId)>&);
 bool to_other_levels(Msg,const Writer&,Lane);
} current_mode;
Mode& mode(){return current_mode;}
namespace join {u16 proxy=kNoId;std::map<PeerId,u16> chars;u32 generation=1;u32 world_generation(){return generation;}
 u16 to_local(u16 id){return proxy==kNoId?id:(id==0?proxy:(id==proxy?0:id));}
 u16 to_host(u16 id){return to_local(id);}u16 proxy_of_peer(PeerId p){auto it=chars.find(p);return it==chars.end()?kNoId:it->second;}}
namespace world {std::map<u16,PeerId> owners;std::map<u16,CSE_ALifeInventoryItem> entities;
 CSE_Abstract* server_entity(u16 id){if(counting)++entity_lookups;auto i=entities.find(id);return i==entities.end()?nullptr:&i->second;}
 PeerId avatar_peer(u16 id){auto it=owners.find(id);return it==owners.end()?kInvalidPeer:it->second;}
 bool is_player_proxy(u16 id){return owners.count(id)!=0;}
 u16 avatar_of(PeerId peer){for(auto x:owners)if(x.second==peer)return x.first;return kNoId;}}
namespace players {std::map<u16,Fvector> positions;
 bool reported_position(u16 id,Fvector& p,u64& age){auto i=positions.find(id);if(i==positions.end())return false;p=i->second;age=0;return true;}}
struct Packet {PeerId to;Msg type;std::vector<u8> data;};
std::vector<Packet> downstream,upstream;
void Session::send(PeerId to,Lane,Msg type,const Writer& w){NotCounted c;downstream.push_back({to,type,w.data()});}
namespace net {bool connected=true;bool live(){return connected;}
 void client_send(Msg type,const Writer& w,Lane){NotCounted c;upstream.push_back({mgr().self(),type,w.data()});}
 void to_peer(PeerId to,Msg type,const Writer& w,Lane){mgr().session().send(to,Lane::Unreliable,type,w);}}
bool host_receives(const PeerInfo& p,PeerId except){return p.id!=except&&p.state==PeerState::Joined;}
bool passes_to(Msg,PeerId p){return mode().where(p)==Where::Here;}
struct CoopDelivery { DELIVERY_COOP };
struct ServerDelivery { DELIVERY_SERVER };
bool server_route=false;
void Mode::deliver_filtered(Msg t,const Writer& w,Lane l,PeerId except,const std::function<bool(PeerId)>& fn)
{if(server_route)ServerDelivery{}.deliver_filtered(t,w,l,except,fn);else CoopDelivery{}.deliver_filtered(t,w,l,except,fn);}
bool Mode::to_other_levels(Msg t,const Writer& w,Lane l)
{return server_route?ServerDelivery{}.to_other_levels(t,w,l):CoopDelivery{}.to_other_levels(t,w,l);}
// the world server's part (srv/coop_voice_radio_srv.cpp): its bridges and its players' levels
namespace mapserver {std::vector<PeerId> bridges;std::map<PeerId,u16> bridge_levels;
 bool is_bridge(PeerId p){return bridge_levels.count(p)!=0;}const std::vector<PeerId>& host_bridges(){return bridges;}
 u16 level_of_bridge(PeerId p){auto i=bridge_levels.find(p);return i==bridge_levels.end()?u16(0xffff):i->second;}}
namespace levels {std::map<PeerId,u16> player_levels;u16 level_of_player(PeerId p){auto i=player_levels.find(p);return i==player_levels.end()?u16(0xffff):i->second;}}
}
'''
MAIN = r'''
int main(){using namespace coop;using namespace coop::voice;
    for(int role=0;role<3;++role){
        reset();current_mode.player=true;current_mode.leads=role==0;mgr().self_id=role==0?0:2;
        join::proxy=role==0?kNoId:12;g_enabled=1;g_muted=0;g_mode=0;net::connected=true;
        binds[0]=42;binds[1]=337;input.keys.clear();input.keys[337]=true;
        int before=input_opens;frame();CHECK(input_opens==before+1);CHECK(!is_local_speaking());
        g_capture[0].samples.fill(10000);g_capture[0].header.dwBytesRecorded=640;g_capture[0].header.dwFlags|=WHDR_DONE;
        frame();CHECK(g_tx_frames==1);CHECK(is_local_speaking());CHECK(std::string(status())=="transmitting");
        CHECK(speech_range()>3);
        mgr().now+=kStreamIdleMs+1;
        g_capture[g_capture_next].samples.fill(30);g_capture[g_capture_next].header.dwBytesRecorded=640;g_capture[g_capture_next].header.dwFlags|=WHDR_DONE;
        frame();CHECK(g_tx_frames==2);CHECK(speech_range()==3);
        input.keys.clear();frame();CHECK(!is_local_speaking());CHECK(!g_capture_device);CHECK(std::string(status())=="idle");
        binds[0]=binds[1]=0;frame();CHECK(std::string(status())=="missing_key");CHECK(!g_capture_device);
        binds[0]=42;input.keys[42]=true;g_muted=1;before=input_opens;frame();CHECK(input_opens==before);CHECK(std::string(status())=="muted");
        g_muted=0;focus=false;frame();CHECK(input_opens==before);focus=true;
        menu.on=true;frame();CHECK(input_opens==before);menu.on=false;
        Console->bVisible=true;frame();CHECK(input_opens==before);Console->bVisible=false;
        fail_input=1;frame();CHECK(std::string(status())=="input_error");CHECK(!is_local_speaking());fail_input=0;
        reset();g_enabled=0;frame();CHECK(!g_capture_device);CHECK(std::string(status())=="off");
    }
    for(int route=0;route<2;++route){
        reset();downstream.clear();server_route=route!=0;current_mode.player=route==0;current_mode.leads=true;mgr().self_id=0;
        mgr().s.own_link=route==0;join::proxy=kNoId;g_enabled=0; // personal mute cannot silence others' relay
        mgr().s.peers.clear();current_mode.places.clear();world::owners.clear();join::chars.clear();players::positions.clear();
        current_mode.places[0]=Where::Here;
        for(PeerId p=2;p<=6;++p){PeerInfo info;info.id=p;info.state=PeerState::Joined;info.plays=p!=6;mgr().s.peers[p]=info;
            current_mode.places[p]=p==5?Where::Joining:Where::Here;join::chars[p]=u16(p+10);world::owners[u16(p+10)]=p;players::positions[u16(p+10)]={float(p==4?100:10),0,0};}
        Frame sample;sample.map=map_stamp();sample.sequence=1;sample.audio.fill(encode_mulaw(10000));Writer wire;sample.write(wire);
        g_settings.immersive=false; // the fixed radius: the reach by loudness has its own test
        Reader r(wire.data().data(),wire.size());relay_on_frame(2,r);
        CHECK(downstream.size()==size_t(route==0?3:2));CHECK(g_relay.passed()==1);CHECK(g_relay.refused()==0);
        std::map<PeerId,int> counts;for(auto packet:downstream){++counts[packet.to];CHECK(packet.type==Msg::VoiceAudio);}
        CHECK(counts[2]==1&&counts[3]==1&&counts[4]==0&&counts[5]==0&&counts[6]==0);CHECK(counts[0]==(route==0?1:0));
        // Both directions use exactly this client handler, including host and sender's loopback policy.
        auto packet=downstream.front();
        for(int receiver=0;receiver<3;++receiver){
            reset();g_enabled=1;current_mode.player=true;current_mode.leads=receiver==0;mgr().self_id=receiver==0?0:3;
            join::proxy=receiver==0?kNoId:13;Reader listen(packet.data.data(),packet.data.size());on_audio(kHostPeer,listen);
            CHECK(g_listen.passed()==1);CHECK(is_speaking(12));voice::Stereo pcm{};CHECK(!g_mixer.mix(pcm,mgr().now_ms()));
            CHECK(g_mixer.mix(pcm,mgr().now_ms()+40));CHECK(pcm.right(0)>0); // one frame waits out the prebuffer; he stands to the right
            const u32 rev=revision();refresh_revision();CHECK(revision()>rev);
            mgr().now+=400;frame();CHECK(!is_speaking(12));CHECK(revision()>rev+1);
        }
        reset();g_enabled=1;current_mode.player=true;mgr().self_id=2;join::proxy=12;
        Reader echo(packet.data.data(),packet.data.size());on_audio(kHostPeer,echo);CHECK(g_listen.passed()==0);CHECK(g_listen.of(Drop::Echo)==1);
        g_self_loopback=1;Reader loop(packet.data.data(),packet.data.size());on_audio(kHostPeer,loop);CHECK(g_listen.passed()==1);g_self_loopback=0;
        reset();mgr().self_id=3;join::proxy=13;g_enabled=1;mute(12,true);
        Reader muted_audio(packet.data.data(),packet.data.size());on_audio(kHostPeer,muted_audio);CHECK(g_listen.passed()==0);CHECK(g_listen.of(Drop::Muted)==1);
        mute(12,false);level.title.value="other-map";Reader stale(packet.data.data(),packet.data.size());on_audio(kHostPeer,stale);CHECK(g_listen.passed()==0);CHECK(g_listen.of(Drop::OtherMap)==1);level.title.value="test-map";
        Reader good(packet.data.data(),packet.data.size());on_audio(kHostPeer,good);CHECK(g_listen.passed()==1);
        fail_output=1;playback_frame();CHECK(std::string(status())=="output_error");fail_output=0;
        up=false;frame();CHECK(!g_output_device);CHECK(!g_mixer.speaking(12,mgr().now_ms()));up=true;
    }
    std::cout<<"voice actual engine capture/relay/playback: coop host, guest, server player, map decider PASS\n";return 0;
}
'''

# A new world forgets the order of received audio. Even a low sequence from a fresh stream is accepted immediately.
COOP_TRANSITION = r'''
int main(){using namespace coop;using namespace coop::voice;
    reset();current_mode.player=true;current_mode.leads=true;mgr().self_id=0;join::proxy=kNoId;server_route=false;mgr().s.own_link=true;
    g_settings.immersive=false;g_enabled=1;input.keys.clear();mgr().s.peers.clear();current_mode.places.clear();world::owners.clear();join::chars.clear();players::positions.clear();
    current_mode.places[0]=Where::Here;
    for(PeerId p=2;p<=3;++p){PeerInfo info;info.id=p;info.state=PeerState::Joined;info.plays=true;mgr().s.peers[p]=info;
        current_mode.places[p]=Where::Here;join::chars[p]=u16(p+10);world::owners[u16(p+10)]=p;players::positions[u16(p+10)]={10,0,0};}
    auto speak=[&](PeerId from,u32 seq){Frame f;f.map=map_stamp();f.sequence=seq;f.audio.fill(encode_mulaw(8000));Writer w;f.write(w);
        Reader r(w.data().data(),w.size());relay_on_frame(from,r);};
    auto hear_own_link=[&](){for(auto& packet:downstream)if(packet.to==0){Reader r(packet.data.data(),packet.data.size());on_audio(kHostPeer,r);}downstream.clear();};
    frame();
    for(u32 seq=1;seq<=30;++seq){speak(2,seq);hear_own_link();mgr().now+=20;}
    CHECK(g_relay.passed()==30);CHECK(g_listen.passed()==30);CHECK(is_speaking(12));
    CHECK(std::abs(listener_volume(100, 100, false) - 1.2f) < 0.0001f);
    CHECK(std::abs(listener_volume(50, 50, false) - 0.3f) < 0.0001f);
    CHECK(listener_volume(100, 100, true)==1.f);
    CHECK(listener_volume(0, 100, false)==0.f && listener_volume(100, 0, false)==0.f);
    // the level changes: a new simulator and a new epoch; the client loads it and joins again
    join::generation+=1;mgr().s.epoch+=1;current_mode.places[2]=Where::Joining;
    speak(2,31);hear_own_link();CHECK(g_relay.of(Drop::SpeakerAway)==1); // a frame of his old world while he loads: counted
    mgr().now+=200;frame();CHECK(g_world_changes==1);
    current_mode.places[2]=Where::Here;
    for(u32 seq=1;seq<=5;++seq){speak(2,seq);hear_own_link();mgr().now+=20;}
    CHECK(g_relay.passed()==35);CHECK(g_listen.passed()==35);CHECK(g_listen.of(Drop::Order)==0);CHECK(is_speaking(12));
    // the other client hears him as well: the host's relay addressed him
    speak(2,6);bool to_other=false;for(auto& packet:downstream)to_other=to_other||packet.to==3;CHECK(to_other);downstream.clear();
    mgr().now+=20;frame();CHECK(g_world_changes==1); // one change of the world is one clear
    std::cout<<"voice coop transition: the host relays and hears the client again at once PASS\n";return 0;
}
'''

# A move of the server: the map server of the level relays (no player there), a player leaves for another map and comes back,
# and a player who stayed hears him again. Frames of a player who is not on the map are refused and counted, nothing is relayed
# for him meanwhile; the map server's own world stays the same.
SERVER_TRANSITION = r'''
int main(){using namespace coop;using namespace coop::voice;
    reset();current_mode.player=false;current_mode.leads=true;mgr().self_id=0;join::proxy=kNoId;server_route=true;mgr().s.own_link=false;
    g_settings.immersive=false;g_enabled=0;mgr().s.peers.clear();current_mode.places.clear();world::owners.clear();join::chars.clear();players::positions.clear();
    for(PeerId p=2;p<=3;++p){PeerInfo info;info.id=p;info.state=PeerState::Joined;info.plays=true;mgr().s.peers[p]=info;
        current_mode.places[p]=Where::Here;join::chars[p]=u16(p+10);world::owners[u16(p+10)]=p;players::positions[u16(p+10)]={10,0,0};}
    std::vector<std::vector<u8>> to_listener;
    auto speak=[&](PeerId from,u32 seq){Frame f;f.map=map_stamp();f.sequence=seq;f.audio.fill(encode_mulaw(8000));Writer w;f.write(w);
        Reader r(w.data().data(),w.size());relay_on_frame(from,r);
        for(auto& packet:downstream)if(packet.to==3)to_listener.push_back(packet.data);downstream.clear();};
    frame();
    for(u32 seq=1;seq<=10;++seq)speak(2,seq);
    CHECK(g_relay.passed()==10);CHECK(to_listener.size()==10);
    current_mode.places[2]=Where::Away;speak(2,11);speak(2,12); // he went to another map: late frames reach this one
    current_mode.places[2]=Where::Joining;speak(2,1); // back, still loading
    CHECK(g_relay.of(Drop::SpeakerAway)==3);CHECK(to_listener.size()==10);
    players::positions.erase(12);current_mode.places[2]=Where::Here;speak(2,2); // in, no position reported yet
    CHECK(g_relay.of(Drop::NoPosition)==1);players::positions[12]={10,0,0};
    for(u32 seq=3;seq<=7;++seq)speak(2,seq);
    CHECK(g_relay.passed()==15);CHECK(to_listener.size()==15);
    mgr().now+=20;frame();CHECK(g_world_changes==0);
    // A listener who stays on the map accepts even a low sequence after the stream goes idle.
    reset();current_mode.player=true;current_mode.leads=false;mgr().self_id=3;join::proxy=13;g_enabled=1;frame();
    for(size_t i=0;i<10;++i){Reader r(to_listener[i].data(),to_listener[i].size());on_audio(kHostPeer,r);mgr().now+=20;}
    CHECK(g_listen.passed()==10);
    mgr().now+=3000;frame();
    for(size_t i=10;i<to_listener.size();++i){Reader r(to_listener[i].data(),to_listener[i].size());on_audio(kHostPeer,r);mgr().now+=20;}
    CHECK(g_listen.passed()==15);CHECK(g_listen.of(Drop::Order)==0);CHECK(is_speaking(12));CHECK(g_world_changes==0);
    // a frame relayed from another map's level is refused by its stamp, and counted
    level.title.value="other-map";{Reader r(to_listener[0].data(),to_listener[0].size());on_audio(kHostPeer,r);}level.title.value="test-map";
    CHECK(g_listen.of(Drop::OtherMap)==1);
    std::cout<<"voice server transition: refused while away, relayed and heard again after the move PASS\n";return 0;
}
'''

# coop_voice_rnnoise 1: the microphone opens at 48 kHz, a whole buffer of it goes through the suppressor and down to one frame.
# When the suppressor cannot be made the capture goes on at 16 kHz, logged once, until the player asks for it again.
DENOISE = r'''
int main(){using namespace coop;using namespace coop::voice;
    reset();current_mode.player=true;current_mode.leads=false;mgr().self_id=2;join::proxy=12;g_enabled=1;g_mode=0;g_denoise=1;
    binds[0]=42;input.keys.clear();input.keys[42]=true;frame();
    CHECK(input_rate==kDenoiseRate);CHECK(g_denoising);CHECK(g_capture[0].header.dwBufferLength==kDenoiseCapture*2);
    for(size_t i=0;i<kDenoiseCapture;++i)g_capture[0].samples[i]=int16_t(i%2?6000:-6000); // a tone at 24 kHz: above the band
    g_capture[0].header.dwBytesRecorded=kDenoiseCapture*2;g_capture[0].header.dwFlags|=WHDR_DONE;upstream.clear();frame();
    CHECK(g_tx_frames==1);CHECK(upstream.size()==1);
    {Reader r(upstream[0].data.data(),upstream[0].data.size());Frame f;CHECK(f.read(r));int peak=0;
     for(size_t i=40;i<kSamples;++i)peak=std::max(peak,std::abs(int(decode_mulaw(f.audio[i]))));CHECK(peak<600);}
    input.keys.clear();frame();CHECK(!g_capture_device);
    denoise::refuse=true;input.keys[42]=true;int before=logged;frame();
    CHECK(input_rate==kRate);CHECK(!g_denoising);CHECK(g_denoise_refused);CHECK(logged==before+1);
    CHECK(g_capture[0].header.dwBufferLength==kSamples*2);
    input.keys.clear();frame();input.keys[42]=true;before=logged;frame();CHECK(input_rate==kRate);CHECK(logged==before); // once
    denoise::refuse=false;g_denoise=0;frame();g_denoise=1;frame();CHECK(input_rate==kDenoiseRate);CHECK(g_denoising); // asked again
    std::cout<<"voice noise suppression: 48 kHz through the suppressor, 16 kHz when it is refused PASS\n";return 0;
}
'''

# Capture through the sender's actual world reset: his numbering goes on across the change of the world and starts again with
# the session. The co-op host observes the world without a client reset. What a listener of another map receives of these numbers
# is RADIO_SERVER's, on the actual way between the maps.
VOICE_TRAVEL = r'''
int main(){using namespace coop;using namespace coop::voice;
    reset();
    current_mode.player=true;current_mode.leads=HOST;server_route=SERVER;mgr().s.own_link=HOST;
    mgr().self_id=HOST?kHostPeer:2;join::proxy=HOST?kNoId:12;
    g_enabled=1;g_muted=0;g_mode=0;binds[0]=42;input.keys[42]=true;
    auto capture=[](Frame& result){
        upstream.clear();
        frame();
        if(!g_capture_device)return false;
        g_capture[0].samples.fill(10000);
        g_capture[0].header.dwBytesRecorded=640;
        g_capture[0].header.dwFlags|=WHDR_DONE;
        frame();
        if(upstream.size()!=1 || upstream[0].type!=Msg::VoiceFrame)return false;
        Reader r(upstream[0].data.data(),upstream[0].data.size());
        return result.read(r);
    };
    Frame first,next,fresh;
    CHECK(capture(first));CHECK(first.sequence==1);
    WORLD_RESET
    level.title.value="other-map";++join::generation;
    if(!server_route)++mgr().s.epoch;
    mgr().now+=200;
    CHECK(capture(next));CHECK(next.map!=first.map);
    CHECK(next.sequence==first.sequence+1);
    reset();
    CHECK(capture(fresh));CHECK(fresh.sequence==1);
    std::cout<<"voice sequence through travel PASS\n";return 0;
}
'''

# A listener's mute of a player survives the listener's change of world inside the session: the player's character is a new
# object there (another local id), his peer is the same. The session's end forgets the mute, and so does his leaving. KEEP is the
# call the join makes before the reset of a world replaced inside the session. PLACE is the mode's move: the co-op group's load
# keeps everybody's place, the server's map move takes the listener away and back.
MUTE_THROUGH_TRANSITION = r'''
int main(){using namespace coop;using namespace coop::voice;
    reset();current_mode.player=true;current_mode.leads=false;mgr().self_id=3;join::proxy=13;server_route=SERVER;g_enabled=1;
    mgr().s.peers.clear();current_mode.places.clear();world::owners.clear();join::chars.clear();players::positions.clear();
    current_mode.places[2]=Where::Here;current_mode.places[3]=Where::Here;world::owners[12]=2;world::owners[13]=3;
    auto audio_of=[&](u16 speaker,u32 seq){Audio a;a.speaker=speaker;a.pos[0]=1;a.reach=28;a.frame.map=map_stamp();a.frame.sequence=seq;
        a.frame.audio.fill(encode_mulaw(8000));Writer w;a.write(w);return w.data();};
    auto hear=[&](u16 speaker,u32 seq){auto d=audio_of(speaker,seq);Reader r(d.data(),d.size());on_audio(kHostPeer,r);};
    frame();mute(12,true);hear(12,1);CHECK(g_listen.of(Drop::Muted)==1);CHECK(g_listen.passed()==0);
    // the listener's world is replaced inside the session: everybody's character is a new object
    PLACE_AWAY
    KEEP reset();join::generation+=1;mgr().s.epoch+=1;world::owners.clear();world::owners[22]=2;world::owners[23]=3;join::proxy=23;
    current_mode.places[2]=Where::Here;current_mode.places[3]=Where::Here;frame();
    hear(22,1);CHECK(g_listen.of(Drop::Muted)==1);CHECK(g_listen.passed()==0);CHECK(muted(22));
    // the session ends: the next session's peer with this number is somebody else
    reset();world::owners.clear();world::owners[32]=2;join::proxy=33;frame();
    hear(32,1);CHECK(g_listen.passed()==1);CHECK(!muted(32));
    std::cout<<"voice mute through a change of the world: kept by the speaker's peer, forgotten at the session's end PASS\n";return 0;
}
'''

# configs\coop_voice.ltx: every line of the shipped file is taken; a line out of its bounds keeps the default and is logged.
SETTINGS = r'''
int main(){using namespace coop;using namespace coop::voice;
    FS.present=true;CInifile::lines.Data={SHIPPED_LINES};
    int before=logged;frame();CHECK(logged==before);CHECK(g_settings_loaded);
    EXPECTED_CHECKS
    Settings s;CHECK(!s.set("radius",0.5));CHECK(s.radius==28.f);CHECK(!s.set("radius",NAN));CHECK(!s.set("unknown",1));
    CHECK(s.set("radius",40));CHECK(s.radius==40.f);CHECK(!s.set("prebuffer_frames",9));CHECK(s.set("prebuffer_frames",8));
    g_settings_loaded=false;g_settings=Settings();CInifile::lines.Data={{{"radius"},{"500"}},{{"prebuffer_frames"},{"x"}}};
    before=logged;frame();CHECK(logged==before+2);CHECK(g_settings.radius==28.f);CHECK(g_settings.prebuffer_frames==2);
    std::cout<<"voice settings: the shipped file is taken whole, bad lines keep the defaults PASS\n";return 0;
}
'''


# The relay's word on the reach of a voice (immersive 1): it comes from the audio itself, a shout carries far, a whisper a few
# metres, a client cannot claim a reach. The same relay code runs on the co-op host and on a map server: ROUTE picks the mode's
# delivery.
REACH = r"""
int main(){using namespace coop;using namespace coop::voice;
    reset();current_mode.player=false;current_mode.leads=true;mgr().self_id=0;join::proxy=kNoId;server_route=ROUTE;mgr().s.own_link=!ROUTE;
    g_settings=Settings();mgr().s.peers.clear();current_mode.places.clear();world::owners.clear();join::chars.clear();players::positions.clear();
    const float place[]={0,0,0,20,60}; // the speaker 2 at 0, listeners 3 at 20 m and 4 at 60 m
    for(PeerId p=2;p<=4;++p){PeerInfo info;info.id=p;info.state=PeerState::Joined;info.plays=true;mgr().s.peers[p]=info;
        current_mode.places[p]=Where::Here;join::chars[p]=u16(p+10);world::owners[u16(p+10)]=p;players::positions[u16(p+10)]={place[p],0,0};}
    auto speak=[&](int16_t level,u32 seq){Frame f;f.map=map_stamp();f.sequence=seq;f.audio.fill(encode_mulaw(level));Writer w;f.write(w);
        Reader r(w.data().data(),w.size());downstream.clear();relay_on_frame(2,r);std::map<PeerId,int> to;
        for(auto& k:downstream)if(k.type==Msg::VoiceAudio){Audio a;Reader ar(k.data.data(),k.data.size());if(a.read(ar))++to[k.to];}return to;};
    std::map<PeerId,int> heard;
    for(u32 seq=1;seq<=40;++seq)heard=speak(12000,seq); // a shout, about -9 dBFS: 100 m
    CHECK(heard[3]==1&&heard[4]==1);
    heard=speak(30,41);CHECK(heard[4]==1); // a pause between two words does not shrink the reach at once
    mgr().now+=kStreamIdleMs+1;
    heard=speak(30,42);CHECK(!heard[3]&&!heard[4]); // a new whisper must not inherit the previous shout
    for(u32 seq=43;seq<=82;++seq)heard=speak(12000,seq);
    CHECK(heard[4]==1);
    mgr().now-=1;
    heard=speak(30,83);CHECK(!heard[3]&&!heard[4]);
    relay_reset();
    for(u32 seq=1;seq<=40;++seq)heard=speak(1036,seq); // the normal speech, -30 dBFS: 25 m
    CHECK(heard[3]==1&&heard[4]==0);
    relay_reset();
    for(u32 seq=1;seq<=40;++seq)heard=speak(30,seq); // a whisper, below the floor: 3 m
    CHECK(heard[3]==0&&heard[4]==0);
    CHECK(g_relay.refused()==0);
    std::cout<<"voice reach by loudness: a shout carries, the normal speech 25 m, a whisper 3 m PASS\n";return 0;
}
"""

# The radio scenarios' common part: the players of a level, their tunings, their frames and what the decider sent them.
RADIO_PARTS = r"""

using namespace coop;using namespace coop::voice;
// A player of the level: peer p, character 10+p, at x on the line, holding item `item` of `section` (none: 0).
void place_player(PeerId p,float x,u16 item,const char* section){PeerInfo info;info.id=p;info.state=PeerState::Joined;info.plays=true;
    mgr().s.peers[p]=info;current_mode.places[p]=Where::Here;join::chars[p]=u16(p+10);world::owners[u16(p+10)]=p;
    players::positions[u16(p+10)]={x,0,0};if(item){world::entities[item].ID_Parent=u16(p+10);world::entities[item].s_name.value=section;}}
void tune(PeerId p,u16 item,u16 frequency,u32 revision=1){voice_radio::Tuning t;t.device=item;t.frequency=frequency;t.revision=revision;
    Writer w;t.write(w);Reader r(w.data().data(),w.size());relay_on_radio_state(p,r);}
void talk(PeerId from,u32 seq){Frame f;f.map=map_stamp();f.sequence=seq;f.talk=1;f.audio.fill(encode_mulaw(8000));Writer w;f.write(w);
    Reader r(w.data().data(),w.size());relay_on_frame(from,r);}
bool audio_to(PeerId p,Audio& out){for(auto& k:downstream)if(k.to==p&&k.type==Msg::VoiceAudio){Reader r(k.data.data(),k.data.size());return out.read(r);}return false;}
std::vector<u8> sync_to(PeerId p){std::vector<u8> last;for(auto& k:downstream)if(k.to==p&&k.type==Msg::VoiceRadioSync)last=k.data;return last;}
bool synced(PeerId p,voice_radio::TuningSync& out){auto d=sync_to(p);Reader r(d.data(),d.size());return !d.empty()&&out.read(r);}
// walkie: a walkie; rf: an Rf set; rf_narrow: an Rf set that takes the frequencies up to 60
void radios_ini(){ini_values.clear();ini_values["coop_voice_radios/walkie"]=2;ini_values["coop_voice_radios/rf"]=1;ini_values["rf/power_critical"]=0.1;
    ini_values["coop_voice_radios/rf_narrow"]=1;ini_values["coop_voice_rf_max/rf_narrow"]=60;}
void fresh(bool server){reset();server_route=server;mgr().s.own_link=!server;current_mode.player=!server;current_mode.leads=true;mgr().self_id=0;
    join::proxy=kNoId;g_settings=Settings();g_settings.immersive=false;mgr().s.peers.clear();current_mode.places.clear();world::owners.clear();
    world::entities.clear();join::chars.clear();players::positions.clear();downstream.clear();upstream.clear();level.actor.pos={-5000,0,0};radios_ini();}
// A listener of the decider's frames, taken in order with no reset between them: his walkie `item` (local id) on `frequency`,
// confirmed by the decider's sync.
int hear(PeerId me,u16 my_char,u16 item,u16 frequency,const std::vector<u8>& sync,const std::vector<std::vector<u8>>& frames){
    reset();current_mode.player=true;current_mode.leads=false;mgr().self_id=me;join::proxy=my_char;g_enabled=1;
    level.Objects.all.clear();level.Objects.all[item].sect.value="walkie";
    if(!tune_radio(item,frequency))return 1;radio_frame(mgr().now);if(upstream.empty()||upstream.back().type!=Msg::VoiceRadioState)return 2;
    Reader sr(sync.data(),sync.size());radio_on_sync(kHostPeer,sr);if(local_radio().kind!=voice_radio::Kind::Walkie)return 3;
    for(auto& frame:frames){Reader fr(frame.data(),frame.size());on_audio(kHostPeer,fr);mgr().now+=20;}
    if(g_listen.passed()!=frames.size())return 4;
    tune_radio(item,u16(frequency+1));Reader again(frames.back().data(),frames.back().size());on_audio(kHostPeer,again); // he turned the dial: refused
    return g_listen.of(Drop::Detuned)==1?0:5;}
"""

# Co-op (OWN-2): the host leads the one map and relays every radio of it. A walkie hears every walkie on its frequency, an Rf set a
# set on its frequency within rf_range with a signal that fades; a set that is not the player's is refused and logged.
RADIO_COOP = RADIO_PARTS + r"""
int main(){
    fresh(false);
    place_player(2,0,100,"walkie");place_player(3,500,101,"walkie");place_player(4,100,102,"rf");place_player(5,500,103,"walkie");
    place_player(6,10,0,"");
    tune(2,100,77);tune(3,101,77);tune(4,102,77);tune(5,103,78);
    CHECK(!sync_to(3).empty());
    {voice_radio::TuningSync once,twice;auto d1=sync_to(3);Reader r1(d1.data(),d1.size());CHECK(once.read(r1));
     tune(3,101,77);auto d2=sync_to(3);Reader r2(d2.data(),d2.size());CHECK(twice.read(r2)); // the same word twice: one action
     CHECK(twice.routing_revision==once.routing_revision&&twice.intent_revision==once.intent_revision);}
    int before=logged;tune(6,100,77);CHECK(logged==before+1); // somebody else's walkie: [coop-trust] !
    CHECK(last_line.find("] ! voice_radio_owner")!=std::string::npos);
    {voice_radio::TuningSync refused;auto d=sync_to(6);Reader r(d.data(),d.size());CHECK(refused.read(r));CHECK(refused.device==kNoId);}
    world::entities[106].ID_Parent=14;world::entities[106].s_name.value="rf_narrow";
    before=logged;tune(4,106,77);CHECK(logged==before+1);CHECK(last_line.find("] ! voice_radio_owner")!=std::string::npos); // past its band
    {voice_radio::TuningSync out;auto d=sync_to(4);Reader r(d.data(),d.size());CHECK(out.read(r));CHECK(out.device==kNoId);}
    tune(4,102,77);
    const std::vector<u8> sync3=sync_to(3);downstream.clear();
    talk(2,1);
    Audio a;CHECK(audio_to(3,a));CHECK(a.paths==voice_radio::RadioPath);CHECK(a.kind==voice_radio::Kind::Walkie);CHECK(a.quality==255);
    Audio rf;CHECK(audio_to(4,rf));CHECK(rf.kind==voice_radio::Kind::Rf);CHECK(rf.quality>200&&rf.quality<230); // 100 m: 0.85
    Audio none;CHECK(!audio_to(5,none)); // another frequency, 500 m: nothing
    Audio air;CHECK(audio_to(6,air));CHECK(air.paths==(voice_radio::Acoustic|voice_radio::Legacy)); // 10 m, no radio: the air
    for(auto& k:downstream)CHECK(k.type!=Msg::VoiceRadioUp); // one map: nothing goes up
    std::vector<u8> frame3;for(auto& k:downstream)if(k.to==3&&k.type==Msg::VoiceAudio)frame3=k.data;
    // an emission: every radio hops, each player is told
    downstream.clear();set_radio_events(true,false);
    {voice_radio::TuningSync s;auto d=sync_to(3);Reader r(d.data(),d.size());CHECK(s.read(r));CHECK(s.event==voice_radio::Event::Emission);}
    world::entities[101].ID_Parent=12;mgr().now+=10;relay_frame(mgr().now); // his set left him: seen the next frame
    downstream.clear();talk(2,2);CHECK(!audio_to(3,none));
    CHECK(hear(3,13,101,77,sync3,{frame3})==0);
    std::cout<<"voice radio coop: walkie, Rf by distance, frequency, trust, emission, listener PASS\n";return 0;
}
"""

# Server (OWN-2): the map server of the speaker's level relays the radios of its map as the co-op host does; a walkie frame goes up
# to the world server, which checks the speaker's level and character and passes it to the other map servers (never back); there
# the walkies on that frequency hear it. Two frames of one speaker in a row keep his numbering through the whole way, and one
# listener of another map takes both without a reset between them.
RADIO_SERVER = RADIO_PARTS + r"""
int main(){
    // map server A: the speaker 2 (walkie 77) and an Rf set on the same map; he says two frames in a row
    fresh(true);place_player(2,0,100,"walkie");place_player(4,100,102,"rf");tune(2,100,77);tune(4,102,77);downstream.clear();
    talk(2,1);talk(2,2);
    Audio rf;CHECK(audio_to(4,rf));CHECK(rf.kind==voice_radio::Kind::Rf);
    std::vector<std::vector<u8>> ups;for(auto& k:downstream)if(k.type==Msg::VoiceRadioUp){CHECK(k.to==kHostPeer);ups.push_back(k.data);}
    CHECK(ups.size()==2);
    // the world server: bridges 1001 (level 1, A) and 1002 (level 2, B); the speaker plays on level 1
    fresh(true);current_mode.leads=false;place_player(2,0,0,"");levels::player_levels.clear();levels::player_levels[2]=1;
    mapserver::bridges={1001,1002};mapserver::bridge_levels.clear();mapserver::bridge_levels[1001]=1;mapserver::bridge_levels[1002]=2;
    for(auto& up:ups){Reader r(up.data(),up.size());voice_srv::on_walkie_up(1001,r);}
    std::vector<std::vector<u8>> downs;for(auto& k:downstream)if(k.type==Msg::VoiceRadioDown){CHECK(k.to==1002);downs.push_back(k.data);}
    CHECK(downs.size()==2);
    int before=logged;downstream.clear();
    {Reader r(ups[0].data(),ups[0].size());voice_srv::on_walkie_up(1002,r);} // B says A's player speaks: refused
    {Reader r(ups[0].data(),ups[0].size());voice_srv::on_walkie_up(7,r);} // no map server
    CHECK(downstream.empty());CHECK(logged==before+2);
    // map server B: its walkie 3 on 77 hears both frames in the speaker's order, its walkie 5 on 78 and its Rf set 6 do not
    fresh(true);place_player(3,0,101,"walkie");place_player(5,0,103,"walkie");place_player(6,0,104,"rf");
    tune(3,101,77);tune(5,103,78);tune(6,104,77);const std::vector<u8> sync3=sync_to(3);downstream.clear();
    for(auto& down:downs){Reader r(down.data(),down.size());relay_on_radio_down(kHostPeer,r);}
    std::vector<std::vector<u8>> frames3;std::vector<u32> sequences;
    for(auto& k:downstream)if(k.to==3&&k.type==Msg::VoiceAudio){Audio a;Reader r(k.data.data(),k.data.size());CHECK(a.read(r));
        CHECK(a.paths==voice_radio::RadioPath);CHECK(a.speaker==12);CHECK(a.frame.map==map_stamp());sequences.push_back(a.frame.sequence);
        frames3.push_back(k.data);}
    CHECK(sequences.size()==2);CHECK(sequences[0]==1);CHECK(sequences[1]==sequences[0]+1);
    Audio none;CHECK(!audio_to(5,none));CHECK(!audio_to(6,none));
    downstream.clear();{Reader r(downs[0].data(),downs[0].size());relay_on_radio_down(9,r);}CHECK(downstream.empty()); // not from its world server
    world::owners[12]=2; // the speaker of another map is known to the listener's world
    CHECK(hear(3,13,101,77,sync3,frames3)==0);
    std::cout<<"voice radio server: map server relays, the world server passes a walkie to the other maps only PASS\n";return 0;
}
"""

# The decider's own state of the radios, each mode on its own (MODE: false the co-op host, true a map server).
# BUG-8: no word of a player older than the one it keeps; the order starts again with his presence (co-op: a new world of the
# host, where every client starts his words from 1; server: he left the map and came back).
# BUG-7: the emission of a world the relay no longer leads does not stay (co-op: the new world; server: the map server stopped
# leading its level); the radios hop again when the level's Lua says so.
# BUG-20: a set that ran down or just left the player comes in honest play: declined without the error mark; a set that never was
# his is a [coop-trust] ! line.
RADIO_STATE = RADIO_PARTS + r"""
void leave_world(){if(MODE){current_mode.leads=false;relay_frame(mgr().now);current_mode.leads=true;}
    else{join::generation+=1;mgr().s.epoch+=1;frame();}}
int main(){
    fresh(MODE);frame();place_player(2,0,100,"walkie");place_player(3,10,101,"walkie");tune(2,100,77,5);tune(3,101,77);
    downstream.clear();tune(2,kNoId,0,4); // an older word of his, sent again after the newer one
    CHECK(sync_to(2).empty());
    talk(2,1);Audio a;CHECK(audio_to(3,a));CHECK(a.paths&voice_radio::RadioPath); // he still speaks into his set
    if(MODE){current_mode.places[2]=Where::Away;relay_frame(mgr().now);current_mode.places[2]=Where::Here;}else leave_world();
    downstream.clear();tune(2,100,77,1); // back: his words start again
    {voice_radio::TuningSync s;CHECK(synced(2,s));CHECK(s.device==100);CHECK(s.intent_revision==1);}
    char st[512];relay_status(st,sizeof(st));CHECK(std::string(st).find("stale 1,")!=std::string::npos);
    // an emission, then the relay leaves the world it led
    tune(3,101,77);set_radio_events(true,false);
    {voice_radio::TuningSync s;CHECK(synced(3,s));CHECK(s.event==voice_radio::Event::Emission);}
    leave_world();downstream.clear();tune(3,101,77,2);
    {voice_radio::TuningSync s;CHECK(synced(3,s));CHECK(s.event==voice_radio::Event::None);}
    downstream.clear();set_radio_events(true,false);
    {voice_radio::TuningSync s;CHECK(synced(3,s));CHECK(s.event==voice_radio::Event::Emission);}
    set_radio_events(false,false);
    // honest refusals and a lie
    place_player(4,0,102,"rf");place_player(5,0,0,"");tune(4,102,77);
    {voice_radio::TuningSync s;CHECK(synced(4,s));CHECK(s.device==102);}
    int before=logged;world::entities[102].m_fCondition=0.05f;downstream.clear();tune(4,102,77); // its battery ran down
    CHECK(logged==before+1);CHECK(last_line.find("voice_radio_gone")!=std::string::npos);CHECK(last_line.find("] !")==std::string::npos);
    {voice_radio::TuningSync s;CHECK(synced(4,s));CHECK(s.device==kNoId);}
    world::entities[101].ID_Parent=15;tune(3,101,77,2); // he gave his walkie to player 5 a moment ago; his heartbeat was on its way
    CHECK(logged==before+2);CHECK(last_line.find("it left his inventory")!=std::string::npos);CHECK(last_line.find("] !")==std::string::npos);
    tune(5,101,77);{voice_radio::TuningSync s;CHECK(synced(5,s));CHECK(s.device==101);} // now it is his
    tune(5,100,77); // somebody else's set, never his
    CHECK(logged==before+3);CHECK(last_line.find("] ! voice_radio_owner")!=std::string::npos);CHECK(last_line.find("not his")!=std::string::npos);
    relay_status(st,sizeof(st));CHECK(std::string(st).find("refused 1, declined 2,")!=std::string::npos);
    std::cout<<"voice radio state: order of the words, the world's event, honest refusals PASS\n";return 0;
}
"""

# The decider's cost of the radios (HOT-4, HOT-5), each mode on its own (MODE as above): eight players with sets, all of them speak
# into them. After the first frames the relay allocates nothing (these stubs' delivery is not counted), reads no ini and looks a
# set up once a frame at most. The counts per frame are printed: the measure before and after a change of the relay. DIGEST is
# that of every packet it sent, as the relay that grouped its listeners by their serialized frames sent them: a change of the
# relay's cost does not change a byte on the wire.
RADIO_COST = RADIO_PARTS + r"""
int main(){
    fresh(MODE);
    for(PeerId p=2;p<=9;++p){place_player(p,float(p*20),u16(100+p),p%2?"rf":"walkie");tune(p,u16(100+p),u16(p%3?77:78));}
    auto round=[&](u32 seq){for(PeerId p=2;p<=9;++p)talk(p,seq);};
    for(u32 seq=1;seq<=3;++seq){relay_frame(mgr().now);round(seq);mgr().now+=20;} // the first frames fill what the relay keeps
    const u32 rounds=20;const double frames=rounds*8.0;
    std::vector<std::vector<u8>> wire; // the frames of the speakers, made before the count: the count is the relay's
    for(u32 seq=4;seq<4+rounds;++seq)for(PeerId p=2;p<=9;++p){Frame f;f.map=map_stamp();f.sequence=seq;f.talk=1;
        f.audio.fill(encode_mulaw(int16_t(4000+100*p)));Writer w;f.write(w);wire.push_back(w.data());}
    downstream.clear();downstream.reserve(4096);allocations=ini_reads=entity_lookups=0;
    for(u32 i=0;i<rounds;++i){relay_frame(mgr().now);counting=true;
        for(PeerId p=2;p<=9;++p){const auto& d=wire[i*8+(p-2)];Reader r(d.data(),d.size());relay_on_frame(p,r);}
        counting=false;mgr().now+=20;}
    u32 digest=2166136261u;size_t audio=0;
    auto mix=[&](const void* d,size_t n){for(size_t i=0;i<n;++i){digest^=static_cast<const u8*>(d)[i];digest*=16777619u;}};
    for(auto& k:downstream){mix(&k.to,sizeof(k.to));mix(&k.type,sizeof(k.type));mix(k.data.data(),k.data.size());
        if(k.type==Msg::VoiceAudio){Audio a;Reader r(k.data.data(),k.data.size());CHECK(a.read(r));++audio;}}
    std::cout<<"voice radio cost per speaker frame: allocations "<<allocations/frames<<", ini reads "<<ini_reads/frames
        <<", set look-ups "<<entity_lookups/frames<<"; packets "<<downstream.size()<<" ("<<audio<<" audio), digest "<<std::hex<<digest<<std::dec<<"\n";
    CHECK(digest==DIGEST);CHECK(audio>0);CHECK(allocations==0);CHECK(ini_reads==0);CHECK(entity_lookups<=8LL*rounds);
    std::cout<<"voice radio cost: no allocation, no ini read, a set looked up once a frame PASS\n";return 0;
}
"""


def _shipped_settings() -> dict:
    values = {}
    section = None
    for raw in (ROOT / "gamedata/configs/coop_voice.ltx").read_text(encoding="utf-8").splitlines():
        line = raw.split(";", 1)[0].strip()
        if line.startswith("["):
            section = line.strip("[]")
        elif "=" in line and section == "coop_voice":
            key, value = (part.strip() for part in line.split("=", 1))
            values[key] = value
    return values


def _run_slice(name: str, main: str) -> str:
    # Unit execution is refused if any game is active; every audio and input API in this slice is synthetic.
    subprocess.run(["powershell", "-NoProfile", "-Command", "$allowed = $env:RAYLINK_TEST_STAND_ROOT; foreach ($game in @(Get-Process -Name 'AnomalyCoop*','RayLinkServer*','AnomalyDX*' -ErrorAction SilentlyContinue)) { if (-not $allowed -or -not $game.Path -or -not ([IO.Path]::GetFullPath($game.Path).StartsWith([IO.Path]::GetFullPath($allowed).TrimEnd([char]92) + [char]92, [StringComparison]::OrdinalIgnoreCase))) { throw 'Foreign game active: voice slice compilation refused' } }"], check=True)
    game = ROOT / "engine/src/xrGame/coop"
    coop = ROOT / "engine/src/xrCoop"
    def source(path: Path) -> str:
        return re.sub(r"^#(?:include|pragma).*\n", "", path.read_text(encoding="utf-8-sig"), flags=re.M)
    module = "".join(source(game / name) for name in MODULE_FILES)
    declarations = source(game / "coop_voice.h") + source(game / "coop_voice_parts.h")
    hostplay_source = (game / "hostplay/coop_hostplay_mode.cpp").read_text(encoding="utf-8-sig")
    coop_delivery = (definition(hostplay_source, "void deliver_filtered(").replace(" override", "") + "\n" +
                     definition(hostplay_source, "bool to_other_levels(").replace(" override", ""))
    server_source = (game / "srv/coop_srv_mode.cpp").read_text(encoding="utf-8-sig")
    server_delivery = (definition(server_source, "void to_players(") + "\n" +
                       definition(server_source, "void deliver_filtered(").replace(" override", "") + "\n" +
                       definition(server_source, "bool to_other_levels(Msg type, const Writer& payload, Lane lane)").replace(" override", ""))
    stub = STUB.replace("DELIVERY_COOP", coop_delivery).replace("DELIVERY_SERVER", server_delivery)
    # PeerInfo/PeerState are session facts. Use their real declaration, and supply Session itself above.
    session_header = (coop / "coop_session.h").read_text(encoding="utf-8-sig")
    # Its block includes other session data; extract just the state and peer row.
    peer_state = definition(session_header, "enum class PeerState") + ";"
    peer_info = definition(session_header, "struct PeerInfo") + ";"
    assert stub.count("enum class Where{") == 1
    stub = stub.replace("enum class Where{", peer_state + "\n" + peer_info + "\nenum class Where{")
    with scratch(name) as work:
        src = work / "voice_engine.cpp"
        src.write_text(stub + declarations + module + main, encoding="utf-8")
        exe = work / "voice_engine.exe"
        build(work, "cl /nologo /std:c++17 /EHsc /MD /W4 /utf-8 /D_CRT_SECURE_NO_WARNINGS", [src, coop / "coop_wire.cpp"], exe, includes=[coop])
        done = subprocess.run([str(exe)], text=True, capture_output=True, timeout=30)
        assert done.returncode == 0, done.stdout + done.stderr
        assert "PASS" in done.stdout
        return done.stdout


def test_playback_waits_for_driver_to_release_headers_and_device():
    _run_slice("voice-release", r"""
int main(){
    using namespace coop;
    using namespace coop::voice;
    CHECK(open_output());
    auto& buffer = g_output[0];
    buffer.prepared = true;
    buffer.header.dwUser = 42;
    buffer.header.dwFlags = WHDR_DONE | WHDR_PREPARED;
    g_last_audio_at = mgr().now_ms();
    release_result = WAVERR_STILLPLAYING;
    playback_frame();
    CHECK(buffer.prepared && buffer.header.dwUser == 42);
    CHECK(g_output_device && g_output_error && !closes);
    const int attempts = releases;
    for(int i=0;i<1000;++i){
        CHECK(!open_output());
        close_output();
    }
    CHECK(releases == attempts && buffer.prepared && !closes);
    release_result = 0;
    reset_result = MMSYSERR_ERROR;
    mgr().now += kDeviceRetryMs;
    close_output();
    CHECK(g_output_device && buffer.prepared && releases == attempts && !closes);
    reset_result = 0;
    close_result = WAVERR_STILLPLAYING;
    mgr().now += kDeviceRetryMs;
    CHECK(!open_output());
    CHECK(g_output_device && !buffer.prepared && !buffer.header.dwUser && closes == 1);
    reset();
    CHECK(!open_output() && closes == 1);
    close_result = 0;
    mgr().now += kDeviceRetryMs;
    CHECK(open_output() && !g_output_error && closes == 2);
    buffer.prepared = true;
    buffer.header.dwUser = 81;
    release_result = WAVERR_STILLPLAYING;
    close_output();
    CHECK(buffer.prepared && buffer.header.dwUser == 81 && closes == 2);
    release_result = 0;
    mgr().now += kDeviceRetryMs;
    close_output();
    CHECK(!g_output_device && !buffer.prepared && closes == 3);
    std::cout << "playback ownership PASS" << std::endl;
    return 0;
}
""")


def test_voice_actual_engine_capture_relay_and_playback():
    _run_slice("voice-engine", MAIN)


def test_voice_coop_level_change_host_hears_client_again():
    _run_slice("voice-coop-transition", COOP_TRANSITION)


def test_voice_server_map_move_refused_while_away_and_heard_after():
    _run_slice("voice-server-transition", SERVER_TRANSITION)


def _voice_travel(*, host: bool = False, server: bool = False) -> str:
    game = ROOT / "engine/src/xrGame/coop"
    reset = ""
    if not host:
        entry = definition(game, "void client_on_session_reset(" if server else "void client_prepared(")
        # Use the join's actual voice call immediately before the common reset.
        marker = re.search(r"(voice::\w+\(\);)\s*(?://[^\n]*)?\s*sync::reset\(\);", entry)
        assert marker
        assert "&presence::reset," in definition(game, "const Step kReset[]")
        # "void reset()" names the reset of many modules: the step's one is looked up in presence's sources alone.
        presence = "".join(p.read_text(encoding="utf-8-sig") for p in sorted(game.rglob("coop_presence*.cpp")))
        assert presence.count("void reset()") == 1
        assert "voice::reset();" in definition(presence, "void reset()")
        reset = marker.group(1) + " voice::reset();"
    return (VOICE_TRAVEL.replace("WORLD_RESET", reset).replace("HOST", str(host).lower())
            .replace("SERVER", str(server).lower()))


def test_voice_coop_host_sequence_across_worlds():
    _run_slice("voice-host-sequence", _voice_travel(host=True))


def test_voice_coop_prepared_client_sequence_across_worlds():
    _run_slice("voice-client-sequence", _voice_travel())


def test_voice_server_sequence_across_map_servers():
    _run_slice("voice-map-sequence", _voice_travel(server=True))


def _mute_through_transition(server: bool) -> str:
    away = "current_mode.places[2]=Where::Away;hear(12,2);CHECK(g_listen.of(Drop::SpeakerAway)==1);" if server else ""
    return (MUTE_THROUGH_TRANSITION.replace("SERVER", "true" if server else "false")
            .replace("PLACE_AWAY", away).replace("KEEP", "keep_choices_through_next_reset();"))


def test_voice_noise_suppression_capture_and_its_refusal():
    _run_slice("voice-denoise", DENOISE)


def test_voice_coop_mute_survives_the_groups_load():
    _run_slice("voice-coop-mute", _mute_through_transition(False))


def test_voice_server_mute_survives_a_map_move():
    _run_slice("voice-server-mute", _mute_through_transition(True))


# Each line of configs/coop_voice.ltx and the field of Settings it sets.
SETTING_FIELDS = {"radius": "radius", "position_fresh_ms": "position_fresh_ms", "prebuffer_frames": "prebuffer_frames",
                  "prebuffer_wait_ms": "prebuffer_wait_ms", "trace_interval_ms": "trace_interval_ms", "capture_gain": "capture_gain",
                  "immersive": "immersive", "speech_normal_db": "speech_normal_db", "speech_floor_db": "speech_floor_db",
                  "reach_whisper": "reach.whisper", "reach_quiet": "reach.quiet", "reach_normal": "reach.normal",
                  "reach_raised": "reach.raised", "reach_shout": "reach.shout", "mouth_height": "mouth_height",
                  "rf_range": "rf_range", "electro_range": "electro_range", "interference_sample_ms": "interference_sample_ms"}


def test_voice_settings_shipped_file_is_taken_whole():
    shipped = _shipped_settings()
    assert set(shipped) == set(SETTING_FIELDS)
    lines = ",".join('{{"%s"},{"%s"}}' % (key, value) for key, value in shipped.items())
    checks = "".join("CHECK(std::abs(double(g_settings.%s)-(%s))<1e-6);" % (SETTING_FIELDS[key], value) for key, value in shipped.items())
    _run_slice("voice-settings", SETTINGS.replace("SHIPPED_LINES", lines).replace("EXPECTED_CHECKS", checks))


def test_voice_reach_by_loudness_coop_host():
    _run_slice("voice-reach-coop", REACH.replace("ROUTE", "false"))


def test_voice_reach_by_loudness_map_server():
    _run_slice("voice-reach-server", REACH.replace("ROUTE", "true"))


def test_voice_radio_coop_host_relays_every_radio_of_the_map():
    _run_slice("voice-radio-coop", RADIO_COOP)


def test_voice_radio_server_walkie_reaches_another_map_through_the_world_server():
    _run_slice("voice-radio-server", RADIO_SERVER)


def test_voice_radio_coop_host_keeps_the_order_the_event_and_honest_refusals():
    _run_slice("voice-radio-state-coop", RADIO_STATE.replace("MODE", "false"))


def test_voice_radio_map_server_keeps_the_order_the_event_and_honest_refusals():
    _run_slice("voice-radio-state-server", RADIO_STATE.replace("MODE", "true"))


def test_voice_radio_coop_host_relays_without_allocations_or_ini_reads():
    _run_slice("voice-radio-cost-coop", RADIO_COST.replace("MODE", "false").replace("DIGEST", "0xaafc81adu"))


def test_voice_radio_map_server_relays_without_allocations_or_ini_reads():
    _run_slice("voice-radio-cost-server", RADIO_COST.replace("MODE", "true").replace("DIGEST", "0xe617a9bcu"))


RADIO_UPGRADES = RADIO_PARTS + r"""
int main(){
    fresh(MODE);
    ini_values["coop_voice_rf_base/rf"]=90;
    place_player(2,0,100,"walkie");place_player(3,120,101,"rf");
    tune(2,100,77);tune(3,101,77);Audio a;
    talk(2,1);CHECK(!audio_to(3,a));
    // A receiver hears a walkie on its channel. The reverse trip is speech through the air only.
    players::positions[13].x=60.f;
    ++mgr().now;relay_frame(mgr().now);downstream.clear();talk(2,u32(mgr().now));
    CHECK(audio_to(3,a));CHECK(a.paths==voice_radio::RadioPath);
    downstream.clear();talk(3,1);CHECK(!audio_to(2,a));
    for(auto& packet:downstream)CHECK(packet.type!=Msg::VoiceRadioUp);
    players::positions[13].x=2.f;
    ++mgr().now;relay_frame(mgr().now);downstream.clear();talk(3,2);
    CHECK(audio_to(2,a));CHECK((a.paths&voice_radio::Acoustic)&&!(a.paths&voice_radio::RadioPath));
    for(auto tier : {std::pair<const char*,float>{"up_firsta_coop_rf",160.f},{"up_firstc_coop_rf",230.f},{"up_firste_coop_rf",300.f}}){
        world::entities[101].m_upgrades.push_back(tier.first);
        players::positions[13].x=tier.second-10.f;
        ++mgr().now;relay_frame(mgr().now);downstream.clear();talk(2,u32(mgr().now));CHECK(audio_to(3,a));
        downstream.clear();talk(3,u32(mgr().now));CHECK(!audio_to(2,a));
        players::positions[13].x=tier.second+1.f;
        ++mgr().now;relay_frame(mgr().now);downstream.clear();talk(2,u32(mgr().now));CHECK(!audio_to(3,a));}
    players::positions[13].x=110.f;world::entities[101].m_fCondition=0.f;
    ++mgr().now;relay_frame(mgr().now);downstream.clear();talk(2,u32(mgr().now));CHECK(!audio_to(3,a));
    std::cout<<"voice RF tiers PASS\n";return 0;
}
"""


def test_rf_upgrades_share_the_mechanics_price_table():
    """Both the item and the mechanic need the same prices, upgrade names and range values."""
    import configparser

    configs = ROOT / "gamedata/configs"
    radio = (configs / "mod_system_coop_voice_radio.ltx").read_text(encoding="utf-8-sig")
    tables = [path for path in configs.glob("mod_item_upgrades_*.ltx")
              if f'#include "{path.name}"' in radio.splitlines()]
    prices = configparser.ConfigParser(interpolation=None, inline_comment_prefixes=(";",))
    prices.read(tables, encoding="utf-8-sig")
    for suffix, distance in zip("ace", (160, 230, 300)):
        upgrade = prices[f"up_first{suffix}_coop_rf"]
        effect = prices[upgrade["section"]]
        assert effect.getint("cost") > 0
        assert effect.getint("coop_rf_range") == distance
    assert prices["prop_coop_rf_range"]["params"] == "coop_rf_range"


def test_voice_rf_upgrades_coop():
    _run_slice("voice-upgrades-coop", RADIO_UPGRADES.replace("MODE", "false"))


def test_voice_rf_upgrades_map_server():
    _run_slice("voice-upgrades-map", RADIO_UPGRADES.replace("MODE", "true"))


def test_voice_calibration_keeps_the_microphone_local():
    _run_slice("voice-calibration", r"""
int main(){
    using namespace coop;using namespace coop::voice;
    for(bool host:{false,true}){
        reset();current_mode.player=true;current_mode.leads=host;mgr().self_id=host?0:2;
        g_enabled=1;g_muted=0;g_mode=0;net::connected=true;input.keys.clear();
        set_calibration_capture(true);frame();CHECK(g_capture_device);
        input.keys[42]=true;g_capture[0].samples.fill(1000);g_capture[0].header.dwBytesRecorded=640;
        g_capture[0].header.dwFlags|=WHDR_DONE;frame();CHECK(microphone_sample_live());CHECK(!g_tx_frames);
        CHECK(!apply_calibration(-60,-58,-30,-12));CHECK(apply_calibration(-60,-45,-30,-12));
        set_calibration_capture(false);CHECK(!microphone_sample_live());CHECK(!g_capture_device);
        set_calibration_capture(true);frame();++join::generation;input.keys.clear();frame();CHECK(!g_capture_device);
    }
    std::cout<<"voice private calibration PASS\n";return 0;
}
""")


VOICE_TRAVEL = r"""
int main(){
    using namespace coop;using namespace coop::voice;
    reset();current_mode.player=true;current_mode.leads=false;mgr().self_id=2;join::proxy=12;
    server_route=SERVER;g_enabled=1;g_muted=0;g_mode=0;net::connected=true;input.keys[42]=true;
    Mixer listener;
    auto receive=[&](){
        frame();upstream.clear();
        auto& b=g_capture[g_capture_next];b.samples.fill(5000);b.header.dwBytesRecorded=640;b.header.dwFlags|=WHDR_DONE;
        frame();
        for(const auto& k:upstream)if(k.type==Msg::VoiceFrame){
            Reader r(k.data.data(),k.data.size());Audio a;a.speaker=12;
            if(!a.frame.read(r))return Drop::Malformed;
            return listener.enqueue(a,12,map_stamp(),mgr().now,1.f,false,false);
        }
        return Drop::Off;
    };
    CHECK(receive()==Drop::None);mgr().now+=20;CHECK(receive()==Drop::None);
    keep_choices_through_next_reset();reset();++join::generation;++mgr().s.epoch;mgr().now+=20;
    CHECK(receive()==Drop::None);CHECK(g_tx_sequence==3);
    reset();CHECK(g_tx_sequence==0);
    std::cout<<"voice sequence on world replacement PASS\n";return 0;
}
"""


def test_voice_travel_in_coop_while_the_listener_keeps_the_stream():
    _run_slice("voice-travel-coop", VOICE_TRAVEL.replace("SERVER", "false"))


def test_voice_travel_on_server_while_another_map_keeps_the_stream():
    _run_slice("voice-travel-server", VOICE_TRAVEL.replace("SERVER", "true"))


def test_radio_without_tuning_stays_idle_across_worlds():
    _run_slice("radio-idle", RADIO_PARTS + r"""
int main(){
    fresh(false);g_enabled=1;net::connected=true;
    for(bool client:{false,true}){
        reset();current_mode.leads=!client;upstream.clear();
        if(client){keep_choices_through_next_reset();reset();}
        radio_forget_world();
        radio_frame(100);radio_frame(6000);
        CHECK(upstream.empty());
        CHECK(tune_radio(kNoId,0));radio_frame(6100);
        CHECK(upstream.size()==1 && upstream.front().type==Msg::VoiceRadioState);
        const auto& bytes=upstream.front().data;
        voice_radio::Tuning t;Reader r(bytes.data(),bytes.size());
        CHECK(t.read(r) && t.device==kNoId && t.frequency==0);
    }
    std::cout<<"idle radio across worlds PASS\n";return 0;
}
""")


def test_radio_previous_sync_rejected_after_world_change():
    _run_slice("radio-repeat", RADIO_PARTS + r"""
int main(){
    fresh(false);g_enabled=1;net::connected=true;
    level.Objects.all[100].sect.value="walkie";
    CHECK(tune_radio(100,77));
    auto apply=[](u32 rev){
        voice_radio::TuningSync reply;
        reply.device=join::to_host(100);reply.tuned_frequency=77;reply.effective_frequency=77;
        reply.intent_revision=rev;reply.routing_revision=1;
        Writer w;reply.write(w);
        Reader r(w.data().data(),w.data().size());radio_on_sync(kHostPeer,r);
    };
    const u32 first=g_intent_revision;
    apply(first);CHECK(local_radio().kind==voice_radio::Kind::Walkie);
    keep_choices_through_next_reset();reset();
    CHECK(g_held_device==kNoId && g_sync.device==kNoId && g_intent_revision!=first);
    CHECK(tune_radio(100,77));
    apply(first);CHECK(g_sync.device==kNoId);
    apply(g_intent_revision);CHECK(local_radio().kind==voice_radio::Kind::Walkie);
    reset();CHECK(g_intent_revision==0 && g_held_device==kNoId);
    std::cout<<"stale tuning after world change PASS\n";return 0;
}
""")


def test_voice_map_acoustics_and_held_radio_controls():
    _run_slice("voice-acoustics-controls", RADIO_PARTS + r"""
int main(){
    fresh(false);g_enabled=1;g_reverb=1;net::connected=true;level.title.value="jupiter";
    sound_render.has_env=true;sound_render.env.name="room";
    sample_room(1000);CHECK(g_room_send==1.f);CHECK(g_room.wet>0.f);CHECK(g_acoustic_profile==&voice_acoustic::acoustic_profile("jupiter"));
    CHECK(source_send(2,{},1000)==1.f);sound_render.env.name="default";
    CHECK(source_send(2,{},2000)==0.f);level.ObjectSpace.wall=true;
    CHECK(walls_between(3,{},{5.f,0.f,0.f},2000)<1.f);
    level.ObjectSpace.wall=false;
    CHECK(walls_between(3,{},{5.f,0.f,0.f},2010)<0.7f);
    level.ObjectSpace.wall=true;
    sample_room(2000);CHECK(g_outside);CHECK(g_room.wet>0.f);CHECK(source_send(2,{},2200)>0.f);
    reset();CHECK(!g_outside);CHECK(!g_acoustic_profile);CHECK(!g_room_echo.has_tail());
    CCustomDevice device;level.actor.held=&device;level.Objects.all[100].sect.value="walkie";
    CHECK(tune_radio(100,77));g_sync.device=100;g_sync.intent_revision=g_intent_revision;g_sync.effective_frequency=77;
    input.keys[DIK_HOME]=true;radio_frame(3000);CHECK(radio_panel_requested());radio_frame(3001);CHECK(!radio_panel_requested());
    panel_binds[0]=24;radio_frame(3002);CHECK(!radio_panel_requested());input.keys[24]=true;radio_frame(3003);CHECK(radio_panel_requested());
    input.keys[DIK_INSERT]=true;CHECK(radio_key_down());device.shown=false;CHECK(!radio_key_down());device.shown=true;
    radio_binds[0]=23;CHECK(!radio_key_down());input.keys[23]=true;CHECK(radio_key_down());
    CHECK(radio_wheel(1));CHECK(take_radio_steps()==1);CHECK(!take_radio_steps());
    input.keys[DIK_LSHIFT]=true;CHECK(radio_wheel(-1));CHECK(take_radio_steps()==-10);
    CHECK(radio_wheel(1));device.shown=false;CHECK(!take_radio_steps());CHECK(!radio_wheel(1));
    device.shown=true;level.Objects.all[100].sect.value="rf";CHECK(!radio_wheel(-1));
    std::cout<<"voice room, outdoor and radio controls PASS\n";return 0;
}
""")
