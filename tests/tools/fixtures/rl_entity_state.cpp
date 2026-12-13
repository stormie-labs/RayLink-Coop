#include "coop_object_wire.h"
#include "coop_packet_budget.h"
#include <cstdio>
#include <cstdlib>

using u8 = uint8_t;
using u16 = uint16_t;
using s16 = int16_t;
using u32 = uint32_t;
struct Fvector { float x, y, z; };
struct Fquaternion { float x, y, z, w; };
template<class T> using xr_vector = std::vector<T>;
#define IC inline
#define ICF __forceinline
#include "math.inc"

namespace coop
{
struct Clock { u32 now_ms() const { return 0x12345678; } };
Clock mgr() { return {}; }
namespace net
{
void host_broadcast(Msg type, const Writer& payload, Lane lane)
{
	if (lane != Lane::Unreliable)
		std::abort();
	Writer packet;
	packet.u16(u16(type));
	packet.bytes(payload.ptr(), payload.size());
	for (size_t i = 0; i < packet.size(); ++i)
		std::printf("%02x", unsigned(packet.ptr()[i]));
}
void host_send(PeerId, Msg, const Writer&, Lane) { std::abort(); }
}
#include "objects.inc"
}

int main(int argc, char** argv)
{
	using namespace coop;
	if (argc != 4)
		return 2;
	const bool host_plays = std::string(argv[1]) == "coop";
	const u16 id = host_plays ? 0x1234 : 0x5678;
	const float negative_zero = std::strtof(argv[2], nullptr);
	xr_vector<Pose> poses{
		{{1, -2, 0.5f}, {0, 0, 0, 1}, {negative_zero, 0.125f, -0.125f}, {0.f, -0.125f, 0.125f}},
		{{-1, 2, 0}, {-0.5f, 0.5f, -1, 0}, {-327.67f, 327.67f, 0.f}, {-500, 500, negative_zero}}
	};
	if (!host_plays)
		std::swap(poses.front(), poses.back());
	poses.resize(std::atoi(argv[3]), poses.back());
	Batcher samples(Msg::EntityState, u8(StateKind::Samples), true, Lane::Unreliable, kInvalidPeer);
	Writer entry;
	object_wire::write_body(entry, id, SfMoving, poses, pack_velocity);
	samples.add(entry);
}
