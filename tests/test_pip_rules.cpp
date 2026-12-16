#include "test_util.h"

#include "coop_pip_rules.h"
#include "coop_lens_rules.h"

#include <cmath>
#include <cstdint>
#include <cstring>
#include <initializer_list>
#include <limits>
#include <stdexcept>
#include <type_traits>
#include <utility>
#include <vector>

namespace
{
constexpr float kPi = 3.14159265f;

bool near(float a, float b, float tolerance = 1e-4f)
{
	return std::abs(a - b) <= tolerance;
}

coop::pip::Optic optic_4x32()
{
	return {1.f, 4.f, 32.f, 80.f};
}
} // namespace

TEST(pip_magnification_narrows_the_view_by_the_tangent)
{
	using coop::pip::fov_for_magnification;
	CHECK(near(fov_for_magnification(90.f, 1.f), 90.f));
	// tan(45 deg) / 2 = 0.5, twice its arc tangent in degrees
	CHECK(near(fov_for_magnification(90.f, 2.f), 2.f * std::atan(0.5f) * 180.f / kPi));
	CHECK(fov_for_magnification(67.5f, 8.f) < fov_for_magnification(67.5f, 4.f));
	// a narrow view is close to the plain ratio
	CHECK(near(fov_for_magnification(10.f, 4.f), 2.5f, 0.01f));
}

TEST(pip_magnification_refuses_what_is_not_a_magnification)
{
	using coop::pip::fov_for_magnification;
	const float nan = std::numeric_limits<float>::quiet_NaN();
	CHECK(near(fov_for_magnification(75.f, 0.5f), 75.f));
	CHECK(near(fov_for_magnification(75.f, nan), 75.f));
	CHECK(near(fov_for_magnification(75.f, 1e9f), coop::pip::kMinFovDeg));
	CHECK(near(fov_for_magnification(nan, 4.f), fov_for_magnification(coop::pip::kMaxFovDeg, 4.f)));
}

TEST(pip_look_scale_follows_the_lens_image)
{
	using namespace coop::pip;
	CHECK(near(look_scale(75.f, 75.f, 1.f), 1.f));
	CHECK(near(look_scale(75.f, 75.f, 2.f), 2.f));
	CHECK(near(look_scale(75.f, fov_for_magnification(75.f, 4.f), 1.f), 0.25f));
	CHECK(near(look_scale(75.f, fov_for_magnification(75.f, 4.f), 2.f), 0.5f));
	const float nan = std::numeric_limits<float>::quiet_NaN();
	CHECK(near(look_scale(nan, 10.f, 1.f), 1.f));
	CHECK(near(look_scale(75.f, nan, 1.f), 1.f));
	CHECK(near(look_scale(75.f, 10.f, nan), 1.f));
	CHECK(near(look_scale(75.f, 10.f, -1.f), 1.f));
}

TEST(pip_approach_is_the_same_at_any_frame_rate)
{
	using coop::pip::approach;
	CHECK(near(approach(1.f, 5.f, 0.f, 0.016f), 5.f));
	CHECK(near(approach(1.f, 5.f, 12.f, 0.f), 1.f));
	const float once = approach(1.f, 5.f, 12.f, 0.05f);
	const float twice = approach(approach(1.f, 5.f, 12.f, 0.025f), 5.f, 12.f, 0.025f);
	CHECK(near(once, twice));
	CHECK(once > 1.f && once < 5.f);
	CHECK(near(approach(std::numeric_limits<float>::quiet_NaN(), 5.f, 12.f, 0.05f), 5.f));
	CHECK(near(approach(1.f, 5.f, 12.f, std::numeric_limits<float>::infinity()), 5.f));
}

TEST(pip_magnification_steps_evenly_in_ratio)
{
	using coop::pip::step_magnification;
	// half way in ratio: 2 to 8 passes 4
	const float half = std::log(2.f);
	CHECK(near(step_magnification(2.f, 8.f, half, 1.f), 4.f, 1e-3f));
	CHECK(near(step_magnification(8.f, 2.f, half, 1.f), 4.f, 1e-3f));
	CHECK(near(step_magnification(1.f, 4.f, 12.f, 10.f), 4.f, 1e-3f));
	CHECK(near(step_magnification(0.f, 4.f, 12.f, 10.f), 4.f, 1e-3f));
}

TEST(pip_optic_is_checked_before_it_is_kept)
{
	using namespace coop::pip;
	CHECK(valid(optic_4x32()));
	CHECK(valid(Optic{6.f, 6.f, 42.f, 90.f}));
	CHECK(!valid(Optic{4.f, 2.f, 32.f, 80.f}));
	CHECK(!valid(Optic{0.5f, 2.f, 32.f, 80.f}));
	CHECK(!valid(Optic{1.f, kMaxMagnification * 2.f, 32.f, 80.f}));
	CHECK(!valid(Optic{1.f, 4.f, 0.f, 80.f}));
	CHECK(!valid(Optic{1.f, 4.f, 32.f, 1.f}));
	CHECK(!valid(Optic{1.f, std::numeric_limits<float>::quiet_NaN(), 32.f, 80.f}));
	CHECK(near(clamp_magnification(optic_4x32(), 9.f), 4.f));
	CHECK(near(clamp_magnification(optic_4x32(), 0.2f), 1.f));
	CHECK(near(clamp_magnification(optic_4x32(), 2.5f), 2.5f));
	CHECK(near(clamp_magnification(optic_4x32(), std::numeric_limits<float>::quiet_NaN()), 1.f));
}

