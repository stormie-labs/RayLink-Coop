#pragma once

#include <atomic>

namespace coop
{
struct ModeStamp
{
	std::atomic<uint64_t> m_value{1};
	static inline int s_count = 0;
	static std::atomic<int> s_flips;
};

inline ModeStamp g_mode_stamp;
inline std::atomic<int> g_flips{0};
static int g_count = 0;
thread_local int g_depth = 0;
inline constexpr int kLimit = 4;
inline const char* kName = "stamp";
static const int kSize = 2;
inline int stamp_of() { return 1; }
struct Frame { inline static thread_local const Frame* top = nullptr; };
extern int g_outside;
}
