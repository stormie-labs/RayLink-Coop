// Container release and ownership callbacks in the inventory fixture.
void box_relcase_cost()
{
	constexpr int boxes = 8, listed = 64;
	std::vector<CInventoryBox> all(boxes);
	CAI_Stalker npc;
	npc.id = 900;
	CInventoryItem item;
	item.id = 1000;
	level.Objects.all = {&npc, &item};
	for (int b = 0; b < boxes; ++b)
	{
		all[b].id = u16(100 + b);
		for (int i = 0; i < listed; ++i) all[b].m_items.push_back(u16(2000 + i));
		level.Objects.all.push_back(&all[b]);
	}
	all[0].m_items.push_back(1000);
	all[3].m_items.insert(all[3].m_items.begin(), 1000);
	level.Objects.finds = 0;
	for (auto& box : all) box.net_Relcase(&npc);
	check(level.Objects.finds == 0, "a non-item destroy reads no box list");
	for (auto& box : all) box.net_Relcase(&item);
	check(all[0].m_items.size() == listed && all[3].m_items.size() == listed && all[3].m_items.front() == 2000,
		"destroyed item leaves every box that listed it, the rest keep order");
	for (auto& box : all) check(box.m_items.size() == listed, "other ids untouched");

	// Release timings are machine dependent. Print each branch apart (a non-item, an item no box lists, a listed
	// item that really leaves), best of several passes, for the lead's HOT record.
	enum class Dying { NonItem, Absent, Listed };
	const char* names[] = {"non-item", "absent id", "listed id"};
	for (int count : {16, 64})
		for (int size : {32, 128})
		{
			std::vector<CInventoryBox> set(count);
			for (int b = 0; b < count; ++b) set[b].id = u16(100 + b);
			std::vector<CInventoryItem> items(1024);
			std::vector<CAI_Stalker> npcs(1024);
			for (size_t i = 0; i < items.size(); ++i) items[i].id = u16(3000 + i), npcs[i].id = u16(5000 + i);
			for (Dying kind : {Dying::NonItem, Dying::Absent, Dying::Listed})
			{
				double best = 1e18;
				for (int repeat = 0; repeat < 7; ++repeat)
				{
					for (auto& box : set)
					{
						box.m_items.clear();
						for (int i = 0; i < size; ++i) box.m_items.push_back(u16(2000 + i));
						if (kind == Dying::Listed) box.m_items.push_back(3000);
					}
					level.Objects.all = {nullptr};
					const auto begin = std::chrono::steady_clock::now();
					for (size_t i = 0; i < items.size(); ++i)
					{
						CObject* one = kind == Dying::NonItem ? static_cast<CObject*>(&npcs[i]) : &items[i];
						if (kind == Dying::Listed && i >= 1) break; // the one listed id leaves each box once
						level.Objects.all[0] = one; // the dying object is still registered
						for (auto& box : set) box.net_Relcase(one);
					}
					const double ns = std::chrono::duration<double, std::nano>(std::chrono::steady_clock::now() - begin).count();
					best = std::min(best, ns / (kind == Dying::Listed ? 1.0 : double(items.size())) / count);
				}
				std::printf("relcase boxes=%d ids=%d %s: %.1f ns per box (best of 7)\n", count, size, names[int(kind)], best);
			}
		}
	for (int size : {128, 512, 2048})
	{
		double best = 1e18;
		for (int repeat = 0; repeat < 7; ++repeat)
		{
			xr_vector<u16> ids;
			const auto begin = std::chrono::steady_clock::now();
			for (int i = 0; i < size; ++i) coop::container::register_box_item(ids, u16(i), false);
			best = std::min(best, std::chrono::duration<double, std::micro>(std::chrono::steady_clock::now() - begin).count());
			check(ids.size() == size_t(size), "every TAKE listed once");
		}
		std::printf("box fill %d TAKE: %.1f us (best of 7)\n", size, best);
	}
}

void box_case(const std::string& scenario)
{
	CInventoryBox box;
	box.id = 7;
	box.m_in_use = coop::mode().actor_is_player();
	ui.box = &box;
	CInventoryItem item, neighbor, other, replacement;
	neighbor.id = 43;
	other.id = 44;
	level.Objects.all = {&box, &item, &neighbor, &other};
	deliver(7, GE_OWNERSHIP_TAKE, 43);
	deliver(7, GE_OWNERSHIP_TAKE, 42);
	deliver(7, GE_TRADE_BUY, 44);
	check(item.parent == &box && !item.visible && !item.enabled, "box took child");
	if (scenario == "box-release")
	{
		box.m_items.push_back(42);
		item.H_SetParent(nullptr);
		item.setDestroy(true);
		box.net_Relcase(&item);
		level.Objects.net_Unregister(&item);
		level.Objects.all.push_back(&replacement);
		TIItemContainer remaining;
		box.AddAvailableItems(remaining);
		check(box.m_items == std::vector<u16>{43,44} && remaining == TIItemContainer{&neighbor,&other},
			"release without reject cannot expose reused id");
		return;
	}
	if (scenario == "box") deliver(7, GE_OWNERSHIP_TAKE, 42);
	check(box.m_items == std::vector<u16>{43,42,44} && ui.takes == 3 * int(box.m_in_use), "box TAKE and UI once");
	if (scenario == "box-legacy") box.m_items.insert(box.m_items.end(), {42,42});
	const bool listed = scenario != "box-failed";
	sibling_present = true;
	holder.children = {43,44};
	if (listed) holder.children.push_back(42);
	xrServer server;
	NET_Packet p;
	server.state.u_EventGen(p, GE_DESTROY, 42);
	destroy_leaf(server, p);
	check(!present && holder.children == std::vector<u16>{43,44}, "server box cleared");
	int events = 0;
	receive(server, [&](u16 type, u16 dest) {
		++events;
		check(!item.parent && box.m_items == std::vector<u16>{43,44}, "box released every occurrence before callbacks");
		check(item.getDestroy() == (type == GE_DESTROY) && dest == (type == GE_DESTROY ? 42 : 7), "box event applied");
	});
	check(events == 1 + listed && item.getDestroy() && box_callbacks == int(box.m_in_use), "one detach and final destroy");
	item.net_Destroy();
	box.net_Relcase(&item);
	level.Objects.net_Unregister(&item);
	for (bool reuse : {false,true})
	{
		if (reuse) level.Objects.all.push_back(&replacement);
		TIItemContainer items;
		box.AddAvailableItems(items);
		check(items == TIItemContainer{&neighbor,&other}, "search excludes missing or reassigned id");
		if (items != TIItemContainer{&neighbor,&other}) continue;
		std::sort(items.begin(), items.end(), InventoryUtilities::GreaterRoomInRuck);
		check(items == TIItemContainer{&other,&neighbor}, "search sort order");
		CUIActorMenu menu;
		menu.m_pInvBox = &box;
		menu.m_pDeadBodyBagList = &items;
		for (int filter : {0, 1})
		{
			menu.filter = filter;
			menu.label.text.clear();
			menu.UpdateDeadBodyBag();
			check(menu.label.text == "4.0 kg", "s_all and filtered search weight");
		}
	}
}
