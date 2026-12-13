#pragma once

namespace coop
{
struct ModeStamp
{
	static constexpr int kStart = 1;
	static int count();
	static inline const char* const kName = "stamp";
	int value = 0;
};

inline constexpr int kLimit = 4;
static constexpr int kSize = 2;
inline const char* const kTitle = "stamp";
inline int stamp_of() { return 1; }
static int stamp_twice(int v) { return v * 2; }
struct Frame { inline static thread_local const Frame* const top = nullptr; };
extern int g_outside;
using StampFn = int (*)(int);
inline std::function<void()> make_hook();
}
