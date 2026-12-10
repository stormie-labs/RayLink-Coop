// Anomaly Coop unit tests: a container that hears "taken out" of an item it does not hold (O1-container; crash reports of
// builds 56-57: RL-QHQ3-2TUG, RL-NHT6-8SZ3, RL-29NA-4ZS6 CInventoryBox::OnEvent, RL-WKWE-CPCY CAI_Trader::OnEvent; plausible
// #1710-1712, a destroyed item left in its holder's backpack).
//
// The rule (engine/src/xrCoop/coop_container_rules.h) and its wiring in four stock engine functions:
//   - CLevel::cl_Process_Event (Level.cpp), GE_DESTROY_REJECT: the holder hears GE_OWNERSHIP_REJECT only when the child is a
//     game object here (stock told it even when the child was not found);
//   - CInventoryBox::OnEvent (InventoryBox.cpp), GE_OWNERSHIP_REJECT / GE_TRADE_SELL: erase only an id the box lists (stock
//     erased end() in a release build: memmove of -2 bytes, access violation), detach only its own child;
//   - CAI_Trader::OnEvent (ai/trader/ai_trader.cpp), the same events: DropItem only of a found item its inventory lists (stock
//     read a null item);
//   - CInventoryItem::net_Destroy (inventory_item.cpp): an item that goes away while a live holder's inventory still lists it
//     is taken out of the lists (stock only VERIFYed it in a debug build).
// The engine files cannot be linked into this exe: the wiring is checked on their source (comments dropped, white space
// folded), as tests/test_move_admission_wiring.cpp does; tests/tools/test_container_reject.py executes the four functions.
// COOP_ENGINE_SRC=<dir> reads the engine sources from that copy of engine/src instead (mutation checks).
//
// Both modes run this code unchanged (the Core never asks the mode): a co-op client and a player's client of a map server
// apply the decider's moves through their local server; the co-op host, the map server and the world server keep the game
// objects of an online container's children, where the rule changes nothing.
#include "test_util.h"

#include "coop_container_rules.h"

#include <cstdlib>
#include <fstream>
#include <regex>
#include <string>

namespace
{
namespace c = coop::container;

std::string engine_source(const char* relative)
{
	std::string root;
	if (const char* other = std::getenv("COOP_ENGINE_SRC"))
		root = other;
	else
	{
		const std::string here = __FILE__;
		const size_t slash = here.find_last_of("/\\");
		root = (slash == std::string::npos ? std::string(".") : here.substr(0, slash) + "/..") + "/engine/src";
	}
	const std::string path = root + "/" + relative;
	std::ifstream in(path, std::ios::binary);
	if (!in.good())
		t::report_failure(__FILE__, __LINE__, "cannot read " + path);
	std::ostringstream out;
	out << in.rdbuf();
	return out.str();
}

// One top-level function (it closes at the start of a line), comments dropped, white space folded. Empty when absent.
std::string function_of(const std::string& source, const char* signature)
{
	const size_t start = source.find(signature);
	if (start == std::string::npos)
		return std::string();
	const size_t end = source.find("\n}", start);
	if (end == std::string::npos)
		return std::string();
	std::string body = std::regex_replace(source.substr(start, end + 2 - start), std::regex(R"(//[^\n]*)"), "");
	return std::regex_replace(body, std::regex(R"(\s+)"), " ");
}

void expect_has(const std::string& code, const char* what, const char* fragment)
{
	if (code.find(fragment) == std::string::npos)
		t::report_failure(__FILE__, __LINE__, std::string(what) + ": missing \"" + fragment + "\"");
}

void expect_not(const std::string& code, const char* what, const char* fragment)
{
	if (code.find(fragment) != std::string::npos)
		t::report_failure(__FILE__, __LINE__, std::string(what) + ": must not have \"" + fragment + "\"");
}

size_t count_of(const std::string& code, const char* fragment)
{
	size_t n = 0;
	for (size_t at = code.find(fragment); at != std::string::npos; at = code.find(fragment, at + 1))
		++n;
	return n;
}

bool same(const c::BoxStep& s, bool unlist, bool detach, bool note)
{
	return s.unlist == unlist && s.detach == detach && s.note == note;
}

bool same(const c::Leftover& l, bool unlist, bool forget, bool note)
{
	return l.unlist == unlist && l.forget == forget && l.note == note;
}
} // namespace

