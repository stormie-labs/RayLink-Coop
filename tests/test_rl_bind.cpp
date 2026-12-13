#include "test_util.h"
#include "coop_game_link.h"
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>

using namespace coop::game_link;

namespace
{
const std::string session_id = "0123456789abcdef0123456789abcdef";
const std::string attempt_id = "123456789abcdef0123456789abcdef0";
const std::string connection_id = "abcdef0123456789abcdef0123456789";
const std::string bind_line = R"(@rl bind {"v":1,"op":"bind","session_id":")" + session_id +
	R"(","generation":18446744073709551615,"attempt_id":")" + attempt_id + R"(","connection_id":")" + connection_id +
	R"(","purpose":"check","src_port":51001,"dst_port":5445,"ttl_ms":10000})";
const std::string unbind_line = R"(@rl unbind {"v":1,"op":"unbind","connection_id":")" + connection_id + R"("})";
const std::string unbound = R"(@rl unbound {"v":1,"op":"unbound","connection_id":")" + connection_id + "\"}\n";
const std::string bound = R"(@rl bound {"v":1,"op":"bound","connection_id":")" + connection_id + "\",\"ok\":";

std::string edit(std::string s, const std::string& from, const std::string& to)
{
	return s.replace(s.find(from), from.size(), to);
}

struct Sink : BindingReceiver
{
	std::atomic<unsigned> binds{0}, unbinds{0}, cancelled{0};
	Bound bind(const Binding& b) override
	{
		++binds;
		return b.session_id == session_id && b.attempt_id == attempt_id && b.connection_id == connection_id &&
			b.dst_port == 5445 ? Bound::Ok : Bound::Conflict;
	}
	void unbind(const std::string& connection) override { if (connection == connection_id) ++unbinds; }
	void cancel_all() override { ++cancelled; }
};

struct Pipe
{
	std::wstring name = L"\\\\.\\pipe\\rl-bind-" + std::to_wstring(GetCurrentProcessId());
	wchar_t old[512]{};
	HANDLE handle = INVALID_HANDLE_VALUE;
	std::string received;
	Pipe()
	{
		GetEnvironmentVariableW(L"RAYLINK_GAME_LINK", old, 512);
		SetEnvironmentVariableW(L"RAYLINK_GAME_LINK", name.c_str());
		handle = CreateNamedPipeW(name.c_str(), PIPE_ACCESS_DUPLEX, PIPE_TYPE_BYTE | PIPE_NOWAIT, 1, 32768, 32768, 0, nullptr);
	}
	void close()
	{
		if (handle != INVALID_HANDLE_VALUE)
			CloseHandle(handle);
		handle = INVALID_HANDLE_VALUE;
	}
	~Pipe()
	{
		close();
		SetEnvironmentVariableW(L"RAYLINK_GAME_LINK", *old ? old : nullptr);
	}
	bool send(const std::string& text)
	{
		DWORD n = 0;
		return WriteFile(handle, text.data(), DWORD(text.size()), &n, nullptr) && n == text.size();
	}
	bool wait_for(const std::string& what)
	{
		return t::pump_until({}, 3000, [&] {
			char b[1024];
			DWORD n = 0;
			if (ReadFile(handle, b, sizeof(b), &n, nullptr))
				received.append(b, n);
			return received.find(what) != std::string::npos;
		});
	}
};

void commands(Audience audience, bool listener, bool attached)
{
	Pipe pipe;
	Sink sink;
	Link link;
	link.start(audience, attached ? &sink : nullptr);
	if (listener)
		link.listener(5445);
	const auto hello = "@rl hello v=1 run=" + std::to_string(GetCurrentProcessId()) + "\n";
	REQUIRE(pipe.wait_for(hello));
	link.publish({State::Single});
	REQUIRE(pipe.send("@rl join addr=127.0.0.1:5445 link=11\n" + edit(bind_line,"51001","0") + "\n" +
		bind_line + "\n" + unbind_line + "\r\n"));
	REQUIRE(pipe.wait_for(unbound));
	const auto reply = bound + (attached && listener ? "true,\"reason\":null}\n" : "false,\"reason\":\"CONFLICT\"}\n");
	CHECK(pipe.received.find(reply + unbound) != std::string::npos);
	std::string address, via;
	uint64_t request = 0;
	CHECK(link.join_request(address, via, request) == (audience == Audience::Player));
	if (audience == Audience::CommandsOnly)
		CHECK_EQ(pipe.received, hello + reply + unbound);
	CHECK_EQ(sink.binds.load(), attached && listener ? 1u : 0u);
	CHECK_EQ(sink.unbinds.load(), attached ? 1u : 0u);
	pipe.close();
	REQUIRE(t::pump_until({}, 3000, [&] { return link.lost(); }));
	link.stop();
	CHECK_EQ(sink.cancelled.load(), attached ? 1u : 0u);
}
}

