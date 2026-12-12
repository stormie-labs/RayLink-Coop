// Anomaly Coop unit tests: the content declarations this repository ships (gamedata*\configs\coop_content_*.ltx,
// docs/COOP_API.md 3.1) parse with the engine's own parser, refuse nothing, and keep what decides the world compared.
#include "test_util.h"

#include "coop_content_rules.h"

#include <filesystem>
#include <fstream>
#include <map>
#include <sstream>
#include <string>
#include <vector>

using namespace coop;

namespace
{
// The repository root: tests\ is next to this source file.
std::filesystem::path repo_root()
{
	return std::filesystem::path(__FILE__).parent_path().parent_path();
}

// The text of every shipped declaration, by its path relative to the repository root ("gamedata_gamma/configs/x.ltx").
std::map<std::string, std::string> shipped()
{
	std::map<std::string, std::string> out;
	const auto root = repo_root();
	for (const auto& top : std::filesystem::directory_iterator(root))
	{
		const std::string name = top.path().filename().string();
		if (!top.is_directory() || name.rfind("gamedata", 0) != 0)
			continue;
		const auto configs = top.path() / "configs";
		if (!std::filesystem::is_directory(configs))
			continue;
		for (const auto& file : std::filesystem::directory_iterator(configs))
		{
			const std::string file_name = file.path().filename().string();
			if (!file.is_regular_file() || !content_declaration_file("configs\\" + file_name))
				continue;
			std::ifstream in(file.path(), std::ios::binary);
			std::stringstream text;
			text << in.rdbuf();
			out[name + "/configs/" + file_name] = text.str();
		}
	}
	return out;
}

ContentRules gamma_rules()
{
	ContentRules all;
	for (const auto& [path, text] : shipped())
		if (path.rfind("gamedata_gamma/", 0) == 0)
			all = union_rules(all, parse_declaration(text).rules);
	return all;
}
} // namespace

TEST(content_shipped_declarations_parse_without_refusals)
{
	const auto files = shipped();
	REQUIRE(files.size() >= 3);
	for (const auto& [path, text] : files)
	{
		const auto d = parse_declaration(text);
		CHECK_EQ(path + (d.refused.empty() ? "" : ": refused " + d.refused[0]), path);
		CHECK(!d.name.empty());
		// a declaration names files the players may have differently, or only whose its MCM options are (COOP_API 3.2)
		CHECK(!d.rules.local.empty() || text.find("[options_") != std::string::npos);
	}
}

TEST(content_gamma_shader_mods_leave_the_picture_local_and_the_world_compared)
{
	const ContentRules rules = gamma_rules();
	// how the game looks on this machine: the three shader mods' files
	for (const char* local : {"shaders\\r3\\deffer_base.ps", "scripts\\ssfx_ao_mcm.script", "scripts\\ssfx_001_settings.script",
			 "configs\\text\\eng\\ssfx_ui_ao.xml", "configs\\text\\rus\\ssfx_ui_wind.xml", "configs\\environment\\weathers\\w_clear1.ltx",
			 "configs\\mod_system_sss_zones.ltx", "scripts\\ui_debug_weather.script", "scripts\\bind_anomaly_field.script",
			 "configs\\coop_content_gamma_atmospherics.ltx"})
		CHECK_EQ(std::string(local) + (content_local(rules, local) ? "" : " compared"), std::string(local));
	// what decides the world stays compared: AI, our own files, the gameplay scripts and configs around the patterns
	for (const char* compared : {"scripts\\visual_memory_manager.script", "scripts\\coop_mods_core.script",
			 "configs\\mod_system_coop_hud_gamma.ltx", "scripts\\ssfx.script", "scripts\\xr_effects.script",
			 "configs\\text\\eng\\st_items.xml", "configs\\system.ltx", "configs\\mod_system_sss_zones_extra.ltx",
			 "spawns\\all.spawn"})
		CHECK_EQ(std::string(compared) + (content_local(rules, compared) ? " local" : ""), std::string(compared));
}
