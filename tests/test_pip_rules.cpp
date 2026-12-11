#include "test_util.h"

#include "coop_pip_rules.h"
#include "coop_lens_rules.h"

#include <cmath>
#include <limits>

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

TEST(pip_lens_stays_stock_without_a_lens_pass)
{
	using coop::lens_view::lens_ready;
	CHECK(lens_ready(true, true));
	CHECK(!lens_ready(true, false)); // a renderer without the pass: no look scale, no lanes, nothing asked
	CHECK(!lens_ready(false, true));
	CHECK(!lens_ready(false, false));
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

TEST(pip_stock_lens_angle_keeps_the_second_view_angle_of_a_second_view_lens)
{
	using coop::pip::stock_lens_fov;
	CHECK(near(stock_lens_fov(false, 7.f, 15.f), 15.f)); // a lens material: the stock zoomed angle
	CHECK(near(stock_lens_fov(true, 7.f, 15.f), 7.f)); // the stock second view: the angle its lens samples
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

TEST(pip_stock_lens_leads_only_for_a_lens_the_weapon_draws)
{
	using coop::lens_view::stock_lens;
	CHECK(stock_lens(true, false, false)); // the stock second view
	CHECK(stock_lens(false, true, false)); // a lens material of the scope was drawn
	CHECK(!stock_lens(false, true, true)); // a 2D scope overlay hides the model: no lens to draw through
	CHECK(!stock_lens(false, false, false));
}

TEST(pip_stock_lens_is_drawn_when_the_stock_path_showed_it)
{
	using coop::lens_view::stock_lens_up;
	// the stock second view: up once the weapon turns into its aim, also while it turns out of it
	CHECK(stock_lens_up(true, true, false));
	CHECK(!stock_lens_up(true, false, true));
	// a lens material: while the player zooms, when the stock zoom narrowed the camera
	CHECK(stock_lens_up(false, false, true));
	CHECK(!stock_lens_up(false, true, false));
}

TEST(pip_scope_lens_materials_see_the_lens_view_only_after_it_was_drawn)
{
	using coop::lens_view::redirect_scene;
	CHECK(redirect_scene(false, 41, 41, true));
	CHECK(!redirect_scene(true, 41, 41, true)); // inside the lens pass its own scene colour is generic_temp already
	CHECK(!redirect_scene(false, 40, 41, true)); // the capture of an earlier frame
	CHECK(!redirect_scene(false, 41, 41, false)); // no scope lens to draw
	CHECK(!redirect_scene(false, coop::lens_view::kNoFrame, 0, true));
}

TEST(pip_scope_lens_materials_read_the_lens_angle_only_inside_the_redirect)
{
	using coop::lens_view::material_fov;
	CHECK(near(material_fov(true, 75.f, 15.f), 15.f));
	CHECK(near(material_fov(false, 75.f, 15.f), 75.f));
}

TEST(pip_screen_lens_cover_keeps_the_scene_density_or_the_lens_part_of_the_screen)
{
	using namespace coop::pip;
	// no upscaler, a lens view with another reader, a broken size: the lens pass draws the whole lens angle
	CHECK(near(lens_cover(true, 1080, 1080), 1.f));
	CHECK(near(lens_cover(false, 360, 1080), 1.f));
	CHECK(near(lens_cover(true, 0, 1080), 1.f));
	CHECK(near(lens_cover(true, 1440, 1080), 1.f));
	// a coarse scene draws the lens part of the screen: at ultra performance a third, so no less than the lens part
	CHECK(near(lens_cover(true, 360, 1080), kScreenLensCover));
	// a fine scene keeps one scene pixel per display pixel: it covers no less than its own density
	CHECK(near(lens_cover(true, 720, 1080), 720.f / 1080.f, 1e-4f));
	CHECK(lens_cover(true, 360, 1080) < 1.f);
}

TEST(pip_cover_angle_takes_that_part_of_the_half_angle_tangent)
{
	using namespace coop::pip;
	CHECK(near(cover_fov(20.f, 1.f), 20.f));
	CHECK(near(std::tan(deg_to_rad(cover_fov(20.f, 0.5f)) * 0.5f), 0.5f * std::tan(deg_to_rad(20.f) * 0.5f), 1e-5f));
	// the projection of the narrowed angle scales by the inverse of the cover
	CHECK(near(projection_scale(20.f, cover_fov(20.f, 0.6f)), 1.f / 0.6f, 1e-3f));
	// nothing sane to narrow: the angle stays
	const float nan = std::numeric_limits<float>::quiet_NaN();
	CHECK(near(cover_fov(20.f, nan), 20.f));
	CHECK(near(cover_fov(20.f, 0.f), 20.f));
	CHECK(near(cover_fov(20.f, 1.5f), 20.f));
}
