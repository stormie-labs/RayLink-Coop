// What the lens pass leaves to the main view of the same frame (tests/tools/test_pip_lens_chain.py), run with the engine's own
// code pasted where the ACTUAL_ markers stand (a body's wallmarks: fixtures/pip_lens_wallmarks.cpp):
// - the frame's texture upkeep: the start of CRender::Render (r4_R_render.cpp), inside the lens pass (with lens_pass.h Held
//   alive) and in the main view;
// - lens_pass.h Held: what it turns off while the pass draws and gives back after it;
// - lens_pass.h return_lights and coop_lens_marks: the lights' and the accumulator's frame marks the pass gives back, read by the
//   main view's CLight_DB::add_light and CRenderTarget::phase_accumulator at every frame number, the wrap to 0 too.
#include "xrCoop/coop_lens_rules.h"

#include <cstdint>
#include <optional>
#include <cstdio>
#include <cstring>
#include <vector>
#include <atomic>
#include <map>
#include <string>

struct Fmatrix { float m[16]; };
typedef uint32_t u32;
typedef int BOOL;
#define TRUE 1
#define FALSE 0

template <class T>
using xr_vector = std::vector<T>;

struct Point
{
	float value = 0;
	float distance_to_sqr(const Point&) const { return 1.f; }
	void mad(Point a, Point b, float r) { value = a.value + b.value * r; }
};
struct DeviceState
{
	Point vCameraPosition;
	u32 dwFrame = 1;
	bool b_is_Ready = true;
};
DeviceState Device;

namespace coop
{
namespace lens_view
{
// ACTUAL_MOTION_STORE
bool g_drawing = false;
bool drawing()
{
	return g_drawing;
}
}
}

// ---------------------------------------------------------------- the texture upkeep and Held
int ps_r__tex_evict_interval = 600; // r__tex_evict_interval's default

// Use the DX11 texture age and eviction code. Only GPU bindings and resource I/O are stubs.
#define USE_DX11
#define RDEVICE Device
#define VERIFY(expr) ((void)0)
using LPCSTR = const char*;
using xr_string = std::string;
int ps_r__tex_evict_enabled = 1;
int ps_r__tex_evict_batch_size = 200;
int ps_r__tex_evict_age_frames = 1800;
enum : u32 { rstVertex = 16, rstGeometry = 32, rstHull = 48, rstDomain = 64, rstCompute = 80, rstInvalid = 96 };
struct Bindings
{
	void SetPSResource(u32, int) {}
	void SetVSResource(u32, int) {}
	void SetGSResource(u32, int) {}
	void SetHSResource(u32, int) {}
	void SetDSResource(u32, int) {}
	void SetCSResource(u32, int) {}
} SRVSManager;
struct CTexture
{
	u32 dwLastUsedFrame = 0;
	struct { bool bUser = false, bLoaded = true, bLoadedAsStaging = false; } flags;
	std::atomic<u32> dwReference{1};
	xr_string cName = "world";
	int m_pSRView = 0;
	void wait_for_loading() {}
	void ProcessStaging() {}
	void Apply(u32 dwStage);
	void Unload() { flags.bLoaded = false; }
};
struct CResourceManager
{
	struct Guard { void Enter() {} void Leave() {} } creationGuard;
	using map_Texture = std::map<LPCSTR, CTexture*>;
	map_Texture m_textures;
	void EvictStalledTextures();
};
// ACTUAL_APPLY
// ACTUAL_EVICTION

struct ResourceManager : CResourceManager
{
	unsigned upkeeps = 0;
	void EvictStalledTextures()
	{
		++upkeeps;
		CResourceManager::EvictStalledTextures();
	}
};
struct dxRenderDeviceRender
{
	ResourceManager store;
	ResourceManager* Resources = &store;
	static dxRenderDeviceRender& Instance()
	{
		static dxRenderDeviceRender render;
		return render;
	}
};

void start_of_render()
{
	ACTUAL_TEXTURE_UPKEEP
}