TEST(pip_circle_overlap_is_the_shared_area_of_the_smaller_circle)
{
	using coop::pip::circle_overlap;
	CHECK(near(circle_overlap(2.f, 4.f, 0.f), 1.f));
	CHECK(near(circle_overlap(2.f, 4.f, 2.f), 1.f));
	CHECK(near(circle_overlap(2.f, 4.f, 6.f), 0.f));
	CHECK(near(circle_overlap(2.f, 4.f, 9.f), 0.f));
	// two equal circles one radius apart share (2 pi / 3 - sqrt(3) / 2) / pi of each
	CHECK(near(circle_overlap(1.f, 1.f, 1.f), (2.f * kPi / 3.f - std::sqrt(3.f) / 2.f) / kPi));
	CHECK(circle_overlap(2.f, 4.f, 3.f) > circle_overlap(2.f, 4.f, 4.f));
	CHECK(near(circle_overlap(0.f, 4.f, 1.f), 0.f));
}

TEST(pip_eye_box_darkens_as_the_eye_leaves_the_exit_pupil)
{
	using namespace coop::pip;
	const Optic o = optic_4x32();
	const EyeBox centred = eye_box(o, 4.f, 0.f, 0.f);
	CHECK(near(centred.exit_pupil_mm, 8.f));
	CHECK(near(centred.shadow, 0.f));
	CHECK(near(centred.dir_x, 0.f) && near(centred.dir_y, 0.f));

	const EyeBox right = eye_box(o, 4.f, 3.f, 0.f);
	CHECK(right.shadow > 0.f && right.shadow < 1.f);
	CHECK(near(right.dir_x, 1.f) && near(right.dir_y, 0.f));

	const EyeBox out = eye_box(o, 4.f, 0.f, -20.f);
	CHECK(near(out.shadow, 1.f));
	CHECK(near(out.dir_y, -1.f));

	// a higher magnification has a smaller exit pupil and darkens sooner
	CHECK(eye_box(o, 4.f, 2.5f, 0.f).shadow < eye_box(Optic{1.f, 16.f, 32.f, 80.f}, 16.f, 2.5f, 0.f).shadow);
}

TEST(pip_eye_offset_follows_a_change_of_aim_not_a_steady_one)
{
	using namespace coop::pip;
	const Drift steady{0.01f, 0.f};
	Drift base{0.f, 0.f};
	// a jump shows at once
	const Drift first = eye_offset_mm(base, steady, 80.f);
	CHECK(near(first.x, 0.8f) && near(first.y, 0.f));
	// held long enough, the baseline takes it and the offset goes
	for (int i = 0; i < 600; ++i)
		base = follow(base, steady, kDriftRate, 0.016f);
	const Drift later = eye_offset_mm(base, steady, 80.f);
	CHECK(near(later.x, 0.f, 1e-3f));
}

TEST(pip_section_magnification_is_one_number_or_a_range)
{
	using coop::pip::parse_magnification;
	float lo = 0.f;
	float hi = 0.f;
	CHECK(parse_magnification("4", lo, hi));
	CHECK(near(lo, 4.f) && near(hi, 4.f));
	CHECK(parse_magnification(" 1.5 , 6 ", lo, hi));
	CHECK(near(lo, 1.5f) && near(hi, 6.f));
	lo = hi = -1.f;
	CHECK(!parse_magnification(nullptr, lo, hi));
	CHECK(!parse_magnification("", lo, hi));
	CHECK(!parse_magnification("x4", lo, hi));
	CHECK(!parse_magnification("4,", lo, hi));
	CHECK(!parse_magnification("4 6", lo, hi));
	CHECK(!parse_magnification("4, 6, 8", lo, hi));
	CHECK(near(lo, -1.f) && near(hi, -1.f));
}

TEST(pip_projection_narrows_by_the_ratio_of_half_angle_tangents)
{
	using namespace coop::pip;
	CHECK(near(projection_scale(75.f, 75.f), 1.f));
	CHECK(near(projection_scale(75.f, fov_for_magnification(75.f, 4.f)), 4.f, 1e-3f));
	// the look follows the inverse of the narrowing
	CHECK(near(look_scale(75.f, fov_for_magnification(75.f, 6.f), 1.f) * projection_scale(75.f, fov_for_magnification(75.f, 6.f)), 1.f, 1e-3f));
	const float nan = std::numeric_limits<float>::quiet_NaN();
	CHECK(near(projection_scale(nan, 10.f), 1.f));
	CHECK(near(projection_scale(75.f, 0.f), 1.f));
	CHECK(near(projection_scale(75.f, 200.f), 1.f));
}

TEST(pip_lens_pass_replaces_frame_alternation_only_where_the_renderer_draws_it)
{
	using coop::lens_view::second_view_frame;
	// the lens pass itself is a second-view frame
	CHECK(second_view_frame(true, false, false, false, 1, 2));
	// stock: an active second view takes every other frame
	CHECK(second_view_frame(false, true, false, false, 4, 2));
	CHECK(!second_view_frame(false, true, false, false, 5, 2));
	CHECK(!second_view_frame(false, false, false, false, 4, 2));
	// asked and drawn by the renderer: no frame alternates
	CHECK(!second_view_frame(false, true, true, true, 4, 2));
	// asked, but this renderer has no lens pass: the stock alternation stays
	CHECK(second_view_frame(false, true, true, false, 4, 2));
	CHECK(!second_view_frame(false, true, true, false, 5, 2));
	// no delay is no alternation
	CHECK(!second_view_frame(false, true, false, false, 4, 0));
}

