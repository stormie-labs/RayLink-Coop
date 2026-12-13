// The lens view's production chain, run frame by frame (tests/tools/test_pip_lens_chain.py): the console's pip_lens, the game's
// request (xrGame/coop/coop_pip.cpp frame, built as it is), the state it hands over (xrEngine/coop/coop_lens_view.cpp, built as
// it is), the stock camera of the second view (CCameraManager::ApplyDevice), the start of a frame (CRenderDevice::Begin), the
// lens pass's entry in the renderer (lens_pass.h draw over coop_lens_rules.h draw_lens) and the show (dxRenderDeviceRender::End,
// its DX12 and its DX11 branch). The test pastes the engine's own code where the ACTUAL_ markers stand. The renderer's steps of
// the pass are counted, not drawn: they narrow Device's angle and say drawing() as lens_pass.h Drawn does.
#include "pip_lens_chain.h"
#include "xrEngine/coop/coop_lens_view.h"
#include "xrGame/coop/coop_pip.h"

#include <cmath>
#include <cstdlib>
#include <cstring>
#include <initializer_list>

float g_ironsights_factor = 1.f; // xrEngine's console
bool g_dedicated_server = false; // xrEngine/x_ray.cpp; the server's start sets it (coop_headless_read_key)
void coop_headless_read_key(const char* command_line); // pip_lens_server_key.cpp
bool install_mode_case(const char* name, bool& actor_is_player); // pip_lens_modes.cpp

// ---------------------------------------------------------------- xrEngine/device.cpp
// ACTUAL_IS_SVP_FRAME

BOOL begin_frame()
{
	ACTUAL_BEGIN_GATE
	return TRUE;
}

// ---------------------------------------------------------------- xrEngine/CameraManager.cpp
void apply_device(float camera_fov)
{
	Device.fFOV = camera_fov;
	ACTUAL_APPLY_SVP
}

// ---------------------------------------------------------------- Layers/xrRender/dxRenderDeviceRender.cpp
namespace shown
{
unsigned dx12 = 0;
unsigned dx11 = 0;
}

struct Context
{
	HRESULT Status() { return S_OK; }
	const char* FailedOperation() { return ""; }
};
struct SwapChain
{
	HRESULT Present(UINT, UINT)
	{
		++shown::dx11;
		return S_OK;
	}
};
struct ChainDesc
{
	BOOL Windowed = TRUE;
};
struct Hardware
{
	Context* pContext;
	SwapChain* m_pSwapChain;
	ChainDesc m_ChainDescFullscreen;
	bool m_SupportsVRR = false;
};
Context g_context;
SwapChain g_chain;
Hardware HW{&g_context, &g_chain, {}, false};
namespace dx12
{
HRESULT Present(SwapChain*, UINT, UINT)
{
	++shown::dx12;
	return S_OK;
}
void Require(HRESULT, const char*) {}
}
struct DeviceFlags
{
	bool test(u32) const { return false; }
};
DeviceFlags psDeviceFlags;
constexpr u32 rsVSync = 1;
constexpr UINT DXGI_PRESENT_ALLOW_TEARING = 0x200;

#define USE_DX11
void end_dx12()
{
#define RAYLINK_DX12
	ACTUAL_END_PRESENT
#undef RAYLINK_DX12
}

void end_dx11()
{
	ACTUAL_END_PRESENT
}
#undef USE_DX11

// ---------------------------------------------------------------- Layers/xrRender/coop/lens_pass.h
struct Renderer
{
	unsigned lens = 0; // lens views drawn
	unsigned scenes = 0; // scenes drawn: the lens view's and the main view's
	float lens_fov = 0.f; // Device.fFOV the lens view drew at
	bool lens_svp_frame = false; // IsSVPFrame() while the lens view drew
	unsigned nested = 0; // lens views the lens view's own Render() started
};

namespace coop_render
{
namespace lens_pass
{
template <class Renderer>
void draw(Renderer& r);

class Narrowed
{
	float main;

public:
	explicit Narrowed(float fov) : main(Device.fFOV)
	{
		Device.fFOV = fov;
		coop::lens_view::set_drawing(true);
	}
	~Narrowed()
	{
		coop::lens_view::set_drawing(false);
		Device.fFOV = main;
	}
	Narrowed(const Narrowed&) = delete;
	Narrowed& operator=(const Narrowed&) = delete;
};

template <class R>
struct Pass
{
	R& r;
	bool scene_up() const { return true; }
	void join() {}
	Narrowed hold(float fov_deg) { return Narrowed(fov_deg); }
	void render()
	{
		++r.lens;
		r.lens_fov = Device.fFOV;
		r.lens_svp_frame = Device.m_SecondViewport.IsSVPFrame();
		const unsigned before = r.lens;
		draw(r); // the lens view's own Render() starts with lens_pass::draw too
		r.nested += r.lens - before;
		++r.scenes;
	}
	void main_view() {}
};

// ACTUAL_LENS_DRAW
} // namespace lens_pass
} // namespace coop_render

