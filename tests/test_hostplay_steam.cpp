// Steam supplies addresses without a link. Only a repeat of the active address leaves the session alone.
#include "test_util.h"
#include "coop_game_launch.h"
#include "coop_mode.h"

namespace
{
class QuietLayer final : public coop::Layer
{
public:
	const char* name() const override { return "quiet"; }
	bool boot_frame() override { return false; }
	coop::Mode* mode_of(coop::Entry, coop::SessionMode) override { return nullptr; }
};
} // namespace

TEST(hostplay_steam_a_layer_asks_no_join_by_default)
{
	QuietLayer l;
	std::string address = "unchanged", via = "nobody";
	uint64_t link = 17;
	CHECK(!l.join_request(address, via, link));
	CHECK_EQ(address, std::string("unchanged"));
	CHECK_EQ(via, std::string("nobody"));
	CHECK_EQ(link, 17u);
}

TEST(hostplay_steam_repeat_switch_and_retry)
{
	using namespace coop::game_link;
	Launch launch;
	const std::string a = "127.0.0.1:5445", b = "127.0.0.1:5446";
	std::vector<std::string> calls;
	bool active = false;
	auto invite = [&](const std::string& address) {
		launch.invite(active, address, 0, [&] {
			calls.push_back("stop " + launch.connect);
			launch.clear_request();
			launch.end();
			active = false;
		});
		launch.step(active, active, 100, [&](const std::string& to) {
			calls.push_back(to);
			launch.started(Start::Automatic);
			active = true;
		});
	};
	invite(a);
	invite(a);
	CHECK(launch.welcomed && launch.connect_tries == 1 && launch.next_connect == 5100);
	invite(b);
	CHECK(!launch.welcomed && launch.connect_tries == 1);
	invite(b);
	invite(a);
	const std::vector<std::string> expected{a, "stop " + a, b, "stop " + b, a};
	CHECK(calls == expected);
	launch.end();
	active = false;
	invite(a);
	CHECK_EQ(calls.size(), expected.size() + 1);
	CHECK_EQ(calls.back(), a);
	CHECK(!launch.current.id && launch.current.target.empty());
}