TEST(pip_main_frames_stay_continuous_only_where_the_lens_pass_replaces_alternation)
{
	using coop::lens_view::frames_alternate;
	CHECK(!frames_alternate(false, false, false));
	CHECK(frames_alternate(true, false, false));
	CHECK(frames_alternate(true, true, false)); // no lens pass in this renderer: stock
	CHECK(frames_alternate(true, false, true)); // nothing asked: stock
	CHECK(!frames_alternate(true, true, true));
}

TEST(pip_optic_follows_the_weapon_not_a_reused_id)
{
	using coop::pip::optic_belongs;
	CHECK(optic_belongs(12, "wpn_ak74_scope", 12, "wpn_ak74_scope"));
	CHECK(optic_belongs(12, "", 12, "wpn_ak74_scope")); // a script's optic: the section binds at its first frame
	CHECK(!optic_belongs(12, "wpn_ak74_scope", 12, "wpn_pm")); // the id now names another object
	CHECK(!optic_belongs(12, "wpn_ak74_scope", 13, "wpn_ak74_scope"));
	CHECK(!optic_belongs(12, "wpn_ak74_scope", 12, nullptr));
}

TEST(pip_stock_zoom_angle_is_the_angle_the_stock_zoom_gave_the_main_camera)
{
	using coop::pip::stock_zoom_fov;
	// a scope: its zoom factor times 0.75
	CHECK(near(stock_zoom_fov(55.f, 20.f, 1.25f), 15.f));
	CHECK(near(stock_zoom_fov(75.f, 20.f, 1.25f), 15.f)); // the base angle does not change a scope's zoom
	// iron sights (factor 0): the half-angle tangent shrinks by the ironsights factor
	const double half = 55.0 * 0.5 * 3.14159265358979 / 180.0;
	const float irons = float(std::atan(std::tan(half) / 1.25) / (0.5 * 3.14159265358979 / 180.0));
	CHECK(near(stock_zoom_fov(55.f, 0.f, 1.25f), irons, 1e-3f));
	CHECK(stock_zoom_fov(55.f, 0.f, 1.25f) < 55.f);
}

TEST(pip_stock_look_keeps_the_stock_zoomed_ratio)
{
	using coop::pip::stock_look_scale;
	const float nan = std::numeric_limits<float>::quiet_NaN();
	// stock: the look scaled by camera / g_fov with the camera at the zoomed angle; now the camera keeps 75 degrees and the
	// lens factor gives back 15 / 75
	CHECK(near((75.f / 75.f) * stock_look_scale(75.f, 15.f), 15.f / 75.f));
	// while the camera still eases toward its angle the product stays the stock ratio
	CHECK(near((60.f / 75.f) * stock_look_scale(60.f, 15.f), 15.f / 75.f));
	CHECK(near(stock_look_scale(nan, 15.f), 1.f));
	CHECK(near(stock_look_scale(75.f, nan), 1.f));
	CHECK(near(stock_look_scale(75.f, 0.f), 1.f));
	CHECK(near(stock_look_scale(0.f, 15.f), 1.f));
}

TEST(pip_scene_markers_only_follow_a_magnified_scene_and_expire)
{
	using namespace coop::lens_view;
	Markers marks;
	CHECK(!marks.add({0, 0, 1, 0, 1}));
	CHECK(!marks.add({0, 0, std::numeric_limits<float>::infinity(), 1, 1}));
	for (uint32_t i = 0; i < Markers::limit; ++i)
	{
		CHECK(marks.add({float(i), 0, 1, 1, 1}));
	}
	CHECK(!marks.add({0, 0, 1, 1, 1}));
	Markers drawn;
	drawn.take(marks);
	CHECK(marks.count == 0 && drawn.count == Markers::limit);
	CHECK(drawn.items[1].x == 1);
	drawn.take(marks);
	CHECK(drawn.count == 0);
	CHECK(!scene_markers({}, false));
	CHECK(scene_markers({}, true));
	CHECK(scene_markers({true, 50, false}, false));
	CHECK(scene_markers({true, 50, true}, false));
}

TEST(pip_scope_lens_materials_see_the_lens_view_only_after_it_was_drawn)
{
	using coop::lens_view::redirect_scene;
	CHECK(redirect_scene(false, coop::lens_view::Capture{true, 41}, 41, true));
	// inside the lens pass its own scene colour is generic_temp already
	CHECK(!redirect_scene(true, coop::lens_view::Capture{true, 41}, 41, true));
	CHECK(!redirect_scene(false, coop::lens_view::Capture{true, 40}, 41, true)); // the capture of an earlier frame
	CHECK(!redirect_scene(false, coop::lens_view::Capture{true, 41}, 41, false)); // no scope lens to draw
	CHECK(!redirect_scene(false, coop::lens_view::Capture{}, 0, true));
}

TEST(pip_scope_lens_materials_see_nothing_before_the_first_lens_view_even_at_the_last_frame_number)
{
	using coop::lens_view::redirect_scene;
	// the frame counter takes every value, its last one too: no capture is no capture at any frame
	CHECK(!redirect_scene(false, coop::lens_view::Capture{}, 0xFFFFFFFFu, true));
	CHECK(!redirect_scene(false, coop::lens_view::Capture{}, 0, true));
	CHECK(redirect_scene(false, coop::lens_view::Capture{true, 0xFFFFFFFFu}, 0xFFFFFFFFu, true));
	CHECK(!redirect_scene(false, coop::lens_view::Capture{true, 0xFFFFFFFFu}, 0, true)); // the counter wrapped: an old capture
}