TEST(rl_bind_valid)
{
	Binding b;
	REQUIRE(parse_binding(bind_line, b));
	CHECK(b.generation == UINT64_MAX && b.session_id == session_id && b.attempt_id == attempt_id && b.connection_id == connection_id);
	CHECK(b.src_port == 51001 && b.dst_port == 5445 && b.ttl_ms == 10000 && b.purpose == "check" && !b.remove);
	CHECK(parse_binding(edit(bind_line, "check", "join"), b) && b.purpose == "join");
	CHECK(parse_binding(edit(unbind_line, "\"v\":1", "\"\\u0076\" : 1"), b) && b.remove && b.connection_id == connection_id);
	CHECK_EQ(binding_reply(b, Bound::Ok), unbound.substr(0, unbound.size() - 1));
	REQUIRE(parse_binding(bind_line, b));
	CHECK(binding_reply(b, Bound::Busy).find("\"CHECK_BUSY\"") != std::string::npos);
	CHECK(binding_reply(b, Bound::Expired).find("\"EXPIRED\"") != std::string::npos);
}

TEST(rl_bind_invalid)
{
	Binding b;
	for (const auto& bad : {edit(bind_line,"bind {","bind  {"), bind_line + " ", bind_line + "{}", bind_line.substr(0, 40),
		edit(bind_line,"\"v\":1","\"v\":2"), edit(bind_line,"\"v\":1","\"v\":1,\"\\u0076\":1"),
		edit(bind_line,"\"v\":1","\"extension\":1,\"v\":1"), edit(bind_line,"\"bind\"","\"unbind\""),
		edit(bind_line,"18446744073709551615","18446744073709551616"), edit(bind_line,"51001","01"),
		edit(bind_line,"51001","65536"), edit(bind_line,"51001","1.0"), edit(bind_line,"51001","true"),
		edit(bind_line,"5445","0"), edit(bind_line,"10000","-1"), edit(bind_line,"10000","0"),
		edit(bind_line,"10000","4294967296"), edit(bind_line,"check","play"), edit(bind_line,connection_id,"A"+connection_id.substr(1)),
		edit(bind_line,connection_id,connection_id.substr(1)), edit(bind_line,"\"ttl_ms\":10000",""), edit(bind_line,",\"ttl_ms\":10000",""),
		edit(unbind_line,"\"v\":1","\"v\":1,\"ttl_ms\":1"), edit(unbind_line,"unbind {","bind {"),
		edit(unbind_line,"\"v\":1","\"v\":\"1\""), edit(unbind_line,connection_id,"\\u00xx"), edit(unbind_line,"{","{\r")})
		CHECK(!parse_binding(bad, b));
}

TEST(rl_bind_framing)
{
	for (const std::string end : {"\n", "\r\n"})
	{
		Frames frames;
		unsigned accepted = 0;
		auto consume = [&](const std::string& line) {
			Binding b;
			if (parse_binding(line, b))
				++accepted;
		};
		const auto exact = edit(bind_line, "{", "{" + std::string(4096 - end.size() - bind_line.size(), ' ')) + end;
		frames.feed(exact.substr(0, 4000), consume);
		CHECK_EQ(accepted, 0u);
		frames.feed(exact.substr(4000), consume);
		CHECK_EQ(accepted, 1u);
		frames.feed(edit(exact, "{", "{ ") + std::string(4100, 'x') + exact + unbind_line + end + bind_line, consume);
		CHECK_EQ(accepted, 2u);
	}
}

TEST(rl_srv_world_commands) { commands(Audience::CommandsOnly, true, true); }
TEST(rl_srv_world_without_registry) { commands(Audience::CommandsOnly, true, false); }
TEST(rl_coop_host_commands) { commands(Audience::Player, true, true); }
TEST(rl_player_without_listener) { commands(Audience::Player, false, true); }

TEST(rl_coop_overflow_stop_restart)
{
	struct Paused final : Sink
	{
		std::atomic<bool> entered{false}, release{false};
		void unbind(const std::string&) override
		{
			entered = true;
			t::pump_until({}, 5000, [&] { return release.load(); });
		}
	} paused;
	Link channel;
	const Activity last{State::CoopJoining, 0, 0, 0, 66};
	{
		Pipe pipe;
		channel.start(Audience::Player, &paused);
		REQUIRE(pipe.wait_for("@rl hello"));
		REQUIRE(pipe.send("@rl join addr=127.0.0.1:5445 link=11\n" + unbind_line + "\n"));
		REQUIRE(t::pump_until({}, 3000, [&] { return paused.entered.load(); }));
		for (uint64_t i = 1; i <= 66; ++i)
			channel.publish({State::CoopJoining, 0, 0, 0, i});
		CHECK_EQ(channel.losses().overflow, 2u);
		paused.release = true;
		channel.stop();
	}
	Pipe pipe;
	channel.start();
	REQUIRE(pipe.wait_for("@rl hello"));
	const auto counts = channel.losses();
	CHECK(!counts.overflow && !counts.replaced && !counts.disconnected);
	std::string addr, via;
	uint64_t request = 0;
	CHECK(!channel.join_request(addr, via, request));
	channel.publish(last);
	const auto expected = format(activity(1, last)) + "\n";
	REQUIRE(pipe.wait_for(expected));
	REQUIRE(pipe.send(unbind_line + "\n"));
	REQUIRE(pipe.wait_for(unbound));
	CHECK_EQ(pipe.received, "@rl hello v=1 run=" + std::to_string(GetCurrentProcessId()) + "\n" + expected + unbound);
	channel.stop();
}
