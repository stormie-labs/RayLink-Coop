// Anomaly Coop unit tests: why a map server hands a grant back at once, and the lines that say it (xrCoop/srv/coop_grant_rules.h).
// The production bind_squad over these rules runs in tests/test_s6_npc_paths.py.
#include "test_util.h"

#include "srv/coop_grant_rules.h"

#include <string>

namespace grant = coop::levels::grant;

// A squad from the wire binds only when every member is here as a free offline creature; the first that is not says why.
TEST(grant_member_refusal_names_the_member_test_that_failed)
{
	CHECK(grant::member_refusal(true, false, false, true) == grant::Refusal::None);
	CHECK(grant::member_refusal(false, false, false, false) == grant::Refusal::MemberAbsent);
	CHECK(grant::member_refusal(true, true, false, true) == grant::Refusal::MemberOnline);
	CHECK(grant::member_refusal(true, true, true, true) == grant::Refusal::MemberOnline);
	CHECK(grant::member_refusal(true, false, true, true) == grant::Refusal::MemberHeld);
	CHECK(grant::member_refusal(true, false, false, false) == grant::Refusal::MemberNotCreature);
}

TEST(grant_refusals_have_their_own_words)
{
	const grant::Refusal all[] = {grant::Refusal::NotHere, grant::Refusal::OnlineHere, grant::Refusal::BadState,
	    grant::Refusal::MemberAbsent, grant::Refusal::MemberOnline, grant::Refusal::MemberHeld, grant::Refusal::MemberNotCreature,
	    grant::Refusal::BadMember, grant::Refusal::OtherLevel};
	for (size_t i = 0; i < std::size(all); ++i)
	{
		CHECK(std::string(grant::refusal_text(all[i])) != "none");
		for (size_t j = 0; j < i; ++j)
			CHECK(std::string(grant::refusal_text(all[i])) != grant::refusal_text(all[j]));
	}
	CHECK_EQ(std::string(grant::refusal_text(grant::Refusal::MemberOnline)), std::string("is online here"));
	CHECK_EQ(std::string(grant::refusal_text(grant::Refusal::OtherLevel)), std::string("it walked off this level on the world server"));
}

// A squad handed back again and again is said once in full; the rest only count, but for every 100th hand-back of all.
TEST(grant_handback_lines_are_budgeted)
{
	CHECK(grant::handback_line(true, 1));
	CHECK(grant::handback_line(true, 57));
	CHECK(!grant::handback_line(false, 2));
	CHECK(!grant::handback_line(false, 99));
	CHECK(grant::handback_line(false, 100));
	CHECK(grant::handback_line(false, 200));
	CHECK(!grant::handback_line(false, 201));
}
