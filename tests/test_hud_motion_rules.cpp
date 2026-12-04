// Anomaly Coop unit tests: a first-person item whose model does not fit its section stays usable (coop_hud_motion_rules.h,
// xrGame/coop/coop_hud_motion.cpp, the hooks in xrGame/player_hud.cpp). Stock stops the game when the item model has neither
// the motion the section asks for nor "idle", and when the HUD visual is a skeleton without motions. A mod update that ships
// such a model stopped every player who took the weapon or met a stalker carrying it: the section asks for one set of names
// (sv98_draw), the model names its motions another way (sv98_*) and has no "idle"; a scope variant's HUD visual is a rigid
// skeleton with two bones.
#include "test_util.h"

#include "coop_hud_motion_rules.h"

#include <fstream>
#include <iterator>
#include <set>
#include <string>
#include <vector>

namespace hud = coop::hud_motion;

namespace
{
// An xrGame source: xrGame is outside the native test binary, its hooks are checked as text.
std::string game_source(const char* file)
{
	std::string path = __FILE__;
	path.resize(path.find_last_of("\\/") + 1);
	std::ifstream in(path + "../engine/src/xrGame/" + file, std::ios::binary);
	REQUIRE(in.good());
	return std::string(std::istreambuf_iterator<char>(in), std::istreambuf_iterator<char>());
}

// The text of `src` from `first` up to `next`.
std::string between(const std::string& src, const char* first, const char* next)
{
	const size_t begin = src.find(first);
	REQUIRE(begin != std::string::npos);
	const size_t end = src.find(next, begin + 1);
	REQUIRE(end != std::string::npos);
	return src.substr(begin, end - begin);
}

bool has(const std::string& text, const char* part)
{
	return text.find(part) != std::string::npos;
}

// The cycles of a model, as IKinematicsAnimated::ID_Cycle_Safe finds them; it remembers every name it was asked about.
struct Model
{
	std::set<std::string> cycles;
	mutable std::vector<std::string> asked;

	bool operator()(const char* name) const
	{
		asked.emplace_back(name);
		return cycles.count(name) != 0;
	}
};

// A motion name for comparison; no motion reads "<none>".
std::string shown(const char* name)
{
	return name ? std::string(name) : std::string("<none>");
}

// An SV-98 model that names its motions after the weapon and has no "idle".
Model weapon_named_sv98()
{
	return Model{{"sv98_misfire", "sv98_unjam", "sv98_shoot_last", "sv98_shoot", "sv98_idle", "sv98_reload", "sv98_reload_empty"}, {}};
}

// The SV-98 model the section is written for: the item motions are named after the action.
Model action_named_sv98()
{
	return Model{{"reload", "shoot", "reload_empty", "misfire", "reload_empty_m", "reload_m", "idle", "idle_empty"}, {}};
}
} // namespace

// A model that fits its section: stock's first choice, the motion the section asks for.
TEST(hud_item_motion_plays_the_asked_motion_as_stock)
{
	const Model m = weapon_named_sv98();
	CHECK_EQ(hud::pick_item_motion("sv98_shoot", "sv98_idle", m), hud::ItemMotion::Asked);
	CHECK_EQ(shown(hud::item_motion_name(hud::ItemMotion::Asked, "sv98_shoot", "sv98_idle")), std::string("sv98_shoot"));
	CHECK_EQ(m.asked.size(), size_t(1)); // nothing else is looked up on the stock path
}

// Stock's second choice: the model's own "idle" when the asked motion is missing.
TEST(hud_item_motion_falls_back_to_the_model_idle_as_stock)
{
	const Model m = action_named_sv98();
	CHECK_EQ(hud::pick_item_motion("sv98_draw", "sv98_idle", m), hud::ItemMotion::ModelIdle);
	CHECK_EQ(shown(hud::item_motion_name(hud::ItemMotion::ModelIdle, "sv98_draw", "sv98_idle")), std::string("idle"));
	CHECK_EQ(m.asked.size(), size_t(2));
}

// Where stock stopped the game ("model has no motion [idle]"): the item plays the motion its section plays for anm_idle.
TEST(hud_item_motion_without_the_asked_motion_and_idle_plays_the_section_idle)
{
	const Model m = weapon_named_sv98();
	const hud::ItemMotion pick = hud::pick_item_motion("sv98_draw", "sv98_idle", m);
	CHECK_EQ(pick, hud::ItemMotion::SectionIdle);
	CHECK_EQ(shown(hud::item_motion_name(pick, "sv98_draw", "sv98_idle")), std::string("sv98_idle"));
}

// No motion of the model fits at all: no item motion starts, the item keeps its pose and the weapon stays usable.
TEST(hud_item_motion_without_any_fitting_motion_holds_the_pose_instead_of_stopping)
{
	const Model m{{"reload", "shoot"}, {}};
	const hud::ItemMotion pick = hud::pick_item_motion("sv98_draw", "sv98_idle", m);
	CHECK_EQ(pick, hud::ItemMotion::HoldPose);
	REQUIRE(hud::item_motion_name(pick, "sv98_draw", "sv98_idle") == nullptr);
}

