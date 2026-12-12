// Anomaly Coop unit tests: the local console port (coop_console_port_rules.h, xrEngine/coop/coop_console_port.cpp).
// A tool on the same PC (a stand script, an agent) sends console lines over TCP and the game runs them on its main thread as
// typed ones. The port opens only with -console_port on the command line, listens on the loopback address alone and never on
// another one: there is no setting that opens it to the network. A line is plain text up to kMaxLine bytes; a longer one, or one
// with a control byte, is refused whole with a reply, never cut or run in part. The queue to the main thread is bounded and a
// line it cannot take is refused with a reply, not dropped. Every process with a console has the port, in either mode, and a
// line does the same thing as when it is typed into that process's console. Only a tool that can read the files of this PC user
// gets in: the first line must be the port's token, made anew at every start and written to a file beside the process's log
// (never into the log); a connection without it, or anything that looks like HTTP (a web page sending to the loopback
// address), is closed at once. A reply the tool does not take, or the port stopping, ends the connection too.
#include "test_util.h"

#include "coop_console_port_rules.h"

#include <cstring>
#include <string>
#include <vector>

using namespace coop::console_port;

namespace
{
struct Fed
{
	std::vector<std::string> lines;
	std::vector<Refusal> refused;
};

Fed feed(LineSplitter& split, const std::string& bytes)
{
	Fed out;
	split.feed(bytes.data(), bytes.size(), [&](std::string_view line) { out.lines.emplace_back(line); },
		[&](Refusal why) { out.refused.push_back(why); });
	return out;
}
} // namespace

TEST(console_port_is_off_without_its_key)
{
	Options o;
	const char* error = nullptr;
	CHECK(parse_options("-skip_intro -nosound", o, error));
	CHECK(!o.on);
	CHECK(error == nullptr);
	CHECK(parse_options("-console_portable", o, error)); // a longer key is not this one
	CHECK(!o.on);
	CHECK(parse_options(nullptr, o, error));
	CHECK(!o.on);
}

TEST(console_port_key_alone_takes_the_default_port)
{
	Options o;
	const char* error = nullptr;
	REQUIRE(parse_options("-nosound -console_port -skip_intro", o, error));
	CHECK(o.on);
	CHECK_EQ(o.port, kDefaultPort);
	REQUIRE(parse_options("-console_port", o, error));
	CHECK(o.on);
	CHECK_EQ(o.port, kDefaultPort);
}

TEST(console_port_key_with_a_number_takes_that_port)
{
	Options o;
	const char* error = nullptr;
	REQUIRE(parse_options("-console_port 40123 -nosound", o, error));
	CHECK(o.on);
	CHECK_EQ(o.port, uint16_t(40123));
}

TEST(console_port_refuses_a_port_out_of_range_and_stays_off)
{
	const char* bad[] = {"-console_port 80", "-console_port 65536", "-console_port 0", "-console_port 4x000",
		"-console_port 0040123"};
	for (const char* line : bad)
	{
		Options o;
		const char* error = nullptr;
		CHECK(!parse_options(line, o, error));
		CHECK(!o.on);
		CHECK(error != nullptr);
	}
}

TEST(console_port_listens_on_the_loopback_address_only)
{
	// 127.0.0.1 in network byte order is what the socket binds; nothing else is ever produced
	static_assert(kListenAddress == 0x7f000001u, "the console port listens on 127.0.0.1");
}

TEST(console_port_splits_lines_on_lf_and_crlf_and_keeps_a_part_for_later)
{
	LineSplitter split;
	Fed a = feed(split, "stat_fps\r\nr__framelimit 60\nhud_");
	REQUIRE(a.lines.size() == 2);
	CHECK(a.lines[0] == "stat_fps");
	CHECK(a.lines[1] == "r__framelimit 60");
	CHECK(a.refused.empty());
	Fed b = feed(split, "weapon 0\n");
	REQUIRE(b.lines.size() == 1);
	CHECK(b.lines[0] == "hud_weapon 0");
}

TEST(console_port_trims_blanks_and_skips_empty_lines)
{
	LineSplitter split;
	Fed a = feed(split, "   \n\t  perf_overlay 2 \t\r\n\n");
	REQUIRE(a.lines.size() == 1);
	CHECK(a.lines[0] == "perf_overlay 2");
	CHECK(a.refused.empty());
}

TEST(console_port_refuses_an_overlong_line_whole_and_goes_on)
{
	LineSplitter split;
	const std::string longline(kMaxLine + 1, 'a');
	// the long line comes in two pieces: it is refused once, at its end, and nothing of it runs
	Fed a = feed(split, longline.substr(0, 700));
	CHECK(a.lines.empty());
	CHECK(a.refused.empty());
	Fed b = feed(split, longline.substr(700) + "\nquit_not\n");
	REQUIRE(b.refused.size() == 1);
	CHECK(b.refused[0] == Refusal::TooLong);
	REQUIRE(b.lines.size() == 1);
	CHECK(b.lines[0] == "quit_not");
	Fed c = feed(split, std::string(kMaxLine, 'b') + "\n"); // exactly the limit passes
	CHECK_EQ(c.lines.size(), size_t(1));
	CHECK(c.refused.empty());
}