TEST(pip_lens_bodies_answer_only_from_the_list_readied_after_the_lens_dsgraph)
{
	using coop::lens_view::LensBodies;
	static_assert(std::is_same_v<decltype(&LensBodies::drew), bool (LensBodies::*)(const void*) const>,
		"drew is a question: it changes nothing");
	LensBodies bodies;
	int a = 0, b = 0, c = 0;
	CHECK(!bodies.drew(&a)); // before the lens view's dsgraph
	bodies.add(&b);
	bodies.add(&a);
	bodies.add(&a); // the body entered the graph twice
	CHECK(!bodies.drew(&a) && !bodies.drew(&b)); // collected, not readied: no answer from a list in the making
	bodies.ready();
	const LensBodies& asked = bodies;
	CHECK(asked.drew(&a) && asked.drew(&b) && !asked.drew(&c));
	CHECK(asked.drew(&a) && asked.drew(&b) && !asked.drew(&c)); // asking again answers the same
	bodies.add(&c); // added after ready: no answer until the list is readied again
	CHECK(!bodies.drew(&a) && !bodies.drew(&c));
	bodies.ready();
	CHECK(bodies.drew(&a) && bodies.drew(&b) && bodies.drew(&c));
	bodies.clear(); // the pass ends: the next starts empty
	CHECK(!bodies.drew(&a));
	bodies.ready();
	CHECK(!bodies.drew(&a) && !bodies.drew(&b) && !bodies.drew(&c));
}

TEST(pip_lens_bodies_hold_many_bodies_each_once)
{
	using coop::lens_view::LensBodies;
	LensBodies bodies;
	std::vector<int> drawn(5000), not_drawn(5000);
	for (int round = 0; round < 3; ++round) // each body met three times while the dsgraph is built
		for (size_t i = drawn.size(); i-- > 0;)
			bodies.add(&drawn[i]);
	bodies.ready();
	bool all = true;
	for (size_t i = 0; i < drawn.size(); ++i)
		all = all && bodies.drew(&drawn[i]) && !bodies.drew(&not_drawn[i]);
	CHECK(all);
}

TEST(pip_lens_kept_gives_each_body_back_byte_for_byte_after_a_throw)
{
	using coop::lens_view::LensKept;
	struct Matrix
	{
		float m[16];
	};
	struct Skin
	{
		uint32_t frame;
		Matrix last, now;
	};
	std::vector<Skin> skins(128);
	for (uint32_t i = 0; i < skins.size(); ++i)
		skins[i] = {i, {{float(i)}}, {{float(i + 1)}}};
	const auto before = skins;
	LensKept<Matrix>::Store store;
	try
	{
		LensKept<Matrix> kept(store);
		for (Skin& skin : skins)
		{
			store.keep(skin.frame);
			store.keep(skin.last);
			store.keep(skin.now);
			skin.last = skin.now;
			skin.now.m[3] = 9.f;
			skin.frame = 256;
		}
		for (const Skin& skin : skins)
			CHECK(skin.frame == 256 && skin.now.m[3] == 9.f);
		throw 1;
	}
	catch (int)
	{
	}
	CHECK(std::memcmp(skins.data(), before.data(), skins.size() * sizeof(Skin)) == 0);
	skins[0].frame = 257;
	{
		LensKept<Matrix> next(store);
	}
	CHECK(skins[0].frame == 257);
	CHECK(store.frames.empty() && store.matrices.empty());
}

TEST(pip_lens_pass_gives_back_frame_marks_that_are_not_this_frames_at_any_frame_number)
{
	using coop::lens_view::not_this_frame;
	for (const uint32_t frame : {0u, 1u, 600u, 0x7FFFFFFFu, 0xFFFFFFFFu})
	{
		CHECK(not_this_frame(frame) != frame);
	}
}

TEST(pip_scope_lens_materials_read_the_lens_angle_only_inside_the_redirect)
{
	using coop::lens_view::material_fov;
	CHECK(near(material_fov(true, 75.f, 15.f), 15.f));
	CHECK(near(material_fov(false, 75.f, 15.f), 75.f));
}

TEST(pip_lens_is_on_by_default_and_on_only_where_the_renderer_draws_it)
{
	using namespace coop::lens_view;
	CHECK(lens_pass_on(true, kPipLensDefault)); // the default draws the lenses that lead the zoom inside the frame
	CHECK(!lens_pass_on(true, 0)); // pip_lens 0 keeps the whole stock path
	CHECK(lens_pass_on(true, 1));
	CHECK(!lens_pass_on(false, 1)); // a renderer without the pass
	// pip_lens 0 keeps the second view's stock alternation
	CHECK(frames_alternate(true, true, lens_pass_on(true, 0)));
	CHECK(second_view_frame(false, true, true, lens_pass_on(true, 0), 4, 2));
	CHECK(!second_view_frame(false, true, true, lens_pass_on(true, 0), 5, 2));
}

namespace
{
constexpr float kFov = 80.f; // g_fov

// The renderer's steps for draw_lens: each call is counted; render() records the camera and the held state it ran under.
struct FakePass
{
	bool up = true;
	float camera_fov = kFov; // Device.fFOV, the main camera's angle
	bool drawing = false; // coop::lens_view::drawing()
	unsigned held = 0; // live Held objects
	unsigned joins = 0;
	unsigned renders = 0;
	unsigned main_views = 0;
	float rendered_fov = 0.f;
	bool rendered_held = false;

	class Held
	{
		FakePass& pass;
		float main;

	public:
		Held(FakePass& p, float fov) : pass(p), main(p.camera_fov)
		{
			pass.camera_fov = fov;
			pass.drawing = true;
			++pass.held;
		}
		~Held()
		{
			pass.camera_fov = main;
			pass.drawing = false;
			--pass.held;
		}
		Held(const Held&) = delete;
		Held& operator=(const Held&) = delete;
	};