// ---- the rule

// A holder drops (DropItem: out of the lists and off the holder together) only an item that is a game object here and
// that it lists. A trader reached a null item (b57) or would drop another holder's item.
TEST(container_rules_reject_applies_only_to_a_listed_game_object)
{
	CHECK(c::reject_applies(true, true));
	CHECK(!c::reject_applies(true, false)); // the item is someone else's (or nobody's): nothing of ours to undo
	CHECK(!c::reject_applies(false, true)); // no game object: DropItem would read a null item
	CHECK(!c::reject_applies(false, false)); // RL-WKWE-CPCY
}

// A box keeps ids (m_items) and attaches game objects (H_Parent) separately: it erases only an id it lists and detaches only
// its own child. Any other combination is one plain log line.
TEST(container_rules_box_reject_erases_only_a_listed_id_and_detaches_only_its_child)
{
	// child found, listed, held by the box: the stock path, nothing to say
	CHECK(same(c::box_reject(true, true, true), true, true, false));
	// child found, not listed, not held: b56 RL-QHQ3-2TUG (the take never reached the box): nothing to do
	CHECK(same(c::box_reject(true, false, false), false, false, true));
	// child found, listed, held by someone else: the id goes, the other holder keeps its child
	CHECK(same(c::box_reject(true, true, false), true, false, true));
	// child found, not listed, held by the box: it comes off, the list had nothing to erase
	CHECK(same(c::box_reject(true, false, true), false, true, true));
	// no game object, listed: the stale id goes (AddAvailableItems would hand the UI a null item)
	CHECK(same(c::box_reject(false, true, false), true, false, true));
	// no game object, not listed: nothing at all
	CHECK(same(c::box_reject(false, false, false), false, false, true));
	// "held" without a game object cannot be true; the rule still never detaches nothing
	CHECK(!c::box_reject(false, true, true).detach);
	CHECK(!c::box_reject(false, false, true).detach);
}

// An item that goes away while the inventory it names still lists it: taken out only when that inventory's owner is still
// in the level (else its memory is gone and is never read). A slot only the inventory's own code clears: the item leaves
// the lists but keeps naming the inventory the slot belongs to.
TEST(container_rules_leftover_on_destroy_takes_out_only_from_a_live_holder)
{
	CHECK(same(c::leftover_on_destroy(true, true, false), true, true, true));   // backpack or belt: out, forgotten, logged
	CHECK(same(c::leftover_on_destroy(true, true, true), true, false, true));   // a slot: out of the lists, the slot stays
	CHECK(same(c::leftover_on_destroy(true, false, false), false, false, false)); // the holder let it go: stock
	CHECK(same(c::leftover_on_destroy(false, true, false), false, false, false)); // the holder went first: never read
	CHECK(same(c::leftover_on_destroy(false, false, false), false, false, false));
	CHECK(same(c::leftover_on_destroy(false, true, true), false, false, false));
}

// ---- the wiring (stock engine files, CRLF, read as text)

TEST(container_wiring_level_tells_the_holder_only_of_a_found_child)
{
	const std::string code = function_of(engine_source("xrGame/Level.cpp"), "void CLevel::cl_Process_Event(");
	REQUIRE(!code.empty());
	const char* what = "CLevel::cl_Process_Event";
	expect_has(code, what,
	    "if (ok) { GO->OnEvent(P, GE_OWNERSHIP_REJECT); Game().OnDestroy(GD); GD->OnEvent(P, GE_DESTROY); } else Msg(\"[coop] ");
	CHECK_EQ(count_of(code, "GO->OnEvent(P, GE_OWNERSHIP_REJECT);"), size_t(1));
	expect_not(code, what, "} GO->OnEvent(P, GE_OWNERSHIP_REJECT); if (ok)");
	expect_not(code, what, "Msg(\"[coop] !");
	// the rest of the stock function stays: the other events go to the object as before
	expect_has(code, what, "if (type == GE_DESTROY) { Game().OnDestroy(GO); } GO->OnEvent(P, type);");
}

