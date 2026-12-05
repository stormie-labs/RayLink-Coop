// Executes the engine's own GiveMoneySafe and CScriptGameObject::TransferMoney
// (xrGame/script_game_object_inventory_owner.cpp), cut out by tests/tools/test_transfer_money.py into transfer_money.inc.
//
// game_object:transfer_money moves money from the payer to the receiver. The process that decides the receiver's money
// (the call gate answers Run) moves the amount that left the payer; a client's own actor only pays (Request: the host's
// journal); any other client call is refused. The owners, the gate and the script log are stubs that record what they
// were asked. The gate answer is set by each scenario: coop-host-* and server-map-* run the same arithmetic under the
// same stubbed Run and do not exercise the real mode routing. One scenario per run: transfer_money.exe <scenario>.
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <limits>
#include <string>
#include <vector>

#define IC inline
#define VERIFY(expr) \
	do               \
	{                \
	} while (0)

using u32 = uint32_t;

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
int g_errors = 0; // script_log lines of eLuaMessageTypeError
int g_gate_calls = 0;
} // namespace

class CObject
{
public:
	virtual ~CObject() = default;
};

class CInventoryOwner
{
public:
	virtual ~CInventoryOwner() = default;
	u32 get_money() const { return m_money; }
	// As CInventoryOwner::set_money (xrGame/InventoryOwner.cpp): an owner with infinite money never goes below its balance.
	void set_money(u32 value, bool send_event)
	{
		m_money = infinite ? (value > m_money ? value : m_money) : value;
		++sets;
		if (send_event)
			++events;
	}
	u32 m_money = 0;
	bool infinite = false;
	int sets = 0;
	int events = 0;
};

class Character : public CObject, public CInventoryOwner
{
};

template<class T, class F> T smart_cast(F* from) { return dynamic_cast<T>(from); }

class CScriptGameObject
{
public:
	explicit CScriptGameObject(CObject* o) : m_object(o) {}
	CObject& object() const { return *m_object; }
	void TransferMoney(int money, CScriptGameObject* pForWho);

private:
	CObject* m_object;
};

namespace ScriptStorage
{
enum ELuaMessageType
{
	eLuaMessageTypeError,
};
}

struct ScriptEngine
{
	void script_log(ScriptStorage::ELuaMessageType type, const char*)
	{
		if (type == ScriptStorage::eLuaMessageTypeError)
			++g_errors;
	}
};
struct AiSpace
{
	ScriptEngine engine;
	ScriptEngine& script_engine() { return engine; }
};
AiSpace g_ai;
AiSpace& ai() { return g_ai; }

namespace coop
{
namespace calls
{
enum class Gate : uint8_t
{
	Run,
	Request,
	Refuse,
};
}
namespace callgate
{
calls::Gate g_answer = calls::Gate::Run;
calls::Gate client_gate(const char* name, CObject*)
{
	check(std::strcmp(name, "game_object:transfer_money") == 0, "the gate is asked about transfer_money");
	++g_gate_calls;
	return g_answer;
}
} // namespace callgate
} // namespace coop

#include "transfer_money.inc"