	bool scene_up() const { return up; }
	void join() { ++joins; }
	Held hold(float fov) { return Held(*this, fov); }
	void render()
	{
		++renders;
		rendered_fov = camera_fov;
		rendered_held = drawing && held == 1;
	}
	void main_view() { ++main_views; }
};

// What a frame reads of the weapon in the hands (CWeapon): scope_lense_fov (0: no second view), the zoom factor the wheel sets,
// whether the sight is up (zoom rotation past 0.05) and whether the player zooms. The two come apart while the weapon turns into
// and out of its aim. scope: the zoom is an attached scope's (IsScopeAttached); magnifying: the main view drew a scope-lens
// material that magnifies the frame behind it in the last frame (the renderer's fact, magnifying_lens).
struct Weapon
{
	float lense_fov = 0.f;
	float zoom_factor = 0.f;
	bool aimed = false;
	bool zoomed = false;
	bool scope = false;
	bool magnifying = false;
};

Weapon held(float lense_fov, float zoom_factor, bool aimed, bool zoomed)
{
	Weapon w;
	w.lense_fov = lense_fov;
	w.zoom_factor = zoom_factor;
	w.aimed = aimed;
	w.zoomed = zoomed;
	return w;
}

Weapon aimed(float lense_fov, float zoom_factor)
{
	return held(lense_fov, zoom_factor, true, true);
}

// The sights of the scenarios, as GAMMA's sections give them.
const Weapon kPka = aimed(13.f, 0.f); // w_ak74m_n_pka: the stock second view, scope_lense_fov 13
Weapon scoped(float zoom_factor, bool magnifying)
{
	Weapon w = aimed(0.f, zoom_factor);
	w.scope = true;
	w.magnifying = magnifying;
	return w;
}

const Weapon k3dss = scoped(30.f, true); // a 3D shader scope: its lens magnifies the frame, no second view
const Weapon kReflex = scoped(40.f, false); // a reflex sight: a scope-lens reticle that samples nothing behind it
const Weapon kIronSights = aimed(0.f, 0.f);
Weapon see_through_irons()
{
	Weapon w = kIronSights;
	w.magnifying = true; // whatever the renderer says of a see-through material, iron sights are no scope
	return w;
}

// Device frames as the engine runs them, one step a frame:
// - the game's request: coop::pip::frame (second_view_lens, or scope_lens_view at the stock zoom's angle, with what it reads of
//   CWeapon; stock_frame);
// - the camera: CCameraManager::ApplyDevice gives a frame the stock second view takes (IsSVPFrame: second_view_frame) the angle
//   hud_params.y (scope_lense_fov) and marks it isCamReady;
// - the render: CRender::Render runs lens_pass::draw (draw_lens) first, then the scene;
// - the show: dxRenderDeviceRender::End presents a frame that is neither IsSVPFrame() nor isCamReady.
struct Frames
{
	int pip_lens = coop::lens_view::kPipLensDefault;
	uint32_t frame = 1;
	unsigned scenes = 0;
	unsigned shown = 0;
	unsigned svp_frames = 0;
	coop::lens_view::LensAsk game;
	float lens_fov = 0.f; // the angle the lens image was drawn at this frame (0: none)
	FakePass pass;

	void step(const Weapon& w)
	{
		using namespace coop::lens_view;
		const bool renderer_draws = lens_pass_on(true, pip_lens);
		const bool second_view = w.lense_fov > 0.005f; // CWeapon::IsSecondVPZoomPresent
		// coop::pip::frame reads no weapon without the lens pass
		if (!renderer_draws)
			game = LensAsk{};
		else if (second_view)
			game = second_view_lens(second_view, w.aimed, w.zoomed, w.lense_fov);
		else
			game = scope_lens_view(w.scope, w.magnifying, false, w.aimed, w.zoomed, coop::pip::stock_zoom_fov(kFov, w.zoom_factor, 1.f));
		const bool svp_active = second_view && w.aimed; // CWeapon::UpdateSecondVP
		const bool svp_frame = second_view_frame(false, svp_active, game.ask.wanted, renderer_draws, frame, 2);
		const bool cam_ready = svp_frame;
		lens_fov = svp_frame ? w.lense_fov : 0.f;
		const unsigned before = pass.renders;
		draw_lens(pass, game.ask);
		if (pass.renders != before)
			lens_fov = pass.rendered_fov;
		scenes += 1 + (pass.renders - before);
		svp_frames += svp_frame ? 1 : 0;
		if (!second_view_frame(false, svp_active, game.ask.wanted, renderer_draws, frame, 2) && !cam_ready)
			++shown;
		++frame;
	}

	void run(const Weapon& w, unsigned n)
	{
		for (unsigned i = 0; i < n; ++i)
			step(w);
	}

	double scenes_per_shown() const { return shown ? double(scenes) / double(shown) : 0.0; }
};

Frames frames(int pip_lens, const Weapon& w, unsigned n)
{
	Frames f;
	f.pip_lens = pip_lens;
	f.run(w, n);
	return f;
}
} // namespace

TEST(pip_lens_pass_draws_once_under_the_held_lens_camera)
{
	using coop::lens_view::draw_lens;
	FakePass pass;
	CHECK(draw_lens(pass, {true, 13.f, false}));
	CHECK(pass.joins == 1 && pass.renders == 1 && pass.main_views == 1);
	CHECK(near(pass.rendered_fov, 13.f));
	CHECK(pass.rendered_held); // the camera, drawing() and the main view's state are held across the scene draw
	CHECK(near(pass.camera_fov, kFov) && !pass.drawing && pass.held == 0); // and given back after it
	FakePass idle;
	CHECK(!draw_lens(idle, {}));
	CHECK(idle.joins == 0 && idle.renders == 0 && idle.main_views == 0);
	FakePass menu;
	menu.up = false;
	CHECK(!draw_lens(menu, {true, 13.f, false}));
	CHECK(menu.joins == 0 && menu.renders == 0);
}