TEST(container_wiring_box_reject_erases_and_detaches_by_the_rule)
{
	const std::string code = function_of(engine_source("xrGame/InventoryBox.cpp"), "void CInventoryBox::OnEvent(");
	REQUIRE(!code.empty());
	const char* what = "CInventoryBox::OnEvent";
	expect_has(code, what,
	    "it = std::find(m_items.begin(), m_items.end(), id); const coop::container::BoxStep step = "
	    "coop::container::box_reject(itm != nullptr, it != m_items.end(), itm && itm->H_Parent() == this); "
	    "if (step.unlist) m_items.erase(it);");
	expect_has(code, what, "if (step.note) Msg(\"[coop] box ");
	expect_has(code, what,
	    "if (!step.detach) break; itm->H_SetParent(NULL, dont_create_shell); if (m_in_use) {");
	expect_not(code, what, "VERIFY(it!=m_items.end()); m_items.erase(it);");
	CHECK_EQ(count_of(code, "m_items.erase("), size_t(1));
	expect_not(code, what, "Msg(\"[coop] box !");
	// the packet is read as before: the flag after the id, then the shell decision
	expect_has(code, what,
	    "bool just_before_destroy = !P.r_eof() && P.r_u8(); bool dont_create_shell = (type == GE_TRADE_SELL) || "
	    "just_before_destroy;");
	// the take path is stock
	expect_has(code, what, "m_items.push_back(id); itm->H_SetParent(this); itm->setVisible(FALSE); itm->setEnabled(FALSE);");
}

TEST(container_wiring_trader_drops_only_a_listed_game_object)
{
	const std::string code = function_of(engine_source("xrGame/ai/trader/ai_trader.cpp"), "void CAI_Trader::OnEvent(");
	REQUIRE(!code.empty());
	const char* what = "CAI_Trader::OnEvent";
	const char* guard =
	    "CInventoryItem* item = Obj ? smart_cast<CInventoryItem*>(Obj) : nullptr; "
	    "if (!coop::container::reject_applies(Obj != nullptr, item && item->m_pInventory == &inventory())) { Msg(\"[coop] trader ";
	const char* drop =
	    "break; } Obj->SetTmpPreDestroy(just_before_destroy); "
	    "inventory().DropItem(smart_cast<CGameObject*>(Obj), just_before_destroy, dont_create_shell);";
	expect_has(code, what, guard);
	expect_has(code, what, drop);
	const size_t read = code.find("bool dont_create_shell = (type == GE_TRADE_SELL) || just_before_destroy;");
	CHECK(read != std::string::npos);
	CHECK(read < code.find(guard));
	CHECK(code.find(guard) < code.find(drop));
	CHECK_EQ(count_of(code, "Obj->SetTmpPreDestroy("), size_t(1));
	CHECK_EQ(count_of(code, "inventory().DropItem("), size_t(1));
	expect_not(code, what, "Msg(\"[coop] trader !");
}

