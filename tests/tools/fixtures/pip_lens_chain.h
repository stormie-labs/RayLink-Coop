// The engine around the lens view's production chain, for tests/tools/test_pip_lens_chain.py: what xrGame/coop/coop_pip.cpp,
// xrEngine/coop/coop_lens_view.cpp and the cut-out device and renderer code read of the engine. The game state is plain data
// the driver (pip_lens_chain.cpp) sets frame by frame; nothing here decides what the chain under test decides.
#pragma once

#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <map>
#include <string>

#define ENGINE_API
#define IC inline

typedef uint8_t u8;
typedef uint16_t u16;
typedef uint32_t u32;
typedef int32_t s32;
typedef int BOOL;
typedef unsigned int UINT;
typedef long HRESULT;
#define TRUE 1
#define FALSE 0
#define S_OK 0L
#define FAILED(hr) (((HRESULT)(hr)) < 0)

struct Fvector
{
	float x = 0.f, y = 0.f, z = 0.f;
	float dotproduct(const Fvector& o) const { return x * o.x + y * o.y + z * o.z; }
};

struct Fvector4
{
	float x = 0.f, y = 0.f, z = 0.f, w = 0.f;
	void set(float a, float b, float c, float d) { x = a; y = b; z = c; w = d; }
};

struct shared_str
{
	std::string s;
	shared_str() = default;
	shared_str(const char* t) : s(t ? t : "") {}
	const char* c_str() const { return s.c_str(); }
	size_t size() const { return s.size(); }
	bool operator==(const shared_str& o) const { return s == o.s; }
	bool operator!=(const shared_str& o) const { return s != o.s; }
};

inline void Msg(const char*, ...) {}

// pSettings: the sections of the weapons the driver hands out
struct Settings
{
	std::map<std::string, std::map<std::string, std::string>> sections;
	bool line_exist(const shared_str& sect, const char* key) const
	{
		const auto s = sections.find(sect.s);
		return s != sections.end() && s->second.count(key) != 0;
	}
	const char* r_string(const shared_str& sect, const char* key) const { return sections.at(sect.s).at(key).c_str(); }
	float r_float(const shared_str& sect, const char* key) const { return float(std::atof(r_string(sect, key))); }
};
inline Settings g_settings;
inline Settings* pSettings = &g_settings;
#define READ_IF_EXISTS(ltx, method, section, name, default_value) \
	(((ltx)->line_exist(section, name)) ? ((ltx)->method(section, name)) : (default_value))

namespace ShaderBus
{
inline u32 try_register(const char*, const char*, const char*, const char*) { return 1; }
inline const char* owner_of(const char*) { return nullptr; }
inline void set(u32, float, float, float, float) {}
}

struct lua_State;
struct luaL_Reg
{
	const char* name;
	int (*func)(lua_State*);
};
inline void lua_pushboolean(lua_State*, int) {}
inline void lua_pushstring(lua_State*, const char*) {}
inline void lua_pushnil(lua_State*) {}
inline void lua_createtable(lua_State*, int, int) {}
namespace coop
{
namespace lua_api
{
inline bool arg_number(lua_State*, int, double&) { return false; }
inline bool arg_number_in(lua_State*, int, double, double, double&) { return false; }
inline bool arg_whole(lua_State*, int, double, double, double&) { return false; }
inline bool arg_object_id(lua_State*, int, u16&) { return false; }
inline void set_num(lua_State*, const char*, double) {}
inline void set_bool(lua_State*, const char*, bool) {}
inline void fill(lua_State*, const char*, const luaL_Reg*) {}
}
}

// The console: CMD4 registers a variable with its range; the driver writes it as the console's command would.
struct ConsoleVar
{
	void* value = nullptr;
	double lo = 0.0;
	double hi = 0.0;
};
inline std::map<std::string, ConsoleVar> g_console;
struct CCC_Float;
struct CCC_Integer;
inline void console_add(const char* name, void* value, double lo, double hi) { g_console[name] = {value, lo, hi}; }
#define CMD4(cls, name, ptr, lo, hi) console_add(name, ptr, lo, hi)

// The weapon in the hands, as CWeapon answers the chain.
struct CGameObject;
struct CInventoryItem
{
	CGameObject* body = nullptr;
	CGameObject& object() { return *body; }
	virtual ~CInventoryItem() = default;
};

struct CWeapon : CInventoryItem
{
	u16 id = 7;
	shared_str section = "wpn_test";
	int zoom_type = 0; // 0: the sight, as CWeapon::GetZoomType
	float rotation = 0.f; // GetZRotatingFactor: 0 at the hip, 1 aimed
	bool zoomed = false;
	float second_vp_factor = 0.f; // scope_lense_fov (GetSecondVPZoomFactor), 0: no stock second view
	float zoom_factor = 0.f;
	bool overlay = false; // a 2D scope overlay (ZoomTexture)
	bool scope = false; // the zoom is an attached or built-in scope's (IsScopeAttached), not iron sights
	unsigned overlay_asks = 0; // ZoomTexture() calls: it resets the 2D scope flag as it answers
	Fvector last_fd{0.f, 0.f, 1.f};

