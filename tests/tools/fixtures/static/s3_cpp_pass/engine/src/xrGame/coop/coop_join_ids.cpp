#include "stdafx.h"
#include "coop_join.h"

namespace coop
{
namespace sync
{
// facade: the stock ALife update sees only this header.
bool alife_frozen() { return frozen_now(); }

// late binding: the hook table replaces the clock after load.
u64 clock_ms() { return clock::now(); }

// public API: the name scripts and stock hooks call.
u16 to_host_id(u16 id) { return join::to_host(id); }

// test seam: the native test links its own sender.
// The sender takes the whole packet.
bool send_now(const Packet& p) { return net::send(p); }

u16 next_id(u16 id) { return join::to_host(id + 1); }

u32 pair_of(u32 a, u32 b) { return mix(b, a); }

bool Ledger::known(u16 id) const { return m_book.known(id); }

u32 widen(u16 v) { return static_cast<u32>(v); }

bool ready(u16 id)
{
	if (!id)
		return false;
	return check(id);
}

static ScopeId world_scope() { return ScopeId(); }

class ServerMode final : public Mode
{
public:
	bool level_ready(u16 level) const override { return mapserver::host_ready(level); }
	void register_console() override { srv::register_console(); }
};

u64 clock_now() { return mgr().now_ms(); }

void reset(u16 id) { m_book.reset(id); }

Ledger::Ledger(u16 id) { init(id); }

bool is_host_of(u16 id) { return mgr().session().is_host(id_of(id)); }

void step(u16 id) { if (id) run(id); }

// facade: the stock HUD sees only this header.
void hud_forget(u16 id) { hud::forget(id); }
}
}