void render(Renderer& r)
{
	coop_render::lens_pass::draw(r);
	++r.scenes;
}

// ---------------------------------------------------------------- the frames
struct Frame
{
	bool asked = false;
	float ask_fov = 0.f;
	bool scope_lenses = false;
	bool svp_frame = false; // IsSVPFrame() of the main view
	bool cam_ready = false;
	bool begun = false;
	Renderer r;
	unsigned dx12 = 0;
	unsigned dx11 = 0;
	bool leads = false;
	float look = 0.f;
	bool drawing_after = false;
	float fov_after = 0.f;
};

int g_failures = 0;
const char* g_scenario = "";

#define CHECK_AT(frame, expr) \
	do \
	{ \
		if (!(expr)) \
		{ \
			std::printf("%s, frame %u: %s\n", g_scenario, unsigned(frame), #expr); \
			++g_failures; \
		} \
	} while (0)

CWeapon g_weapon;
CActor g_player;

// One frame as the engine runs it: the game (coop::pip::frame, then the weapon's stock second view: CWeapon::UpdateSecondVP turns
// it on while the weapon turns into its aim, CActor::UpdateCL hands its angle to hud_params.y), the camera, then the frame drawn
// and shown.
Frame step(bool aimed, bool zoomed)
{
	g_weapon.rotation = aimed ? 1.f : 0.f;
	g_weapon.zoomed = zoomed;
	++Device.dwFrame;
	coop::pip::frame();
	Device.m_SecondViewport.isActive = g_weapon.IsSecondVPZoomPresent() && g_weapon.GetZRotatingFactor() > 0.05f;
	g_persistent.constants.hud_params.y = g_weapon.GetSecondVPZoomFactor();
	apply_device(g_fov);

	Frame f;
	const coop::lens_view::Request asked = coop::lens_view::asked();
	f.asked = asked.wanted;
	f.ask_fov = asked.fov_deg;
	f.scope_lenses = asked.scope_lenses;
	f.svp_frame = Device.m_SecondViewport.IsSVPFrame();
	f.cam_ready = Device.m_SecondViewport.isCamReady;
	f.begun = begin_frame() != FALSE;
	if (f.begun)
	{
		render(f.r);
		const unsigned dx12 = shown::dx12;
		const unsigned dx11 = shown::dx11;
		end_dx12();
		end_dx11();
		f.dx12 = shown::dx12 - dx12;
		f.dx11 = shown::dx11 - dx11;
	}
	f.leads = coop::pip::lens_leads();
	f.look = coop::pip::look_scale(g_fov);
	f.drawing_after = coop::lens_view::drawing();
	f.fov_after = Device.fFOV;
	return f;
}

void set_pip_lens(int value)
{
	*static_cast<int*>(g_console.at("pip_lens").value) = value;
}

bool near(float a, float b)
{
	return std::fabs(a - b) < 1e-3f;
}

// The stock frame: no lens view asked or drawn; the second view, while it is up, takes every other frame at its own angle
// (CCameraManager::ApplyDevice) and that frame is not shown (End); the look is not scaled.
void check_stock(const Frame& f)
{
	const u32 n = Device.dwFrame;
	CHECK_AT(n, !f.asked);
	CHECK_AT(n, f.r.lens == 0 && f.r.scenes == 1);
	const bool second_view = Device.m_SecondViewport.IsSVPActive();
	CHECK_AT(n, f.svp_frame == (second_view && n % Device.m_SecondViewport.frameDelay == 0));
	CHECK_AT(n, f.cam_ready == f.svp_frame);
	CHECK_AT(n, f.dx12 == (f.svp_frame ? 0u : 1u) && f.dx11 == f.dx12);
	CHECK_AT(n, !f.leads && near(f.look, 1.f));
	CHECK_AT(n, !f.drawing_after && near(f.fov_after, f.svp_frame ? g_persistent.constants.hud_params.y : g_fov));
}

// A frame whose lens view the pass draws inside it at `fov`: IsSVPFrame() only while the pass draws, the main view at g_fov and
// shown every frame.
void check_lens(const Frame& f, float fov, bool scope_lenses, bool leads)
{
	const u32 n = Device.dwFrame;
	CHECK_AT(n, f.asked && near(f.ask_fov, fov) && f.scope_lenses == scope_lenses);
	CHECK_AT(n, f.r.lens == 1 && f.r.scenes == 2 && f.r.nested == 0);
	CHECK_AT(n, near(f.r.lens_fov, fov) && f.r.lens_svp_frame);
	CHECK_AT(n, !f.svp_frame && !f.cam_ready);
	CHECK_AT(n, f.dx12 == 1 && f.dx11 == 1);
	CHECK_AT(n, f.leads == leads);
	CHECK_AT(n, !f.drawing_after && near(f.fov_after, g_fov));
}

// A process that draws no frames: nothing begins, nothing is drawn or shown, and the game asks for no lens view (the renderer
// never says it draws the pass).
void check_dark(const Frame& f)
{
	const u32 n = Device.dwFrame;
	CHECK_AT(n, !f.begun && !f.asked && f.r.lens == 0 && f.dx12 == 0 && f.dx11 == 0);
	CHECK_AT(n, !f.leads && near(f.look, 1.f));
}

constexpr float kSecondView = 13.f; // w_ak74m_n_pka's scope_lense_fov

void hold_second_view()
{
	g_weapon.second_vp_factor = kSecondView;
	g_weapon.zoom_factor = 0.f;
}

// The first frame of a process: coop::pip::frame runs before the first Render(), so the renderer has not said yet that it draws
// the pass and that frame is stock in either setting.
void first_frame()
{
	check_stock(step(true, true));
}

void scenario_default()
{
	const auto pip_lens = g_console.find("pip_lens");
	CHECK_AT(0, pip_lens != g_console.end());
	if (pip_lens == g_console.end())
		return;
	CHECK_AT(0, pip_lens->second.lo == 0.0 && pip_lens->second.hi == 1.0);
	CHECK_AT(0, *static_cast<int*>(pip_lens->second.value) == 0);
	hold_second_view();
	first_frame();
	unsigned shown_frames = 0;
	for (int i = 0; i < 12; ++i)
	{
		const Frame f = step(true, true);
		check_stock(f);
		shown_frames += f.dx12;
	}
	CHECK_AT(Device.dwFrame, shown_frames == 6); // the stock alternation: every other frame is the second view's
}

void scenario_lens(bool aimed, bool zoomed)
{
	set_pip_lens(1);
	hold_second_view();
	first_frame();
	for (int i = 0; i < 12; ++i)
	{
		const Frame f = step(aimed, zoomed);
		if (aimed)
			check_lens(f, kSecondView, false, zoomed);
		else
			check_stock(f);
	}
}

// A weapon without the stock second view: a 3DSS scope (scope-lens materials, the stock zoom), iron sights, a 2D scope overlay.
// The lens pass draws none of them; the stock zoom stays.
void scenario_no_second_view(float zoom_factor, bool scope_lens, bool overlay, int setting = 1)
{
	set_pip_lens(setting);
	g_weapon.second_vp_factor = 0.f;
	g_weapon.zoom_factor = zoom_factor;
	g_weapon.overlay = overlay;
	g_scope_lens_drawn = scope_lens;
	first_frame();
	for (int i = 0; i < 8; ++i)
		check_stock(step(true, true));
}

void give_optic()
{
	g_settings.sections["wpn_optic"]["pip_magnification"] = "4";
	g_weapon.section = "wpn_optic";
	g_weapon.second_vp_factor = 0.f;
}

void scenario_optic(int pip_lens)
{
	if (pip_lens)
		set_pip_lens(pip_lens);
	give_optic();
	first_frame();
	const float fov = coop::pip::fov_for_magnification(g_fov, 4.f);
	for (int i = 0; i < 8; ++i)
	{
		const Frame f = step(true, i >= 4);
		if (pip_lens)
			check_lens(f, fov, true, i >= 4);
		else
			check_stock(f);
	}
}

void scenario_switch()
{
	hold_second_view();
	set_pip_lens(1);
	first_frame();
	for (int i = 0; i < 4; ++i)
		check_lens(step(true, true), kSecondView, false, true);
	set_pip_lens(0);
	for (int i = 0; i < 6; ++i)
		check_stock(step(true, true));
	set_pip_lens(1);
	for (int i = 0; i < 4; ++i)
		check_lens(step(true, true), kSecondView, false, true);
}

// The lens view submits the published models of a body, its script attachments, its attached items and the item in its
// hands without the game's render callbacks; it skips the viewer's own body and an invisible one. The main view calls them.
void check_submissions()
{
	CInventoryOwner actor;
	CAttachableItem item;
	CHudItemObject weapon;
	actor.items[0] = &item;
	actor.held.active = &weapon;
	script_attachment root, child, hud;
	hud.kind = eSA_HUD;
	root.children[1] = &child;
	actor.children = {{1, &root}, {2, &hud}};
	root.renderable.xform = 3;
	child.renderable.xform = 7;
	item.item.renderable.xform = 11;
	weapon.item.renderable.xform = 13;
	IDSGraphManager graph;
	coop::lens_view::set_drawing(true);
	coop::lens_view::submit(&actor, &graph, g_pGameLevel);
	CHECK_AT(Device.dwFrame, graph.drawn == 35);
	CHECK_AT(Device.dwFrame, !actor.callbacks && !root.callbacks && !child.callbacks && !hud.callbacks && !item.item.callbacks);
	CHECK_AT(Device.dwFrame, !weapon.item.callbacks);
	graph.drawn = 0;
	weapon.hidden = true;
	coop::lens_view::submit(&actor, &graph, g_pGameLevel);
	CHECK_AT(Device.dwFrame, graph.drawn == 22);
	weapon.hidden = false;
	actor.worn = &weapon;
	graph.drawn = 0;
	coop::lens_view::submit(&actor, &graph, g_pGameLevel);
	CHECK_AT(Device.dwFrame, graph.drawn == 22);
	actor.worn = nullptr;
	actor.transparency = 1.f;
	coop::lens_view::submit(&actor, &graph, g_pGameLevel);
	CHECK_AT(Device.dwFrame, graph.drawn == 22);
	actor.transparency = 0.f;
	g_pGameLevel->camera = &actor;
	coop::lens_view::submit(&actor, &graph, g_pGameLevel);
	CHECK_AT(Device.dwFrame, graph.drawn == 22);
	g_pGameLevel->camera = nullptr;
	coop::lens_view::set_drawing(false);
	coop::lens_view::submit(&actor, &graph, g_pGameLevel);
	CHECK_AT(Device.dwFrame, actor.callbacks == 1);
}

// A process of one kind of MODE_CASES (pip_lens_modes.cpp): that kind's answers are the process's mode, its command line is read
// at its start as the engine reads it. Its actor is a player's: it draws as a player's process does, with the default, pip_lens 1
// and back to 0 (the stock second view in the hands), and each change gives the frame back as stock had it. A server's process
// (its actor a ghost) begins no frame and asks for no lens view in either setting.
void scenario_mode(const char* kind, const char* command_line)
{
	bool player = false;
	CHECK_AT(0, install_mode_case(kind, player));
	coop_headless_read_key(command_line);
	CHECK_AT(0, g_dedicated_server == !player);
	CHECK_AT(0, *static_cast<int*>(g_console.at("pip_lens").value) == 0);
	hold_second_view();
	unsigned shown_frames = 0;
	for (int i = 0; i < 6; ++i)
	{
		const Frame f = step(true, true);
		player ? check_stock(f) : check_dark(f);
		shown_frames += f.dx12;
	}
	CHECK_AT(Device.dwFrame, shown_frames == (player ? 3u : 0u));
	for (const int pip_lens : {1, 0, 1, 0})
	{
		set_pip_lens(pip_lens);
		if (player && pip_lens)
			check_submissions();
		for (int i = 0; i < 6; ++i)
		{
			const Frame f = step(true, true);
			if (!player)
				check_dark(f);
			else if (pip_lens)
				check_lens(f, kSecondView, false, true);
			else
				check_stock(f);
		}
	}
	for (int i = 0; i < 2; ++i)
	{
		const Frame f = step(false, false); // the weapon lowered: nothing of the lens view stays
		player ? check_stock(f) : check_dark(f);
		CHECK_AT(Device.dwFrame, !Device.m_SecondViewport.IsSVPActive());
	}
}

int main(int argc, char** argv)
{
	if (argc < 2)
		return 2;
	g_scenario = argv[1];
	coop::pip::register_console();
	g_player.items.active = &g_weapon;
	g_actor = &g_player;
	const char* s = argv[1];
	if (!std::strcmp(s, "default"))
		scenario_default();
	else if (!std::strcmp(s, "lens"))
	{
		scenario_lens(true, true);
		check_submissions();
	}
	else if (!std::strcmp(s, "aimed"))
		scenario_lens(true, false);
	else if (!std::strcmp(s, "hip"))
		scenario_lens(false, false);
	else if (!std::strcmp(s, "3dss_default"))
		scenario_no_second_view(30.f, true, false, 0);
	else if (!std::strcmp(s, "3dss"))
		scenario_no_second_view(30.f, true, false);
	else if (!std::strcmp(s, "iron_sights"))
		scenario_no_second_view(0.f, false, false);
	else if (!std::strcmp(s, "overlay"))
		scenario_no_second_view(4.f, true, true);
	else if (!std::strcmp(s, "optic"))
		scenario_optic(1);
	else if (!std::strcmp(s, "optic_default"))
		scenario_optic(0);
	else if (!std::strcmp(s, "switch"))
		scenario_switch();
	else if (!std::strcmp(s, "mode") && argc == 4)
		scenario_mode(argv[2], argv[3]);
	else
		return 2;
	std::printf("%s: %d failure(s)\n", g_scenario, g_failures);
	return g_failures ? 1 : 0;
}
