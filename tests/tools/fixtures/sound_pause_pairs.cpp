// Executes the engine's own sound pause and its callers, cut out by tests/tools/test_sound_pause_pairs.py:
//   sound_pause_engine.inc  pauseMngr::Pause (xrCore/FTimer.cpp); CSoundRender_Emitter::pause, i_stop, stop
//                           (xrSound/SoundRender_Emitter_StartStop.cpp); CSoundRender_Core::stop_emitters,
//                           restart_emitters, pause_emitters (xrSound/SoundRender_Core.cpp); CSoundRender_CoreA::switch_device
//                           (xrSound/SoundRender_CoreA.cpp); CRenderDevice::Pause (renamed stock_Pause) and Paused
//                           (xrEngine/device.cpp)
//   sound_pause_game.inc    CMainMenu::Activate (xrGame/MainMenu.cpp); CGamePersistent::OnAppActivate, OnAppDeactivate,
//                           CanBePaused, Disconnect (xrGame/GamePersistent.cpp)
//   sound_pause_phase.inc   Manager::set_phase; sound_pause_silence.inc host_silence_off, host_silence_step
//                           (xrGame/coop/coop_manager.cpp)
//   sound_pause_join.inc    the unpauses of client_load_world and client_on_join_complete (xrGame/coop/coop_join.cpp)
// over stand-ins for the rest. The fixture calls them in the engine's order (the test checks that order in the engine's
// text): a level that goes, the menu, a join, the frames of a session.
//
// A sound pause is a level of the core: every emitter playing when it is taken is paused at that level, and only lowering
// the level from it frees them. A pause never given back leaves them paused for the life of their sound (a replay rewinds the
// paused emitter); the end of the world's sounds (Disconnect) stops them all. Each scenario ends with every sound that plays
// audible and every pause our code took given back exactly once.
// One scenario per run: sound_pause_pairs.exe <scenario>.
#include <algorithm>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <memory>
#include <string>
#include <vector>
#include "coop_world_gate.h"
#include "coop_game_launch.h"

using u8 = std::uint8_t;
using u16 = std::uint16_t;
using u32 = std::uint32_t;
using u64 = std::uint64_t;
using BOOL = int;
using LPCSTR = const char*;
using xr_string = std::string;
template <class T> using xr_vector = std::vector<T>;
using string256 = char[256];
#define TRUE 1
#define FALSE 0
#define PROF_EVENT(...)
#define VERIFY(expr) ((void)0)
constexpr float EPS_S = 0.0000001f;

#include "coop_silence_pause.h"
#include "coop_ui_rules.h"
#include "sound_pause_start.inc"

namespace
{
int g_failures = 0;
void check(bool ok, const char* what)
{
	if (!ok)
	{
		std::fprintf(stderr, "FAIL: %s\n", what);
		std::printf("FAIL: %s\n", what);
		++g_failures;
	}
}
} // namespace

void Msg(const char* format, ...)
{
	char line[1024];
	va_list args;
	va_start(args, format);
	std::vsnprintf(line, sizeof(line), format, args);
	va_end(args);
	std::printf("  log: %s\n", line);
}
void Log(const char* text) { Msg("%s", text); }

// --- the sound core ---
class CSoundRender_Emitter;
struct ref_sound_data
{
	CSoundRender_Emitter* feedback = nullptr;
};
using ref_sound_data_ptr = ref_sound_data*;

class CSoundRender_Target
{
public:
	virtual ~CSoundRender_Target() = default;
};
class CSoundRender_TargetA : public CSoundRender_Target
{
public:
	void _destroy() {}
	BOOL _initialize() { return TRUE; }
};

