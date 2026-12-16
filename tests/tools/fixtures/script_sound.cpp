#include <cstring>
#include <cstdlib>
#include <functional>

#define IC inline
#define VERIFY(x) do { if (!(x)) std::exit(2); } while (0)

struct Fvector
{
	float x, y, z;
	Fvector& set(float a, float b, float c) { x = a; y = b; z = c; return *this; }
};
struct CSound_params
{
	float volume, freq, min_distance, max_distance;
	Fvector position;
};
struct Sound
{
	bool valid = false;
	const CSound_params* channel = nullptr;
	bool _handle() const { return valid; }
	const CSound_params* get_params() { VERIFY(valid); return channel; }
};
struct CScriptSound
{
	mutable Sound m_sound;
	bool IsPlaying() const { return m_sound.channel != nullptr; }
	// PARAMS
	const float GetVolume() const;
	const float GetFrequency() const;
	const float GetMinDistance() const;
	const float GetMaxDistance() const;
	Fvector GetPosition() const;
};

namespace ScriptStorage { enum { eLuaMessageTypeError }; }
struct Engine
{
	Engine& script_engine() { return *this; }
	void script_log(int, const char*) {}
};
Engine ai() { return {}; }

// READS

int main(int argc, char** argv)
{
	if (argc != 2) return 3;
	CScriptSound s;
	CSound_params first{ 0.75f, 1.5f, 2.f, 18.f, {1, 2, 3} };
	CSound_params next{ 0.25f, 0.5f, 3.f, 33.f, {8, 7, 6} };
	if (std::strcmp(argv[1], "empty")) s.m_sound.valid = true;
	if (std::strcmp(argv[1], "empty") && std::strcmp(argv[1], "ready"))
	{
		s.m_sound.channel = &first;
		if (s.GetVolume() != first.volume) return 4;
		if (std::strcmp(argv[1], "playing")) s.m_sound.channel = nullptr;
		if (!std::strcmp(argv[1], "restarted")) s.m_sound.channel = &next;
	}
	const CSound_params idle{ 0.f, 1.f, 0.f, 0.f, {} };
	const auto& expected = s.m_sound.channel ? *s.m_sound.channel : idle;
	__try
	{
		if (GET_volume != expected.volume || GET_frequency != expected.freq) return 6;
		if (GET_min_distance != expected.min_distance || GET_max_distance != expected.max_distance) return 7;
		const Fvector where = GET_position;
		if (where.x != expected.position.x || where.y != expected.position.y || where.z != expected.position.z) return 8;
	}
	__except (1)
	{
		return 9;
	}
	return 0;
}
