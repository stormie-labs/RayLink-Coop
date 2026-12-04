// Executes the engine's own cmd_param (xrGame/coop/coop_manager.cpp: the value of a co-op key of the command line), cut out by
// tests/tools/test_command_line_case.py into command_line_case.inc, over a stand-in of Core.Params and GetCommandLineA, with the
// real xrCoop/coop_text.h.
//
// Core.Params is the process's command line lower-cased in place (xrCore.cpp), then the lines of an optional commandline.txt
// appended. The launcher starts the game with -coop_nick <the profile's name>, which keeps its letters: "StormIe" must not
// become "stormie" in the game. A value the raw command line does not hold at the same place stays as read.
// One scenario per run: command_line_case.exe <scenario>.
#include <cstdio>
#include <cstring>
#include <string>

#include "coop_text.h"

typedef const char* LPCSTR;
typedef std::string xr_string;

namespace
{
int g_failures = 0;
void check(bool ok, const char* what)
{
	if (!ok)
	{
		std::fprintf(stderr, "FAIL: %s\n", what);
		++g_failures;
	}
}
std::string g_raw;
std::string g_params;
} // namespace

const char* GetCommandLineA() { return g_raw.c_str(); }
struct CoreStub
{
	char* Params;
} Core;

namespace coop
{
namespace
{
#include "command_line_case.inc"
} // namespace
} // namespace coop

namespace
{
// The game's start: the raw line, and Core.Params as xrCore makes it (the raw line lower-cased, then `appended`).
void start(const char* raw, const char* appended = "")
{
	g_raw = raw;
	g_params = raw;
	for (char& c : g_params)
		c = coop::ascii::lower(c);
	g_params += appended;
	Core.Params = &g_params[0];
}

std::string param(const char* key, bool* found = nullptr)
{
	xr_string v = "<untouched>";
	const bool ok = coop::cmd_param(key, v);
	if (found)
		*found = ok;
	return ok ? v : std::string("<absent>");
}

void expect(const char* key, const char* want)
{
	const std::string got = param(key);
	if (got != want)
	{
		std::fprintf(stderr, "FAIL: %s is '%s', want '%s'\n", key, got.c_str(), want);
		++g_failures;
	}
}
} // namespace

int main(int argc, char** argv)
{
	const char* scenario = argc > 1 ? argv[1] : "";
	if (!std::strcmp(scenario, "launcher_nick"))
	{
		start("\"E:\\Games\\Anomaly\\bin\\AnomalyDX11AVX.exe\" -coop_nick StormIe_01 -coop_connect Host.Example:27960");
		expect("-coop_nick", "StormIe_01");
		expect("-coop_connect", "Host.Example:27960");
	}
	else if (!std::strcmp(scenario, "numbers"))
	{
		start("AnomalyDX11.exe -coop_host 27960 -coop_autostatus 5");
		expect("-coop_host", "27960");
		expect("-coop_autostatus", "5");
	}
	else if (!std::strcmp(scenario, "key_without_value"))
	{
		start("AnomalyDX11.exe -coop_host -coop_nick Kent");
		expect("-coop_host", "");
		expect("-coop_nick", "Kent");
	}
	else if (!std::strcmp(scenario, "commandline_txt"))
	{
		// a key of commandline.txt is in Core.Params only: its value stays as read
		start("AnomalyDX11.exe -coop_connect 10.0.0.7", " -coop_nick fromfile");
		expect("-coop_nick", "fromfile");
		expect("-coop_connect", "10.0.0.7");
	}
	else if (!std::strcmp(scenario, "absent"))
	{
		start("AnomalyDX11.exe -coop_nickname Kent");
		bool found = true;
		param("-coop_nick", &found);
		check(!found, "a longer key with the same beginning is not -coop_nick");
	}
	else
	{
		std::fprintf(stderr, "unknown scenario '%s'\n", scenario);
		return 2;
	}
	std::printf("%s: %d failure(s)\n", scenario, g_failures);
	return g_failures == 0 ? 0 : 1;
}