class CSoundRender_Emitter
{
public:
	enum State
	{
		stStopped = 0,
		stPlaying,
		stPlayingLooped,
	};
	CSoundRender_Target* target = nullptr;
	ref_sound_data_ptr owner_data = nullptr;
	State m_current_state = stStopped;
	int iPaused = 0; // the constructor's (the test checks it)
	BOOL bStopping = FALSE;
	BOOL bRewind = FALSE;
	void Event_ReleaseOwner() {}
	BOOL isPlaying() { return m_current_state != stStopped; }
	void pause(BOOL bVal, int id);
	void stop(BOOL bDeffered);
	void i_stop();
};

class CSoundRender_Core
{
public:
	BOOL bReady = TRUE;
	int m_iPauseCounter = kStockPauseLevelAtStart;
	xr_vector<CSoundRender_Emitter*> s_emitters;
	xr_vector<CSoundRender_Target*> s_targets;
	int pause_emitters(bool val);
	void stop_emitters();
	void restart_emitters();
	void i_start(CSoundRender_Emitter*) {}
	void i_stop(CSoundRender_Emitter* E) { E->target = nullptr; }
};

struct ALCdevice
{
};
struct ALCcontext
{
};
ALCdevice g_al_devices[4];
ALCcontext g_al_contexts[4];
int g_al_opened = 0;
ALCdevice* alcOpenDevice(const char*) { return &g_al_devices[++g_al_opened % 4]; }
ALCcontext* alcCreateContext(ALCdevice*, const void*) { return &g_al_contexts[g_al_opened % 4]; }
void alcCloseDevice(ALCdevice*) {}
void alcMakeContextCurrent(ALCcontext*) {}
void alcDestroyContext(ALCcontext*) {}
struct ALDeviceDesc
{
	string256 name;
	string256 name_al;
};
struct ALDeviceList
{
	ALDeviceDesc focusrite{"Focusrite USB", "Focusrite USB"};
	const ALDeviceDesc* GetDeviceDescByName(LPCSTR) { return &focusrite; }
};
xr_string snd_device_name = "Speakers";

class CSoundRender_CoreA : public CSoundRender_Core
{
public:
	ALDeviceList m_list;
	ALCdevice* pDevice = &g_al_devices[0];
	ALCcontext* pContext = &g_al_contexts[0];
	ALDeviceList* pDeviceList = &m_list;
	void DestroyEffect() {}
	void LoadEffect() {}
	void switch_device(LPCSTR device_name);
};
CSoundRender_CoreA g_core;
CSoundRender_CoreA* Sound = &g_core;
CSoundRender_Core* SoundRender = &g_core;

// --- the device ---
class CTimer_paused
{
public:
	void Pause(bool) {}
};
class pauseMngr
{
public:
	xr_vector<CTimer_paused*> m_timers;
	bool m_paused = false;
	bool Paused() { return m_paused; }
	void Pause(const bool b);
};
pauseMngr& g_pauseMngr()
{
	static pauseMngr manager;
	return manager;
}

struct Registrator
{
	void Add(const void*, int = 0) {}
	void Remove(const void*) {}
};
class CRenderDevice
{
public:
	u32 dwFrame = 100;
	float fTimeDelta = 0.f;
	Registrator seqFrame;
	Registrator seqRender;
	void Pause(BOOL bOn, BOOL bTimer, BOOL bSound, LPCSTR reason);
	void stock_Pause(BOOL bOn, BOOL bTimer, BOOL bSound, LPCSTR reason);
	bool Paused();
};
CRenderDevice Device;
bool g_bBenchmark = false;
bool g_dedicated_server = false;
BOOL bShowPauseString = TRUE;