TEST(container_wiring_item_destroy_takes_out_its_leftover)
{
	const std::string code = function_of(engine_source("xrGame/inventory_item.cpp"), "void CInventoryItem::net_Destroy()");
	REQUIRE(!code.empty());
	const char* what = "CInventoryItem::net_Destroy";
	// the inventory is read only when its owner is still a registered object (pointer compare, no read of the owner)
	expect_has(code, what,
	    "CInventoryOwner* owner = g_pGameLevel->Objects.o_get_by_iterator(i)->cast_inventory_owner(); "
	    "if (owner && &owner->inventory() == m_pInventory) inv = m_pInventory;");
	expect_has(code, what, "coop::container::leftover_on_destroy(inv != nullptr, listed, in_slot)");
	expect_has(code, what, "if (left.unlist) {");
	expect_has(code, what, "list->erase(it);");
	expect_has(code, what, "inv->CalcTotalWeight(); inv->InvalidateState();");
	expect_has(code, what, "if (left.note) Msg(\"[coop] item ");
	expect_has(code, what, "if (left.forget) m_pInventory = NULL;");
	expect_not(code, what, "VERIFY(std::find(m_pInventory->m_all");
	expect_not(code, what, "DropItem(");
	expect_not(code, what, "Msg(\"[coop] item !");
}

TEST(inventory_drop_tasks_skip_idle_inventory_scans)
{
	const std::string source = engine_source("xrGame/Inventory.cpp");
	const std::string body = function_of(source, "void CInventory::UpdateDropTasks()");
	REQUIRE(!body.empty());
	const size_t idle = body.find("if (m_pending_drop_items.empty())");
	const size_t slots = body.find("for (u16 i = FirstSlot();");
	CHECK(idle != std::string::npos);
	CHECK(slots == std::string::npos);
	CHECK(body.find("return;", idle) != std::string::npos);
	const size_t lists = body.find("TIItemContainer* lists[] = {&m_belt, &m_ruck}");
	CHECK(lists == std::string::npos);
	expect_has(body, "CInventory::UpdateDropTasks", "m_pending_drop_items.begin()");
	expect_has(body, "CInventory::UpdateDropTasks", "m_pending_drop_items.find(request.order)");
	expect_has(body, "CInventory::UpdateDropTasks", "request.generation");
	expect_has(body, "CInventory::UpdateDropTasks", "Objects.net_Find(request.object_id)");
	expect_has(body, "CInventory::UpdateDropTasks", "current_item != request.item");
	const std::string header = engine_source("xrGame/Inventory.h");
	expect_has(header, "CInventory pending request order", "placement < other.placement : sequence < other.sequence");
}

TEST(inventory_drop_task_requests_follow_item_lifetime)
{
	const std::string item_source = engine_source("xrGame/inventory_item.cpp");
	const std::string set_drop = function_of(item_source, "void CInventoryItem::SetDropManual(BOOL val)");
	REQUIRE(!set_drop.empty());
	expect_has(set_drop, "CInventoryItem::SetDropManual", "m_pInventory->SetDropTaskPending(this, val != FALSE)");

	const std::string inventory_source = engine_source("xrGame/Inventory.cpp");
	const std::string clear = function_of(inventory_source, "void CInventory::Clear()");
	const std::string drop = function_of(inventory_source, "bool CInventory::DropItem(");
	const std::string set_pending = function_of(inventory_source, "void CInventory::SetDropTaskPending(");
	const std::string forget = function_of(inventory_source, "void CInventory::ForgetDropTaskItem(");
	REQUIRE(!clear.empty());
	REQUIRE(!drop.empty());
	REQUIRE(!set_pending.empty());
	REQUIRE(!forget.empty());
	expect_has(clear, "CInventory::Clear", "m_pending_drop_items.clear()");
	expect_has(clear, "CInventory::Clear", "m_pending_drop_index.clear()");
	expect_has(clear, "CInventory::Clear", "item->m_pInventory = NULL");
	expect_has(clear, "CInventory::Clear", "item->m_inventory_list_order = 0");
	expect_has(drop, "CInventory::DropItem", "ForgetDropTaskItem(pIItem)");
	expect_has(set_pending, "CInventory::SetDropTaskPending", "order.placement = 0");
	expect_has(set_pending, "CInventory::SetDropTaskPending", "order.placement = 1");
	expect_has(set_pending, "CInventory::SetDropTaskPending", "order.placement = 2");
	expect_has(forget, "CInventory::ForgetDropTaskItem", "item->m_inventory_list_order = 0");

	const std::string slot = function_of(inventory_source, "bool CInventory::Slot(");
	const std::string belt = function_of(inventory_source, "bool CInventory::Belt(");
	const std::string ruck = function_of(inventory_source, "bool CInventory::Ruck(");
	expect_has(slot, "CInventory::Slot", "SetDropTaskPending(pIItem, pIItem->GetDropManual())");
	expect_has(slot, "CInventory::Slot", "pIItem->m_inventory_list_order = 0");
	expect_has(belt, "CInventory::Belt", "SetDropTaskPending(pIItem, pIItem->GetDropManual())");
	expect_has(belt, "CInventory::Belt", "pIItem->m_inventory_list_order = m_next_drop_order++");
	expect_has(ruck, "CInventory::Ruck", "SetDropTaskPending(pIItem, pIItem->GetDropManual())");
	expect_has(ruck, "CInventory::Ruck", "pIItem->m_inventory_list_order = m_next_drop_order++");

	const std::string destroy = function_of(item_source, "void CInventoryItem::net_Destroy()");
	REQUIRE(!destroy.empty());
	expect_has(destroy, "CInventoryItem::net_Destroy", "inv->ForgetDropTaskItem(this)");
	const std::string reinit = function_of(item_source, "void CInventoryItem::reinit()");
	const std::string destructor = function_of(item_source, "CInventoryItem::~CInventoryItem()");
	expect_has(reinit, "CInventoryItem::reinit", "m_pInventory->ForgetDropTaskItem(this)");
	expect_has(destructor, "CInventoryItem::~CInventoryItem", "m_pInventory->ForgetDropTaskItem(this)");
}

