#pragma once

#include <atomic>

namespace coop
{
enum class WriterGate { Open, Closed };

inline std::atomic<WriterGate>& writer_gate_setting()
{
	static std::atomic<WriterGate> v{WriterGate::Open};
	return v;
}

static std::atomic<int> g_gate_flips{0};

inline int next_ticket()
{
	static int ticket = 0;
	return ++ticket;
}
}