// --- the game ---
enum EGameIDs : u32
{
	eGameIDNoGame = 0,
	eGameIDSingle = 1,
};
struct IGame_Level
{
};
IGame_Level g_level;
IGame_Level* g_pGameLevel = nullptr;
struct LevelStub
{
	void* game = this;
	bool IsDemoPlay() { return false; }
} g_level_stub;
LevelStub& Level() { return g_level_stub; }
u32 GameID() { return eGameIDSingle; }
namespace Particles
{
namespace Details
{
inline void Destroy(void*) {}
} // namespace Details
} // namespace Particles
struct GameParams
{
	u32 m_e_game_type = eGameIDNoGame; // no world yet: the menu of the game's start
};
class IGame_Persistent
{
public:
	GameParams m_game_params;
	void Disconnect() {}
	u32 GameType() { return m_game_params.m_e_game_type; }
};
class CGamePersistent : public IGame_Persistent
{
	using inherited = IGame_Persistent;

public:
	void* ambient_particles = nullptr;
	bool CanBePaused();
	void OnAppActivate();
	void OnAppDeactivate();
	void Disconnect();
};
CGamePersistent g_persistent;
CGamePersistent* g_pGamePersistent = &g_persistent;
bool IsGameTypeSingle() { return g_pGamePersistent->GameType() == eGameIDSingle; }

namespace coop
{
enum class Phase
{
	Off,
	Hosting,
	Connecting,
	Handshaked,
	ReceivingWorld,
	LoadingWorld,
	Live,
};
const char* phase_name(Phase p)
{
	static const char* const names[] = {"off", "hosting", "connecting", "handshaked", "receiving-world", "loading-world", "live"};
	return names[int(p)];
}
struct Mode
{
	bool leads = false;
	bool decides = false;
	bool leads_level() const { return leads; }
	bool decides_world() const { return decides; }
};
Mode g_mode; // none outside a session
Mode& mode() { return g_mode; }
void reset_mode() { g_mode = Mode{}; }
u8 roles_of(Phase) { return 0; }
struct ModeStamp
{
	void bump() {}
} g_mode_stamp;
bool g_crash_hook_exit_registered = false;
void set_crash_hook(bool) {}
void remove_crash_hook() {}
namespace hud_text
{
void say_n(const char*, const char*, u32) {}
} // namespace hud_text

u64 g_now = 1000;
class Session
{
	struct Impl
	{
		online_reconcile::MarkerFence m_online_set_fence;
		wgate::HoldQueue m_held;
	};
	std::unique_ptr<Impl> m = std::make_unique<Impl>();

public:
	u32 silent = 0; // since the host was last heard
	u32 ms_since_host_heard() const { return silent; }
	u16 listen_port() const { return 5445; }
	void begin_world_join();
	void drop_silent_host();
};
#include "sound_pause_session.inc"
class Manager
{
public:
	Phase m_phase = Phase::Off;
	u64 m_live_since_ms = 0;
	u8 m_roles = 0;
	Session m_session;
	void set_phase(Phase p);
	u64 now_ms() const { return g_now; }
	Session& session() { return m_session; }
	bool active() const { return m_phase != Phase::Off; }
	bool is_live_client() const { return m_phase == Phase::Live; }
	Phase phase() const { return m_phase; }
};
Manager g_manager;
Manager& mgr() { return g_manager; }

namespace game_link
{
struct TestChannel
{
	u16 port = 0;
	void listener(u16 value) { port = value; }
};
TestChannel& channel() { static TestChannel link; return link; }
} // namespace game_link

game_link::Launch g_auto;
void publish_activity(Manager& manager)
{
	if (!manager.active())
		check(!g_auto.current.id && g_auto.current.target.empty(), "the old link ends before idle publication");
}

namespace
{
#include "sound_pause_coop_decls.inc"
void host_silence_off(SilenceEnd reason);
} // namespace
#include "sound_pause_phase.inc"
namespace
{
#include "sound_pause_silence.inc"
} // namespace
#include "sound_pause_join.inc"
} // namespace coop