struct Flags32
{
	u32 flags = 0;
	bool is(u32 mask) const { return (flags & mask) == mask; }
	BOOL test(u32 mask) const { return (flags & mask) ? TRUE : FALSE; }
	void set(u32 mask, BOOL value) { flags = value ? (flags | mask) : (flags & ~mask); }
};
struct Fvector4
{
	float x = 0.f, y = 0.f, z = 0.f, w = 0.f;
};
constexpr u32 rsDetails = 1u << 3;
constexpr u32 RFLAG_ACTOR_SHADOW = 1u << 0;
Flags32 psDeviceFlags;
Flags32 ps_actor_shadow_flags;
Fvector4 ps_ssfx_grass_shadows;

struct CHOM
{
	bool enabled = true;
	void Disable() { enabled = false; }
	void Enable() { enabled = true; }
};

struct CRandom
{
	int seed = 0;
};
CRandom Random;

struct Visibility
{
	int tag = 0;
	bool pending = true;
	bool visible = false;
	Visibility& operator=(int n) { tag = n; return *this; }
	bool operator==(int n) const { return tag == n; }
};
struct IRender_Light
{
	enum { POINT, SPOT };
};
struct light;
struct Spatial
{
	struct
	{
		int sector = 1;
		unsigned type = 1;
		struct
		{
			float R = 1;
			Point P;
		} sphere;
	} spatial;
	light* source = nullptr;
	light* dcast_Light() const { return source; }
};
struct light
{
	Visibility vis;
	Spatial data;
	Spatial* SpatialComponent = &data;
	struct
	{
		bool bActive = true, bStatic = false, bShadow = false, bVolumetric = false;
		int type = IRender_Light::POINT;
	} flags;
	Point position, direction;
	float color = 0, range = 1, m_volumetric_quality = 1, m_volumetric_intensity = 0, m_volumetric_distance = 1;
	void* ignore_object = nullptr;
	void* decor_object[6]{};
	light* omipart_parent = nullptr;
	light* omnipart[6]{};
	int omnipart_num = -1;
	int s_point_msaa[8]{}, s_spot_msaa[8]{};
	int m_xform = 0, X = 0, m_parent_u_frame = 0, distance = 0;
	std::vector<int> m_sectors;
	bool has_light_visible_from_sectors(const struct Graph&) { return true; }
	float get_LOD() { ++distance; return 1.f; }
	void xform_calc() { ++m_parent_u_frame; ++X; ++m_xform; }
	bool get_hud_mode() const { return false; }
	void set_hud_mode(bool) {}
	void set_volumetric(bool v) { flags.bVolumetric = v; }
	void set_volumetric_quality(float v) { m_volumetric_quality = v; }
	void set_volumetric_intensity(float v) { m_volumetric_intensity = v; }
	void set_volumetric_distance(float v) { m_volumetric_distance = v; }
	u32 m_moving_frames = 0;
	u32 frame_render = 0;
};

struct Graph
{
	std::vector<Spatial*> lstLights;
	int i_frustum = 0;
	int queries = 0;
	void r_dsgraph_capture_lights() { ++queries; }
	struct Queues
	{
		std::vector<int> pending;
		template <bool> void clear() { pending.clear(); }
	} RGraph;
};
struct Space
{
	void q_frustum(std::vector<Spatial*>&, int, int, int) {}
} space;
Space* g_SpatialSpaceLights = &space;
struct ISpatial_DB { enum { O_ORDERED }; };
constexpr unsigned STYPE_LIGHTSOURCE = 1, R2FLAG_R1LIGHTS = 2;
constexpr float ps_r2_shadow_lod_min = 0.f;
#ifndef M_SQRT1_2
constexpr float M_SQRT1_2 = 0.70710678f;
#endif
struct EnvironmentState
{
	float fog_distance = 30.f;
	EnvironmentState* CurrentEnv = this;
	EnvironmentState& Environment() { return *this; }
} environment;
EnvironmentState* g_pGamePersistent = &environment;
float _sqr(float x) { return x * x; }
Flags32 ps_r2_ls_flags;
float g_fSCREEN, r_dtex_range, r_ssaDISCARD, r_ssaDONTSORT, r_ssaLOD_A, r_ssaLOD_B;
float r_ssaGLOD_start, r_ssaGLOD_end, r_ssaHZBvsTEX;

