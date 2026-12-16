// Transfer, reservation and destroy-history checks use the same inventory and mode.
void transfer(const std::string& scenario)
{
	CActor a;
	CAI_Trader b;
	a.id = 7;
	b.id = 8;
	CInventory first{&a}, second{&b};
	a.inv = &first;
	b.inv = &second;
	CInventoryItem item;
	level.Objects.all = {&a, &b, &item};
	deliver(7, GE_OWNERSHIP_TAKE, 42);
	check(item.parent == &a && first.weight == 2 && first.m_all.size() == 1, "initial owner");
	if (scenario == "pure")
	{
		const auto before = coop::InventoryLifetime::takes.count();
		check(coop::InventoryLifetime::repeated(first, &item) && !coop::InventoryLifetime::repeated(second, &item),
			"query observes ownership");
		check(before == coop::InventoryLifetime::takes.count() && !matches("repeated TAKE"), "query consumed diagnostic budget");
		return;
	}
	if (scenario == "direct-foreign" || scenario == "foreign")
	{
		if (scenario == "foreign") deliver(8, GE_OWNERSHIP_TAKE, 42);
		else second.Take(&item, false, false);
		check(item.parent == &a && item.m_pInventory == &first && second.m_all.empty() && !b.takes,
			"unconfirmed foreign take must not change holder");
		return;
	}
	if (scenario == "ordered" || scenario == "trader")
	{
		deliver(7, GE_TRADE_SELL, 42);
		check(!item.parent && !item.m_pInventory && first.m_all.empty() && a.drops == 1, "SELL first");
	}
	server_item.ID_Parent = 8;
	deliver(8, scenario == "handover" ? GE_OWNERSHIP_TAKE : GE_TRADE_BUY, 42);
	check(first.m_all.empty() && first.m_ruck.empty() && !first.weight && a.drops == 1, "first released before second took");
	check(item.parent == &b && item.m_pInventory == &second && second.weight == 2 && b.takes == 1, "new owner alone holds item");
	if (scenario == "handover") deliver(7, GE_OWNERSHIP_REJECT, 42);
	check(item.parent == &b && item.m_pInventory == &second && !b.drops && !first.weight, "late reject cannot undo transfer");
	holder.ID = 8;
	if (scenario != "trader") holder.children = {42};
	xrServer server;
	NET_Packet p;
	server.state.u_EventGen(p, GE_DESTROY, 42);
	destroy_leaf(server, p);
	receive(server, [&](u16 type, u16) {
		check(!item.parent && !item.m_pInventory && second.m_all.empty() && b.drops == 1, "trader detached once");
		check(item.getDestroy() == (type == GE_DESTROY), "trader delivery order");
	});
	check(!present && item.getDestroy() && !first.weight && !second.weight, "both copies gone");
}

namespace coop::requests { int g_out_lock; }
namespace coop::numbered
{
using events::xrCriticalSectionGuard;
struct { std::map<u16, u16> held; } client;
#include "reservation.inc"
}

namespace coop::requests
{
lua_errors::LogBudget g_log{2};
enum class Reason { Ok, Missing, Moved };
#include "counters.inc"
ScriptMoveCounters g_script_moves;
const char* reason_name(Reason reason) { return reason == Reason::Missing ? "missing" : "moved"; }
Reason admitted_move(u16, u16, u16, void*, xr_string&) { throw std::runtime_error("unexpected move"); }
#include "moves.inc"
}

void reserved_transfer()
{
	using namespace coop;
	constexpr u16 item_id = 42;
	constexpr u16 owner_id = 7;
	server_item.ID = item_id;
	server_item.ID_Parent = owner_id;
	numbered::client.held[item_id] = 1;

	// An in-place transfer normally falls through to stock, but only after the reservation is gone.
	check(requests::host_transfer_item(item_id, owner_id, owner_id) == mode().decides_here(),
		"only the local authority must stop a reserved in-place transfer");
	check(!requests::g_script_moves.in_place, "a reserved transfer must not reach the stock path");
	check(server_item.ID_Parent == owner_id, "a reserved item keeps its owner");

	numbered::client.held.erase(item_id);
	check(!requests::host_transfer_item(item_id, owner_id, owner_id), "release restores the stock path");
	check(requests::g_script_moves.in_place == unsigned(mode().decides_here()), "only the authority records the release");
}