// --- the main menu ---
struct CUIDialogWnd
{
	bool IsShown() { return false; }
	void HideDialog() {}
	bool NeedCursor() const { return false; }
};
struct UIGameStub
{
	const CUIDialogWnd* TopInputReceiver() { return nullptr; }
};
UIGameStub* CurrentGameUI() { return nullptr; }
struct UICursor
{
	bool visible = false;
	bool IsVisible() { return visible; }
	void Show() { visible = true; }
} g_cursor;
UICursor& GetUICursor() { return g_cursor; }
struct CConsole
{
	bool bVisible = false;
	void Hide() { bVisible = false; }
	void Show() { bVisible = true; }
	void Execute(const char*) {}
} g_console;
CConsole* Console = &g_console;
struct CCameraManager
{
	static void ResetPP() {}
};
struct LoadScreen
{
	bool IsActive() { return false; }
} load_screen_renderer;
struct DiscordInfo
{
	bool mainmenu = false;
} discord_gameinfo;
bool b_shniaganeed_pp = false;
enum class ECoreParams
{
	keep_lua,
};
struct CoreStub
{
	struct
	{
		bool test(ECoreParams) const { return false; }
	} ParamsData;
} Core;
struct Flags16
{
	u16 flags = 0;
	u16 test(u16 mask) const { return flags & mask; }
	void set(u16 mask, BOOL value)
	{
		if (value)
			flags |= mask;
		else
			flags &= ~mask;
	}
};
class CMainMenu
{
public:
	enum
	{
		flRestoreConsole = (1 << 0),
		flRestorePause = (1 << 1),
		flRestorePauseStr = (1 << 2),
		flActive = (1 << 3),
		flNeedChangeCapture = (1 << 4),
		flRestoreCursor = (1 << 5),
		flGameSaveScreenshot = (1 << 6),
		flNeedVidRestart = (1 << 7),
	};
	Flags16 m_Flags;
	u32 m_screenshotFrame = u32(-1);
	u32 m_deactivated_frame = 0;
	bool m_lua_retry = false;
	bool m_lua_retried = false;
	CUIDialogWnd m_dialog;
	CUIDialogWnd* m_startDialog = &m_dialog;
	bool ReloadUI() { return true; }
	void CleanInternals() {}
	void IR_Release() {}
	void Activate(bool bActivate);
};
CMainMenu g_menu;

#include "sound_pause_engine.inc"
#include "sound_pause_game.inc"

// --- the calls of a session, in the engine's order ---
using coop::mgr;
using coop::Phase;

struct PauseCall
{
	std::string reason;
	bool on;
	bool sound;
	int before;
	int after;
};
std::vector<PauseCall> g_calls;

int takes(const char* reason)
{
	return int(std::count_if(g_calls.begin(), g_calls.end(), [reason](const PauseCall& c) { return c.on && c.reason == reason; }));
}
// A give-back the device swallowed (its last answer was not above zero) lowers nothing.
int gives(const char* reason)
{
	return int(std::count_if(g_calls.begin(), g_calls.end(),
	                         [reason](const PauseCall& c) { return !c.on && c.reason == reason && c.after == c.before - 1; }));
}

int paused_emitters()
{
	return int(std::count_if(g_core.s_emitters.begin(), g_core.s_emitters.end(),
	                         [](CSoundRender_Emitter* e) { return e->iPaused != 0; }));
}

void CRenderDevice::Pause(BOOL bOn, BOOL bTimer, BOOL bSound, LPCSTR reason)
{
	const int before = g_core.m_iPauseCounter;
	stock_Pause(bOn, bTimer, bSound, reason);
	g_calls.push_back({reason, !!bOn, !!bSound, before, g_core.m_iPauseCounter});
	std::printf("  Device.Pause(%s, %s, %s, \"%s\"): sound level %d -> %d, clock %s, paused emitters %d\n",
	            bOn ? "TRUE" : "FALSE", bTimer ? "TRUE" : "FALSE", bSound ? "TRUE" : "FALSE", reason, before,
	            g_core.m_iPauseCounter, Paused() ? "stopped" : "runs", paused_emitters());
}

void step(const char* what)
{
	std::printf("%s: sound level %d, clock %s, paused emitters %d of %d\n", what, g_core.m_iPauseCounter,
	            Device.Paused() ? "stopped" : "runs", paused_emitters(), int(g_core.s_emitters.size()));
}