TEST(inventory_grid_autogrow_preserves_orientation_and_stops_for_wide_items)
{
	const std::string source = engine_source("xrGame/ui/UIDragDropListEx.cpp");
	const std::string body = function_of(source, "Ivector2 CUICellContainer::FindFreeCell(");
	REQUIRE(!body.empty());
	expect_has(body, "CUICellContainer::FindFreeCell", "IsAutoGrow() && size.x <= m_cellsCapacity.x");
	expect_has(body, "CUICellContainer::FindFreeCell", "return FindFreeCell(_size)");
	expect_not(body, "CUICellContainer::FindFreeCell", "return FindFreeCell(size)");
	expect_has(source, "inventory occupancy cache", "void CUICellContainer::RebuildOccupancyRows()");
	expect_has(source, "inventory occupancy cache", "m_occupancy_rows[word_row + x / 64] |= u64(1) << (x % 64)");
	expect_has(source, "inventory occupancy search", "IsRoomFreeFromOccupancy(tmp, size)");
	expect_has(source, "inventory occupancy mutation", "UpdateOccupancyRegion(cell_pos, cs, true);");
	expect_has(source, "inventory occupancy mutation", "UpdateOccupancyRegion(pos, cs, false);");
	expect_has(source, "inventory mutable cell fallback", "m_occupancy_legacy_access = true;");
	expect_has(source, "inventory cell draw de-duplication", "res.erase(unique_end, res.end());");
}

TEST(inventory_grid_first_fit_cursor_tracks_1x1_mutations)
{
	const std::string source = engine_source("xrGame/ui/UIDragDropListEx.cpp");
	const std::string find_free = function_of(source, "Ivector2 CUICellContainer::FindFreeCell(");
	const std::string has_space = function_of(source, "bool CUICellContainer::HasFreeSpace(");
	const std::string rebuild = function_of(source, "void CUICellContainer::RebuildOccupancyRows()");
	const std::string update = function_of(source, "void CUICellContainer::UpdateOccupancyRegion(");

	REQUIRE(!find_free.empty());
	REQUIRE(!has_space.empty());
	REQUIRE(!rebuild.empty());
	REQUIRE(!update.empty());
	expect_has(find_free, "1x1 first-fit fast path", "size.x == 1 && size.y == 1");
	expect_has(find_free, "1x1 first-fit cursor", "m_first_free_cell_index < m_cells.size()");
	expect_has(has_space, "1x1 free-space fast path", "return m_first_free_cell_index < m_cells.size()");
	expect_has(rebuild, "first-fit cursor rebuild", "m_first_free_cell_index = FindFirstFreeCellIndex()");
	expect_has(update, "first-fit cursor insertion", "IsCellOccupiedFromOccupancy(m_first_free_cell_index)");
	expect_has(update, "first-fit cursor removal", "m_first_free_cell_index = first_cell_index");
	expect_has(source, "first-fit row-major scan", "return static_cast<size_t>(y) * columns + word * 64 + first_set_bit(free_bits)");
}

