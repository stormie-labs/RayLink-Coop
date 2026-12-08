#ifdef NDEBUG
#error These checks require assertions
#endif
#include <cassert>
#define ECORE_API
struct R_constant {};
struct Fmatrix;
struct Fvector4;
#include "../../engine/src/Layers/xrRender/R_Backend_tree.h"

#ifdef RAYLINK_DX12
struct Backend
{
    R_constant* slots[5]{};
    int calls = 0;
    R_constant* get_c(int name)
    {
        ++calls;
        return slots[name];
    }
};

int main()
{
    R_tree::Bindings bindings;
    R_constant a, b;
    Backend backend;
    backend.slots[0] = &a;
    backend.slots[4] = &b;
    int wave = 0, wind = 1, setup = 2, current = 3, previous = 4;
    for (int i = 0; i < 4000; ++i)
    {
        bindings.resolve(backend, wave, wind, setup, current, previous);
        assert(bindings.prevWave == &a && !bindings.prevWind && !bindings.setup);
        assert(!bindings.current && bindings.previous == &b);
    }
    assert(backend.calls == 5);
    bindings.invalidate();
    backend.slots[0] = nullptr;
    backend.slots[1] = &b;
    backend.slots[2] = &a;
    backend.slots[3] = &b;
    backend.slots[4] = nullptr;
    bindings.resolve(backend, wave, wind, setup, current, previous);
    assert(backend.calls == 10);
    assert(!bindings.prevWave && bindings.prevWind == &b && bindings.setup == &a);
    assert(bindings.current == &b && !bindings.previous);
}
#endif