struct WorldSound
{
	const char* name;
	bool looped;
	ref_sound_data data;
};
// CSoundRender_Core::play: a sound whose emitter still lives rewinds it, else it gets a new one (unpaused)
void play(WorldSound& s)
{
	if (s.data.feedback)
		return;
	CSoundRender_Emitter* e = new CSoundRender_Emitter();
	e->owner_data = &s.data;
	e->m_current_state = s.looped ? CSoundRender_Emitter::stPlayingLooped : CSoundRender_Emitter::stPlaying;
	s.data.feedback = e;
	g_core.s_emitters.push_back(e);
}
bool audible(const WorldSound& s)
{
	return s.data.feedback && s.data.feedback->isPlaying() && s.data.feedback->iPaused == 0;
}
// CSoundRender_Core::destroy: the sound goes, its emitter stops
void destroy(WorldSound& s)
{
	if (s.data.feedback)
		s.data.feedback->stop(FALSE);
}
// The frame of the sound core: a one-shot that is not paused ends (a paused one never does: its end moves on while paused),
// and every stopped emitter is deleted (CSoundRender_Core::update, the emitter's footer).
void sound_frame()
{
	for (CSoundRender_Emitter* e : g_core.s_emitters)
	{
		if (e->m_current_state == CSoundRender_Emitter::stPlaying && !e->iPaused)
		{
			e->m_current_state = CSoundRender_Emitter::stStopped;
			if (e->owner_data)
			{
				e->owner_data->feedback = nullptr;
				e->owner_data = nullptr;
			}
		}
	}
	auto& list = g_core.s_emitters;
	for (auto it = list.begin(); it != list.end();)
	{
		if (!(*it)->isPlaying())
		{
			delete *it;
			it = list.erase(it);
		}
		else
			++it;
	}
}

// The world's sounds: an ambient loop and the music, both alive for the whole level.
WorldSound g_ambient{"ambient", true, {}};
WorldSound g_music{"music", true, {}};
WorldSound g_shot{"shot", false, {}};

bool g_disconnect_queued = false;
bool g_start_queued = false;

// CApplication::OnEvent eDisconnect
void engine_disconnect()
{
	g_disconnect_queued = false;
	if (g_pGameLevel)
	{
		destroy(g_ambient);
		destroy(g_music);
		destroy(g_shot);
		g_pGameLevel = nullptr;
		if (!g_start_queued)
		{
			g_menu.Activate(false);
			g_menu.Activate(true);
		}
	}
	g_pGamePersistent->Disconnect();
	sound_frame();
	step("the level went (eDisconnect)");
}

// CApplication::OnEvent eStart: the menu closes, the new world's game type, the level and its sounds
void engine_start()
{
	g_start_queued = false;
	g_menu.Activate(false);
	g_pGamePersistent->m_game_params.m_e_game_type = eGameIDSingle;
	g_pGameLevel = &g_level;
	play(g_ambient);
	play(g_music);
	step("the level is up (eStart)");
}

// The Manager's session.on_disconnected, and Manager::stop (the player's own leave, outside a frame): the world is left
// (deferred), then the phase goes Off.
void link_ends(const char* reason)
{
	Msg("! [coop] disconnected: %s", reason);
	if (mgr().active() && !coop::mode().decides_world() && g_pGameLevel)
		g_disconnect_queued = true;
	mgr().set_phase(Phase::Off);
	check(!coop::g_auto.current.id && !coop::game_link::channel().port, "Off drops the current link and listener");
	// whatever ends it: no frame steps the silence after Off, and the next session's first frame is another context
	check(takes("coop_host_silent") == gives("coop_host_silent"), "the end of the session gives back the silence's pause");
}
void coop::Session::drop_silent_host() { link_ends("connection to host lost"); }

