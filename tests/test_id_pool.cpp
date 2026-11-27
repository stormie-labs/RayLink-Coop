// Anomaly Coop unit tests: who gives a new server id (xrCoop/coop_mode.h Mode::new_id, Mode::may_create; docs/MODES.md rule 7).
//
// The stock xrServer asks the session's mode in one line (PerformIDgen, CoopMayCreate) and hands it the stock generator
// (coop::StockIds). What each process kind answers:
//   Co-op (the co-op host, a co-op client) and no session: the stock generator's id, untouched (stock.take(id)); every create may
//   start. Their sources are read below, NoneMode runs in tests/test_mode_answers.cpp.
//   Server: the world server and a player of a server world answer the same as the co-op; a map server answers through its own pool
//   (srv/coop_id_pool.h): its pool first, the stock generator's id only when the pool is empty and never silently; a create may not
//   start with an empty pool under coop_writer_gate = enforce. The order of the pool step runs here (id_pool::take_new); the engine
//   bodies that feed it (the pool, the setting, the log lines) are read from the source in tests/test_writer_gate.cpp.
#include "test_util.h"
#include "coop_mode.h"
#include "support/fake_mode.h"
#include "../engine/src/xrGame/coop/srv/coop_id_pool.h" // pure: the order of a map server's new id

#include <fstream>
#include <regex>
#include <sstream>
#include <string>
#include <vector>

namespace
{
std::string engine_file(const std::string& rel)
{
	std::string here = __FILE__;
	const size_t slash = here.find_last_of("\\/");
	here.resize(slash == std::string::npos ? 0 : slash);
	std::ifstream in(here + "/../engine/src/" + rel, std::ios::binary);
	std::ostringstream s;
	s << in.rdbuf();
	return s.str();
}

// The source with // and /* */ comments blanked (string literals kept), so a brace in a comment does not count.
std::string code_of(const std::string& src)
{
	std::string out = src;
	enum class St
	{
		Code,
		Line,
		Block,
		Str,
		Chr
	} st = St::Code;
	for (size_t i = 0; i < out.size(); ++i)
	{
		const char c = out[i];
		const char n = i + 1 < out.size() ? out[i + 1] : '\0';
		switch (st)
		{
		case St::Code:
			if (c == '/' && n == '/')
			{
				st = St::Line;
				out[i] = out[i + 1] = ' ';
				++i;
			}
			else if (c == '/' && n == '*')
			{
				st = St::Block;
				out[i] = out[i + 1] = ' ';
				++i;
			}
			else if (c == '"')
				st = St::Str;
			else if (c == '\'')
				st = St::Chr;
			break;
		case St::Line:
			if (c == '\n')
				st = St::Code;
			else
				out[i] = ' ';
			break;
		case St::Block:
			if (c == '*' && n == '/')
			{
				out[i] = out[i + 1] = ' ';
				++i;
				st = St::Code;
			}
			else if (c != '\n')
				out[i] = ' ';
			break;
		case St::Str:
			if (c == '\\')
				++i;
			else if (c == '"')
				st = St::Code;
			break;
		case St::Chr:
			if (c == '\\')
				++i;
			else if (c == '\'')
				st = St::Code;
			break;
		}
	}
	return out;
}

std::string collapse(const std::string& s)
{
	const std::string r = std::regex_replace(s, std::regex(R"(\s+)"), " ");
	return std::regex_replace(r, std::regex(R"(^ | $)"), "");
}

std::string braced(const std::string& code, size_t open)
{
	int depth = 1;
	size_t i = open + 1;
	for (; i < code.size() && depth; ++i)
		depth += code[i] == '{' ? 1 : (code[i] == '}' ? -1 : 0);
	return depth ? "" : code.substr(open + 1, i - 2 - open);
}

std::string class_body(const std::string& code, const std::string& name)
{
	std::smatch m;
	if (!std::regex_search(code, m, std::regex(R"(\bclass\s+)" + name + R"(\b[^;{]*\{)")))
		return "";
	return braced(code, size_t(m.position(0) + m.length(0) - 1));
}

// The collapsed body of the override `name` in a class body ("<none>" when the class has no such override).
std::string hook(const std::string& cls, const std::string& name)
{
	std::smatch m;
	if (!std::regex_search(cls, m, std::regex(R"(\b)" + name + R"(\s*\([^;{)]*\)\s*(?:const\s*)?override\s*\{)")))
		return "<none>";
	return collapse(braced(cls, size_t(m.position(0) + m.length(0) - 1)));
}

// The pool of a map server as the pure step sees it: the ids it hands out in turn (kNoId once it is empty); every look is counted.
struct Pool
{
	std::vector<uint16_t> free;
	size_t looks = 0;
	uint16_t operator()()
	{
		++looks;
		if (free.empty())
			return coop::kNoId;
		const uint16_t id = free.front();
		free.erase(free.begin());
		return id;
	}
};

// What the step reported as a stock id taken with the pool empty.
struct Took
{
	std::vector<uint16_t> ids;
	void operator()(uint16_t id) { ids.push_back(id); }
};
} // namespace

namespace pool = coop::srv::id_pool;

// Server, a map server: a new id without a number is its pool's; the stock generator is asked for exactly that id, once.
TEST(id_pool_map_server_takes_its_own_pool_first)
{
	t::FakeStockIds stock;
	Pool own{{0x2100, 0x2101}};
	Took took;
	CHECK_EQ(int(pool::take_new(coop::kNoId, stock, own, took)), 0x2100);
	CHECK_EQ(int(pool::take_new(coop::kNoId, stock, own, took)), 0x2101);
	CHECK_EQ(stock.asked.size(), size_t(2));
	CHECK_EQ(int(stock.asked[0]), 0x2100);
	CHECK_EQ(int(stock.asked[1]), 0x2101);
	CHECK_EQ(own.looks, size_t(2));
	CHECK(took.ids.empty()); // nothing to report: no stock id was taken
}