TEST(pip_a_3d_scope_draws_its_lens_view_at_the_stock_zoom_angle_under_pip_lens_1)
{
	using namespace coop::lens_view;
	// pip_lens 0: the stock zoom, one scene for each shown frame
	const Frames stock = frames(0, k3dss, 120);
	CHECK(stock.pass.renders == 0 && stock.scenes_per_shown() == 1.0);
	CHECK(!stock.game.ask.wanted && !stock.game.leads);
	// pip_lens 1: the lens view at the angle the stock zoom gives the main camera (30 * 0.75), and the scope-lens materials
	// sample it: the material sees the image and the angle it saw in the stock zoom, the main camera keeps g_fov
	const Frames lens = frames(1, k3dss, 120);
	CHECK(lens.pass.renders == 120 && lens.scenes_per_shown() == 2.0);
	CHECK(lens.game.ask.wanted && lens.game.leads && lens.game.ask.scope_lenses);
	CHECK(near(lens.lens_fov, 22.5f) && near(lens.game.ask.fov_deg, 22.5f));
	CHECK(capture_scene(true, lens.game.ask)); // its pass takes its scene colour for the materials
	CHECK(redirect_scene(false, Capture{true, 9}, 9, true)); // the main view binds it for generic_temp
	CHECK(near(material_fov(true, kFov, lens.game.ask.fov_deg), 22.5f)); // and reports its angle
}

TEST(pip_a_3d_scope_asks_only_while_aimed_and_zoomed)
{
	using coop::lens_view::scope_lens_view;
	const auto up = scope_lens_view(true, true, false, true, true, 22.5f);
	CHECK(up.ask.wanted && up.leads && up.ask.scope_lenses && near(up.ask.fov_deg, 22.5f));
	// the weapon turning into its aim before the zoom, the zoom on while the weapon is still at the hip, the hip
	for (const auto& [aimed, zoomed] : {std::pair{true, false}, std::pair{false, true}, std::pair{false, false}})
	{
		const auto lens = scope_lens_view(true, true, false, aimed, zoomed, 22.5f);
		CHECK(!lens.ask.wanted && !lens.leads);
	}
	Frames hip;
	hip.pip_lens = 1;
	Weapon w = k3dss;
	w.zoomed = false;
	hip.run(w, 4);
	CHECK(hip.pass.renders == 0 && hip.scenes_per_shown() == 1.0);
}

TEST(pip_see_through_sights_reflex_reticles_and_2d_overlays_keep_the_stock_zoom)
{
	using coop::lens_view::scope_lens_view;
	// iron sights (no scope) with a see-through material, a scope whose scope-lens material does not magnify the frame (a reflex
	// reticle, a see-through housing without the angle), a 2D overlay, an angle the lens camera cannot take
	CHECK(!scope_lens_view(false, true, false, true, true, 50.f).ask.wanted);
	CHECK(!scope_lens_view(true, false, false, true, true, 30.f).ask.wanted);
	CHECK(!scope_lens_view(true, true, true, true, true, 30.f).ask.wanted);
	const float nan = std::numeric_limits<float>::quiet_NaN();
	for (const float fov : {0.05f, 171.f, nan})
		CHECK(!scope_lens_view(true, true, false, true, true, fov).ask.wanted);
	for (const Weapon& w : {kReflex, kIronSights, see_through_irons()})
	{
		const Frames f = frames(1, w, 60);
		CHECK(f.pass.renders == 0 && f.scenes_per_shown() == 1.0);
		CHECK(!f.game.ask.wanted && !f.game.leads);
	}
}

TEST(pip_the_magnifying_lens_fact_holds_for_the_next_frame_only)
{
	using namespace coop::lens_view;
	CHECK(!lens_drawn_lately(Capture{}, 0));
	CHECK(lens_drawn_lately(Capture{true, 41}, 41));
	CHECK(lens_drawn_lately(Capture{true, 41}, 42)); // the game reads the main view of the frame before
	CHECK(!lens_drawn_lately(Capture{true, 41}, 43)); // a frame without the main view's scope-lens draw: stale
	CHECK(lens_drawn_lately(Capture{true, 0xFFFFFFFFu}, 0)); // across the wrap of the frame counter
	CHECK(!lens_drawn_lately(Capture{true, 5}, 4));
}

TEST(pip_iron_sights_draw_one_scene_a_frame_in_both_settings)
{
	for (int pip_lens = 0; pip_lens <= 1; ++pip_lens)
	{
		const Frames f = frames(pip_lens, kIronSights, 120);
		CHECK(f.pass.renders == 0);
		CHECK(f.scenes_per_shown() == 1.0);
		CHECK(!f.game.ask.wanted && !f.game.leads);
	}
}

TEST(pip_the_second_view_draws_two_scenes_a_shown_frame_in_both_settings)
{
	// pip_lens 0: the stock second view takes every other frame, which is not shown
	const Frames stock = frames(0, kPka, 120);
	CHECK(stock.pass.renders == 0 && stock.svp_frames == 60 && stock.shown == 60);
	CHECK(stock.scenes_per_shown() == 2.0);
	// pip_lens 1: the lens pass draws it inside every shown frame
	const Frames lens = frames(1, kPka, 120);
	CHECK(lens.pass.renders == 120 && lens.svp_frames == 0 && lens.shown == 120);
	CHECK(lens.scenes_per_shown() == 2.0);
}