TEST(console_port_refuses_a_line_with_a_control_byte)
{
	LineSplitter split;
	Fed a = feed(split, std::string("cfg_save\0x\nok_line\n", 19));
	REQUIRE(a.refused.size() == 1);
	CHECK(a.refused[0] == Refusal::ControlByte);
	REQUIRE(a.lines.size() == 1);
	CHECK(a.lines[0] == "ok_line");
	Fed b = feed(split, "bell\x07here\n");
	CHECK_EQ(b.refused.size(), size_t(1));
	CHECK(b.lines.empty());
}

TEST(console_port_queue_is_bounded_and_says_so)
{
	Queue q;
	for (size_t i = 0; i < kMaxQueued; ++i)
		CHECK(q.push("x"));
	CHECK(!q.push("one too many"));
	CHECK_EQ(q.refused(), uint32_t(1));
	std::vector<std::string> taken;
	q.take(taken);
	CHECK_EQ(taken.size(), kMaxQueued);
	CHECK(q.push("room again"));
}

TEST(console_port_replies_name_the_refusal)
{
	CHECK(std::string(reply_of(Refusal::TooLong)).find("long") != std::string::npos);
	CHECK(std::string(reply_of(Refusal::ControlByte)).find("control") != std::string::npos);
	CHECK(std::string(reply_of(Refusal::QueueFull)).find("busy") != std::string::npos);
	CHECK(reply_of(Refusal::TooLong)[0] == '!');
}

TEST(console_port_token_is_hex_of_its_bytes)
{
	uint8_t bytes[kTokenBytes];
	for (size_t i = 0; i < kTokenBytes; ++i)
		bytes[i] = uint8_t(i * 17);
	char text[kTokenSize];
	token_text(bytes, text);
	CHECK_EQ(std::string(text), std::string("00112233445566778899aabbccddeeff"));
	CHECK_EQ(std::string(text).size(), kTokenBytes * 2);
}

TEST(console_port_token_file_lies_beside_the_log)
{
	char out[64];
	CHECK(token_path("game\\appdata\\logs\\xray_me.log", out, sizeof(out)));
	CHECK_EQ(std::string(out), std::string("game\\appdata\\logs\\xray_me.console_port_token"));
	CHECK(token_path("game\\a.b\\log", out, sizeof(out))); // a dot in a folder is no extension
	CHECK_EQ(std::string(out), std::string("game\\a.b\\log.console_port_token"));
	CHECK(token_path("logs/x.y.log", out, sizeof(out)));
	CHECK_EQ(std::string(out), std::string("logs/x.y.console_port_token"));
	CHECK(!token_path("", out, sizeof(out))); // no log yet: no token file, the port stays closed
	CHECK(!token_path(nullptr, out, sizeof(out)));
	char small[8];
	CHECK(!token_path("game\\logs\\xray_me.log", small, sizeof(small)));
}

TEST(console_port_knows_http_when_it_sees_it)
{
	CHECK(looks_like_http("GET / HTTP/1.1"));
	CHECK(looks_like_http("POST /run HTTP/1.1"));
	CHECK(looks_like_http("OPTIONS * HTTP/1.1"));
	CHECK(looks_like_http("PRI * HTTP/2.0"));
	CHECK(looks_like_http("Host: 127.0.0.1:47390"));
	CHECK(looks_like_http("host: localhost"));
	CHECK(looks_like_http("User-Agent: Mozilla/5.0"));
	CHECK(looks_like_http("Origin: http://example.com"));
	CHECK(looks_like_http("Content-Length: 12"));
	CHECK(looks_like_http("Sec-Fetch-Mode: no-cors"));
	CHECK(looks_like_http("anything /path HTTP/1.0"));
	CHECK(!looks_like_http("g_god 1"));
	CHECK(!looks_like_http("get_info"));
	CHECK(!looks_like_http("host_start"));
	CHECK(!looks_like_http("say hello: world"));
	CHECK(!looks_like_http("perf_overlay 2"));
}

namespace
{
const char* const kToken = "00112233445566778899aabbccddeeff";

// One connection of the port: what was queued and what was answered.
struct Conversation
{
	Talk talk{kToken};
	std::vector<std::string> pushed;
	std::vector<std::string> replies;
	bool queue_full = false;
	bool stopping = false;
	int sends_left = 1000; // a tool that stops taking replies after this many

	bool feed(const std::string& bytes)
	{
		return talk.feed(bytes.data(), bytes.size(),
			[this](std::string_view line) {
				if (queue_full)
					return false;
				pushed.emplace_back(line);
				return true;
			},
			[this](const char* text) {
				if (sends_left <= 0)
					return false;
				--sends_left;
				replies.emplace_back(text);
				return true;
			},
			[this] { return stopping; });
	}
};
} // namespace

