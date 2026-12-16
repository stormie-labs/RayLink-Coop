// Crash reporting must preserve the failing selection across resets and concurrent writes.
#pragma once

// The crash after a long load, which runs no frame: the empty selection #`crash_at` is the Init whose R_ASSERT crashes, of an NPC
// (id 4242) other than the ones read before it (id 100). The line budget may have let it out of the store; the crash prints it anyway.
// After `ok` found profiles, the store of selection lines is full: it says how many it overwrote and keeps the newest.
void crash_after(u64 crash_at, int ok)
{
	CSE_ALifeTraderAbstract read, crashing;
	read.base()->ID=100;
	crashing.base()->ID=4242;
	crashing.m_sCharacterProfile="sniper";
	busy=false;
	fallback=true;
	for (int i=0;i<ok;++i)
	{
		read.m_SpecificCharacter.clear();
		CCharacterInfo info;
		info.Init(&read);
	}
	busy=true;
	fallback=false;
	for (u64 i=1;i<crash_at;++i) read_npc(read);
	CHECK(logs.empty());
	const int soft=soft_fails;
	CHECK(init_crashes(crashing));
	CHECK(soft_fails==soft+1);
	if (!mgr().active()) { CHECK(logs.empty()); return; }
	const std::string number="#"+std::to_string(crash_at)+" ";
	const std::string last=last_empty((number+"suppressed=").c_str());
	CHECK(last.find(" id=4242 ")!=std::string::npos && last.find("source=Init")!=std::string::npos);
	CHECK(last.find("profile=sniper")!=std::string::npos && last.find("reason=no_candidates")!=std::string::npos);
	CHECK(last.find(" busy=1 ")!=std::string::npos && last.find(" tid="+std::to_string(GetCurrentThreadId())+" ")!=std::string::npos);
	const bool kept=coop::lua_errors::line_allowed(crash_at,sc::kDiagnosticBurst); // the budget's own say on the store
	u64 allowed=u64(kept);
	for (u64 n=1;n<crash_at;++n) allowed+=coop::lua_errors::line_allowed(n,sc::kDiagnosticBurst);
	for (int n=1;n<=ok;++n) allowed+=coop::lua_errors::line_allowed(u64(n),sc::kDiagnosticBurst);
	CHECK(logs.size()==std::min<u64>(allowed,64)+u64(allowed>64)+1);
	auto line=[](const std::string& number,const char* reason) {
		return std::count_if(logs.begin(),logs.end(),[&](const std::string& l) {
			return l.rfind("[coop] profile selection #",0)==0 && l.find(number)!=std::string::npos && l.find(reason)!=std::string::npos;
		});
	};
	CHECK(line(number,"id=4242")==int(kept));
	if (ok)
	{
		// 45 lines of each outcome (the first 20 and every hundredth of 2500) and the crash's: 64 kept, the oldest went
		CHECK(logged("26 older line(s) overwritten"));
		CHECK(line("#2500 suppressed=2455 ","source=STATE_Read id=100 profile=guard class=guard reason=no_candidates")==1);
		CHECK(line("#1 suppressed=0 ","reason=candidates")==0);
		CHECK(line("#2500 suppressed=2455 ","reason=candidates")==1);
	}
	logs.clear();
	sc::frame();
	CHECK(logs.empty());
}
// A reset says what waits in the store (a level's end: no frame since the last lines) and keeps nothing of the old session: neither
// the store, nor the budgets, nor a thread's last empty selection.
void ring_reset()
{
	CSE_ALifeTraderAbstract trader;
	busy=true;
	fallback=false;
	for (int i=0;i<3;++i) read_npc(trader);
	CHECK(logs.empty());
	sc::reset();
	if (mgr().active()) CHECK(logs.size()==3 && logged("#3 suppressed=0 ") && logged("source=STATE_Read"));
	else CHECK(logs.empty());
	logs.clear();
	sc::frame();
	CHECK(logs.empty());
	trader.base()->ID=55;
	CHECK(init_crashes(trader)); // the first of the new session, and its own cell
	if (mgr().active()) CHECK(logs.size()==2 && !last_empty("#1 suppressed=0 ").empty() && !last_empty(" id=55 ").empty());
	else CHECK(logs.empty());
	logs.clear();
	sc::reset();
	logs.clear();
	coop::on_crash(); // a crash in the next session, before any selection: nothing of the old one
	CHECK(logs.empty());
}
// Another thread selects while the game thread flushes and resets: every line is whole, says its own thread, and none stays behind.
void ring_race()
{
	std::atomic<bool> stop{false};
	std::atomic<int> made{0};
	std::thread worker([&] {
		CSE_ALifeTraderAbstract trader;
		trader.base()->ID=77;
		while (!stop.load())
		{
			trader.m_SpecificCharacter.clear();
			coop::spawn_commit::spawn_diagnostics::resolve_profile(trader,"STATE_Read");
			++made;
		}
	});
	for (int i=0;i<200 || made.load()<5000;++i)
	{
		sc::frame();
		if (i%10==0) sc::reset();
	}
	stop.store(true);
	worker.join();
	sc::reset();
	CHECK(made.load()>0);
	for (const auto& line:logs)
		if (line.rfind("[coop] profile selection #",0)==0)
			CHECK(line.find(" id=77 profile=guard ")!=std::string::npos && line.find(" tid=1 ")==std::string::npos);
	if (!mgr().active()) CHECK(logs.empty());
	logs.clear();
	sc::frame();
	CHECK(logs.empty());
}
// The store cannot help at these numbers. Only the decision made before VERIFY3 can explain the failing Init.
void crash_permission()
{
	CSE_ALifeTraderAbstract trader;
	trader.base()->ID=4242;
	busy=true;
	fallback=false;
	for (int n:{21,2501})
	{
		sc::reset();
		coop::debug::configure(true);
		for (int i=1;i<n;++i) read_npc(trader);
		sc::frame();
		logs.clear();
		at_soft_fail=[] { coop::debug::configure(false); };
		CHECK(init_crashes(trader));
		at_soft_fail=nullptr;
		if (mgr().active())
		{
			const auto number="#"+std::to_string(n)+" ";
			CHECK(logs.size()==1 && last_empty(number.c_str()).find("source=Init id=4242 ")!=std::string::npos);
		}
		else CHECK(logs.empty());
	}
}
// Turning diagnostics back on at the next VERIFY3 cannot make the previous choice current again.
void crash_next()
{
	CSE_ALifeTraderAbstract trader;
	busy=true;
	fallback=false;
	read_npc(trader);
	sc::frame();
	coop::debug::configure(false);
	at_soft_fail=[] { coop::debug::configure(true); };
	CHECK(init_crashes(trader));
	at_soft_fail=nullptr;
	CHECK(logs.empty());
}
// Request a reset as fill_line records the writer. It runs immediately if the store is free, otherwise at unlock.
void crash_reset()
{
	CSE_ALifeTraderAbstract trader;
	busy=true;
	fallback=false;
	if (mgr().active()) at_thread_id=[] {
		bool available=false;
		std::thread probe([&] {
			xrCriticalSectionTryGuard guard(sc::spawn_diagnostics::lock);
			available=guard.owns_lock();
		});
		probe.join();
		if (available) sc::reset();
		else xrCriticalSection::after_unlock=[] { sc::reset(); };
	};
	at_soft_fail=[] {
		if (mgr().active()) CHECK(logs.size()==1 && logged("source=Init"));
		else CHECK(logs.empty());
		logs.clear();
	};
	CHECK(init_crashes(trader));
	at_soft_fail=nullptr;
	CHECK(!at_thread_id && !xrCriticalSection::after_unlock);
	CHECK(logs.empty());
}
// A second handler can enter while Msg prints the first batch. Its two new lines must not overwrite the first batch.
void crash_output()
{
	CSE_ALifeTraderAbstract trader;
	busy=true;
	fallback=false;
	read_npc(trader,"first");
	trader.base()->ID=4242;
	bool entered=false;
	at_soft_fail=[&] {
		at_message=[&] {
			if (entered) return;
			entered=true;
			std::thread other([] {
				{
					xrCriticalSectionTryGuard probe(sc::spawn_diagnostics::lock);
					CHECK(probe.owns_lock());
					if (!probe.owns_lock()) return;
				}
				CSE_ALifeTraderAbstract second;
				read_npc(second,"other");
				read_npc(second,"other");
				coop::on_crash();
			});
			other.join();
		};
	};
	CHECK(init_crashes(trader));
	at_soft_fail=nullptr;
	at_message=nullptr;
	CHECK(entered==mgr().active());
	if (mgr().active()) CHECK(logged("[coop] profile selection #2 suppressed=0 ") && logged("source=Init id=4242 "));
	else CHECK(logs.empty());
}
// The crash comes while another thread holds the store's lock (taken between the empty selection and its R_ASSERT): the store stays
// unlogged, the crashing thread's last empty selection is still said.
void held_lock()
{
	CSE_ALifeTraderAbstract trader;
	trader.base()->ID=4242;
	busy=true;
	fallback=false;
	std::mutex m;
	std::condition_variable cv;
	bool held=false, release=false;
	std::thread holder;
	at_soft_fail=[&] {
		holder=std::thread([&] {
			sc::spawn_diagnostics::lock.lock();
			{ std::lock_guard<std::mutex> g(m); held=true; }
			cv.notify_all();
			std::unique_lock<std::mutex> g(m);
			cv.wait(g,[&] { return release; });
			sc::spawn_diagnostics::lock.unlock();
		});
		std::unique_lock<std::mutex> g(m);
		cv.wait(g,[&] { return held; });
	};
	CHECK(init_crashes(trader));
	at_soft_fail=nullptr;
	if (mgr().active())
	{
		CHECK(logs.size()==2 && logged("the waiting lines stay unlogged, another thread holds their lock"));
		CHECK(!last_empty("#1 suppressed=0 ").empty() && !last_empty(" id=4242 ").empty() && !last_empty("source=Init").empty());
	}
	else CHECK(logs.empty());
	{ std::lock_guard<std::mutex> g(m); release=true; }
	cv.notify_all();
	if (holder.joinable()) holder.join();
	logs.clear();
	sc::frame(); // the lines the crash could not take are still there
	if (mgr().active()) CHECK(logs.size()==1 && logged("[coop] profile selection #1 ") && logged(" id=4242 "));
	else CHECK(logs.empty());
}