// Server, a map server: an empty pool gives the stock generator's any free id, outside the pool, and reports it (never silently).
TEST(id_pool_map_server_empty_pool_takes_a_reported_stock_id)
{
	t::FakeStockIds stock;
	stock.next = 0x0400;
	Pool own;
	Took took;
	CHECK_EQ(int(pool::take_new(coop::kNoId, stock, own, took)), 0x0400);
	CHECK_EQ(stock.asked.size(), size_t(1)); // one stock call for one id
	CHECK_EQ(int(stock.asked[0]), int(coop::kNoId));
	CHECK_EQ(took.ids.size(), size_t(1));
	CHECK_EQ(int(took.ids[0]), 0x0400);
}

// Server, a map server: an id asked by number (a switch online, a lease, a reserved id) is the stock generator's to give as asked;
// the pool is not looked at (an empty pool would ask its world for a block) and nothing is reported.
TEST(id_pool_map_server_id_by_number_skips_the_pool)
{
	t::FakeStockIds stock;
	Pool own{{0x2100}};
	Took took;
	CHECK_EQ(int(pool::take_new(0x0123, stock, own, took)), 0x0123);
	CHECK_EQ(stock.asked.size(), size_t(1));
	CHECK_EQ(int(stock.asked[0]), 0x0123);
	CHECK_EQ(own.looks, size_t(0));
	CHECK(took.ids.empty());
}

// Each process kind answers the two hooks itself. Co-op (both modes, in their common base), the world server and a player of a server
// world: the stock generator's id untouched and every create may start; a map server: its pool (srv/coop_id_pool).
TEST(id_pool_each_mode_answers_its_own)
{
	const std::string srv = code_of(engine_file("xrGame/coop/srv/coop_srv_mode.cpp"));
	const std::string coop = code_of(engine_file("xrGame/coop/hostplay/coop_hostplay_mode.cpp"));
	REQUIRE(!srv.empty() && !coop.empty());
	struct Want
	{
		std::string cls, new_id, may_create;
		bool co;
	};
	const Want wants[] = {
		{"CoopModeBase", "return stock.take(id);", "return true;", true},
		{"WorldServerMode", "return stock.take(id);", "return true;", false},
		{"ServerClientMode", "return stock.take(id);", "return true;", false},
		{"MapServerMode", "return id_pool::take(id, stock);", "return id_pool::may_create(what);", false},
	};
	for (const Want& w : wants)
	{
		const std::string cls = class_body(w.co ? coop : srv, w.cls);
		CHECK_EQ(w.cls + (cls.empty() ? " missing" : " found"), w.cls + " found");
		CHECK_EQ(w.cls + ": " + hook(cls, "new_id"), w.cls + ": " + w.new_id);
		CHECK_EQ(w.cls + ": " + hook(cls, "may_create"), w.cls + ": " + w.may_create);
		CHECK_EQ(w.cls + ": " + hook(cls, "takes_own_ids"), w.cls + ": <none>");
		CHECK_EQ(w.cls + ": " + hook(cls, "own_free_id"), w.cls + ": <none>");
	}
	// the co-op modes name no id pool of the server
	CHECK(coop.find("id_pool") == std::string::npos);
	CHECK(srv.find("#include \"coop/srv/coop_id_pool.h\"") != std::string::npos);
}

// The stock xrServer keeps the stock generator and asks the mode in one line; the policy is not in the stock files any more.
TEST(id_pool_stock_server_asks_the_mode_in_one_line)
{
	const std::string h = code_of(engine_file("xrGame/xrServer.h"));
	REQUIRE(!h.empty());
	const size_t gen_at = h.find("IC u16 PerformIDgen(u16 ID)");
	REQUIRE(gen_at != std::string::npos);
	CHECK_EQ(collapse(braced(h, h.find('{', gen_at))), std::string("return coop::mode().new_id(ID, *this);"));
	// the stock generator behind coop::StockIds: one id per call, as the stock PerformIDgen gave it
	CHECK(h.find("private coop::StockIds") != std::string::npos);
	const size_t take_at = h.find("u16 take(u16 id) override");
	REQUIRE(take_at != std::string::npos);
	CHECK_EQ(collapse(braced(h, h.find('{', take_at))), std::string("return m_tID_Generator.tfGetID(id);"));
	const size_t may_at = h.find("bool CoopMayCreate(const char* what)");
	REQUIRE(may_at != std::string::npos);
	CHECK_EQ(collapse(braced(h, h.find('{', may_at))), std::string("return coop::mode().may_create(what);"));
	CHECK(h.find("CoopTookStockId") == std::string::npos);
	CHECK(h.find("takes_own_ids") == std::string::npos);
	CHECK(h.find("own_free_id") == std::string::npos);
	CHECK(h.find("#include \"xrCoop/coop_mode.h\"") != std::string::npos); // the coop sources get mode() through it

	const std::string s = code_of(engine_file("xrGame/xrServer_process_spawn.cpp"));
	REQUIRE(!s.empty());
	CHECK(s.find("coop::mode()") == std::string::npos);
	CHECK(s.find("CoopTookStockId") == std::string::npos);
	CHECK(s.find("xrServer::CoopMayCreate") == std::string::npos);
	CHECK(s.find("coop_router.h") == std::string::npos);
	CHECK(s.find("W9") == std::string::npos);
}