TEST(console_port_first_line_is_the_token)
{
	Conversation c;
	CHECK(c.feed(std::string(kToken) + "\r\ng_god 1\n"));
	CHECK(c.talk.open());
	CHECK(c.pushed == std::vector<std::string>{"g_god 1"}); // the token itself never runs
	CHECK(c.replies == (std::vector<std::string>{"ok\n", "ok\n"}));
	// the token may come in parts
	Conversation d;
	CHECK(d.feed(std::string(kToken).substr(0, 10)));
	CHECK(d.feed(std::string(kToken).substr(10) + "\nhud_draw 0\n"));
	CHECK(d.pushed == std::vector<std::string>{"hud_draw 0"});
}

TEST(console_port_closes_without_the_token)
{
	Conversation c;
	CHECK(!c.feed("g_god 1\nmore lines\n"));
	CHECK(c.pushed.empty());
	CHECK(!c.talk.open());
	CHECK_EQ(c.replies.size(), size_t(1));
	CHECK(c.replies[0] == std::string(reply_of(Close::NoToken)));
	// a near miss is no token
	Conversation d;
	CHECK(!d.feed(std::string(kToken).substr(1) + "\n"));
	// a line refused by its form before the token closes too
	Conversation e;
	CHECK(!e.feed(std::string(kMaxLine + 5, 'x') + "\n" + kToken + "\n"));
	CHECK(!e.talk.open());
	// a port that has no token lets nobody in
	Talk none{""};
	CHECK(!none.feed("x\n", 2, [](std::string_view) { return true; }, [](const char*) { return true; }, [] { return false; }));
}

TEST(console_port_closes_on_http)
{
	// a web page sending to the loopback address: its request line comes first
	Conversation c;
	CHECK(!c.feed("POST / HTTP/1.1\r\nHost: 127.0.0.1:47390\r\n\r\n" + std::string(kToken) + "\ng_god 1\n"));
	CHECK(c.pushed.empty());
	CHECK(c.replies == std::vector<std::string>{reply_of(Close::Http)});
	// after the token too
	Conversation d;
	CHECK(!d.feed(std::string(kToken) + "\nHost: localhost\ng_god 1\n"));
	CHECK(d.pushed.empty());
	CHECK(std::string(reply_of(Close::Http)).find("HTTP") != std::string::npos);
	CHECK(reply_of(Close::NoToken)[0] == '!');
}

TEST(console_port_after_the_token_refusals_keep_the_connection)
{
	Conversation c;
	CHECK(c.feed(std::string(kToken) + "\n" + std::string(kMaxLine + 5, 'x') + "\nnext\n"));
	CHECK(c.pushed == std::vector<std::string>{"next"});
	CHECK(c.replies == (std::vector<std::string>{"ok\n", reply_of(Refusal::TooLong), "ok\n"}));
	c.queue_full = true;
	CHECK(c.feed("one more\n"));
	CHECK(c.replies.back() == std::string(reply_of(Refusal::QueueFull)));
}

TEST(console_port_a_stopping_port_runs_nothing_more)
{
	Conversation c;
	CHECK(c.feed(std::string(kToken) + "\n"));
	c.stopping = true;
	CHECK(!c.feed("g_god 1\n"));
	CHECK(c.pushed.empty());
}

TEST(console_port_a_failed_reply_ends_the_connection)
{
	// the tool takes the token's answer and no more: the first failed reply ends it, the lines after it do not run
	Conversation c;
	c.sends_left = 1;
	CHECK(!c.feed(std::string(kToken) + "\nfirst\nsecond\nthird\n"));
	CHECK(c.pushed == std::vector<std::string>{"first"});
	CHECK(!c.feed("fourth\n"));
	CHECK(c.pushed == std::vector<std::string>{"first"});
}

// A connection that has not sent the token within kTokenWaitMs is closed: it would hold the port's one place for good.
TEST(console_port_waits_for_the_token_a_bounded_time)
{
	static_assert(kTokenWaitMs == 5000, "the token comes within five seconds");
	std::vector<std::string> replies;
	const auto send = [&replies](const char* text) {
		replies.emplace_back(text);
		return true;
	};
	const auto push = [](std::string_view) { return true; };
	const auto running = [] { return false; };
	Talk silent(kToken, 1000);
	CHECK(silent.waiting(1000, send));
	CHECK(silent.waiting(5999, send));
	CHECK(replies.empty());
	CHECK(!silent.waiting(6000, send));
	CHECK(replies == std::vector<std::string>{"! closed: no token\n"});
	CHECK(!silent.feed("x\n", 2, push, send, running)); // nothing more after the close
	CHECK_EQ(replies.size(), size_t(1));
	// a part of the token in time is no token
	Talk slow(kToken, 1000);
	CHECK(slow.feed(kToken, 10, push, send, running));
	CHECK(!slow.waiting(6000, send));
	// the token in time: no limit after it
	Talk quick(kToken, 1000);
	CHECK(quick.feed((std::string(kToken) + "\n").c_str(), std::strlen(kToken) + 1, push, send, running));
	CHECK(quick.waiting(1000000, send));
	// a clock read out of order keeps waiting
	Talk back(kToken, 1000);
	CHECK(back.waiting(500, send));
}