// A script motion's section has no anm_idle: the asked motion, then "idle", then the pose.
TEST(script_item_motion_without_a_section_idle_holds_the_pose)
{
	const Model m = weapon_named_sv98();
	CHECK_EQ(hud::pick_item_motion("item_use", nullptr, m), hud::ItemMotion::HoldPose);
	CHECK_EQ(hud::pick_item_motion("item_use", "", m), hud::ItemMotion::HoldPose);
	CHECK_EQ(hud::pick_item_motion("sv98_idle", nullptr, m), hud::ItemMotion::Asked);
}

// An empty name is never looked up: the model is asked only about real motion names.
TEST(hud_item_motion_never_looks_up_an_empty_name)
{
	const Model m{{}, {}};
	CHECK_EQ(hud::pick_item_motion("", "", m), hud::ItemMotion::HoldPose);
	REQUIRE(m.asked.size() == 1);
	CHECK_EQ(m.asked[0], std::string("idle"));
}

// The HUD visual: an animated skeleton takes the stock path, a skeleton without motions (a rigid model) is shown in its bind
// pose instead of stopping the game; a visual without bones cannot carry the item and stays refused.
TEST(hud_visual_without_motions_is_shown_in_its_bind_pose)
{
	CHECK_EQ(hud::visual_use(true, true), hud::Visual::Animated);
	CHECK_EQ(hud::visual_use(false, true), hud::Visual::BindPose);
	CHECK_EQ(hud::visual_use(false, false), hud::Visual::Refused);
}

// One log line per broken section, and the list of reported sections is bounded.
TEST(hud_broken_section_is_reported_once_and_the_list_is_bounded)
{
	hud::Reported reported;
	REQUIRE(reported.first("wpn_sv98_hud"));
	REQUIRE(!reported.first("wpn_sv98_hud"));
	REQUIRE(reported.first("wpn_groza_po4x34_hud"));
	for (size_t i = 2; i < hud::Reported::kMaxReported; ++i)
		REQUIRE(reported.first(("section_" + std::to_string(i)).c_str()));
	REQUIRE(!reported.first("one_more_section"));
	REQUIRE(!reported.first("wpn_sv98_hud"));
}

// The engine applies the rule where stock stopped: the item model is made by item_model, a missing item motion goes to
// item_motion and no cycle starts without a valid one, in the item's own motions and in a script motion.
TEST(hud_player_hud_applies_the_rule_where_stock_stopped)
{
	const std::string src = game_source("player_hud.cpp");
	const std::string load = between(src, "void attachable_hud_item::load(", "player_hud_motion* attachable_hud_item::find_motion(");
	CHECK(has(load, "coop::hud_models::item_model(::Render->model_Create(visual_name), visual_name, sect_name.c_str())"));
	CHECK(!has(load, "dcast_PKinematicsAnimated()"));

	const std::string play = between(src, "u32 attachable_hud_item::anim_play(", "player_hud::player_hud()");
	CHECK(!has(play, "R_ASSERT3(M2.valid()"));
	CHECK(has(play, "if (!M2.valid()) // coop:"));
	CHECK(has(play, "coop::hud_models::item_motion(ka, item_anm_name.c_str(), m_hand_motions, m_sect_name.c_str()"));
	CHECK(has(play, "for (u16 pid = 0; M2.valid() && pid < pc; ++pid)"));

	const std::string script = between(src, "u32 player_hud::script_anim_play(", "bool player_hud::allow_activation(");
	CHECK(!has(script, "R_ASSERT4(M2.valid()"));
	CHECK(has(script, "coop::hud_models::item_motion(script_anim_item_model, item_anm_name.c_str(), nullptr, section"));
	CHECK(has(script, "for (u16 pid = 0; M2.valid() && pid < pc; ++pid)"));

	// The engine side picks with the rule and logs once per section; a model that fits takes the stock cast.
	const std::string coop = game_source("coop/coop_hud_motion.cpp");
	CHECK(has(coop, "hud_motion::pick_item_motion(asked_name, section_idle,"));
	CHECK(has(coop, "find_motion(\"anm_idle\")"));
	CHECK(has(coop, "return smart_cast<IKinematics*>(animated);"));
	CHECK(has(coop, "if (first_report(section))"));
}

// Server, world and map server: the process's own actor is a ghost nobody plays; it attaches no first-person item, so it builds
// no HUD model for the active weapon. Co-op host and client, a server's player and a single game: their own actor is a player
// and attaching is stock.
TEST(hud_a_ghost_actor_attaches_no_first_person_item)
{
	const std::string attach = between(game_source("player_hud.cpp"), "void player_hud::attach_item(CHudItem* item)",
		"attachable_hud_item* pi = item->HudItemData();");
	CHECK(has(attach, "if (!coop::mode().actor_is_player()) return;"));
}
