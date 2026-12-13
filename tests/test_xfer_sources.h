#pragma once
#include <filesystem>
#include <fstream>
#include <sstream>

// Wiring may move between the transfer owners. Read each implementation once, including private declarations.
inline std::string xfer_sources()
{
	const auto dir = std::filesystem::path(__FILE__).parent_path().parent_path() / "engine/src/xrGame/coop/srv";
	std::ostringstream result;
	for (const auto& file : std::filesystem::directory_iterator(dir))
	{
		const auto& path = file.path();
		if (path.stem().string().find("coop_levels_xfer") != 0 || (path.extension() != ".cpp" && path.extension() != ".h"))
			continue;
		std::ifstream in(path);
		REQUIRE(in.is_open());
		result << in.rdbuf() << '\n';
	}
	return result.str();
}