void diagnostic(const std::string& scenario)
{
	using namespace coop;
	const bool decides = mode().decides_here();
	CObject item, npc;
	npc.id = 7;
	item.parent = &npc;
	level.Objects.all = {&item, &npc};
	debug::enable(false);
	events::host_on_destroy(&server_item);
	debug::enable(true);
	check(!events::last_destroy(42).found, "debug off stored a destroy");
	if (scenario == "history")
	{
		for (u16 i = 0; i < container::DestroyHistory::capacity + 3; ++i)
		{
			server_item.ID = i;
			events::host_on_destroy(&server_item);
		}
		check(!events::last_destroy(2).found && events::last_destroy(3).found == decides, "oldest entries displaced");
		check(matches("first eviction") == int(decides), "report the first history eviction once");
		if (decides)
		{
			events::g_destroys.print_status();
			check(matches("3 evicted") == 1, "status reports losses");
		}
		events::host_discard();
		if (decides)
		{
			events::g_destroys.print_status();
			check(matches("0 evicted") == 1, "world change resets status");
		}
		check(!events::last_destroy(3).found, "clear history on world change");
		return;
	}
	check(!requests::host_transfer_item(42, 7, 7), "legal self transfer still uses stock");
	server_item.ID_Parent = 65535;
	events::host_on_destroy(&server_item);
	present = false;
	if (scenario == "budget" && decides)
	{
		present = true;
		for (int i = 0; i < 5; ++i)
		{
			requests::g_log.allow();
			requests::host_transfer_item(42, 7, 9);
		}
		check(matches("refused: moved") == 3, "other budget");
		lines.clear();
		present = false;
	}
	debug::enable(scenario != "quiet");
	lua_register(L, "transfer", [](lua_State* state) -> int {
		lua_pushboolean(state, coop::requests::host_transfer_item(42, 7, 7));
		return 1;
	});
	run_lua("function keep_item_hook(n) local ok; if n>0 then ok=keep_item_hook(n-1) else ok=transfer() end; "
		"return ok end; result=keep_item_hook(20)");
	lua_getglobal(L, "result");
	check(bool(lua_toboolean(L, -1)) == decides, "authority refuses, others pass through");
	if (!decides || !debug::on())
	{
		check(stack_reads == 0 && holder_reads == 0 && !collected, "no lookup or stack while off");
		check(lines.size() == size_t(decides) && matches("item 42") == int(decides) &&
			matches("refused: missing") == int(decides), "first basic refusal with reason and id");
	}
	else
	{
		check(matches("script transfer") == 1 && matches("frame 17, parent after reject 65535") == 1, "first refusal and history");
		check(matches("keep_item_hook") > 0 && lines.size() <= 10 && !matches("! [LUA]"), "bounded Release Lua frames");
		check(collected == 8, "collect only eight frames of a deep stack");
	}
	for (int i = 2; i <= 100; ++i)
	{
		const auto before = matches("script transfer");
		requests::host_transfer_item(42, 7, 7);
		const bool logged = decides && (i <= 3 || i == 100);
		check(matches("script transfer") == before + int(logged), "sample exactly 1, 2, 3 and 100");
	}
	check(matches("script transfer") == (decides ? 4 : 0) && matches("x100") == int(decides) &&
		stack_reads == (decides && debug::on() ? 4 : 0), "exact repeat budget");
	if (scenario == "release" && decides)
	{
		present = true;
		requests::host_transfer_item(42, 7, 9);
		check(matches("refused: moved") == 1, "missing budget does not suppress other refusals");
	}
}