using ref_rt = int;
struct RenderTarget
{
	bool m_bHasActiveVolumetric = false, m_bHasActiveVolumetric_spot = false;
	u32 dwLightMarkerID = 5;
	float im_noise_time = 3.f, param_blur = 0.6f;
	u32 im_noise_shift_w = 4, im_noise_shift_h = 5;
	float f_bloom_factor = 1.f;
	float f_luminance_adapt = 0.5f;
	u32 dwAccumulatorClearMark = 0;
#ifdef TEST_DX12_EXPOSURE
	ref_rt rt_LUM_pool[4] = {1, 2, 3, 4};
	float lens_luminance_adapt = 0.5f;
#else
	ref_rt rt_LUM_pool[2] = {1, 2};
#endif
};

#ifdef TEST_DX12_EXPOSURE
#define RAYLINK_DX12
#endif
// ACTUAL_LENS_MARKS
#ifdef TEST_DX12_EXPOSURE
#undef RAYLINK_DX12
#endif

namespace coop_render
{
namespace lens_pass
{
// ACTUAL_HELD

// ACTUAL_RETURN_LIGHTS
}
}

// The start of the main view's CLight_DB::add_light (r2 to r4): a light already collected in this frame is not collected again.
bool add_light(light* L)
{
	ACTUAL_ADD_LIGHT_ONCE
	return true;
}

// CRenderTarget::phase_accumulator: the accumulator is cleared at its first use in a frame.
bool accumulator_cleared(RenderTarget& t)
{
	u32& dwAccumulatorClearMark = t.dwAccumulatorClearMark;
	if (ACTUAL_ACCUMULATOR_MARKED)
		return false;
	dwAccumulatorClearMark = Device.dwFrame;
	return true;
}

struct FakeRenderer
{
	int ViewBase = 2;
	Graph GMBase;
	RenderTarget* Target = nullptr;
	struct
	{
		bool noshadows = false, dx10_msaa = true, dx10_msaa_opt = false;
		unsigned dx10_msaa_samples = 2;
	} o;
	struct { std::vector<light*> v_point, v_spot, v_shadowed; } LP_normal;
	CHOM HOM;
	std::vector<light*> v_all_lights;
	u32 uLastLTRACK = 0;
};

