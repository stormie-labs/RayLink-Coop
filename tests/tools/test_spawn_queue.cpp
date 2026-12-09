#include "xrEngine/frame_move_trace.h"
#include "xrCoop/coop_ids.h"
#include "xrCoop/coop_spawn_order.h"
#include <algorithm>
#include <cassert>
#include <memory>
#include <string>

using u16 = unsigned short;
using shared_str = std::string;
enum { M_EVENT, M_SPAWN, OTHER };
static int reads, allocations;
static bool locked;

struct xrSRWLockGuard
{
    explicit xrSRWLockGuard(int) { assert(!locked); locked = true; }
    ~xrSRWLockGuard() { assert(locked); locked = false; }
};
struct NET_Packet { u16 parent; };
struct ProcessNetPacket { NET_Packet P; };
template<class T> using intrusive_ptr = std::unique_ptr<T>;
template<class T> intrusive_ptr<T> make_intrusive()
{
    ++allocations;
    return std::make_unique<T>();
}
struct NET_Event
{
    int ID, tag;
    u16 parent;
    void implication(NET_Packet& packet) const
    {
        assert(locked && ID == M_SPAWN);
        packet.parent = parent;
        ++reads;
    }
};
static void GetSpawnInfo(NET_Packet& packet, u16& parent, shared_str&) { parent = packet.parent; }

struct Queue { std::vector<NET_Event> queue; };
struct CLevel
{
    int prefetch_lock = 0;
    Queue* spawn_events;
    void SortSpawnEventsQueue();
};

#include "sort.inl"

int main()
{
    using namespace dx12::trace;
    Queue events;
    CLevel level;
    level.spawn_events = &events;
    level.SortSpawnEventsQueue();
    events.queue.push_back({M_SPAWN, 0, 7});
    level.SortSpawnEventsQueue();
    assert(!allocations && !reads && !locked);

    events.queue.insert(events.queue.end(), {{M_EVENT, 1, 0}, {M_SPAWN, 2, coop::kNoId},
        {M_SPAWN, 3, 0}, {OTHER, 4, 0}, {M_SPAWN, 5, coop::kNoId}});
    MoveTime times[unsigned(MovePart::Count)]{};
    activeMove = times;
    level.SortSpawnEventsQueue();
    activeMove = nullptr;
    assert(!locked);
    assert(reads == 4);
    assert(allocations == 1);
    assert(times[unsigned(MovePart::SpawnSortWait)].measured);
    assert(times[unsigned(MovePart::SpawnSort)].measured);
    assert(!times[unsigned(MovePart::SpawnEvents)].measured);

    // A worker can append after the sort releases the lock and before the consumer swaps.
    events.queue.push_back({M_SPAWN, 6, coop::kNoId});
    const int expected[] = {2, 5, 0, 3, 1, 4, 6};
    assert(events.queue.size() == 7);
    for (unsigned i = 0; i < 7; ++i)
        assert(events.queue[i].tag == expected[i]);
}
