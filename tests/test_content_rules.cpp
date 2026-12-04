#include "test_util.h"
#include "coop_content_rules.h"

using namespace coop;

TEST(content_declaration_sections_and_union)
{
	const auto d = parse_declaration("; header\r\n[content]\nname = Example pack ; title\n[local] ; group\n"
		" SHADERS/ \r\nscripts/pack_*.script\nshaders\\ ; duplicate\n\n[unused]\nignored\n"
		"[check]\n Shaders/Folder/KEEP.ps ; exact\n");
	CHECK_EQ(d.name, "Example pack");
	CHECK(d.refused.empty());
	CHECK((d.rules.local == std::vector<std::string>{"scripts\\pack_*.script", "shaders\\"}));
	CHECK((d.rules.check == std::vector<std::string>{"shaders\\folder\\keep.ps"}));
	const auto extra = parse_declaration("[local]\nsounds/\nshaders/\n");
	auto both = union_rules(d.rules, extra.rules);
	CHECK(both == union_rules(extra.rules, d.rules));
	CHECK_EQ(both.local.size(), size_t(3));
	CHECK(both.check == d.rules.check);
}

TEST(content_patterns_refused_in_declarations_and_on_wire)
{
	for (const std::string bad : {"key = value", "/shaders/x.ps", "C:/x.ps", "abc:def", "abc..def", "scripts/",
		"configs/game/", "scripts/*/abc.script", "scripts/*.script", "configs/ab*.ltx", "abc?.ps", "[entry] = value"})
	{
		const auto d = parse_declaration("[local]\n" + bad + "\n");
		REQUIRE(d.refused.size() == 1);
		CHECK(d.refused[0].find(bad + ": ") == 0);
		CHECK(d.rules.local.empty());
		Writer w;
		w.varu(0);
		w.varu(1);
		w.str(bad);
		Reader r(w.ptr(), w.size());
		ContentRules rules;
		CHECK(!rules.read(r));
	}
}

TEST(content_matching_reserves_gameplay_and_handles_directories)
{
	const auto rules = parse_declaration("[local]\nshaders/\nscripts/abc*.script\ntextures/*/map*.dds\n"
		"configs/environment/\nconfigs/text/\nconfigs/ui/\nsounds/\nspawns/a.spawn\nlevels/l/a\nai/a.ai\n"
		"configs/system.ltx\nscripts/coop_s.script\n[check]\nshaders/keep.ps\nconfigs/coop_content_pack.ltx\n").rules;
	for (const char* path : {"shaders/deep/file.ps", "Scripts/ABC.script", "scripts/abcdef.script", "textures/a/map1.dds",
		"CONFIGS/coop_CONTENT_pack.LTX", "configs/environment/a", "configs/text/a", "configs/ui/a", "sounds/a"})
		CHECK(content_local(rules, path));
	for (const char* path : {"shaders/keep.ps", "shaders/COOP_x.ps", "shaders/deep/MOD_SYSTEM_COOP_a.ps", "spawns/a.spawn",
		"levels/l/a", "ai/a.ai", "CONFIGS/SYSTEM.LTX", "scripts/coop_s.script", "scripts/abc/a.script",
		"textures/a/b/map1.dds", "configs/nested/coop_content_a.ltx", "scripts/other.script"})
		CHECK(!content_local(rules, path));
	CHECK(content_local({}, "configs/coop_content_pack.ltx"));
	Manifest full = {{"gamedata\\shaders\\deep\\file.ps", 2}, {"db\\shaders\\a", 3}, {"gamedata\\shaders\\keep.ps", 4}};
	const Manifest kept = content_filtered(full, rules);
	REQUIRE(kept.size() == 2);
	CHECK_EQ(kept[0].path, full[1].path);
	CHECK_EQ(kept[1].path, full[2].path);
	CHECK_EQ(content_fingerprint(full, rules), manifest_fingerprint(kept));
}

