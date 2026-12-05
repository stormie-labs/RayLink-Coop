// Anomaly Coop unit tests: a first-person item whose model does not fit its section stays usable (coop_hud_motion_rules.h,
// xrGame/coop/coop_hud_motion.cpp, the hooks in xrGame/player_hud.cpp). Stock stops the game when the item model has neither
// the motion the section asks for nor "idle", and when the HUD visual is a skeleton without motions. A mod update that ships
// such a model stopped every player who took the weapon or met a stalker carrying it: the section asks for one set of names
// (sv98_draw), the model names its motions another way (sv98_*) and has no "idle"; a scope variant's HUD visual is a rigid
// skeleton with two bones. A bone the section or the hands name that the model lacks is never read or written past the
// model's bones (release builds check none of these reads); a motion library that keys only the first bones of a model that
// appends more (a scope mount bone) keeps its animations (xrEngine/SkeletonMotions.cpp, xrEngine/coop_motion_library.h).
#include "test_util.h"

#include "coop_hud_motion_rules.h"

#include <cmath>
#include <cstdint>
#include <fstream>
#include <iterator>
#include <set>
#include <string>
#include <utility>
#include <vector>

namespace hud = coop::hud_motion;

namespace
{
// An engine source under engine/src: xrGame and the render are outside the native test binary, their hooks are checked as text.
std::string engine_source(const std::string& file)
{
	std::string path = __FILE__;
	path.resize(path.find_last_of("\\/") + 1);
	std::ifstream in(path + "../engine/src/" + file, std::ios::binary);
	REQUIRE(in.good());
	return std::string(std::istreambuf_iterator<char>(in), std::istreambuf_iterator<char>());
}

std::string game_source(const char* file)
{
	return engine_source(std::string("xrGame/") + file);
}

// Reads a motion library the way motions_value::load (xrEngine/SkeletonMotions.cpp) does: little-endian numbers, zero-terminated
// names, chunks of (u32 id, u32 size, data).
struct LibraryReader
{
	const std::vector<uint8_t>& data;
	size_t pos;