// Manager::frame: nothing at Off; the session's update (where the link may end), then the silence step. Then the sound
// core's frame; the engine's deferred events come at the start of the next frame.
void frame(u32 silent_ms, bool link_lost = false)
{
	++Device.dwFrame;
	coop::g_now += 33;
	if (g_disconnect_queued)
		engine_disconnect();
	if (g_start_queued)
		engine_start();
	if (mgr().m_phase != Phase::Off)
	{
		mgr().session().silent = silent_ms;
		if (link_lost)
			link_ends("connection to host lost");
		coop::host_silence_step();
	}
	sound_frame();
}

// A client's way into a world: the session starts, the world arrives (client_load_world), the level loads, the client
// goes live and the host's JoinComplete comes.
void client_joins(const coop::Mode& answers)
{
	coop::g_auto.current = {42, "destination"};
	mgr().set_phase(Phase::Connecting);
	coop::g_mode = answers; // the Welcome installs the session's mode
	mgr().set_phase(Phase::ReceivingWorld);
	mgr().set_phase(Phase::LoadingWorld);
	coop::join_load_unpause();
	g_start_queued = true; // "start server(...)": deferred
	g_menu.Activate(false); // "main_menu off"
	step("the world arrived (client_load_world)");
	frame(0); // eStart
	mgr().set_phase(Phase::Live);
	coop::join_complete_unpause();
	step("live");
}

void game_start()
{
	step("the game starts");
	g_menu.Activate(true);
	step("the main menu of the game's start");
}

void silence(u32 from_ms, u32 to_ms)
{
	for (u32 t = from_ms; t <= to_ms; t += 500)
		frame(t);
}

void expect_all_audible(const char* when)
{
	std::printf("check (%s): ambient %s, music %s, paused emitters %d\n", when, audible(g_ambient) ? "plays" : "SILENT",
	            audible(g_music) ? "plays" : "SILENT", paused_emitters());
	check(audible(g_ambient) && audible(g_music), when);
	check(paused_emitters() == 0, when);
	play(g_shot);
	check(audible(g_shot), "a new sound plays");
	sound_frame();
}

void expect_given_back_once()
{
	std::printf("check: coop_host_silent taken %d, given back %d\n", takes("coop_host_silent"), gives("coop_host_silent"));
	check(takes("coop_host_silent") == 1, "our pause is taken once for the silence");
	check(gives("coop_host_silent") == 1, "our pause is given back once, and the give-back lowers the level");
}

const coop::Mode kClientOfServer{false, false};
const coop::Mode kClientOfCoop{false, false};
const coop::Mode kCoopHost{true, true};

// A client whose host goes silent until the link ends; a second session in the same process, its deaths, the options with a
// change of device.
void two_sessions(const coop::Mode& answers)
{
	game_start();
	client_joins(answers);
	expect_all_audible("the first session plays");
	frame(0);
	silence(21025, 21525); // the first frame after a stall already sees 21 s of silence
	step("the host is silent");
	frame(21558, true); // the link ends before the 30 s
	step("the link ended");
	frame(0); // eDisconnect: the menu
	check(!mgr().active(), "the session is over");
	client_joins(answers);
	expect_all_audible("the second session starts");
	for (int death = 0; death < 2; ++death)
		frame(0); // a fall and a respawn take no pause
	g_menu.Activate(true);
	step("the options are open");
	g_core.switch_device("Focusrite USB");
	step("the device switched");
	g_menu.Activate(false);
	step("the options closed");
	expect_all_audible("after the device switch");
	expect_given_back_once();
}

