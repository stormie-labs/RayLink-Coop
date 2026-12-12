// Anomaly Coop unit tests: where the engine's file system took a file from (coop_fs_origin_rules.h, xrCore/fs_origin.h), as
// coop_lua_profile print shows it beside each script file. Only what the file system knows: the archive the file was
// registered from, or the folder of a loose file; a path below the game's root, else only the archive's file name or the last
// folder, so no full path (and no account name in it) reaches the log. The engine knows no mod and no mod manager: the text
// never names one. It is the same in every process and either mode.
#include "test_util.h"

#include "coop_fs_origin_rules.h"

#include <string>

using namespace coop::fs_origin;

namespace
{
std::string text(bool archive, const char* container, const char* root)
{
	char out[kTextSize];
	describe(out, sizeof(out), archive, container, root);
	return out;
}
} // namespace

TEST(fs_origin_below_the_root)
{
	CHECK_EQ(std::string(below("e:\\games\\anomaly\\gamedata\\x.script", "E:/Games/Anomaly/")),
		std::string("gamedata\\x.script"));
	CHECK_EQ(std::string(below("e:\\games\\anomaly\\db\\a.db0", "e:\\games\\anomaly")), std::string("db\\a.db0"));
	CHECK(below("e:\\games\\anomalyx\\a.db0", "e:\\games\\anomaly") == nullptr); // a sibling folder is not below
	CHECK(below("e:\\games", "e:\\games\\anomaly\\") == nullptr);
	CHECK(below("e:\\games\\anomaly", "e:\\games\\anomaly") == nullptr); // the root itself
	CHECK(below("x", "") == nullptr);
	CHECK(below(nullptr, "e:\\") == nullptr);
}

TEST(fs_origin_loose_file_names_its_folder)
{
	const char* root = "e:\\games\\anomaly\\";
	CHECK_EQ(text(false, "e:\\games\\anomaly\\gamedata\\scripts\\coop_core.script", root),
		std::string("folder gamedata\\scripts"));
	CHECK_EQ(text(false, "e:\\games\\anomaly\\fsgame.ltx", root), std::string("folder (the game's root)"));
	// outside the root: the last folder only, never the full path
	CHECK_EQ(text(false, "c:\\users\\someone\\virtual\\gamedata\\scripts\\a.script", root), std::string("folder scripts"));
}

TEST(fs_origin_archive_names_the_archive)
{
	const char* root = "e:\\games\\anomaly\\";
	CHECK_EQ(text(true, "e:\\games\\anomaly\\db\\configs.db", root), std::string("archive db\\configs.db"));
	CHECK_EQ(text(true, "d:\\elsewhere\\packs\\extra.db0", root), std::string("archive extra.db0"));
}

TEST(fs_origin_unknown_file)
{
	CHECK_EQ(text(false, nullptr, "e:\\"), std::string("not in the file system"));
	CHECK_EQ(text(true, "", "e:\\"), std::string("not in the file system"));
	char tiny[8];
	describe(tiny, sizeof(tiny), true, "e:\\a\\b.db", "e:\\");
	CHECK_EQ(std::string(tiny), std::string("archive"));
}
