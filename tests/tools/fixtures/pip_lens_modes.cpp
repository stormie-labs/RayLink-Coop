// The process kinds of tests/support/fake_mode.h for the lens view's chain (pip_lens_chain.cpp): the kind a run plays becomes the
// process's mode, so coop::mode() answers in it as that kind's real mode answers (tests/test_mode_answers.cpp checks the rows).
#include "support/fake_mode.h"

#include <cstring>
#include <memory>

namespace
{
std::unique_ptr<t::FakeMode> g_mode;
}

namespace coop
{
Mode& mode()
{
	return *g_mode;
}
} // namespace coop

// The kind `name` of MODE_CASES becomes this process's mode; false when no kind has that name. `actor_is_player`: the answer of
// the installed mode, asked as the engine asks it.
bool install_mode_case(const char* name, bool& actor_is_player)
{
	const t::ModeCase& kind = t::mode_case(name);
	if (std::strcmp(kind.name, name))
		return false;
	g_mode = std::make_unique<t::FakeMode>(kind);
	actor_is_player = coop::mode().actor_is_player();
	return true;
}