#define CHECK_HELD(expr) \
	do \
	{ \
		if (!(expr)) \
		{ \
			std::printf("held: %s\n", #expr); \
			++failures; \
		} \
	} while (0)

// A lens-only binding renews the shared stamp before the main view runs the due eviction pass.
// At the age boundary it expires too, unless the lens or main view has bound it again.
int check_eviction()
{
	int failures = 0;
	ResourceManager& resources = *dxRenderDeviceRender::Instance().Resources;
	CTexture seen, idle;
	resources.m_textures = {{"seen", &seen}, {"idle", &idle}};
	Device.dwFrame = ps_r__tex_evict_age_frames;
	coop::lens_view::g_drawing = true;
	start_of_render();
	seen.Apply(0);
	coop::lens_view::g_drawing = false;
	start_of_render();
	CHECK_HELD(seen.dwLastUsedFrame == Device.dwFrame && seen.flags.bLoaded && !idle.flags.bLoaded);
	Device.dwFrame += ps_r__tex_evict_age_frames;
	start_of_render();
	CHECK_HELD(!seen.flags.bLoaded);
	resources.m_textures.clear();
	return failures;
}

int check_upkeep()
{
	int failures = 0;
	unsigned in_lens = 0;
	unsigned in_main = 0;
	unsigned due = 0;
	FakeRenderer r;
	ResourceManager& resources = *dxRenderDeviceRender::Instance().Resources;
	for (const u32 frame : {599u, 600u, 1200u, 1201u, 2147483647u, 4294966800u, 4294967294u})
	{
		Device.dwFrame = frame;
		due += frame % 600u == 0 ? 1u : 0u;
		{
			coop_render::lens_pass::Held held(r);
			coop::lens_view::g_drawing = true;
			const unsigned before = resources.upkeeps;
			start_of_render();
			in_lens += resources.upkeeps - before;
			coop::lens_view::g_drawing = false;
		}
		const unsigned before = resources.upkeeps;
		start_of_render();
		in_main += resources.upkeeps - before;
		CHECK_HELD(ps_r__tex_evict_interval == 600);
	}
	if (in_lens != 0 || in_main != due)
	{
		std::printf("upkeep: %u in the lens pass, %u in the main view, %u due\n", in_lens, in_main, due);
		++failures;
	}
	return failures;
}

// At every frame number the lens view collects its light and clears the accumulator, then the main view collects the same light
// and clears the accumulator again.
int check_marks()
{
	int failures = 0;
	for (const u32 frame : {1u, 600u, 4294967295u, 0u})
	{
		Device.dwFrame = frame;
		FakeRenderer r;
		RenderTarget target;
		light lamp;
		r.v_all_lights = {&lamp};
		target.dwAccumulatorClearMark = frame - 7u; // the last frame's
		lamp.frame_render = frame - 9u;
		coop_render::lens_pass::light_inputs().emplace_back(lamp);
		const coop_lens_marks marks = coop_lens_marks::hold(target);
		target.im_noise_time = -1.f;
		target.param_blur = 1.f;
		target.im_noise_shift_w = target.im_noise_shift_h = 0;
		const bool lens_light = add_light(&lamp);
		const bool lens_clear = accumulator_cleared(target);
		coop_render::lens_pass::return_lights();
#ifdef TEST_DX12_EXPOSURE
		CHECK_HELD(target.rt_LUM_pool[0] == 3 && target.rt_LUM_pool[1] == 4);
#endif
		target.f_luminance_adapt = 0.25f;
		std::swap(target.rt_LUM_pool[0], target.rt_LUM_pool[1]);
		marks.give_back(target);
		CHECK_HELD(target.rt_LUM_pool[0] == 1 && target.rt_LUM_pool[1] == 2);
		CHECK_HELD(target.f_luminance_adapt == 0.5f);
		// The main view advances independently. The next lens pass exits before combine.
		std::swap(target.rt_LUM_pool[0], target.rt_LUM_pool[1]);
		const auto next = coop_lens_marks::hold(target);
#ifdef TEST_DX12_EXPOSURE
		CHECK_HELD(target.rt_LUM_pool[0] == 4 && target.rt_LUM_pool[1] == 3);
		CHECK_HELD(target.f_luminance_adapt == 0.25f);
#endif
		next.give_back(target);
		CHECK_HELD(target.rt_LUM_pool[0] == 2 && target.rt_LUM_pool[1] == 1);
#ifdef TEST_DX12_EXPOSURE
		CHECK_HELD(target.rt_LUM_pool[2] == 4 && target.rt_LUM_pool[3] == 3);
#endif
		CHECK_HELD(target.im_noise_time == 3.f && target.param_blur == 0.6f);
		CHECK_HELD(target.im_noise_shift_w == 4 && target.im_noise_shift_h == 5);
		CHECK_HELD(target.dwAccumulatorClearMark == frame - 7u && lamp.frame_render == frame - 9u);
		const bool main_light = add_light(&lamp);
		const bool main_clear = accumulator_cleared(target);
		if (!lens_light || !lens_clear || !main_light || !main_clear)
		{
			std::printf("FAILED frame %u: the lens view collects the light %d, clears %d; the main view collects it %d, "
				"clears %d\n", frame, lens_light, lens_clear, main_light, main_clear);
			++failures;
		}
	}
	return failures;
}

int check_graph()
{
	using namespace coop_render::lens_pass;
	int failures = 0;
	FakeRenderer r;
	RenderTarget target;
	r.Target = &target;
	light lamp, faces[6];
	lamp.flags.bShadow = true;
	lamp.data.source = &lamp;
	lamp.position.value = 12;
	lamp.s_point_msaa[1] = 9;
	lamp.s_spot_msaa[1] = 8;
	r.GMBase.lstLights.push_back(&lamp.data);
	r.v_all_lights.push_back(&lamp);
	for (int i = 0; i < 6; ++i)
	{
		lamp.omnipart[i] = &faces[i];
		r.v_all_lights.push_back(&faces[i]);
	}
	r.GMBase.RGraph.pending = {8};
	for (bool interrupt : {false, true})
	{
		coop::lens_view::g_drawing = true;
		try
		{
			Given<FakeRenderer> snapshot(r);
			Held held(r);
			CHECK_HELD(r.GMBase.RGraph.pending.empty());
			r.GMBase.RGraph.pending.push_back(4);
			r.ViewBase = 4;
			r_ssaDISCARD = 2;
			capture_lights(r);
			CHECK_HELD(r.GMBase.queries == 0 && r.LP_normal.v_shadowed.size() == 6);
			CHECK_HELD(!lamp.vis.pending && faces[1].position.value == 12);
			CHECK_HELD(faces[1].s_point_msaa[1] == 9 && faces[5].s_spot_msaa[1] == 8);
			r.LP_normal.v_shadowed.clear();
			if (interrupt)
				throw 1;
		}
		catch (int) {}
		coop::lens_view::g_drawing = false;
		CHECK_HELD(r.ViewBase == 2 && r_ssaDISCARD == 0 && r.GMBase.RGraph.pending == std::vector<int>{8});
		for (auto* l : r.v_all_lights)
		{
			CHECK_HELD(l->X == 0 && l->m_xform == 0 && l->m_parent_u_frame == 0 && l->distance == 0);
			CHECK_HELD(l->vis.pending && !l->vis.visible && l->omnipart_num == -1 && !l->omipart_parent);
			CHECK_HELD(l->position.value == (l == &lamp ? 12 : 0));
			CHECK_HELD(l == &lamp || (!l->s_point_msaa[1] && !l->s_spot_msaa[1]));
		}
	}
	capture_lights(r);
	CHECK_HELD(r.GMBase.queries == 1);
	return failures;
}

int check_held(BOOL details, float grass, BOOL actor_shadow)
{
	int failures = 0;
	FakeRenderer r;
	light a, b;
	a.vis = 3;
	a.m_moving_frames = 5;
	b.vis = 4;
	b.m_moving_frames = 32;
	r.v_all_lights = {&a, &b};
	r.uLastLTRACK = 9;
	Random.seed = 77;
	psDeviceFlags.set(rsDetails, details);
	ps_ssfx_grass_shadows.x = grass;
	static u32 frame;
	frame = 17;
	ps_actor_shadow_flags.set(RFLAG_ACTOR_SHADOW, actor_shadow);
	{
		coop_render::lens_pass::Held held(r);
		CHECK_HELD(psDeviceFlags.is(rsDetails) == (details != FALSE) && ps_ssfx_grass_shadows.x < 0.f);
		CHECK_HELD(!ps_actor_shadow_flags.test(RFLAG_ACTOR_SHADOW) && !r.HOM.enabled);
		a.vis = b.vis = 0; // the pass's own tests, draws and probes
		a.m_moving_frames = 6;
		b.m_moving_frames = 0; // b moved while the pass drew
		r.uLastLTRACK = 10;
		Random.seed = 78;
		coop::lens_view::motion_store<Fmatrix>().keep(frame);
		frame = 18;
	}
	CHECK_HELD(frame == 17);
	CHECK_HELD(psDeviceFlags.is(rsDetails) == (details != FALSE) && ps_ssfx_grass_shadows.x == grass);
	CHECK_HELD(ps_actor_shadow_flags.test(RFLAG_ACTOR_SHADOW) == actor_shadow && r.HOM.enabled);
	CHECK_HELD(a.vis == 3 && b.vis == 4 && a.m_moving_frames == 5 && b.m_moving_frames == 0);
	CHECK_HELD(r.uLastLTRACK == 9 && Random.seed == 77);
	return failures;
}

int main(int argc, char** argv)
{
	if (argc != 2)
		return 2;
	int failures = 0;
	if (!std::strcmp(argv[1], "eviction"))
		failures = check_eviction();
	else if (!std::strcmp(argv[1], "upkeep"))
		failures = check_upkeep();
	else if (!std::strcmp(argv[1], "marks"))
		failures = check_marks() + check_graph();
	else if (!std::strcmp(argv[1], "held"))
		failures = check_held(TRUE, 0.6f, TRUE) + check_held(FALSE, 0.f, FALSE) + check_held(TRUE, 1.f, FALSE);
	else
		return 2;
	std::printf("%s: %d failure(s)\n", argv[1], failures);
	return failures ? 1 : 0;
}
