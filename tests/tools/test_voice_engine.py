"""Run the actual voice module and mode delivery bodies against deterministic WinMM/input adapters."""
import re
import subprocess
from pathlib import Path
from native_slice import ROOT, build, definition, scratch

STUB = r'''
#define NOMINMAX
#include <windows.h>
#include <mmsystem.h>
#include <algorithm>
#include <array>
#include <cmath>
#include <cstring>
#include <functional>
#include <iostream>
#include <map>
#include <string>
#include <vector>
#include "coop_voice_rules.h"
#include "coop_hash.h"
using u8=uint8_t;using u16=uint16_t;using u32=uint32_t;using u64=uint64_t;
#define CHECK(x) do { if(!(x)) {std::cerr<<"line "<<__LINE__<<": " #x "\n";return 1;} } while(0)
void Msg(const char*,...) {}
void xr_strcpy(char* out,size_t n,const char* in) {strncpy_s(out,n,in,_TRUNCATE);}
#define CMD4(...) (void)0
int input_opens=0,output_writes=0,input_count=1,output_count=1,fail_input=0,fail_output=0;
MMRESULT fake_in_open(HWAVEIN* p,UINT,const WAVEFORMATEX*,DWORD_PTR,DWORD_PTR,DWORD) {++input_opens;if(fail_input)return 1;*p=(HWAVEIN)1;return 0;}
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
#define waveOutReset fake_ok
#define waveOutUnprepareHeader fake_ok
#define waveOutClose fake_ok
#define waveInPrepareHeader fake_prepare
#define waveOutPrepareHeader fake_out_prepare
#define waveInAddBuffer fake_add
#define waveOutWrite fake_write
#define waveInStart fake_ok
#define waveInGetNumDevs fake_in_count
#define waveOutGetNumDevs fake_out_count
#define waveInGetDevCapsW fake_in_caps
#define waveOutGetDevCapsW fake_out_caps
struct Fvector {float x=0,y=0,z=0;};
bool _valid(const Fvector& p){return std::isfinite(p.x)&&std::isfinite(p.y)&&std::isfinite(p.z);}
struct CActor {Fvector pos;Fvector Position(){return pos;}};
template<class T,class U> T smart_cast(U* p){return static_cast<T>(p);}
struct SharedName {std::string value="test-map";const char* c_str()const{return value.c_str();}};
struct FakeLevel {CActor actor;SharedName title;CActor* CurrentEntity(){return &actor;}SharedName name(){return title;}} level;
FakeLevel& Level(){return level;}void* g_pGameLevel=&level;
struct Input {std::map<int,bool> keys;bool iGetAsyncKeyState(int k){return keys[k];}} input;
Input* pInput=&input;
struct ConsoleType {bool bVisible=false;void AddCommand(void*){}} console;
ConsoleType* Console=&console;
struct Menu {bool on=false;bool IsActive(){return on;}} menu;
Menu* MainMenu(){return &menu;}
struct DeviceType {HWND m_hWnd=(HWND)1;} Device;
bool focus=true;HWND fake_foreground(){return focus?Device.m_hWnd:nullptr;}
#define GetForegroundWindow fake_foreground
constexpr int kCOOP_VOICE=1;
int binds[2]={42,0};int get_action_dik(int,int i){return binds[i];}
namespace coop {
enum class Where{Here,Away,Joining};
class Endpoint {public:template<class F> void on(Msg,F){}};
class Session:public Endpoint {
public:std::map<PeerId,PeerInfo> peers;
 const PeerInfo* peer(PeerId p){auto i=peers.find(p);return i==peers.end()?nullptr:&i->second;}
 template<class F> void for_each_joined(F fn){for(auto& x:peers)if(x.second.state==PeerState::Joined)fn(x.second);}
 void send(PeerId,Lane,Msg,const Writer&);
 bool local(){return own_link;}
 bool own_link=true;
};
struct Manager {u64 now=1000;PeerId self_id=0;Session s;bool active(){return true;}PeerId self(){return self_id;}u64 now_ms(){return now;}Session& session(){return s;}} manager;
Manager& mgr(){return manager;}
bool up=true;bool world_up(){return up;}
struct Mode {bool player=true,leads=true;std::map<PeerId,Where> places;
 bool actor_is_player(){return player;}bool leads_level(){return leads;}
 Where where(PeerId p){auto i=places.find(p);return i==places.end()?Where::Away:i->second;}
 void deliver_filtered(Msg,const Writer&,Lane,PeerId,const std::function<bool(PeerId)>&);
} current_mode;
Mode& mode(){return current_mode;}
namespace join {u16 proxy=kNoId;std::map<PeerId,u16> chars;
 u16 to_local(u16 id){return proxy==kNoId?id:(id==0?proxy:(id==proxy?0:id));}
 u16 to_host(u16 id){return to_local(id);}u16 proxy_of_peer(PeerId p){auto it=chars.find(p);return it==chars.end()?kNoId:it->second;}}
namespace world {std::map<u16,PeerId> owners;
 PeerId avatar_peer(u16 id){auto it=owners.find(id);return it==owners.end()?kInvalidPeer:it->second;}
 bool is_player_proxy(u16 id){return owners.count(id)!=0;}
 u16 avatar_of(PeerId peer){for(auto x:owners)if(x.second==peer)return x.first;return kNoId;}}
namespace players {std::map<u16,Fvector> positions;
 bool reported_position(u16 id,Fvector& p,u64& age){auto i=positions.find(id);if(i==positions.end())return false;p=i->second;age=0;return true;}}
struct Packet {PeerId to;Msg type;std::vector<u8> data;};
std::vector<Packet> downstream,upstream;
void Session::send(PeerId to,Lane,Msg type,const Writer& w){downstream.push_back({to,type,w.data()});}
namespace net {bool connected=true;bool live(){return connected;}
 void client_send(Msg type,const Writer& w,Lane){upstream.push_back({mgr().self(),type,w.data()});}
 void to_peer(PeerId to,Msg type,const Writer& w,Lane){mgr().session().send(to,Lane::Unreliable,type,w);}}
bool host_receives(const PeerInfo& p,PeerId except){return p.id!=except&&p.state==PeerState::Joined;}
bool passes_to(Msg,PeerId p){return mode().where(p)==Where::Here;}
struct CoopDelivery { DELIVERY_COOP };
struct ServerDelivery { DELIVERY_SERVER };
bool server_route=false;
void Mode::deliver_filtered(Msg t,const Writer& w,Lane l,PeerId except,const std::function<bool(PeerId)>& fn)
{if(server_route)ServerDelivery{}.deliver_filtered(t,w,l,except,fn);else CoopDelivery{}.deliver_filtered(t,w,l,except,fn);}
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
        Reader r(wire.data().data(),wire.size());on_frame_from_player(2,r);
        CHECK(downstream.size()==size_t(route==0?3:2));
        std::map<PeerId,int> counts;for(auto packet:downstream){++counts[packet.to];CHECK(packet.type==Msg::VoiceAudio);}
        CHECK(counts[2]==1&&counts[3]==1&&counts[4]==0&&counts[5]==0&&counts[6]==0);CHECK(counts[0]==(route==0?1:0));
        // Both directions use exactly this client handler, including host and sender's loopback policy.
        auto packet=downstream.front();
        for(int receiver=0;receiver<3;++receiver){
            reset();g_enabled=1;current_mode.player=true;current_mode.leads=receiver==0;mgr().self_id=receiver==0?0:3;
            join::proxy=receiver==0?kNoId:13;Reader listen(packet.data.data(),packet.data.size());on_audio(kHostPeer,listen);
            CHECK(g_rx_frames==1);CHECK(is_speaking(12));voice::Pcm pcm{};CHECK(g_mixer.mix(pcm,mgr().now_ms()));CHECK(pcm[0]>0);
            const u32 rev=revision();refresh_revision();CHECK(revision()>rev);
            mgr().now+=400;frame();CHECK(!is_speaking(12));CHECK(revision()>rev+1);
        }
        reset();g_enabled=1;current_mode.player=true;mgr().self_id=2;join::proxy=12;
        Reader echo(packet.data.data(),packet.data.size());on_audio(kHostPeer,echo);CHECK(g_rx_frames==0);
        g_self_loopback=1;Reader loop(packet.data.data(),packet.data.size());on_audio(kHostPeer,loop);CHECK(g_rx_frames==1);g_self_loopback=0;
        reset();mgr().self_id=3;join::proxy=13;g_enabled=1;mute(12,true);
        Reader muted_audio(packet.data.data(),packet.data.size());on_audio(kHostPeer,muted_audio);CHECK(g_rx_frames==0);
        mute(12,false);level.title.value="other-map";Reader stale(packet.data.data(),packet.data.size());on_audio(kHostPeer,stale);CHECK(g_rx_frames==0);level.title.value="test-map";
        Reader good(packet.data.data(),packet.data.size());on_audio(kHostPeer,good);CHECK(g_rx_frames==1);
        fail_output=1;playback_frame();CHECK(std::string(status())=="output_error");fail_output=0;
        up=false;frame();CHECK(!g_output_device);CHECK(!g_mixer.speaking(12,mgr().now_ms()));up=true;
    }
    std::cout<<"voice actual engine capture/relay/playback: coop host, guest, server player, map decider PASS\n";return 0;
}
'''

