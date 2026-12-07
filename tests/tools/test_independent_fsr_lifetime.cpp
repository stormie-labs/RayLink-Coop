// Compile this TU with SkinMotion.cpp and d3dcompiler.lib. Substitute failing SDK
// entry points directly so the actual lifecycle can be checked without a GPU.
#include "../../engine/src/Layers/RayLinkFsr/Fsr.cpp"
#include <cstdio>

namespace RayLinkFsr
{
namespace
{
int waits, failWait, destroys;
bool failDetach, failDestroy;
ffxReturnCode_t drain(ffxContext*, const ffxDispatchDescHeader*)
{
    return ++waits == failWait ? 1u : 0u;
}
ffxReturnCode_t detach(ffxContext*, const ffxConfigureDescHeader*) { return failDetach ? 1u : 0u; }
ffxReturnCode_t destroy(ffxContext* context, const ffxAllocationCallbacks*)
{
    ++destroys;
    *context = nullptr;
    return failDestroy ? 1u : 0u;
}
}
#define REQUIRE(x) do { if (!(x)) { std::printf("FAIL line %d: %s\n", __LINE__, #x); return 1; } } while (false)
int exercise()
{
    api.dispatch = drain;
    api.configure = detach;
    api.destroy = destroy;
    proxy = &proxy;
    s.generate = &s.generate;
    s.upscale = &s.upscale;
    s.bound = true;
    generationActive = Fsr;
    failWait = 1;
    REQUIRE(FAILED(BeforeResize()));
    REQUIRE(destroys == 0 && generationActive == Fsr && s.bound);
    REQUIRE(FAILED(BeforePresent()));
    REQUIRE(!Resolve(nullptr, true));
    failWait = 0;
    failDetach = true;
    REQUIRE(FAILED(Shutdown()));
    REQUIRE(destroys == 0 && generationActive == Fsr && s.bound && proxy);
    failDetach = false;
    failWait = waits + 2;
    REQUIRE(FAILED(BeforeResize()));
    REQUIRE(destroys == 0 && s.bound && s.generate && proxy);
    failWait = 0;
    failDestroy = true;
    REQUIRE(FAILED(Shutdown()));
    REQUIRE(s.generate && s.upscale && proxy);
    failDestroy = false;
    REQUIRE(SUCCEEDED(Shutdown()));
    REQUIRE(!s.bound && !s.generate && !s.upscale && !proxy && generationActive == Off);
    REQUIRE(SUCCEEDED(Shutdown()));
    return 0;
}
}
int main() { return RayLinkFsr::exercise(); }