	u16 ID() const { return id; }
	const shared_str& cNameSect() const { return section; }
	int GetZoomType() const { return zoom_type; }
	float GetZRotatingFactor() const { return rotation; }
	bool IsZoomed() const { return zoomed; }
	float GetSecondVPZoomFactor() const { return second_vp_factor; }
	bool IsSecondVPZoomPresent() const { return GetSecondVPZoomFactor() > 0.005f; }
	float GetZoomFactor() const { return zoom_factor; }
	const Fvector& get_LastFD() const { return last_fd; }
	bool IsScopeAttached() const { return scope; }
	void* ZoomTexture()
	{
		++overlay_asks;
		return overlay ? this : nullptr;
	}
};

template <class T, class F>
T smart_cast(F* from)
{
	return dynamic_cast<T>(from);
}

struct CCameraBase
{
};

struct CInventory
{
	CInventoryItem* active = nullptr;
	CInventoryItem* ActiveItem() const { return active; }
};

struct CActor
{
	CInventory items;
	CCameraBase first_eye;
	CCameraBase third_eye;
	bool first_person = true;
	CInventory& inventory() { return items; }
	bool getDestroy() const { return false; }
	bool g_Alive() const { return true; }
	CCameraBase* cam_Active() { return first_person ? &first_eye : &third_eye; }
	CCameraBase* cam_FirstEye() { return &first_eye; }
};

inline CActor* g_actor = nullptr;
inline CActor* Actor() { return g_actor; }

struct CLevel
{
	CActor* CurrentEntity() const { return g_actor; }
};
inline CLevel g_level;
inline CLevel& Level() { return g_level; }

class IDSGraphManager
{
public:
	int drawn = 0;
	void add_Dynamic(int* visual, int* transform) { drawn += *visual * *transform; }
};
struct CObject;
class IRenderable
{
public:
	int visual = 1;
	struct Model { int* visual; int xform; } renderable{&visual, 1};
	int callbacks = 0;
	virtual void renderable_Render(IDSGraphManager*) { ++callbacks; }
	virtual CObject* dcast_CObject() { return nullptr; }
	IRenderable* dcast_Renderable() { return this; }
	float transparency = 0.f;
	float GetTransparency() { return transparency; }
};
inline int ps_r2_heatvision = 0;
struct CObject : IRenderable
{
	CObject* dcast_CObject() override { return this; }
};
enum { eSA_HUD, eSA_World };
struct script_attachment : IRenderable
{
	int kind = eSA_World;
	int GetType() { return kind; }
	std::map<int, script_attachment*> children;
	auto* GetAttachments() { return &children; }
};
struct CGameObject : CObject
{
	std::map<int, script_attachment*> children;
	auto* GetAttachments() { return &children; }
};
struct CAttachableItem
{
	CGameObject item;
	auto& object() { return item; }
};
struct CHudItem
{
	bool hidden = false;
	bool IsHidden() const { return hidden; }
	virtual ~CHudItem() = default;
};
struct CHudItemObject : CInventoryItem, CHudItem
{
	CGameObject item;
	CHudItemObject() { body = &item; }
};
struct CAttachmentOwner : CGameObject
{
	CAttachableItem* items[1]{};
	CInventoryItem* worn = nullptr;
	auto& attached_objects() { return items; }
	bool attached(const CInventoryItem* item) const { return item == worn; }
};
struct CInventoryOwner : CAttachmentOwner
{
	CInventory held;
	CInventory& inventory() { return held; }
};
struct GameLevel
{
	CObject* camera = nullptr;
	CObject* CurrentViewEntity() { return camera; }
	bool bReady = true;
};
inline GameLevel g_game_level;
inline GameLevel* g_pGameLevel = &g_game_level;
inline float g_fov = 67.5f;
// The scope in the hands draws a scope-lens material that magnifies the frame behind it (it samples generic_temp and reads the view
// angle): the main view says so of each frame it draws (xrRender/coop/lens_scene.h Scope), the driver's render() stands in.
inline bool g_magnifying_lens = false;

// Device: the frame, the camera and the stock second view.
struct CRenderDevice
{
	struct CSecondVPParams
	{
		bool isActive = false;
		u8 frameDelay = 2;
		bool isCamReady = false;
		bool IsSVPActive() { return isActive; }
		bool IsSVPFrame();
	};

	u32 dwFrame = 0;
	float fTimeGlobal = 0.f;
	float fTimeDelta = 1.f / 60.f;
	float fFOV = 67.5f;
	Fvector vCameraRight{1.f, 0.f, 0.f};
	Fvector vCameraTop{0.f, 1.f, 0.f};
	CSecondVPParams m_SecondViewport;
};
inline CRenderDevice Device;

// g_pGamePersistent->m_pGShaderConstants->hud_params.y: CActor::UpdateCL writes the second view's angle into it each frame.
struct ShaderConstants
{
	Fvector4 hud_params;
};
struct GamePersistent
{
	ShaderConstants constants;
	ShaderConstants* m_pGShaderConstants = &constants;
};
inline GamePersistent g_persistent;
inline GamePersistent* g_pGamePersistent = &g_persistent;