def test_voice_actual_engine_capture_relay_and_playback():
    # Unit execution is refused if any game is active; every audio and input API in this slice is synthetic.
    subprocess.run(["powershell", "-NoProfile", "-Command", "$allowed = $env:RAYLINK_TEST_STAND_ROOT; foreach ($game in @(Get-Process -Name 'AnomalyCoop*','RayLinkServer*','AnomalyDX*' -ErrorAction SilentlyContinue)) { if (-not $allowed -or -not $game.Path -or -not ([IO.Path]::GetFullPath($game.Path).StartsWith([IO.Path]::GetFullPath($allowed).TrimEnd([char]92) + [char]92, [StringComparison]::OrdinalIgnoreCase))) { throw 'Foreign game active: voice slice compilation refused' } }"], check=True)
    game = ROOT / "engine/src/xrGame/coop"
    coop = ROOT / "engine/src/xrCoop"
    module = (game / "coop_voice.cpp").read_text(encoding="utf-8-sig")
    module = re.sub(r"^#include .*\n", "", module, flags=re.M)
    declarations = (game / "coop_voice.h").read_text(encoding="utf-8-sig")
    declarations = re.sub(r"^#(?:include|pragma).*\n", "", declarations, flags=re.M)
    coop_delivery = definition(game / "hostplay/coop_hostplay_mode.cpp", "void deliver_filtered(").replace(" override", "")
    server_source = (game / "srv/coop_srv_mode.cpp").read_text(encoding="utf-8-sig")
    server_delivery = (definition(server_source, "void to_players(") + "\n" +
                       definition(server_source, "void deliver_filtered(").replace(" override", ""))
    stub = STUB.replace("DELIVERY_COOP", coop_delivery).replace("DELIVERY_SERVER", server_delivery)
    # PeerInfo/PeerState are session facts. Use their real declaration, and supply Session itself above.
    session_header = (coop / "coop_session.h").read_text(encoding="utf-8-sig")
    # Its block includes other session data; extract just the state and peer row.
    peer_state = definition(session_header, "enum class PeerState") + ";"
    peer_info = definition(session_header, "struct PeerInfo") + ";"
    stub = stub.replace("namespace coop {\nenum class Where", "namespace coop {\n" + peer_state + "\n" + peer_info + "\nenum class Where")
    with scratch("voice-engine") as work:
        src = work / "voice_engine.cpp"
        src.write_text(stub + declarations + module + MAIN, encoding="utf-8")
        exe = work / "voice_engine.exe"
        build(work, "cl /nologo /std:c++17 /EHsc /MD /W4 /utf-8 /D_CRT_SECURE_NO_WARNINGS", [src, coop / "coop_wire.cpp"], exe, includes=[coop])
        done = subprocess.run([str(exe)], text=True, capture_output=True, timeout=30)
        assert done.returncode == 0, done.stdout + done.stderr
        assert "PASS" in done.stdout