void run(const std::string& scenario)
{
	if (scenario == "server-client")
		two_sessions(kClientOfServer);
	else if (scenario == "coop-client")
		two_sessions(kClientOfCoop);
	else if (scenario == "coop-host")
	{
		// a single-player game hosted from its menu; a silent client means nothing to the host's world
		g_pGamePersistent->m_game_params.m_e_game_type = eGameIDSingle;
		g_pGameLevel = &g_level;
		play(g_ambient);
		play(g_music);
		g_menu.Activate(true);
		step("single player, the menu is open");
		mgr().set_phase(Phase::Hosting);
		check(coop::game_link::channel().port == mgr().session().listen_port(), "hosting sets the listener");
		coop::g_mode = kCoopHost;
		g_menu.Activate(false);
		step("hosting");
		silence(0, 31000);
		g_menu.Activate(true);
		g_menu.Activate(false);
		expect_all_audible("the host plays on");
		check(takes("coop_host_silent") == 0, "the host never takes the silence's pause");
	}
	else if (scenario == "menu-before-silence")
	{
		game_start();
		client_joins(kClientOfServer);
		g_menu.Activate(true);
		silence(2000, 4000);
		frame(0);
		g_menu.Activate(false);
		expect_all_audible("menu open before the silence, closed after the answer");
		expect_given_back_once();
	}
	else if (scenario == "menu-during-silence")
	{
		game_start();
		client_joins(kClientOfServer);
		silence(2000, 3000);
		g_menu.Activate(true);
		silence(3500, 4000);
		frame(0);
		g_menu.Activate(false);
		expect_all_audible("menu opened in the silence, closed after the answer");
		expect_given_back_once();
	}
	else if (scenario == "menu-across-answer")
	{
		game_start();
		client_joins(kClientOfServer);
		silence(2000, 3000);
		g_menu.Activate(true);
		g_menu.Activate(false);
		frame(0);
		expect_all_audible("menu opened and closed in the silence");
		expect_given_back_once();
	}
	else if (scenario == "menu-open-at-loss")
	{
		game_start();
		client_joins(kClientOfServer);
		g_menu.Activate(true);
		silence(2000, 5000);
		frame(5500, true);
		frame(0); // eDisconnect closes the session's menu and opens the one of no world
		client_joins(kClientOfServer);
		expect_all_audible("the next session after a loss with the menu open");
		expect_given_back_once();
	}
	else if (scenario == "unfocused-at-loss")
	{
		game_start();
		client_joins(kClientOfServer);
		silence(2000, 3000);
		g_pGamePersistent->OnAppDeactivate();
		silence(3500, 4000);
		frame(4500, true);
		frame(0);
		g_pGamePersistent->OnAppActivate();
		client_joins(kClientOfServer);
		expect_all_audible("the next session after a loss behind another window");
		expect_given_back_once();
	}
	else if (scenario == "host-answers")
	{
		game_start();
		client_joins(kClientOfServer);
		silence(2000, 9000);
		frame(0);
		expect_all_audible("the host answers again");
		expect_given_back_once();
	}
	else if (scenario == "silent-to-the-end")
	{
		game_start();
		client_joins(kClientOfServer);
		silence(2000, 30000); // the client's own count ends the session (drop_silent_host)
		check(!mgr().active(), "the silence ended the session");
		frame(0);
		client_joins(kClientOfServer);
		expect_all_audible("the next session after the client's own count");
		expect_given_back_once();
	}
	else if (scenario == "leaves-in-silence")
	{
		// the player leaves from the menu while the host is silent: the session ends between frames, and no frame steps
		// the silence after Off
		game_start();
		client_joins(kClientOfServer);
		silence(2000, 3000);
		g_menu.Activate(true);
		link_ends("left by the player");
		silence(3500, 4000);
		frame(0);
		client_joins(kClientOfServer);
		expect_all_audible("the next session after the player's own leave");
		expect_given_back_once();
	}
	else
	{
		std::fprintf(stderr, "unknown scenario %s\n", scenario.c_str());
		std::exit(2);
	}
}

int main(int argc, char** argv)
{
	if (argc != 2)
		return 2;
	run(argv[1]);
	std::printf("%s: %s\n", argv[1], g_failures ? "FAILED" : "ok");
	return g_failures ? 1 : 0;
}