TEST(inventory_icon_layers_only_rebuild_when_layout_changes)
{
	const std::string source = engine_source("xrGame/ui/UICellCustomItems.cpp");
	const size_t start = source.find("void CUIInventoryCellItem::Update()");
	const size_t end = source.find("\nvoid CUIInventoryCellItem::UpdateItemText()", start);
	REQUIRE(start != std::string::npos);
	REQUIRE(end != std::string::npos);
	const std::string update = source.substr(start, end - start);
	const size_t layout_gate = update.find("if (!m_layer_layout_valid ||");
	const size_t layer_setup = update.find("InitLayer(");
	REQUIRE(layout_gate != std::string::npos);
	REQUIRE(layer_setup != std::string::npos);
	CHECK(layout_gate < layer_setup);
	CHECK(count_of(update, "InitLayer(") == 1);
	expect_has(source, "inventory icon layer creation", "layer->m_icon = NULL;");
	expect_has(source, "inventory icon layer attachment", "m_layer_last_heading = Heading();");
	expect_has(source, "inventory icon layer layout cache", "m_layer_last_kx != kx");
	expect_has(update, "inventory icon layer color update", "SetTextureColor(color);");
	expect_not(update, "inventory icon layer color update", "(*it)->m_icon->SetTextureColor(color)");
}

TEST(inventory_condition_progress_skips_unchanged_ui_writes)
{
	const std::string source = engine_source("xrGame/ui/UICellItem.cpp");
	const std::string update = function_of(source, "void CUICellItem::UpdateConditionProgressBar()");
	REQUIRE(!update.empty());
	expect_has(update, "condition progress layout cache", "current_pos.x != x || current_pos.y != y");
	expect_has(update, "condition progress value cache", "m_pConditionState->GetProgressPos() != progress");
	expect_has(update, "condition progress clamp", "clamp(progress, m_pConditionState->GetRange_min()");
	expect_has(update, "condition progress visible state", "if (!m_pConditionState->IsShown())");
	expect_has(update, "condition progress hidden state", "if (m_pConditionState->IsShown())");
	expect_has(update, "condition background state", "m_pConditionState->IsShownBackground()");
	expect_has(update, "condition gradient state", "if (m_pConditionState->m_bUseGradient)");
}

TEST(inventory_item_text_skips_unchanged_formatting)
{
	const std::string source = engine_source("xrGame/ui/UICellCustomItems.cpp");
	const std::string inventory_text = function_of(source, "void CUIInventoryCellItem::UpdateItemText()");
	const std::string ammo_text = function_of(source, "void CUIAmmoCellItem::UpdateItemText()");
	REQUIRE(!inventory_text.empty());
	REQUIRE(!ammo_text.empty());
	expect_has(inventory_text, "inventory text cache", "m_text_last_count == count");
	expect_has(inventory_text, "inventory text helper cache", "m_text_last_helper_count == helper_count");
	expect_has(inventory_text, "inventory text unchanged fast path", "return;");
	expect_has(inventory_text, "inventory text visibility cache", "m_text->IsShown()");
	expect_has(inventory_text, "inventory helper count correction", "(IsHelper() ? 1 : 0)");
	expect_has(ammo_text, "ammo text cache", "m_ammo_last_total != total");
	expect_has(ammo_text, "ammo text formatting cache", "xr_sprintf(str, \"%d\", total)");
	expect_has(ammo_text, "ammo text visibility cache", "m_text->IsShown()");
}

