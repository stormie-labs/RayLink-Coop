#pragma once

namespace coop
{
enum class WriterGate { Open, Closed };

constexpr WriterGate kDefaultGate = WriterGate::Open;

inline const char* gate_name(WriterGate g)
{
	static const char* const names[] = {"open", "closed"};
	return names[static_cast<int>(g)];
}

inline int gate_limit()
{
	static constexpr int kLimit = 4;
	return kLimit;
}
}
