#include <cstdlib>
#include <cstring>
#include <string>

using LPCSTR = const char*;
using string32 = char[32];
namespace ACTOR_DEFS { string32 g_quick_use_slots[4] = { "medkit", "", "bandage", "bread" }; }
using namespace ACTOR_DEFS;

struct IReader
{
	int flags = 0, strings = 0;
	unsigned r_u8() { return ++flags % 2; }
	void r_stringZ(char* dest, size_t size)
	{
		const char* other[] = { "a", "b", "c", "d" };
		if (size != 32 || strings >= 4) std::exit(8);
		strcpy_s(dest, size, other[strings++]);
	}
};
struct CUITaskWnd
{
	bool bits[4]{};
	bool IsTreasuresEnabled() { return bits[0]; }
	void TreasuresEnabled(bool v) { bits[0] = v; }
	bool IsQuestNpcsEnabled() { return bits[1]; }
	void QuestNpcsEnabled(bool v) { bits[1] = v; }
	bool IsSecondaryTasksEnabled() { return bits[2]; }
	void SecondaryTasksEnabled(bool v) { bits[2] = v; }
	bool IsPrimaryObjectsEnabled() { return bits[3]; }
	void PrimaryObjectsEnabled(bool v) { bits[3] = v; }
	int mask() { return bits[0] + 2 * bits[1] + 4 * bits[2] + 8 * bits[3]; }
} tasks;
struct GameUI
{
	CUITaskWnd* pUITaskWnd = &tasks;
	GameUI& GetPdaMenu() { return *this; }
	GameUI* GetGameUI() { return this; }
} ui;
GameUI* CurrentGameUI() { return &ui; }
GameUI& HUD() { return ui; }

struct inherited { void load(IReader&) {} };
struct CInventoryOwner { void load(IReader&) {} };
struct CActor : inherited, CInventoryOwner
{
	bool m_bOutBorder = false;
	unsigned id = 0;
	unsigned ID() const { return id; }
	void load(IReader&);
};

struct CCC_Integer
{
	int* target;
	CCC_Integer(const char*, int* p, int, int) : target(p) {}
	virtual void Execute(const char* args) { *target = std::atoi(args); }
};
CCC_Integer* command = nullptr;
#define CMD1(t, n) do { static t c(n); command = &c; } while (false)
namespace coop
{
	bool active = true, mirror = true, loading = true, nested = false;
	struct Manager
	{
		bool active() const { return coop::active; }
		bool is_live_client() const { return mirror && !loading; }
	} manager;
	Manager& mgr() { return manager; }
	bool is_mirror() { return mirror; }
	namespace join { bool client_loading_world() { return loading; } }
	namespace players
	{
		void own_actor_loaded(CActor& a)
		{
			if (!nested) return;
			nested = false;
			IReader again;
			a.load(again);
		}
	}
}

// CONTROLS
// ACTOR

int main(int argc, char** argv)
{
	if (argc != 2) return 2;
	const std::string mode(argv[1]);
	coop::active = mode != "single";
	coop::mirror = mode != "host";
	coop::loading = mode != "outside";
	coop::nested = mode == "transition";
	CActor actor;
	if (mode == "other") actor.id = 42;
	const bool own = mode == "client" || mode == "reconnect" || mode == "transition";
	coop::client_controls::register_commands();
	if (mode == "reconnect") command->Execute("5");
	if (mode == "transition")
	{
		coop::loading = false;
		tasks.TreasuresEnabled(true);
		tasks.SecondaryTasksEnabled(true);
		coop::client_controls::remember_filters();
		coop::loading = true;
	}
	// Game-start scripts apply the actor defaults before the host's actor packet is read.
	coop::client_controls::before_world_load();
	if (own) strcpy_s(g_quick_use_slots[0], "antirad");
	IReader packet;
	actor.load(packet);
	if (packet.flags != 5 || packet.strings != 4 || !actor.m_bOutBorder) return 3;
	const char* local[] = { "medkit", "", "bandage", "bread" };
	const char* host[] = { "a", "b", "c", "d" };
	for (int i = 0; i != 4; ++i)
		if (std::strcmp(g_quick_use_slots[i], own ? local[i] : host[i])) return 4;
	if (tasks.mask() != (own ? (mode == "client" ? 15 : 5) : 10)) return 5;
	if (own)
	{
		coop::loading = false;
		for (int mask = 0; mask <= 15; ++mask)
		{
			command->Execute(std::to_string(mask).c_str());
			if (tasks.mask() != mask) return 6;
			coop::client_controls::remember_filters();
			if (*command->target != mask) return 7;
		}
	}
	return 0;
}
