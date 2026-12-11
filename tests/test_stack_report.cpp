// Anomaly Coop unit tests: the stack report next to a minidump (coop_stack_report_rules.h, xrEngine/coop/coop_stack_report.cpp).
// A crash or a hang leaves, beside its dump in the logs folder, a text file with the frames of the thread: module and offset
// always, the function and source line when the symbols are there. A build without its .pdb still gives module+offset lines.
// Module and source paths are cut to file names, so the report carries no folder of the player's. Every process writes it the
// same way, in either mode: client, host, world server and map servers.
#include "test_util.h"

#include "coop_stack_report_rules.h"

#include <string>

using namespace coop::stack_report;

namespace
{
std::string line(uint32_t index, const Frame& f)
{
	char out[kLineSize];
	format_frame(out, sizeof(out), index, f);
	return out;
}
} // namespace

TEST(stack_report_file_name_of_a_path)
{
	CHECK_EQ(std::string(file_name_of("C:\\Games\\bin\\xrGame.dll")), std::string("xrGame.dll"));
	CHECK_EQ(std::string(file_name_of("src/xrGame/Actor.cpp")), std::string("Actor.cpp"));
	CHECK_EQ(std::string(file_name_of("plain.exe")), std::string("plain.exe"));
	CHECK_EQ(std::string(file_name_of("ends\\")), std::string());
	CHECK_EQ(std::string(file_name_of(nullptr)), std::string());
}

TEST(stack_report_frame_without_symbols_is_module_and_offset)
{
	Frame f;
	f.address = 0x7ff612341234;
	f.module = "D:\\Users\\someone\\Game\\bin\\xrEngine.exe";
	f.module_base = 0x7ff612340000;
	CHECK_EQ(line(0, f), std::string("#00 xrEngine.exe+0x1234"));
	f.module = "";
	CHECK_EQ(line(7, f), std::string("#07 0x00007ff612341234")); // no module holds it
}

TEST(stack_report_frame_with_symbols_and_lines)
{
	Frame f;
	f.address = 0x180012345;
	f.module = "xrGame.dll";
	f.module_base = 0x180000000;
	f.symbol = "CActor::shedule_Update";
	f.displacement = 0x2c;
	CHECK_EQ(line(3, f), std::string("#03 xrGame.dll+0x12345  CActor::shedule_Update+0x2c"));
	f.file = "E:\\build\\src\\xrGame\\Actor.cpp";
	f.line = 812;
	CHECK_EQ(line(3, f), std::string("#03 xrGame.dll+0x12345  CActor::shedule_Update+0x2c  (Actor.cpp:812)"));
	char tiny[8];
	format_frame(tiny, sizeof(tiny), 3, f); // cut, still terminated
	CHECK_EQ(std::string(tiny), std::string("#03 xrG"));
}

TEST(stack_report_modules_once_each)
{
	ModuleSet m;
	CHECK(!m.add(0));
	CHECK(m.add(0x1000));
	CHECK(m.add(0x2000));
	CHECK(m.add(0x1000));
	REQUIRE(m.count() == 2);
	CHECK_EQ(m.base(1), uint64_t(0x2000));
	for (uint64_t b = 3; m.count() < kMaxModules; ++b)
		CHECK(m.add(b << 12));
	CHECK(!m.add(0x99000));
	CHECK(m.add(0x2000)); // a known one still answers
}

TEST(stack_report_names_of_reports_and_dumps)
{
	char out[128];
	file_name(out, sizeof(out), "AnomalyCoopDX11AVX", "hang", "mdmp", 2026, 12, 11, 9, 5, 7);
	CHECK_EQ(std::string(out), std::string("AnomalyCoopDX11AVX_hang_20261211-090507.mdmp"));
	file_name(out, sizeof(out), "a b/c", "crash", "stack.txt", 2026, 1, 2, 3, 4, 5);
	CHECK_EQ(std::string(out), std::string("a_b_c_crash_20260102-030405.stack.txt"));
	file_name(out, sizeof(out), "", "hang", "mdmp", 2026, 1, 2, 3, 4, 5);
	CHECK_EQ(std::string(out), std::string("game_hang_20260102-030405.mdmp"));

	REQUIRE(report_path_of("E:\\g\\logs\\x_hang_1.mdmp", out, sizeof(out)));
	CHECK_EQ(std::string(out), std::string("E:\\g\\logs\\x_hang_1.stack.txt"));
	REQUIRE(report_path_of("E:\\g.v2\\logs\\dump", out, sizeof(out))); // a dot in a folder is no extension
	CHECK_EQ(std::string(out), std::string("E:\\g.v2\\logs\\dump.stack.txt"));
	CHECK(!report_path_of("E:\\g\\logs\\x.mdmp", out, 12));
}
