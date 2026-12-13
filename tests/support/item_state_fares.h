void measure_travel(const std::string& scenario, CInventoryItem& device, u64& now)
{
	if (scenario == "hot-full")
	{
		std::vector<CInventoryItem> inventory;
		inventory.reserve(255);
		for (u16 id = 2; id <= 256; ++id)
		{
			auto& item = inventory.emplace_back(CInventoryItem{id});
			add_kit(item, false);
			item.parent = &actor;
			actor.inv.m_all.push_back(&item);
		}
		scan_local(false);
		device.state.cond = 41000;
		scan_local(false);
		auto bench = [&](const char* path, auto run)
		{
			measure_writes = true;
			const auto writes = ticket_bytes, start_alloc = allocations;
			const unsigned copied = roster_copies, seen = captures;
			const auto start = std::chrono::steady_clock::now();
			for (int n = 0; n < 99; ++n) run();
			const auto us = std::chrono::duration_cast<std::chrono::microseconds>(std::chrono::steady_clock::now() - start);
			measure_writes = false;
			std::printf("%s 99 x 256: %lld us, %zu allocations, %u roster copies, %u captures, %zu bytes\n",
				path, static_cast<long long>(us.count()), allocations - start_alloc, roster_copies - copied, captures - seen, ticket_bytes - writes);
			expect(ticket_bytes > writes, "benchmark skipped the transport");
		};
		bench("TravelScan", [&]() { receive_item(to_guest.front(), 0); });
		touched_exit = kNoId;
		g_board.view.state = transition::State::Waiting;
		g_board.view.changer = 105;
		g_board.view.attempt = g_board.fare_attempt = 1;
		g_board.view.rows = {{1, transition::Mark::Ready, 80, true, 100}};
		g_board.view.rows.front().quote = g_board.fare_quote = 42;
		g_board.consent = true;
		g_board.fare = 100;
		g_board.consent_goal = 105;
		g_board.intent.sent(now, transition::VoteConsent);
		const auto previous = captures;
		bench("repeat consent", [&]() { transition_step(now += transition::kClaimRefreshMs); });
		expect(captures == previous, "a refresh still scanned inventory");
		return;
	}
	if (scenario == "hot")
	{
		const auto before = view_builds;
		const auto copies = roster_copies;
		measure_writes = true;
		const size_t baseline = allocations;
		const auto start = std::chrono::steady_clock::now();
		for (int i = 0; i < 99; ++i)
		{
			host_board_step(now += 100);
		}
		const auto us = std::chrono::duration_cast<std::chrono::microseconds>(std::chrono::steady_clock::now() - start);
		measure_writes = false;
		const size_t total = allocations - baseline;
#ifdef ITEM_SCAN_WIRE
		const size_t writes = ticket_bytes;
		measure_writes = true;
		const auto before_reply = allocations;
		for (u32 n = 1; n <= 99; ++n) items::send_travel_scan(kHostPeer, n);
		measure_writes = false;
		const auto reply_allocations = allocations - before_reply;
		std::printf("99 reply sends: allocations %zu, bytes %zu\n", reply_allocations, ticket_bytes - writes);
		expect(!reply_allocations && ticket_bytes > writes, "reply allocated or did not send");
		ticket_bytes = writes;
#endif
		std::printf("99 ticks: roster copies %u, views built %u, allocations %zu, %lld us, board bytes %zu, scan bytes %zu\n",
		    roster_copies - copies, view_builds - before, total, static_cast<long long>(us.count()), board_bytes, ticket_bytes);
		expect(board_bytes && ticket_bytes, "measurement skipped board or scan sends");
		expect(!total, "preparation allocated on a send or wait tick");
		expect(roster_copies == copies && view_builds == before, "waiting rebuilt the roster or placard");
		return;
	}
}

#ifdef TRAVEL_LUA
u32 price_of(PeerId peer)
{
	Reader in(boards.back().data(), boards.back().size());
	transition::StateMsg offer;
	expect(offer.read(in) && offer.quote_for(peer), "missing personal quote");
	const auto& row = *offer.row_for(peer);
	expect(!row.free, "passenger not priced");
	lua_State* L = luaL_newstate();
	luaL_openlibs(L);
	auto set = [&](const char* name, double value) { lua_pushnumber(L, value); lua_setglobal(L, name); };
	set("peer", peer);
	set("attempt", offer.attempt);
	set("quote", row.quote);
	set("metres", row.metres);
	if (luaL_dofile(L, "tests/lua/support/transition_offer.lua")) expect(false, lua_tostring(L, -1));
	lua_getglobal(L, "result");
	const u32 fare = u32(lua_tointeger(L, -1));
	lua_close(L);
	return fare;
}
#endif