TEST(content_wire_bounds_on_both_lists)
{
	for (bool second : {false, true})
	{
		for (bool long_pattern : {false, true})
		{
			Writer w;
			if (second)
				w.varu(0);
			w.varu(long_pattern ? 1 : 1025);
			if (long_pattern)
				w.str(std::string(201, 'x'));
			else
				for (size_t i = 0; i < 1025; ++i)
					w.str("file");
			if (!second)
				w.varu(0);
			Reader r(w.ptr(), w.size());
			ContentRules rules;
			CHECK(!rules.read(r));
			CHECK(!r.ok());
		}
	}
}

TEST(content_wire_limits_are_inclusive_and_empty_patterns_fail)
{
	ContentRules limit;
	for (size_t i = 0; i < ContentRules::kMaxPatterns; ++i)
		limit.local.push_back(std::string(196, 'x') + std::to_string(1000 + i));
	limit.check = limit.local;
	Writer w;
	limit.write(w);
	Reader r(w.ptr(), w.size());
	ContentRules result;
	REQUIRE(result.read(r));
	CHECK(result == limit);

	for (const char* blank : {"", " \t "})
	{
		Writer bad;
		bad.varu(1);
		bad.str(blank);
		bad.varu(0);
		Reader rb(bad.ptr(), bad.size());
		CHECK(!result.read(rb));
		CHECK(result == limit);
	}
}

TEST(content_compares_coop_in_any_path_component)
{
	const auto rules = parse_declaration("[local]\nconfigs/ui/\nconfigs/text/\nscripts/modxml_*.script\n"
		"configs/mod_system_coop.ltx\nconfigs/coop/game_schema.json\nconfigs/unlocalizers/unlocalizer_*.ltx\n"
		"configs/items/settings/npc_loadouts/mod_npc_loadouts_*.ltx\nconfigs/misc/task/tm_coop_*.ltx\n"
		"configs/scripts/radar/mod_*.ltx\n[check]\nconfigs/coop_content_*.ltx\n").rules;
	for (const std::string path : {"configs\\mod_system_coop.ltx", "scripts\\modxml_coop_menu.script",
		"configs\\coop\\game_schema.json", "configs\\unlocalizers\\unlocalizer_coop_ui.ltx",
		"configs\\items\\settings\\npc_loadouts\\mod_npc_loadouts_coop.ltx", "configs\\misc\\task\\tm_coop_scorcher.ltx",
		"configs\\scripts\\radar\\mod_radar_coop_scorcher.ltx", "configs\\ui\\ui_coop_menu.xml",
		"configs\\text\\eng\\st_coop_menu.xml", "configs\\ui\\mycooppack\\menu.xml"})
	{
		CHECK_EQ(content_local(rules, path) ? path : "", "");
		Manifest full = {{"gamedata\\" + path, 1}};
		CHECK_EQ(content_filtered(full, rules).size(), size_t(1));
		CHECK_EQ(content_fingerprint(full, rules), manifest_fingerprint(full));
	}
	CHECK(!content_local(rules, "CONFIGS/UI/MyCoOpPack/menu.xml"));
	CHECK(content_local(rules, "CONFIGS/CoOp_Content_pack.LTX"));
	CHECK(content_local(rules, "configs/ui/menu.xml"));
}

TEST(content_fingerprint_manifest_benchmark)
{
	ContentRules rules;
	for (size_t i = 0; i < 128; ++i)
	{
		const auto id = std::to_string(1000 + i);
		rules.local.push_back("scripts\\visual_" + id + "_*.script");
		rules.check.push_back("scripts\\logic_" + id + "_*.script");
	}
	Manifest full;
	for (size_t i = 0; i < 22000; ++i)
		full.push_back({"gamedata\\scripts\\level_object_" + std::to_string(i) + ".script", i});
	const auto expected = manifest_fingerprint(full);
	const auto start = std::chrono::steady_clock::now();
	const auto got = content_fingerprint(full, rules);
	const auto ms = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - start).count();
	std::printf("content_fingerprint (22000 entries, 128 local + 128 check): %.2f ms\n", ms);
	CHECK_EQ(got, expected);
	CHECK(ms < 1500.0);
}