namespace
{
constexpr u32 kMax = std::numeric_limits<u32>::max();

struct Case
{
	Character payer;
	Character receiver;
	CScriptGameObject payer_go{&payer};
	CScriptGameObject receiver_go{&receiver};
	Case(u32 pay, u32 get, coop::calls::Gate gate)
	{
		payer.m_money = pay;
		receiver.m_money = get;
		coop::callgate::g_answer = gate;
	}
};

// A refused or empty transfer changes nobody's money and sends no money event.
void unchanged(const Case& c, u32 pay, u32 get, const char* what)
{
	check(c.payer.m_money == pay, what);
	check(c.receiver.m_money == get, what);
	check(c.payer.sets == 0 && c.receiver.sets == 0, what);
}

// The deciding process (Run) moves exactly `amount`: the payer loses it, the receiver gains it, nothing is made or lost.
void moved(const char* mode)
{
	Case c(100, 50, coop::calls::Gate::Run);
	c.payer_go.TransferMoney(30, &c.receiver_go);
	check(c.payer.m_money == 70, mode);
	check(c.receiver.m_money == 80, mode);
	check(c.payer.events == 1 && c.receiver.events == 1, mode);
	check(g_errors == 0, mode);
}

void whole_balance(const char* mode)
{
	Case c(30, 0, coop::calls::Gate::Run);
	c.payer_go.TransferMoney(30, &c.receiver_go);
	check(c.payer.m_money == 0 && c.receiver.m_money == 30, mode);
}

void insufficient(const char* mode)
{
	Case c(20, 50, coop::calls::Gate::Run);
	c.payer_go.TransferMoney(30, &c.receiver_go);
	unchanged(c, 20, 50, mode);
	check(g_errors == 1, mode);
}

void zero(const char* mode)
{
	Case c(100, 50, coop::calls::Gate::Run);
	c.payer_go.TransferMoney(0, &c.receiver_go);
	unchanged(c, 100, 50, mode);
}

void negative(const char* mode, int amount)
{
	Case c(kMax, 50, coop::calls::Gate::Run);
	c.payer_go.TransferMoney(amount, &c.receiver_go);
	unchanged(c, kMax, 50, mode);
	check(g_errors == 1, mode);
}

void same_owner(const char* mode, coop::calls::Gate gate)
{
	Case c(100, 0, gate);
	c.payer_go.TransferMoney(30, &c.payer_go);
	check(c.payer.m_money == 100, mode);
	check(c.payer.sets == 0, mode);
}

// The receiver cannot hold the whole sum: refused before either balance changes (no money is destroyed by a cap).
void over_cap(const char* mode)
{
	Case c(100, kMax - 10, coop::calls::Gate::Run);
	c.payer_go.TransferMoney(30, &c.receiver_go);
	unchanged(c, 100, kMax - 10, mode);
	check(g_errors == 1, mode);
}

void up_to_cap(const char* mode)
{
	Case c(100, kMax - 30, coop::calls::Gate::Run);
	c.payer_go.TransferMoney(30, &c.receiver_go);
	check(c.payer.m_money == 70 && c.receiver.m_money == kMax, mode);
}

void null_receiver(const char* mode)
{
	Character payer;
	payer.m_money = 100;
	CScriptGameObject go(&payer);
	go.TransferMoney(30, nullptr);
	check(payer.m_money == 100 && payer.sets == 0 && g_errors == 1, mode);
}

// A payer with infinite money keeps its balance, so nothing left it: the receiver gains nothing (no money is made).
void infinite_payer(const char* mode)
{
	Case c(100, 50, coop::calls::Gate::Run);
	c.payer.infinite = true;
	c.payer_go.TransferMoney(30, &c.receiver_go);
	check(c.payer.m_money == 100, mode);
	check(c.receiver.m_money == 50 && c.receiver.sets == 0, mode);
	check(g_errors == 0, mode);
}

// A client's own actor pays through its journal; the receiver's money belongs to the host and stays.
void client_request()
{
	Case c(100, 50, coop::calls::Gate::Request);
	c.payer_go.TransferMoney(30, &c.receiver_go);
	check(c.payer.m_money == 70 && c.payer.events == 1, "client-request: the payer pays");
	check(c.receiver.m_money == 50 && c.receiver.sets == 0, "client-request: the receiver is the host's");
	check(g_gate_calls == 1, "client-request: one gate call");
}

void client_request_insufficient()
{
	Case c(20, 50, coop::calls::Gate::Request);
	c.payer_go.TransferMoney(30, &c.receiver_go);
	unchanged(c, 20, 50, "client-request-insufficient");
	check(g_gate_calls == 0, "client-request-insufficient: refused before the gate");
}

void client_refuse()
{
	Case c(100, 50, coop::calls::Gate::Refuse);
	c.payer_go.TransferMoney(30, &c.receiver_go);
	unchanged(c, 100, 50, "client-refuse");
	check(g_gate_calls == 1, "client-refuse: one gate call");
}

struct Scenario
{
	const char* name;
	void (*run)();
};

const Scenario kScenarios[] = {
	// Co-op: the host's process decides every character's money.
	{"coop-host-moves", [] { moved("coop-host-moves"); }},
	{"coop-host-whole-balance", [] { whole_balance("coop-host-whole-balance"); }},
	{"coop-host-insufficient", [] { insufficient("coop-host-insufficient"); }},
	{"coop-host-zero", [] { zero("coop-host-zero"); }},
	{"coop-host-negative", [] { negative("coop-host-negative", -30); }},
	{"coop-host-int-min", [] { negative("coop-host-int-min", std::numeric_limits<int>::min()); }},
	{"coop-host-same-owner", [] { same_owner("coop-host-same-owner", coop::calls::Gate::Run); }},
	{"coop-host-over-cap", [] { over_cap("coop-host-over-cap"); }},
	{"coop-host-up-to-cap", [] { up_to_cap("coop-host-up-to-cap"); }},
	{"coop-host-null-receiver", [] { null_receiver("coop-host-null-receiver"); }},
	{"coop-host-infinite-payer", [] { infinite_payer("coop-host-infinite-payer"); }},
	// Server: the map server's process decides the money of the characters on its map.
	{"server-map-moves", [] { moved("server-map-moves"); }},
	{"server-map-whole-balance", [] { whole_balance("server-map-whole-balance"); }},
	{"server-map-insufficient", [] { insufficient("server-map-insufficient"); }},
	{"server-map-zero", [] { zero("server-map-zero"); }},
	{"server-map-negative", [] { negative("server-map-negative", -30); }},
	{"server-map-int-min", [] { negative("server-map-int-min", std::numeric_limits<int>::min()); }},
	{"server-map-same-owner", [] { same_owner("server-map-same-owner", coop::calls::Gate::Run); }},
	{"server-map-over-cap", [] { over_cap("server-map-over-cap"); }},
	{"server-map-up-to-cap", [] { up_to_cap("server-map-up-to-cap"); }},
	{"server-map-null-receiver", [] { null_receiver("server-map-null-receiver"); }},
	{"server-map-infinite-payer", [] { infinite_payer("server-map-infinite-payer"); }},
	// A client of either mode: its own actor requests, anyone else is refused.
	{"client-request", client_request},
	{"client-request-insufficient", client_request_insufficient},
	{"client-request-same-owner", [] { same_owner("client-request-same-owner", coop::calls::Gate::Request); }},
	{"client-refuse", client_refuse},
};
} // namespace

int main(int argc, char** argv)
{
	if (argc != 2)
		return 2;
	for (const Scenario& s : kScenarios)
	{
		if (std::strcmp(s.name, argv[1]) == 0)
		{
			s.run();
			return g_failures ? 1 : 0;
		}
	}
	std::fprintf(stderr, "unknown scenario %s\n", argv[1]);
	return 2;
}
