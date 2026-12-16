// Map and world registries must agree on one live instance after a move.
int parent_scenario(std::string name) {
 using namespace join;
 if(name=="server-stale-item" || name=="server-stale-source" || name=="server-stale-target" || name=="server-wrong-section"){
   using namespace levels;
   host=true;
   host_seat(1,1,true);
   item_obj.ID_Parent=body;
   auto prior=parent_head();
   if(name=="server-wrong-section"){
     ++prior.crc;
   } else {
     const u16 id=name=="server-stale-item"?ring:name=="server-stale-source"?body:1;
     auto& names=lifetime::book();
     const auto first=names.live(id);
     names.erase(id);
     if(!first || first==names.get(id).birth) return 1;
   }
   Writer layout;
   layout.u16(ring); layout.u16(1); layout.u32(0); layout.u32(0); layout.u32(0);
   auto apply=[&](const journal::ObjectHead& h,ApplyVerdict expected){
     journal::Entry entry;
     if(!journal::object_entry(wire::LevelEntityHead::Parent,h,layout,entry)) return false;
     u8 why=0;
     const auto verdict=host_apply_fact(10,entry,why,1);
     return verdict==expected && (expected==ApplyVerdict::Applied || why==journal::Identity);
   };
   if(!apply(prior,ApplyVerdict::Refused) || item_obj.ID_Parent!=body || !world_items.player.empty()) return 2;
   if(!apply(parent_head(),ApplyVerdict::Applied) || !world_items.unique()) return 3;
   return apply(parent_head(),ApplyVerdict::Applied) && world_items.unique()?0:4;
 }
 if(name=="server-short-repair"){
   Writer w;
   w.u16(levels::ring);
   w.u8(reconcile::Replace);
   Reader r(w.ptr(),w.size());
   repair::host_on_entity_request(10,r);
   return !replaced && repair::g_rc.asks_malformed==1?0:1;
 }
 if(name=="server-parent-ground" || name=="server-parent-player" || name=="server-parent-box" || name=="server-parent-left"){
   using namespace levels;
   host=true;host_seat(1,1,true);host_seat(2,1,true);
   const u16 to=name=="server-parent-ground"?kNoId:name=="server-parent-box"?88:2;
   world_ring.ID_Parent=1;
   Writer w;w.u16(ring);w.u16(to);Reader layout(w.data().data(),w.data().size());
   srv::move_parent_refused(10,layout);
   if(name=="server-parent-left"){
     generation=0;srv::join_world_frame();return srv::g_world.refused.empty()?0:2;
   }
   return srv::g_world.refused.count(1) && srv::g_world.refused.count(2)==(to==2)?0:1;
 }
 if(name=="server-parent-snapshot" || name=="server-parent-noop" || name=="server-parent-early" || name=="server-parent-repair" || name=="server-parent-fetched" || name=="server-parent-rejoin" || name=="server-parent-reinstall"){
   using namespace levels;
   host=true;
   host_seat(1,1,true);
   map_items.take(); map_ring.ID_Parent=1; item_obj.ID_Parent=body;
   auto parent=[](){
     Writer layout; layout.u16(ring); layout.u16(1); layout.u32(0); layout.u32(0); layout.u32(0);
     journal_object(wire::LevelEntityHead::Parent,parent_head(),layout);
     client_send_journal(); receive(net::packets.back());
   };
   auto request=[](u32 seq){
     wire::LevelMoveMsg m; m.seq=seq; m.kind=wire::LevelMoveMsg::Exit; m.changer=seq==4?34:33;
     Writer w; m.write(w); Reader r(w.data().data(),w.data().size()); srv::request_move(1,r);
     if(!flush_packet.empty()){
       Reader flush(flush_packet.data(),flush_packet.size()); srv::map_on_move_flush(kHostPeer,flush);
       flush_packet.clear();
     }
   };
   auto finish=[](){
     ++srv::Device.dwFrame;
     auto count=net::packets.size(); verifying_map=true; client_send_markers(); verifying_map=false;
     if(net::packets.size()!=count && net::sent.back()==Msg::LevelJournal) receive(net::packets.back());
     srv::join_world_frame(); clock_ms+=5000; srv::join_world_frame();
   };
   skip_apply=name=="server-parent-noop";
   reject_parent=!skip_apply;
   if(name=="server-parent-early"){parent();request(1);} else {request(1);parent();}
   finish();
   if(srv::refused!=1 || !g.table.observes(1,1) || facing) return 1;
   if(name=="server-parent-snapshot"){
     // Capture the authoritative registry while Replace is outstanding. A map's local tree is not in this save.
     using Flush=wire::LevelFlushMsg;
     Flush save{7,Flush::VerifyMove};
     save.checks.push_back(srv::move_parent_state(ring));
     Writer w;
     if(!save.write(w)) return 10;
     world_items.take();world_ring.ID_Parent=1;
     if(srv::move_parent_matches(save.checks.front())) return 11;
     Reader r(w.ptr(),w.size());
     Flush restored;
     if(!restored.read(r) || restored.checks.size()!=1) return 12;
     const auto& link=restored.checks.front();
     if(!link.exists || link.item!=ring || link.holder!=body) return 13;
     world_ring.ID_Parent=link.holder;
     world_items.player.clear();world_items.corpse={link.item};
     if(!srv::move_parent_matches(link) || srv::g_world.refused.empty()) return 14;
     name="server-parent-fetched";
   }
   request(2); finish();
   if(srv::refused!=2 || !g.table.observes(1,1) || facing) return 2;
   if(name=="server-parent-rejoin"){
     ++generation;
     request(3); finish(); levels::host_player_in_world(1);
     return g.table.observes(1,2)?0:5;
   }
   if(name=="server-parent-reinstall"){
     // the world server's and the map server's join parts start anew while the reconciliation is open: the old move never
     // runs, the old debt is gone with its world, and the player's next join moves without it
     if(srv::g_world.refused.empty()) return 20;
     srv::Session world_session; srv::Endpoint map_world;
     srv::join_install_world(world_session);
     srv::join_install_map(map_world);
     if(!srv::g_world.refused.empty() || !srv::g_world.moves.empty() || srv::g_world.round!=0) return 21;
     if(world_session.handlers.size()!=3 || map_world.handlers.size()!=2) return 22;
     const auto sent=net::sent.size();
     finish();
     if(g.table.observes(1,2) || facing || net::sent.size()!=sent) return 23; // nothing of the old move runs or is asked for
     ++generation; // the player joins the new world: his move goes as the rejoin's does, with no debt behind it
     request(6); finish(); levels::host_player_in_world(1);
     return g.table.observes(1,2) && srv::g_world.refused.empty()?0:24;
   }
   if(name=="server-parent-fetched"){
     auto fetch=[](){
       if(net::sent.empty() || net::sent.back()!=Msg::StateDumpRequest) return false;
       const auto& packet=net::packets.back();
       Reader r(packet.data(),packet.size());
       const bool header=r.u16()==ring && r.u8()==reconcile::Replace;
       const auto birth=r.u64();
       return header && birth && birth==lifetime::book().live(ring) && r.ok() && !r.remaining();
     };
     if(!fetch()) return 7;
     auto count=net::sent.size(); // drop the first Replace
     request(5);finish();
     if(!g.table.observes(1,1) || facing || net::sent.size()!=count+1 || !fetch()) return 8;
     const auto& packet=net::packets.back();
     Reader r(packet.data(),packet.size());
     repair::host_on_entity_request(10,r);
     if(!replaced || map_ring.ID_Parent!=body) return 9;
   } else {reject_parent=false;skip_apply=false; parent(); parent();}
   request(3); finish(); levels::host_player_in_world(1);
   if(!g.table.observes(1,2)) return 3;
   request(4); finish(); levels::host_player_in_world(1);
   if(name=="server-parent-fetched")
     return g.table.observes(1,1) && facing==2 && map_items.player.empty() && world_items.player.empty() &&
            map_items.corpse==std::vector<u16>{ring} && map_items.corpse==world_items.corpse?0:6;
   return g.table.observes(1,1) && world_items.unique() && map_items.unique() && facing==2?0:4;
 }
 if(name=="server-return" || name=="server-parent-refused" || name=="server-parent-gap"){
   using namespace levels;
   using Head=wire::LevelEntityHead;
   u64 timeouts=0;
   reject_parent=name=="server-parent-refused";
   host_seat(1,1,true);
   item_obj.ID_Parent=body;
   auto& seats=g.table;
   for(u16 target:{2,1}){
     const u16 source=3-target;
     host=false;
     net::packets.clear(); net::sent.clear();
     flush_packet.clear(); srv::result.clear();
     if(source==1){
       requests::client_move(ring,body,0,nullptr,0);
       if(requests::g_outbox.size()!=1 || !net::sent.empty() || !requests::inventory_pending(timeouts)) return 1;
       requests::send_transfer(requests::g_outbox.front());
       requests::g_outbox.clear();
       client_seat_holds(++clock_ms);
       if(net::sent.size()!=1 || net::sent.front()!=Msg::ReqTransfer) return 2;
       auto& transfer=net::packets.front();
       Reader r(transfer.data(),transfer.size());
       const auto seq=r.u32();
       if(r.u16()!=ring || r.u16()!=body || r.u16()!=0 || !r.ok()) return 3;
       map_items.take(); map_ring.ID_Parent=1;
       if(!requests::g_inflight.erase(seq) || requests::inventory_pending(timeouts)) return 4;
       client_level_move(33,++clock_ms);
     } else client_level_move(34,++clock_ms);
     if(net::sent.empty() || net::sent.back()!=Msg::LevelMove) return 5;
     host=true;
     auto& packet=net::packets.back();
     Reader move(packet.data(),packet.size());
     srv::request_move(1,move);
     if(flush_packet.empty()) return 6;
     Reader flush(flush_packet.data(),flush_packet.size());
     srv::map_on_move_flush(kHostPeer,flush);
     if(srv::next_move_flush()) return 7;
     srv::join_world_frame();
     if(!seats.observes(1,source) || !srv::result.empty()) return 8;
     if(source==1){
       Writer layout;
       layout.u16(ring); layout.u16(1); layout.u32(0); layout.u32(0); layout.u32(0);
       journal_object(Head::Parent,parent_head(),layout);
       client_send_journal();
       if(net::sent.back()!=Msg::LevelJournal) return 9;
       if(name!="server-parent-gap"){
         receive(net::packets.back());
         Reader response(net::journal_reply.data(),net::journal_reply.size());
         wire::LevelJournalAckMsg ack;
         if(!ack.read(response) || ack.refusals.size()!=size_t(reject_parent)) return 20;
         if(reject_parent){
           const auto& row=ack.refusals.front();
           if(row.id!=ring || row.op!=Head::Parent || row.seq!=ack.upto || !row.why) return 21;
         }
         receive(net::packets.back());
       }
       srv::join_world_frame();
       if(!seats.observes(1,source) || (!reject_parent && !srv::result.empty())) return 10;
     }
     ++srv::Device.dwFrame;
     const auto before=net::packets.size();
     g.up.push_back(1);
     client_send_markers();
     if(net::packets.size()!=before) return 11;
     g.up.clear();
     client_send_markers();
     if(net::packets.size()!=before+1 || net::sent.back()!=Msg::LevelJournal) return 18;
     srv::join_world_frame();
     if(!seats.observes(1,source) || (!reject_parent && !srv::result.empty())) return 12;
     receive(net::packets.back());
     srv::join_world_frame();
     if(name!="server-return"){
       clock_ms+=5000;
       srv::join_world_frame();
       return seats.observes(1,source) && srv::refused==1 && facing==0?0:13;
     }
     if(seats.observes(1,source) || seats.observes(1,target) || srv::result.empty()) return 14;
     host=false;
     travel::current.pending_move=true;
     Reader result(srv::result.data(),srv::result.size());
     client_on_level_move_result(kHostPeer,result);
     if(travel::accepted!=int(source) || g_load.move_sent_at) return 15;
     transition_world_replaced();
     host=true;
     levels::host_player_in_world(1);
     if(!seats.observes(1,target) || seats.players()!=1) return 16;
   }
   return map_items.unique() && world_items.unique() && facing==2 && g.batches_repeated==1?0:17;
 }
 return 99;
}
