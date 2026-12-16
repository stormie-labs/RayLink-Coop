// A prepared world must restore local controls and debug flags before the first object loads.
#pragma once

// The tail of a world save as client_load_world reads it: the server's debug after the two parts, and nothing after it.
bool saved_state(const std::vector<u8>& blob, coop::debug::StateMsg& out)
{
	coop::Reader r(blob.data(),blob.size());
	r.u16();
	const u32 online=r.u32();
	for (u32 i=0;i<online && r.ok();++i) r.u16();
	r.skip(r.u32());
	r.skip(r.u32());
	return coop::debug::read_state(r,out) && r.remaining()==0;
}
size_t tail_size(const std::vector<u8>& blob)
{
	coop::debug::StateMsg state;
	CHECK(saved_state(blob,state));
	coop::Writer w;
	coop::debug::write_state(w,state);
	return w.size();
}
// A world save carries the server's debug. A loading player's machine and map server run their log diagnostics on it before the load
// reads the first object (no message comes meanwhile: a fresh save drops the join queue); the game's view of the debug (on, flags,
// anyone_has), the actor's flags and the callback change only at a DebugState, as they do with no state in the save.
void first_load()
{
	using namespace coop;
	const std::string name=current->name;
	const bool writer=mgr().active() && current->answers.decides_world;
	const bool receiver=mgr().active() && !current->answers.decides_world;
	constexpr PeerId peer=3;
	constexpr u8 bits=debug::kFlagGod | debug::kFlagInvisible;
	const std::vector<debug::FlagRow> rows={{peer,bits}};
	// The saves each mode writes or loads: a guest's join and the group's load; a server's players, its map servers.
	std::vector<int> routes={0,1,2};
	if (name=="coop_host" || name=="coop_client") routes={0,2};
	else if (name=="map_server") routes={1};
	else if (name=="server_client") routes={0};
	auto game_view=[&](bool on, u8 flags, int at) {
		const bool same=debug::on()==on && debug::flags(peer)==flags && debug::anyone_has(debug::kFlagInvisible)==bool(flags & debug::kFlagInvisible);
		if (!same) printf("game view at %d: on=%d flags=%u, expected on=%d flags=%u\n",at,int(debug::on()),unsigned(debug::flags(peer)),int(on),unsigned(flags));
		CHECK(same);
	};
	for (bool value:{false,true})
		for (int route:routes)
		{
			const u32 serial=value?3:2;
			debug::reset();
			if (writer)
			{
				debug::g_server.switch_on(debug::Source::LaunchKey);
				if (value) CHECK(debug::g_server.set_flags(peer,bits)==debug::ServerState::FlagsResult::Changed);
				else debug::g_server.switch_off();
			}
			else if (receiver) debug::deliver(value,serial,rows); // what its world server sent before: the same state goes with the save
			std::vector<u8> blob=join::snapshot(route);
			debug::StateMsg saved;
			CHECK(saved_state(blob,saved));
			CHECK(saved.on==(value && mgr().active()) && saved.flags_of(peer)==(value && mgr().active() ? bits:0));
			CHECK(saved.rows.size()==size_t(value && mgr().active()));
			if (writer)
			{
				CHECK(saved.serial==debug::g_server.serial());
				// A change while he loads: its DebugState waits in his join queue, which a fresh save for him drops; that save has it.
				if (value) debug::g_server.set_flags(peer,debug::kFlagAmmo);
				else debug::g_server.switch_on(debug::Source::Console);
				CHECK(saved_state(join::snapshot(route),saved));
				CHECK(saved.serial==debug::g_server.serial() && saved.on && saved.flags_of(peer)==(value?debug::kFlagAmmo:0));
			}
			if (!receiver) continue;
			CHECK(saved.serial==serial);
			// What comes after the load: its join's DebugState (the same serial), a change queued meanwhile (newer), an older one, a
			// DebugState that came before the save (a group's load: a change the host sent after this machine's reset), or none: the
			// join ends first (a stop, a SessionReset) and the next session starts with nothing of this save.
			enum Next { Same, Newer, Older, Before, Dropped };
			for (Next next:{Same,Newer,Older,Before,Dropped})
				for (bool group:{false,true})
				{
					if (group)
					{
						// A group's load: the old world had the state on this machine; its reset keeps the actor's flags only.
						debug::reset();
						debug::deliver(value,serial,rows);
						game_view(value,value?bits:0,__LINE__);
						debug::keep_own_flags_through_next_reset();
					}
					auto& destination = debug::destinations::pending;
					CHECK(destination.arm(1, {}, false, 1));
					debug::reset(); // the join's reset (SessionReset, a group's load) or a fresh map server: nothing heard of this world
					CHECK(destination.armed() == group);
					debug::destinations::cancel();
					game_view(false,0,__LINE__);
					if (next==Before) debug::deliver(!value,serial+1);
					const bool before_on=next==Before && !value;
					const int applied=debug::applies, notified=debug::callbacks, stops=mgr().stops, soft=soft_fails;
					const int snapshots=client_controls::snapshots;
					int starts=0;
					join::commands.start=[&] {
						CHECK(client_controls::snapshots==snapshots+1);
						++starts;
						game_view(before_on,0,__LINE__);
						CHECK(debug::diagnostics_on()==(next==Before ? before_on : value));
						CHECK(applied==debug::applies && notified==debug::callbacks);
						busy=true;
						CSE_ALifeTraderAbstract trader;
						logs.clear();
						read_npc(trader,"watchman");
						CHECK(soft_fails==soft+1 && logs.empty());
						CHECK(init_crashes(trader));
						const bool diagnosed=next==Before ? before_on : value;
						CHECK(logged("source=STATE_Read")==diagnosed && logged("reason=no_candidates")==diagnosed);
						CHECK(!last_empty("source=Init id=7 profile=watchman").empty()==diagnosed);
						CHECK(Random.calls==0);
					};
					mgr().set_phase(Phase::ReceivingWorld);
					join::client_load_world(blob);
					CHECK(starts==1 && mgr().stops==stops);
					const int base_applies=debug::applies, base_callbacks=debug::callbacks;
					if (next==Same)
					{
						debug::deliver(value,serial,rows);
						game_view(value,value?bits:0,__LINE__);
						CHECK(debug::applies==base_applies+1 && debug::callbacks==base_callbacks+1);
						debug::deliver(value,serial,rows); // the same DebugState again: one action
					}
					else if (next==Newer)
					{
						debug::deliver(!value,serial+1);
						game_view(!value,0,__LINE__);
						CHECK(debug::applies==base_applies+1 && debug::diagnostics_on()==!value);
						debug::deliver(!value,serial+1); // the join's own DebugState after the queued one
					}
					else if (next==Older)
					{
						debug::deliver(!value,serial-1); // taken as with no state in the save: the first after a reset
						game_view(!value,0,__LINE__);
						CHECK(debug::applies==base_applies+1 && debug::diagnostics_on()==value && debug::g_world_save.any);
						debug::deliver(value,serial,rows);
						game_view(value,value?bits:0,__LINE__);
						CHECK(debug::applies==base_applies+2);
					}
					else if (next==Dropped)
					{
						debug::reset();
						game_view(false,0,__LINE__);
						CHECK(!debug::diagnostics_on());
						sc::reset();
						continue;
					}
					else
					{
						CHECK(!debug::g_world_save.any && debug::diagnostics_on()==before_on);
						debug::deliver(value,serial,rows); // older than the one it has: dropped
						game_view(before_on,0,__LINE__);
					}
					const int applies_after=debug::applies, callbacks_after=debug::callbacks;
					CHECK(!debug::g_world_save.any && debug::diagnostics_on()==debug::on());
					debug::deliver(value,serial,rows);
					CHECK(debug::applies==applies_after && debug::callbacks==callbacks_after);
					sc::reset();
				}
			// A save whose tail does not read, or that has more after it, is no world: nothing is cached or loads.
			const size_t tail=tail_size(blob);
			int starts=0;
			join::commands.start=[&] { ++starts; };
			const int stops=mgr().stops;
			std::vector<u8> bad=blob;
			bad[bad.size()-tail]=2;
			join::client_load_world(bad);
			bad=blob;
			bad.pop_back();
			join::client_load_world(bad);
			bad.assign(blob.begin(),blob.end()-tail);
			join::client_load_world(bad);
			bad=blob;
			bad.push_back(0);
			join::client_load_world(bad);
			CHECK(starts==0 && mgr().stops==stops+4);
		}
}
// A player's machine still in a car when the group's save comes: the save waits for the detach (on_blob_complete), then loads
// (client_seat_holds) with the same first-load rule.
void seated_load()
{
	using namespace coop;
	const bool receiver=mgr().active() && !current->answers.decides_world;
	for (bool value:{false,true})
	{
		debug::reset();
		if (receiver) debug::deliver(value,5,{{3,debug::kFlagGod}});
		std::vector<u8> save=join::snapshot(2);
		debug::reset();
		int starts=0;
		join::commands.start=[&] {
			++starts;
			CHECK(!debug::on() && debug::flags(3)==0);
			CHECK(debug::diagnostics_on()==value);
			busy=true;
			CSE_ALifeTraderAbstract trader;
			logs.clear();
			CHECK(init_crashes(trader));
			CHECK(!last_empty("source=Init").empty()==value);
		};
		join::g_join.load_issued=false;
		mgr().set_phase(Phase::ReceivingWorld);
		join::g_load.screen.stage=transition::Load::Waiting;
		vehicles::seated=true;
		mgr().clock=1000;
		std::vector<u8> data=save;
		join::on_blob_complete(kHostPeer,0,join::BlobPreparedSave,data);
		CHECK(starts==0 && join::g_load.seated_save.empty()==!receiver);
		mgr().clock=1500;
		join::client_seat_holds(mgr().now_ms());
		CHECK(starts==0);
		vehicles::seated=false;
		join::client_seat_holds(mgr().now_ms());
		CHECK(starts==int(receiver) && join::g_load.seated_save.empty());
		if (receiver)
		{
			debug::deliver(value,5,{{3,debug::kFlagGod}});
			CHECK(debug::on()==value && debug::flags(3)==(value?debug::kFlagGod:0) && debug::diagnostics_on()==value);
		}
		join::g_load.screen.stage=transition::Load::None;
		mgr().clock=42;
		sc::reset();
	}
}