TEST(inventory_native_item_indexes_cover_id_section_class_and_placement)
{
	const std::string header = engine_source("xrGame/Inventory.h");
	const std::string source = engine_source("xrGame/Inventory.cpp");
	REQUIRE(!header.empty());
	REQUIRE(!source.empty());
	expect_has(header, "inventory native id index", "xr_map<u16, PIItem> m_items_by_id");
	expect_has(header, "inventory native section index", "xr_map<shared_str, TIItemContainer> m_items_by_section");
	expect_has(header, "inventory native class index", "xr_map<CLASS_ID, TIItemContainer> m_items_by_class");
	expect_has(header, "inventory native slot index", "xr_map<u16, PIItem> m_items_by_slot");
	expect_has(header, "inventory native belt index", "TIItemContainer m_items_by_belt");
	expect_has(header, "inventory native ruck index", "TIItemContainer m_items_by_ruck");

	expect_has(source, "inventory native index rebuild", "void CInventory::RebuildNativeItemIndexes()");
	expect_has(source, "inventory native index id", "m_items_by_id[item->object().ID()] = item");
	expect_has(source, "inventory native index section", "m_items_by_section[item->object().cNameSect()].push_back(item)");
	expect_has(source, "inventory native index class", "m_items_by_class[item->object().CLS_ID].push_back(item)");
	expect_has(source, "inventory native index placement", "void CInventory::UpdatePlacementIndex(PIItem item)");
	expect_has(source, "inventory indexed object lookup", "m_items_by_id.find(static_cast<u16>(tObjectID))");
	expect_has(source, "inventory indexed section count", "section->second.size()");
	expect_has(source, "inventory indexed class lookup", "m_items_by_class.find(cls_id)");
}

TEST(qk_worker_wait_fast_path_tracks_active_tasks)
{
	const std::string header = engine_source("xrCore/_thread_types.h");
	const std::string device = engine_source("xrEngine/device.cpp");
	REQUIRE(!header.empty());
	REQUIRE(!device.empty());
	expect_has(header, "QK-011 active task counter", "xr_atomic_u32 m_active_tasks");
	expect_has(header, "QK-011 task run accounting", "m_active_tasks.fetch_add(1, std::memory_order_relaxed)");
	expect_has(header, "QK-011 task completion accounting", "m_active_tasks.fetch_sub(1, std::memory_order_release)");
	expect_has(header, "QK-011 empty wait fast path", "if (m_active_tasks.load(std::memory_order_acquire) == 0)");
	expect_has(header, "QK-011 real task wait", "m_group.wait()");
	expect_has(device, "QK-011 wait diagnostics before", "active_before_wait");
	expect_has(device, "QK-011 wait diagnostics after", "active_after_wait");
}

TEST(qk_priority_fairness_orders_oldest_due_tasks)
{
	const std::string source = engine_source("xrEngine/xrSheduler.cpp");
	const std::string console = engine_source("xrGame/console_commands.cpp");
	REQUIRE(!source.empty());
	REQUIRE(!console.empty());
	expect_has(source, "QK-010 fairness opt-in", "BOOL SchedulerFairness = FALSE;");
	expect_has(source, "QK-010 oldest due order", "left.dwTimeOfLastExecute < right.dwTimeOfLastExecute");
	expect_has(source, "QK-010 no RT queue merge", "ItemsBatch");
	expect_has(console, "QK-010 console gate", "scheduler_priority_fairness");
}