TEST(pip_lens_0_draws_the_second_view_at_its_own_angle_without_the_lens_pass)
{
	// pip_lens 0: the stock second view's frames take scope_lense_fov (hud_params.y), and nothing of the lens path runs
	Frames f;
	f.pip_lens = 0;
	for (int i = 0; i < 4; ++i)
	{
		f.step(kPka);
		CHECK(f.pass.renders == 0 && f.pass.joins == 0);
		CHECK(!f.game.ask.wanted && !f.game.leads);
		CHECK(f.lens_fov == 0.f || near(f.lens_fov, 13.f));
	}
	CHECK(f.svp_frames == 2);
}

TEST(pip_second_view_lens_takes_the_stock_angle_from_its_first_frame)
{
	using coop::pip::projection_scale;
	// the stock second view's frame is drawn at scope_lense_fov degrees: w_ak74m_n_pka 13, w_aug_a1_bas 22,
	// w_scar_siber_m2_custom 4.7; the magnification against the eye's own view
	const float lense_fovs[] = {13.f, 22.f, 4.7f};
	const float magnifications[] = {7.36f, 4.32f, 20.45f};
	for (int i = 0; i < 3; ++i)
	{
		Frames f;
		f.pip_lens = 1;
		f.step(aimed(lense_fovs[i], 0.f));
		CHECK(near(f.lens_fov, lense_fovs[i]));
		CHECK(near(projection_scale(kFov, f.lens_fov), magnifications[i], 0.01f * magnifications[i]));
		CHECK(f.game.leads);
	}
	// out of the aim and back in: the first frame back has the angle again
	Frames again;
	again.pip_lens = 1;
	again.run(kPka, 10);
	again.run(held(13.f, 0.f, false, false), 10);
	CHECK(again.pass.renders == 10 && !again.game.ask.wanted && !again.game.leads);
	again.step(kPka);
	CHECK(again.pass.renders == 11 && near(again.lens_fov, 13.f));
	// pip_lens 0 and then 1 during the aim: the stock frames and the first lens frame are at the same angle
	Frames toggled;
	toggled.pip_lens = 0;
	toggled.run(kPka, 4);
	CHECK(toggled.pass.renders == 0 && !toggled.game.leads);
	toggled.pip_lens = 1;
	toggled.step(kPka);
	CHECK(toggled.pass.renders == 1 && near(toggled.lens_fov, 13.f) && toggled.game.leads);
	// and back to 0: the stock second view's frames again, nothing leads
	toggled.pip_lens = 0;
	const unsigned svp_frames = toggled.svp_frames;
	toggled.run(kPka, 2);
	CHECK(toggled.pass.renders == 1 && !toggled.game.leads && toggled.svp_frames == svp_frames + 1);
}

TEST(pip_second_view_lens_keeps_its_angle_through_the_zoom_steps)
{
	// a second view with a variable zoom: the wheel changes the zoom factor (the stock main camera's angle); the stock second
	// view stays at scope_lense_fov (hud_params.y)
	Frames f;
	f.pip_lens = 1;
	for (const float zoom : {60.f, 45.f, 30.f, 45.f})
	{
		f.step(aimed(13.f, zoom));
		CHECK(near(f.lens_fov, 13.f));
		CHECK(f.game.leads);
	}
}

TEST(pip_second_view_lens_asks_while_aimed_and_leads_while_zoomed)
{
	using coop::lens_view::second_view_lens;
	// the weapon turns into its aim before the zoom is on, and out of it after the zoom is off
	const auto turning_in = second_view_lens(true, true, false, 13.f);
	CHECK(turning_in.ask.wanted && !turning_in.leads);
	const auto turning_out = second_view_lens(true, false, true, 13.f);
	CHECK(!turning_out.ask.wanted && turning_out.leads);
	const auto up = second_view_lens(true, true, true, 13.f);
	CHECK(up.ask.wanted && up.leads && near(up.ask.fov_deg, 13.f));
	const auto down = second_view_lens(true, false, false, 13.f);
	CHECK(!down.ask.wanted && !down.leads);
	// through the frames: the lens is drawn on the turning-in frame and not on the turning-out one
	Frames in;
	in.pip_lens = 1;
	in.step(held(13.f, 0.f, true, false));
	CHECK(in.pass.renders == 1 && !in.game.leads);
	Frames out;
	out.pip_lens = 1;
	out.step(held(13.f, 0.f, false, true));
	CHECK(out.pass.renders == 0 && out.game.leads);
}

TEST(pip_second_view_lens_takes_only_an_angle_the_lens_camera_can_take)
{
	using coop::lens_view::second_view_lens;
	using coop::pip::kMaxFovDeg;
	using coop::pip::kMinFovDeg;
	using coop::pip::projection_scale;
	CHECK(second_view_lens(true, true, true, kMinFovDeg).ask.wanted);
	CHECK(projection_scale(kFov, kMinFovDeg) > 1.f);
	CHECK(second_view_lens(true, true, true, kMaxFovDeg).ask.wanted);
	// the stock path takes any scope_lense_fov above 0.005; below 0.1 or above 170 the projection would stay the main one, so the
	// stock second view keeps such a scope
	const float nan = std::numeric_limits<float>::quiet_NaN();
	for (const float fov : {0.05f, 0.09f, 171.f, nan})
	{
		const auto lens = second_view_lens(true, true, true, fov);
		CHECK(!lens.ask.wanted && !lens.leads);
	}
	const Frames f = frames(1, aimed(0.05f, 0.f), 4);
	CHECK(f.pass.renders == 0 && f.svp_frames == 2);
}