	uint32_t number(size_t bytes)
	{
		uint32_t value = 0;
		for (size_t i = 0; i < bytes; ++i)
			value |= uint32_t(data.at(pos + i)) << (8 * i);
		pos += bytes;
		return value;
	}
	uint16_t u16() { return uint16_t(number(2)); }
	uint32_t u32() { return number(4); }
	std::string name()
	{
		std::string text;
		while (data.at(pos) != 0)
			text += char(data.at(pos++));
		++pos;
		return text;
	}
	// Finds chunk `id` in [pos, end): its data starts at `at` and is `size` bytes long.
	bool chunk(uint32_t id, size_t end, size_t& at, size_t& size)
	{
		while (pos + 8 <= end)
		{
			const uint32_t found = u32();
			const uint32_t length = u32();
			if (found == id)
			{
				at = pos;
				size = length;
				return pos + length <= end;
			}
			pos += length;
		}
		return false;
	}
};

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

// A bone the section names that the item model has not is read from the model's root bone, never past the model's bones; a
// bone the model has is read as stock.
TEST(hud_bone_the_model_lacks_is_read_from_the_root_bone)
{
	struct Case
	{
		uint16_t bone, root, read;
	};
	const std::vector<Case> cases{{7, 0, 7}, {0, 3, 0}, {hud::kNoBone, 0, 0}, {hud::kNoBone, 2, 2}};
	for (const Case& c : cases)
		CHECK_EQ(hud::bone_or_root(c.bone, c.root), c.read);
}

// Where stock read past the bones (the fire points) or stopped the game (showing or hiding a bone the model has not), the engine
// takes the rule; the shell point keeps its stock guard.
TEST(hud_item_bones_the_model_lacks_are_guarded_where_stock_read_past_them)
{
	const std::string src = game_source("player_hud.cpp");
	const std::string fire = between(src, "void attachable_hud_item::setup_firedeps(", "bool attachable_hud_item::need_renderable(");
	CHECK(has(fire, "item_bone(m_model, m_measures.m_fire_bone, m_sect_name.c_str(), \"fire_bone\")"));
	CHECK(has(fire, "item_bone(m_model, m_measures.m_fire_bone_silencer, m_sect_name.c_str(), \"fire_bone_silencer\")"));
	CHECK(has(fire, "item_bone(m_model, m_measures.m_fire_bone2, m_sect_name.c_str(), \"fire_bone2\")"));
	CHECK(!has(fire, "LL_GetTransform(m_measures.m_fire_bone)"));
	CHECK(!has(fire, "LL_GetTransform(m_measures.m_fire_bone2)"));
	CHECK(!has(fire, "LL_GetTransform(m_measures.m_fire_bone_silencer)"));
	CHECK(has(fire, "if (m_measures.m_shell_bone == BI_NONE)"));

	const std::string shown = between(src, "void attachable_hud_item::set_bone_visible(", "void attachable_hud_item::update(");
	CHECK(!has(shown, "R_ASSERT2("));
	CHECK(has(shown, "coop::hud_models::missing_bone_visibility(m_model, m_sect_name.c_str(), bone_name.c_str());"));

	const std::string coop = game_source("coop/coop_hud_motion.cpp");
	CHECK(has(coop, "hud_motion::bone_or_root(hud_motion::kNoBone, model->LL_GetBoneRoot())"));
	CHECK(has(coop, "if (first_bone_report(section))"));
}

// A skeleton no motion library fits gets one library with all its bones and no motion: it loads as an animated skeleton without
// cycles and is shown in its bind pose. The bytes are what motions_value::load reads.
TEST(skeleton_without_a_fitting_motion_library_gets_one_without_motions)
{
	const std::vector<std::string> bones{"wpn_body", "bolt", "wpn_scope"};
	const std::vector<uint8_t> library = hud::empty_motion_library(bones);
	REQUIRE(!library.empty());

	size_t at = 0, size = 0;
	LibraryReader top{library, 0};
	REQUIRE(top.chunk(hud::kParamsChunk, library.size(), at, size));
	LibraryReader params{library, at};
	CHECK_EQ(params.u16(), hud::kParamsVersion);
	REQUIRE(params.u16() == 1); // one partition
	CHECK_EQ(params.name(), std::string("default"));
	REQUIRE(params.u16() == bones.size()); // every bone of the skeleton, so the bone counts agree
	for (size_t i = 0; i < bones.size(); ++i)
	{
		CHECK_EQ(params.name(), bones[i]);
		CHECK_EQ(params.u32(), uint32_t(i)); // the library's index of the bone
	}
	CHECK_EQ(params.u16(), uint16_t(0)); // no motion definitions
	CHECK_EQ(params.pos, at + size);

	LibraryReader again{library, 0};
	REQUIRE(again.chunk(hud::kMotionsChunk, library.size(), at, size));
	size_t count_at = 0, count_size = 0;
	LibraryReader motions{library, at};
	REQUIRE(motions.chunk(0, at + size, count_at, count_size));
	CHECK_EQ(count_size, size_t(4)); // r_chunk_safe asserts this size
	LibraryReader count{library, count_at};
	CHECK_EQ(count.u32(), uint32_t(0)); // no motions
}

// The render takes the rule only where stock stopped: no library the model names fits its skeleton. The stop stays for a model
// the fallback cannot load either.
TEST(skeleton_without_a_fitting_motion_library_is_shown_in_its_bind_pose_not_stopped)
{
	const std::string load = between(engine_source("Layers/xrRender/SkeletonAnimated.cpp"),
		"void CKinematicsAnimated::Load(", "m_Partition = m_Motions[0].motions.partition();");
	const size_t hook = load.find("if (m_Motions.empty()) // coop:");
	const size_t stop = load.find("R_ASSERT2(m_Motions.size()");
	REQUIRE(hook != std::string::npos);
	REQUIRE(stop != std::string::npos);
	CHECK(hook < stop);
	CHECK(has(load, "coop_library_without_motions(m_Motions.back().motions, N, current_player_hud_sect.c_str(), bones)"));

	const std::string fallback = engine_source("Layers/xrRender/coop_skeleton_motions.h");
	CHECK(has(fallback, "coop::hud_motion::empty_motion_library("));
	CHECK(has(fallback, "static_assert(coop::hud_motion::kParamsChunk == OGF_S_SMPARAMS"));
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

namespace
{
// A library's bone list as motions_value::load reads it: the bone's name and the library's index of its tracks.
using LibraryBones = std::vector<std::pair<std::string, uint32_t>>;

// The remap motions_value::load (xrEngine/SkeletonMotions.cpp) builds from a library's partitions: library bone i keys the
// skeleton bone of the same name (kNoBone when the skeleton has none). False where the loader's bound check refuses the
// library: an index past the skeleton's bones.
bool library_remap(const std::vector<std::string>& skeleton, const LibraryBones& library, std::vector<uint16_t>& remap)
{
	remap.assign(skeleton.size(), hud::kNoBone);
	for (const auto& bone : library)
	{
		uint16_t id = hud::kNoBone;
		for (size_t i = 0; i < skeleton.size(); ++i)
			if (skeleton[i] == bone.first)
			{
				id = uint16_t(i);
				break;
			}
		if (bone.second >= remap.size())
			return false;
		remap[bone.second] = id;
	}
	return true;
}

// A rifle skeleton and the library made for it: library index i keys skeleton bone i.
std::vector<std::string> rifle_bones()
{
	return {"wpn_body", "bolt", "mag", "trigger", "sight"};
}

LibraryBones library_for(const std::vector<std::string>& bones)
{
	LibraryBones library;
	for (size_t i = 0; i < bones.size(); ++i)
		library.emplace_back(bones[i], uint32_t(i));
	return library;
}

// The tracks the loader reads per motion for `skeleton` and `library`.
uint32_t keyed(const std::vector<std::string>& skeleton, const LibraryBones& library)
{
	std::vector<uint16_t> remap;
	REQUIRE(library_remap(skeleton, library, remap));
	return hud::keyed_bones(remap.data(), uint32_t(remap.size()), uint32_t(library.size()));
}
} // namespace

// A library that keys every bone of the skeleton takes the stock path: the loader reads a track for every bone.
TEST(skeleton_library_that_keys_every_bone_takes_the_stock_path)
{
	CHECK_EQ(keyed(rifle_bones(), library_for(rifle_bones())), uint32_t(5));
	const LibraryBones shuffled{{"mag", 0}, {"wpn_body", 1}, {"sight", 2}, {"bolt", 3}, {"trigger", 4}};
	CHECK_EQ(keyed(rifle_bones(), shuffled), uint32_t(5));
}

// A model that appends bones after the ones its library keys (a GIMP-style weapon with a scope mount bone its animations
// predate) keeps the library: the loader reads the library's tracks, the appended bones hold their bind pose.
TEST(skeleton_with_bones_appended_after_its_library_keeps_the_library_animations)
{
	std::vector<std::string> scoped = rifle_bones();
	scoped.push_back("wpn_scope");
	CHECK_EQ(keyed(scoped, library_for(rifle_bones())), uint32_t(5));

	scoped.push_back("wpn_launcher");
	CHECK_EQ(keyed(scoped, library_for(rifle_bones())), uint32_t(5));

	const LibraryBones shuffled{{"mag", 0}, {"wpn_body", 1}, {"sight", 2}, {"bolt", 3}, {"trigger", 4}};
	CHECK_EQ(keyed(scoped, shuffled), uint32_t(5));
}

// Every other mismatch keeps stock (the loader reads a track for every skeleton bone and refuses the library): a bone
// inserted among the keyed ones, a library bone the skeleton lacks, two library bones on one skeleton bone, a library that
// lists as many bones as the skeleton or more, a library that lists none.
TEST(skeleton_library_with_any_other_mismatch_is_refused_as_stock)
{
	const std::vector<std::string> inserted{"wpn_body", "wpn_scope", "bolt", "mag", "trigger", "sight"};
	CHECK_EQ(keyed(inserted, library_for(rifle_bones())), uint32_t(6));

	const std::vector<std::string> other{"wpn_body", "bolt", "mag", "trigger", "grip", "wpn_scope"};
	CHECK_EQ(keyed(other, library_for(rifle_bones())), uint32_t(6));

	const std::vector<uint16_t> twice{0, 0, 2, 3, 4, hud::kNoBone};
	CHECK_EQ(hud::keyed_bones(twice.data(), 6, 5), uint32_t(6));
	const std::vector<uint16_t> past{0, 1, 2, 3, 4, 4};
	CHECK_EQ(hud::keyed_bones(past.data(), 6, 5), uint32_t(6));

	const std::vector<std::string> fewer{"wpn_body", "bolt", "mag", "trigger"};
	std::vector<uint16_t> remap;
	CHECK(!library_remap(fewer, library_for(rifle_bones()), remap)); // the loader's bound check refuses it
	const std::vector<uint16_t> full{0, 1, 2, 3};
	CHECK_EQ(hud::keyed_bones(full.data(), 4, 5), uint32_t(4));
	CHECK_EQ(hud::keyed_bones(full.data(), 4, 4), uint32_t(4));
	CHECK_EQ(hud::keyed_bones(full.data(), 4, 0), uint32_t(4));
}

// The bind-pose track's rotation is stored as a library stores its keys: each component times 32767, rounded, within range.
TEST(skeleton_bind_pose_key_is_quantized_as_a_library_stores_it)
{
	const float scale = 32767.f;
	CHECK_EQ(hud::quantized(0.f, scale), int16_t(0));
	CHECK_EQ(hud::quantized(1.f, scale), int16_t(32767));
	CHECK_EQ(hud::quantized(-1.f, scale), int16_t(-32767));
	CHECK_EQ(hud::quantized(0.5f, scale), int16_t(16384));
	CHECK_EQ(hud::quantized(-0.5f, scale), int16_t(-16384));
	CHECK_EQ(hud::quantized(1.5f, scale), int16_t(32767));
	CHECK_EQ(hud::quantized(-3.f, scale), int16_t(-32767));
	for (int step = -64; step <= 64; ++step)
	{
		const float value = float(step) / 64.f * 0.999f;
		const float back = float(hud::quantized(value, scale)) / scale;
		CHECK(std::fabs(back - value) <= 0.5f / scale + 1e-6f);
	}
}

// A hands bone the hands model has not takes no finger callback; an item's anchor the model has not (missing, from another
// hands model, or no anchor for the slot) is read from the root bone; a bone the model has is used as stock.
TEST(hud_hands_bone_the_model_lacks_takes_no_callback_and_anchors_read_the_root)
{
	CHECK(hud::model_has_bone(0, 30));
	CHECK(hud::model_has_bone(29, 30));
	CHECK(!hud::model_has_bone(30, 30));
	CHECK(!hud::model_has_bone(hud::kNoBone, 30));

	const std::vector<uint16_t> anchors{12, 20};
	CHECK_EQ(hud::anchor_or_root(anchors.data(), anchors.size(), 0, 30, 0), uint16_t(12));
	CHECK_EQ(hud::anchor_or_root(anchors.data(), anchors.size(), 1, 30, 0), uint16_t(20));
	CHECK_EQ(hud::anchor_or_root(anchors.data(), anchors.size(), 2, 30, 3), uint16_t(3));
	const std::vector<uint16_t> missing{hud::kNoBone};
	CHECK_EQ(hud::anchor_or_root(missing.data(), missing.size(), 0, 30, 3), uint16_t(3));
	const std::vector<uint16_t> stale{40};
	CHECK_EQ(hud::anchor_or_root(stale.data(), stale.size(), 0, 30, 3), uint16_t(3));
	CHECK_EQ(hud::anchor_or_root(nullptr, 0, 0, 30, 3), uint16_t(3));
}

// A weapon's fire bone (read every frame for its aim ray), a scope's script UI bone and a detector's or dosimeter's screen
// bone that the item model lacks are read from the model's root bone instead of past its bones; the advanced detector takes
// no screen callback without its screen bone (its update already skips it).
TEST(hud_weapon_and_device_bones_the_model_lacks_are_read_from_the_root_bone)
{
	const std::string ray = between(game_source("Weapon.cpp"), "Fmatrix CWeapon::RayTransform()", "\n}");
	CHECK(has(ray, "LL_GetTransform(coop::hud_models::item_bone(hi->m_model, measures.m_fire_bone, hi->m_sect_name.c_str(), \"fire_bone\"))"));
	CHECK(!has(ray, "LL_GetTransform(measures.m_fire_bone)"));

	const std::string ui = between(game_source("HudItem.cpp"), "void CHudItem::render_item_3d_ui()", "\n}");
	CHECK(has(ui, "bid = coop::hud_models::item_bone(HudItemData()->m_model, bid, HudItemData()->m_sect_name.c_str(), \"custom_ui_bone\");"));

	const std::string elite = between(game_source("EliteDetector.cpp"), "void CUIArtefactDetectorElite::GetUILocatorMatrix(", "\n}");
	CHECK(has(elite, "bid = coop::hud_models::item_bone(m_parent->HudItemData()->m_model, bid, m_parent->HudItemData()->m_sect_name.c_str(), \"detector_ui_bone\");"));

	const std::string dosimeter = between(game_source("UIDosimeter.cpp"), "void CUIDosimeter::GetUILocatorMatrix(", "\n}");
	CHECK(has(dosimeter, "bid = coop::hud_models::item_bone(m_parent->HudItemData()->m_model, bid, m_parent->HudItemData()->m_sect_name.c_str(), \"cover\");"));

	const std::string advanced = game_source("AdvancedDetector.cpp");
	const std::string set = between(advanced, "void CUIArtefactDetectorAdv::SetBoneCallbacks()", "\n}");
	CHECK(has(set, "if (m_bid == BI_NONE) return; // coop:"));
	CHECK(set.find("if (m_bid == BI_NONE) return;") < set.find("LL_GetBoneInstance(m_bid)"));
	const std::string reset = between(advanced, "void CUIArtefactDetectorAdv::ResetBoneCallbacks()", "\n}");
	CHECK(has(reset, "if (bid == BI_NONE) return; // coop:"));
	CHECK(reset.find("if (bid == BI_NONE) return;") < reset.find("LL_GetBoneInstance(bid)"));
}

// The hands: a finger the hands model lacks takes no callback; the bone an item is held by is read through the anchor rule.
TEST(hud_hands_bones_the_model_lacks_are_guarded_where_stock_wrote_or_read_past_them)
{
	const std::string src = game_source("player_hud.cpp");
	const std::string load = between(src, "void player_hud::load(const shared_str& player_hud_sect, bool force)", "\n}");
	for (const char* finger : {"r_finger0", "r_finger01", "r_finger02"})
		CHECK(has(load, ("if (coop::hud_models::hands_bone(m_model->dcast_PKinematics(), bone_" + std::string(finger) +
			", player_hud_sect.c_str(), \"" + finger + "\"))").c_str()));

	const std::string anchor = between(src, "void player_hud::calc_transform(", "\n}");
	CHECK(has(anchor, "kin->LL_GetTransform(coop::hud_models::hands_anchor(kin, m_ancors, leadGun ? 0 : attach_slot_idx, m_sect_name.c_str()))"));
	CHECK(!has(anchor, "LL_GetTransform(m_ancors["));

	const std::string coop = game_source("coop/coop_hud_motion.cpp");
	CHECK(has(coop, "hud_motion::model_has_bone(bone, model->LL_BoneCount())"));
	CHECK(has(coop, "hud_motion::anchor_or_root(anchors.data(), anchors.size(), slot, model->LL_BoneCount(), model->LL_GetBoneRoot())"));
}

// A rigid item model (no motions) has its bones calculated in the bind pose every update, as the animated path calculates
// its own; nothing else calculates a HUD model's bones, so its fire and shell points were read at the model's origin.
TEST(hud_rigid_item_model_bones_are_calculated_in_their_bind_pose)
{
	const std::string update = between(game_source("player_hud.cpp"), "void attachable_hud_item::update(bool bForce)", "\n}");
	CHECK(has(update, "ka->dcast_PKinematics()->CalculateBones(TRUE);"));
	CHECK(has(update, "else // coop:"));
	CHECK(has(update, "coop::hud_models::bind_pose_bones(m_model);"));
	CHECK(update.find("else // coop:") > update.find("ka->dcast_PKinematics()->CalculateBones(TRUE);"));

	const std::string coop = between(game_source("coop/coop_hud_motion.cpp"), "void bind_pose_bones(", "\n}");
	CHECK(has(coop, "model->CalculateBones_Invalidate();"));
	CHECK(has(coop, "model->CalculateBones(TRUE);"));
}

// The motion loader: a library index past the skeleton's bones refuses the library before it is written; a library that keys
// the first bones reads their tracks and the other bones hold their bind pose; stock reads every bone.
TEST(skeleton_motion_loader_bounds_the_library_index_and_holds_the_bones_it_does_not_key)
{
	const std::string src = engine_source("xrEngine/SkeletonMotions.cpp");
	CHECK(has(src, "#include \"coop_motion_library.h\""));
	const std::string load = between(src, "BOOL motions_value::load(", "MotionVec* motions_value::bone_motions(");
	const size_t bound = load.find("if (m_idx >= rm_bones.size()) bRes = false; // coop:");
	REQUIRE(bound != std::string::npos);
	CHECK(bound < load.find("if (bRes) rm_bones[m_idx] = u16(*b_it);"));

	CHECK(has(load, "u32 keyed_bones = u32(bones->size()); // coop:"));
	CHECK(has(load, "keyed_bones = coop_keyed_bones(N, rm_bones, part_bone_cnt, bones); // coop:"));
	CHECK(has(load, "VERIFY3(part_bone_cnt <= (u16)bones->size(), \"Different bone count '%s'\", N);"));
	CHECK(!has(load, "VERIFY3(part_bone_cnt == (u16)bones->size()"));
	CHECK(has(load, "m_motions[bones->at(i)->name].resize(dwCNT);")); // every bone gets its motions, keyed or not
	CHECK(has(load, "for (u32 i = 0; i < keyed_bones; i++) // coop:"));
	CHECK(has(load, "coop_hold_bind_pose(m_motions, bones, keyed_bones, m_idx, dwLen); // coop:"));

	const std::string hold = engine_source("xrEngine/coop_motion_library.h");
	CHECK(has(hold, "coop::hud_motion::keyed_bones(remap.data(), u32(remap.size()), listed)"));
	CHECK(has(hold, "coop::hud_motion::quantized(rotation.x, KEY_Quant)"));
	CHECK(has(hold, "M.set_flags(flRKeyAbsent);"));
	CHECK(has(hold, "M._initT.set(bone->bind_transform.c);"));
}
