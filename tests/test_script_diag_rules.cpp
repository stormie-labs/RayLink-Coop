// Anomaly Coop unit tests: the Busy Hands report of a destroyed script object (xrCoop/coop_script_diag_rules.h). Live: the log
// had only "top of the stack: number" and an empty stack, so neither the object nor the script was known. The wrapper now keeps
// its id and section, and the line names them with the Lua thread the call came from. The engine glue
// (xrGame/coop/coop_script_diag.cpp) is checked by the build and the log.
#include "test_util.h"

#include "coop_script_diag_rules.h"

#include <string>

using namespace coop::script_diag;

namespace
{
std::string line_of(const Identity* who, const char* thread)
{
	char out[320];
	format_line(out, sizeof out, who, thread);
	return out;
}
} // namespace

TEST(script_diag_line_names_object_and_thread)
{
	const Identity who = make_identity(1234, "wpn_ak74");
	CHECK_EQ(line_of(&who, "the script thread xr_conditions"),
	    std::string("[BusyHandsDebug] destroyed object: id=1234 section=wpn_ak74; from the script thread xr_conditions"));
}

TEST(script_diag_line_with_missing_parts)
{
	CHECK_EQ(line_of(nullptr, "no engine script thread"),
	    std::string("[BusyHandsDebug] destroyed object: no wrapper (null); from no engine script thread"));
	const Identity unknown;
	CHECK_EQ(line_of(&unknown, nullptr), std::string("[BusyHandsDebug] destroyed object: id=65535 section=?; from ?"));
}

TEST(script_diag_section_is_cut_to_its_field)
{
	const Identity who = make_identity(7, std::string(100, 'x').c_str());
	CHECK_EQ(std::string(who.section).size(), kSectionMax);
	CHECK_EQ(make_identity(7, nullptr).section[0], '\0');
}

TEST(script_diag_throttle_writes_three_then_every_thousandth)
{
	Throttle t;
	int written = 0;
	for (int i = 0; i < 2000; ++i)
		written += t.should_log(5) ? 1 : 0;
	CHECK_EQ(written, 5); // 3 first, the 1000th and the 2000th
	CHECK(t.should_log(6)); // another object is never silent
}

TEST(script_diag_throttle_restarts_past_its_table)
{
	Throttle t;
	for (uint32_t k = 0; k < Throttle::kKeys; ++k)
		CHECK(t.should_log(k));
	CHECK(t.should_log(100000)); // a new key past the limit: the table starts again, the key is written
	CHECK(t.should_log(0)); // 0 was dropped with the table: counted anew
}