// Guest one stands in the exit. Each remote yes carries that passenger's price.
void group_fares(const std::string& scenario)
{
	auto* guest = current;
	const bool server = scenario == "server-fare";
	CInventoryItem device{1};
	add_kit(device, false);
	device.parent = &actor;
	actor.inv.m_all = {&device};
	scan_local(false);
	transition::VoteMsg ready; // what a guest at exit 105 says (a server's player never sends it: it goes alone)
	ready.op = transition::VoteReady;
	ready.changer = 105;
	Writer at_exit(16);
	ready.write(at_exit);
	if (!server)
	{
		transition_step(1);
		expect(sent_types.size() == 1 && sent_types.front() == coop::Msg::TransitionVote && outgoing.front() == at_exit.data(),
		    "missing ordinary vote");
	}
	t::FakeMode host(t::mode_case(server ? "world_server" : "coop_host"));
	current = &host;
	CSE_ALifeInventoryItem saved;
	saved.ID_Parent = avatar.ID;
	saved.m_fCondition = items::dequant(60000);
	world::saved[101] = &saved;
	avatar.ID_Parent = second.ID_Parent = kNoId;
	second.ID = 501;
	auto join_player = [](PeerId id, u16 proxy) {
		join::g_join.peers[id] = {proxy, false};
		register_guest(id);
	};
	join_player(1, avatar.ID);
	const bool pair = scenario == "death-retry" || scenario == "route" || scenario == "refused" || scenario == "refund" || scenario == "through";
	if (pair) join_player(2, second.ID);
	money::balances = {{0, scenario == "poor-yes" ? 1000u : 5000u}, {1, 5000u}, {2, 5000u}};
	actor.distance = 800.f;
	second_guest.distance = 500.f;
	if (scenario == "refused" || scenario == "refund") money::refuse = 2;
	money::block_return = scenario == "refund";
	u64& now = manager.clock;
	now = 100;
	{
		Reader vote(at_exit.ptr(), at_exit.size());
		host_on_transition_vote(1, vote);
	}
	host_board_step(now);
	// a yes from afar for this attempt, as the player's machine sends it with the price it showed him (coop.transition_fare)
	auto consent = [&](PeerId from, u32 fare) {
		transition::VoteMsg v;
		v.op = transition::VoteConsent;
		v.changer = 105;
		v.attempt = g_board.attempt;
#ifdef BOARD_QUOTES
		for (const auto& row : g_board.board_view.rows)
			if (row.id == (scenario == "foreign" ? 1 : from)) v.quote = row.quote;
		if (scenario == "stale") ++v.quote;
		if (scenario == "tariff-error") v.op = transition::VoteError;
#endif
#ifdef TRANSITION_FARES
		v.fare = fare;
#else
		(void)fare;
#endif
		Writer w(16);
		v.write(w);
		Reader r(w.ptr(), w.size());
		host_on_transition_vote(from, r);
	};
	if (server)
	{
		// The world server runs no group board: a claim at an exit and a yes from afar (forged or stale) neither move anyone
		// nor take money. Its players leave through LevelMove, free as in Anomaly (receive_before_travel).
		consent(0, 1400);
		for (int i = 0; i < 20; ++i) host_board_step(now += 100);
		expect(!g_board.going && autosaves.empty() && money::changes.empty(), "the world server took a fare or moved a group");
		return;
	}
	expect(g_board.board_lead_known && g_board.attempt && !g_board.going, "the board did not wait for the host");
#ifdef TRAVEL_LUA
	if (scenario == "through")
	{
		consent(0, price_of(0));
		// The board is absent for more than a refresh interval before guest two answers.
		now += 5400;
		host_board_step(now);
		expect(money::changes.empty() && !g_board.going, "price was taken while waiting");
		consent(2, price_of(2));
	}
	else
#endif
	{
		consent(0, scenario == "forged" ? 100 : 1400);
		if (scenario == "route")
		{
			for (u16 route : {702, 701})
			{
				transition::VoteMsg v;
				v.op = transition::VoteRoute;
				v.changer = 105;
				v.route = route;
				Writer out;
				v.write(out);
				Reader in(out.ptr(), out.size());
				host_on_transition_vote(0, in);
				host_board_step(now += 100);
				const auto& row = g_board.board_view.rows.front();
				expect(row.free == (route == 701), "route did not match the host drop point");
				expect(g_board.board.claimed(0), "route lost passenger");
			}
			expect(!g_board.board_view.rows.front().consent && money::changes.empty(), "route kept a paid answer");
			return;
		}
		if (pair) consent(2, 900);
	}
	host_board_step(now += 100);
	if (scenario == "tariff-error")
	{
		expect(trace.find('C') != std::string::npos && money::changes.empty() && !g_board.going, "formula error did not cancel");
		return;
	}
	if (scenario == "foreign" || scenario == "stale")
	{
		expect(!g_board.going && !g_board.board.claimed(0) && money::changes.empty(), "foreign or stale quote accepted");
		return;
	}
	if (scenario == "poor-yes")
	{
		// 1000 RU for a 1400 RU yes: his key does nothing at home, and a yes sent all the same makes no claim here
		for (int i = 0; i < 5; ++i) host_board_step(now += 100);
		expect(!g_board.going && autosaves.empty() && money::changes.empty(), "a yes its player cannot pay made a claim");
		expect(g_board.fares_poor == 1, "the refused yes was not counted");
		return;
	}
	expect(g_board.going && autosaves.empty() && money::changes.empty(), "the decision took money or saved before the scans");
	auto leave = [&]() {
		join::on_peer_left(1);
		sync::on_peer_left(1);
		manager.clients.guests.erase(manager.clients.guests.begin());
	};
	auto round = [&]() {
		current = guest;
		outgoing.clear();
		receive_item(to_guest.back(), 0);
		current = &host;
		for (const Blob& bytes : outgoing) receive_item(bytes);
		if (pair) receive_item(to_second.back(), 2);
		host_board_step(now += 100);
	};
	auto cancelled = [&](const char* what) {
		for (int i = 0; i < 5; ++i) host_board_step(now += transition::kGoFadeMs);
		expect(!g_board.going && autosaves.empty(), what);
		expect(trace.find('G') == std::string::npos && trace.find('C') != std::string::npos, "the attempt was not cancelled in the open");
		s64 net = 0;
		for (const auto& change : money::changes) net += change.second;
		expect(net == 0, "a cancelled attempt kept a fare");
	};
	if (scenario == "last-guest-first")
	{
		leave(); // before his first answer: the host is alone now
		cancelled("the host went on alone after the last guest left before the first scan");
		expect(money::changes.empty(), "a fare was taken for a cancelled attempt");
		return;
	}
	round();
	if (scenario == "last-guest-final")
	{
		expect(!g_board.going_at, "the final scan was skipped");
		leave(); // after his first answer, before the sealed one
		cancelled("the host went on alone after the last guest left before the final scan");
		expect(money::changes.empty(), "a fare was taken for a cancelled attempt");
		return;
	}
	if (scenario == "death-retry")
	{
		const auto previous = g_board.attempt;
		fallen = 2;
		round();
		host_board_step(now += 100);
		expect(g_board.attempt != previous && g_board.board_lead_known && !g_board.going &&
		    g_board.board.claimed(1) && !g_board.board.claimed(0) && money::changes.empty(),
		    "the death did not reopen voting for the surviving anchor");
		return;
	}
	if (scenario == "death") fallen = 1;
	if (scenario == "zero") money::balances[0] = 0;
	if (scenario == "read-fail") money::balances.erase(0);
	if (scenario == "poor") money::balances[0] = 1000; // he spent money after his yes
	if (scenario == "walk") actor.distance = 300.f; // he walks toward the group while the inventories report: his price stays
	round();
	if (scenario == "death" || scenario == "read-fail")
	{
		cancelled("failed preparation still went");
		return;
	}
	if (scenario == "zero")
	{
		expect(g_board.going_at && money::changes.empty() && g_board.fares_short == 1, "zero balance not counted");
		return;
	}
	if (scenario == "through")
	{
		expect(money::balances[0] == 3600 && money::balances[1] == 5000 && money::balances[2] == 4125,
		    "three-player group charged different prices from Lua");
		host_board_step(now += transition::kGoFadeMs);
		expect(autosaves.size() == 1 && money::changes.size() == 2, "wrong release count");
		return;
	}
	if (scenario == "refund")
	{
		expect(!g_board.going && money::balances[0] == 3600 && !money::host_fares_ready(now), "failed return forgotten");
		money::block_return = false;
		host_board_step(now += 1100);
		expect(money::balances[0] == 5000 && money::changes.size() == 2, "return not retried");
		cancelled("failed payment released the group");
		return;
	}
	if (scenario == "refused")
	{
		cancelled("a group went after a fare could not be taken");
		expect(money::changes.size() == 2 && money::changes[0] == std::make_pair(PeerId(0), s64(-1400)) &&
		    money::changes[1] == std::make_pair(PeerId(0), s64(1400)), "the fare taken before the refusal was not returned");
		return;
	}
	const s64 fare = scenario == "poor" ? 1000 : scenario == "forged" ? 100 : 1400; // all he has left when it is less than the price
	expect(g_board.board_view.state == transition::State::Going, "the paid group did not go");
	expect(money::changes.size() == 1 && money::changes[0] == std::make_pair(PeerId(0), -fare) &&
	    money::balances[0] == (scenario == "poor" ? 0u : 5000u - fare) && money::balances[1] == 5000,
	    "the decider's price was not taken exactly once from the one who said yes (or all he had)");
	expect(g_board.board_view.rows.front().paid == fare, "Going omitted the actual debit");
	expect(trace.find('$') != std::string::npos && trace.find('$') < trace.find('G'), "Going was published before the fare was taken");
	if (scenario == "last-guest-going") leave(); // the fare is paid, the group goes: his leaving changes nothing
	for (int i = 0; i < 20; ++i) host_board_step(now += 100);
	expect(autosaves.size() == 1 && trace.find('S') > trace.find('G'), "the save did not follow the paid Going");
	expect(money::changes.size() == 1, "the fare was taken again during the fade");
	if (scenario == "reload" || scenario == "success")
	{
		const auto world = g_world_generation;
		if (scenario == "success") ++g_world_generation;
		money::balances[0] += 50;
		host_load_watch(now += transition::kReloadWatchMs);
		host_load_watch(now += transition::kReloadWatchMs);
		expect(!g_board.awaiting_world && money::host_fares_ready(now), "outcome not closed");
		expect(money::balances[1] == 5000 && money::balances[0] == (world == g_world_generation ? 5050u : 3650u),
		    "wrong balance after load outcome");
		expect(g_join.reset_pending == (scenario == "reload"), "wrong world rejoin outcome");
	}
}