TEST(pip_scope_lens_materials_of_a_second_view_scope_keep_the_main_frame)
{
	using namespace coop::lens_view;
	// a scope with the second view and scope-lens materials: the second view's lens view is not what the materials look through
	const LensAsk lens = second_view_lens(true, true, true, 13.f);
	CHECK(!lens.ask.scope_lenses);
	CHECK(!capture_scene(true, lens.ask));
	// nothing captured: the main view's materials keep generic_temp
	CHECK(!redirect_scene(false, coop::lens_view::Capture{}, 41, true));
	// an optic's lens view is captured in its pass, and its materials look through it in the main view of that frame
	const Request optic = {true, 15.f};
	CHECK(capture_scene(true, optic));
	CHECK(!capture_scene(false, optic)); // the main view does not overwrite the capture
	CHECK(redirect_scene(false, coop::lens_view::Capture{true, 41}, 41, true));
}

namespace
{
struct FakeVis
{
	uint32_t frame2test = 0;
	bool visible = false;
};

struct FakeLight
{
	FakeVis vis;
	uint8_t m_moving_frames = 0;
};

struct FakeRandom
{
	uint32_t holdrand = 1;
	uint32_t next() { return holdrand = holdrand * 214013u + 2531011u; }
};

// CHOM as the lens pass sees it: Disable and Enable (Enable gives back the state Load set: a loaded model).
struct FakeOcclusion
{
	bool enabled = true;
	unsigned disables = 0;
	void Disable()
	{
		enabled = false;
		++disables;
	}
	void Enable() { enabled = true; }
};

using Store = std::vector<coop::lens_view::KeptLight<FakeLight>>;
} // namespace

TEST(pip_lens_pass_gives_the_main_view_its_lights_and_random_sequence_back)
{
	using namespace coop::lens_view;
	FakeLight a;
	a.vis = {7, true};
	a.m_moving_frames = 3;
	FakeLight b;
	b.vis = {9, false};
	b.m_moving_frames = 31;
	FakeLight* lights[] = {&a, &b};
	Store store;
	FakeRandom random;
	random.next();
	const FakeRandom before = random;
	{
		KeptLights<Store> kept_lights(lights, store);
		Kept<FakeRandom> kept_random(random);
		// what the lens pass's draw does to them (light::vis_test, lights_render.cpp, light::vis_update)
		a.vis = {30, false};
		a.m_moving_frames = 4;
		b.vis = {31, true};
		b.m_moving_frames = 32;
		random.next();
		random.next();
	}
	CHECK(a.vis.frame2test == 7 && a.vis.visible && a.m_moving_frames == 3);
	CHECK(b.vis.frame2test == 9 && !b.vis.visible && b.m_moving_frames == 31);
	CHECK(random.holdrand == before.holdrand);
	int value = 5;
	{
		Kept<int> kept(value);
		value = 6;
	}
	CHECK(value == 5);
}

TEST(pip_lens_pass_keeps_a_lights_move_for_the_main_view)
{
	using namespace coop::lens_view;
	// the pass's own shadow draws are taken back
	CHECK(kept_moving_frames(31, 32) == 31);
	CHECK(kept_moving_frames(32, 32) == 32);
	CHECK(kept_moving_frames(0, 1) == 0);
	// the light moved while the pass drew (a point light's part takes its parent's new place: spatial_move resets the count):
	// the main view captures the casters at the new place
	CHECK(kept_moving_frames(32, 0) == 0);
	CHECK(kept_moving_frames(32, 1) == 0);
	FakeLight part;
	part.m_moving_frames = 32;
	FakeLight* lights[] = {&part};
	Store store;
	{
		KeptLights<Store> kept(lights, store);
		part.m_moving_frames = 0; // light::spatial_move
		++part.m_moving_frames; // the pass's shadow draw at the new place (lights_render.cpp: below 32)
	}
	CHECK(part.m_moving_frames == 0);
	CHECK(part.m_moving_frames < 32u); // the main view's shadow draw captures the static casters again
}

TEST(pip_lens_pass_turns_the_main_views_occlusion_off_and_back_on)
{
	using coop::lens_view::Unoccluded;
	FakeOcclusion occlusion;
	{
		Unoccluded<FakeOcclusion> off(occlusion);
		CHECK(!occlusion.enabled && occlusion.disables == 1);
	}
	CHECK(occlusion.enabled);
}

TEST(pip_lens_pass_gives_the_main_views_state_back_when_it_throws)
{
	using namespace coop::lens_view;
	FakeOcclusion occlusion;
	FakeLight a;
	a.vis = {7, true};
	a.m_moving_frames = 31;
	FakeLight* lights[] = {&a};
	Store store;
	FakeRandom random;
	const FakeRandom before = random;
	bool thrown = false;
	try
	{
		Unoccluded<FakeOcclusion> off(occlusion);
		KeptLights<Store> kept_lights(lights, store);
		Kept<FakeRandom> kept_random(random);
		a.vis = {30, false};
		a.m_moving_frames = 32;
		random.next();
		throw std::runtime_error("the scene draw failed");
	}
	catch (const std::runtime_error&)
	{
		thrown = true;
	}
	CHECK(thrown);
	CHECK(occlusion.enabled);
	CHECK(a.vis.frame2test == 7 && a.vis.visible && a.m_moving_frames == 31);
	CHECK(random.holdrand == before.holdrand);
}