TEST(inventory_incremental_weight_tracks_mutations_and_fallback)
{
	const std::string header = engine_source("xrGame/Inventory.h");
	const std::string source = engine_source("xrGame/Inventory.cpp");
	const std::string item_header = engine_source("xrGame/inventory_item.h");
	const std::string item_source = engine_source("xrGame/inventory_item.cpp");
	const std::string ammo_header = engine_source("xrGame/WeaponAmmo.h");
	const std::string ammo_source = engine_source("xrGame/WeaponAmmo.cpp");
	const std::string eatable_header = engine_source("xrGame/eatable_item.h");
	const std::string eatable_source = engine_source("xrGame/eatable_item.cpp");
	REQUIRE(!header.empty());
	REQUIRE(!source.empty());
	expect_has(header, "incremental item weight cache", "xr_map<PIItem, float> m_item_weights");
	expect_has(header, "incremental dirty item weights", "xr_set<PIItem> m_dirty_weight_items");
	expect_has(header, "inventory weight notification", "NotifyWeightChanged(PIItem item)");
	expect_has(source, "inventory weight rebuild", "void CInventory::RebuildWeightCache()");
	expect_has(source, "inventory incremental weight update", "m_fTotalWeight += new_weight - old_weight");
	expect_has(source, "inventory dirty weight update", "m_dirty_weight_items.clear()");
	expect_has(source, "inventory weight take delta", "m_fTotalWeight += pIItem->Weight()");
	expect_has(source, "inventory weight drop delta", "m_fTotalWeight -= weight->second");
	expect_has(item_header, "item weight setter", "void SetWeight(float w);");
	expect_has(item_source, "item weight notification", "m_pInventory->NotifyWeightChanged(this)");
	expect_has(ammo_header, "ammo count setter", "void SetAmmoCount(u16 count);");
	expect_has(ammo_source, "ammo weight notification", "m_pInventory->NotifyWeightChanged(this)");
	expect_has(eatable_header, "eatable remaining uses setter", "void SetRemainingUses(u8 value);");
	expect_has(eatable_source, "eatable weight notification", "m_pInventory->NotifyWeightChanged(this)");
	expect_has(source, "inventory full weight fallback", "RebuildWeightCache()");
}

TEST(inventory_stacking_indexes_sections_and_keeps_legacy_fallbacks)
{
	const std::string source = engine_source("xrGame/ui/UIDragDropListEx.cpp");
	const std::string find = function_of(source, "CUICellItem* CUICellContainer::FindSimilar(");
	const std::string index = function_of(source, "void CUICellContainer::IndexRoot(");
	const std::string unindex = function_of(source, "void CUICellContainer::UnindexRoot(");
	const std::string place = function_of(source, "void CUICellContainer::PlaceItemAtPos(");
	const std::string remove = function_of(source, "CUICellItem* CUICellContainer::RemoveItem(");
	const std::string clear = function_of(source, "void CUICellContainer::ClearAll(");
	REQUIRE(!find.empty());
	REQUIRE(!index.empty());
	REQUIRE(!unindex.empty());
	expect_has(source, "inventory section index type gate", "typeid(*item) != typeid(CUIWeaponCellItem)");
	expect_has(find, "CUICellContainer::FindSimilar", "m_cells_by_section.find(target_cell->object()->m_section_id)");
	expect_has(find, "CUICellContainer::FindSimilar", "m_unindexed_roots.empty()");
	expect_has(find, "CUICellContainer::FindSimilar", "for (CUICellItem* i : section->second)");
	expect_has(find, "CUICellContainer::FindSimilar", "i->EqualTo(itm)");
	expect_has(index, "CUICellContainer::IndexRoot", "m_cells_by_section[inventory_cell->object()->m_section_id].push_back(itm)");
	expect_has(unindex, "CUICellContainer::UnindexRoot", "m_cells_by_section.erase(section)");
	expect_has(place, "CUICellContainer::PlaceItemAtPos", "IndexRoot(itm)");
	expect_has(remove, "CUICellContainer::RemoveItem", "UnindexRoot(itm)");
	expect_has(clear, "CUICellContainer::ClearAll", "m_cells_by_section.clear()");
	expect_has(clear, "CUICellContainer::ClearAll", "m_unindexed_roots.clear()");
}