// A guest's report history keeps kHistory reports for the host. The next one drops the oldest: it is counted, and only the
// first drop since the history was cleared asks for the line in the log.
void evictions()
{
#ifdef ITEM_EVICTIONS
	ItemReports history;
	for (size_t n = 0; n < ItemReports::kHistory; ++n)
	{
		Writer w(8);
		w.u8(1);
		expect(!history.remember(w, 0), "a report within the history was dropped");
	}
	expect(history.evicted == 0, "a full history counted a drop");
	Writer one(8), two(8), three(8);
	expect(history.remember(one, 0) && history.evicted == 1, "report 8193 dropped the oldest silently");
	expect(!history.remember(two, 0) && history.evicted == 2, "the second drop was not counted or logged again");
	history.clear();
	for (size_t n = 0; n < ItemReports::kHistory; ++n)
	{
		Writer w(8);
		history.remember(w, 0);
	}
	expect(history.remember(three, 0) && history.evicted == 3, "a drop after a clear was not logged or the count was lost");
	expect(history.retry_due(5000), "retry timer not started");
	history.reset();
	expect(history.evicted == 0, "another session inherited evictions");
	for (size_t n = 0; n < ItemReports::kBatch; ++n)
	{
		Writer w(8);
		history.remember(w, 0);
	}
	expect(history.retry_due(1000), "another session inherited the retry timer");
#else
	expect(false, "the full report history drops its oldest report without a count");
#endif
}
