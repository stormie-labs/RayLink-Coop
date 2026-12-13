#include "test_util.h"
#include "coop_game_link_rules.h"

using namespace coop::game_link;

TEST(rl_format_round_trip)
{
	for (const char* line : {"@rl hello v=1 run=42", "@rl join addr=127.0.0.1:51234 link=18446744073709551615",
		"@rl activity v=1 seq=15 state=coop_host port=27960 players=2 max=8 link=0"})
	{
		Event e;
		REQUIRE(parse(line, e));
		CHECK_EQ(format(e), std::string(line));
	}
	for (State state : {State::Menu, State::Loading, State::Single, State::CoopJoining, State::CoopGuest,
		State::WorldJoining, State::WorldPlayer})
	{
		Event e;
		REQUIRE(parse(format(activity(9, {state})), e));
		CHECK(e.data.state == state);
	}
}

TEST(rl_format_fields_and_extensions)
{
	const std::string text = "ник a=b \"c\" \\";
	std::string got;
	CHECK(coop::rl_line::fields("x=" + coop::rl_line::value(text), 0,
		[&](const std::string&, const std::string& v) { got = v; }));
	CHECK_EQ(got, text);
	Event e;
	CHECK(parse("@rl notice something new", e) && e.kind == Kind::Unknown);
	CHECK(parse("@rl peer link=1", e) && e.kind == Kind::Unknown);
	CHECK(parse("@rl hello v=1 new=1 new=2 run=8", e) && e.run == 8);
	CHECK(parse("@rl hello run=7 a=b=c x=\"a b=c\" v=1", e) && e.run == 7);
}

TEST(rl_format_invalid_and_framing)
{
	Event e;
	const std::string join = "@rl join addr=127.0.0.1:5142 link=19";
	CHECK(parse(join + " v=1", e) && format(e) == join);
	for (const char* suffix : {" v=2", " v=01", " v=\"\"", " v=1 v=1", " ext=a\rb"})
		CHECK(!parse(join + suffix, e));
	CHECK(!parse(join + " ext=a" + '\0' + "b", e));
	for (const char* bad : {"@rl hello v=1", "@rl hello v=1 run=2 run=3", "@rl hello v=2 run=3", "@rl hello v=1 run=\"2",
		"@rl hello v=1 run=\"2\"foo=x", "@rl activity v=1 seq=1 state=menu port=0 players=0 max=0",
		"@rl join addr=127.0.0.1:65536 link=7", "@rl join addr=127.0.0.1:0 link=7", "@rl join addr=127.0.0.2:1 link=7",
		"@rl join addr=127.0.0.1:123 link=0", "@rl join addr=127.0.0.1:123 link=18446744073709551616"})
		CHECK(!parse(bad, e));
	Frames input;
	std::vector<std::string> lines;
	auto feed = [&](const std::string& chunk) {
		input.feed(chunk, [&](const std::string& line) { lines.push_back(line); });
	};
	feed(std::string(4097, 'x') + "@rl hello v=1 run=1\n" + std::string(4096, 'a') + "\r");
	feed("\n@rl hel");
	feed("lo v=1 run=2\n@rl hello v=1 run=3");
	REQUIRE(lines.size() == 2);
	CHECK(lines.front().size() == 4096);
	CHECK_EQ(lines.back(), std::string("@rl hello v=1 run=2"));
}
