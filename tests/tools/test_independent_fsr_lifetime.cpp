// Exercise the real suspension and release paths with a delayed SDK callback.
#include "../../engine/src/Layers/RayLinkFsr/Fsr.cpp"
#include <cstdio>

namespace RayLinkFsr
{
namespace
{
int waits, failWait, destroys;
bool failDetach, failDestroy;
FfxApiFrameGenerationDispatchFunc queued;
void* borrowed;
bool detached;
ffxReturnCode_t drain(ffxContext* context, const ffxDispatchDescHeader* desc)
{
    if (desc->type == FFX_API_DISPATCH_DESC_TYPE_FRAMEGENERATION)
        return context == &s.generate && *context && s.bound && proxy && !destroys ? FFX_API_RETURN_OK : 1u;
    if (context != &proxy || desc->type != FFX_API_DISPATCH_DESC_TYPE_FRAMEGENERATIONSWAPCHAIN_WAIT_FOR_PRESENTS_DX12)
        return 1u;
    if (++waits == failWait) return 1u;
    if (detached && queued)
    {
        ffxDispatchDescFrameGeneration frame{};
        frame.header.type = FFX_API_DISPATCH_DESC_TYPE_FRAMEGENERATION;
        frame.numGeneratedFrames = 1;
        const auto callback = queued;
        queued = nullptr;
        return callback(&frame, borrowed);
    }
    return FFX_API_RETURN_OK;
}
ffxReturnCode_t detach(ffxContext* context, const ffxConfigureDescHeader* desc)
{
    if (failDetach || context != &s.generate || desc->type != FFX_API_CONFIGURE_DESC_TYPE_FRAMEGENERATION)
        return 1u;
    const auto* cfg = reinterpret_cast<const ffxConfigureDescFrameGeneration*>(desc);
    if (cfg->frameGenerationEnabled || cfg->frameGenerationCallback || cfg->frameGenerationCallbackUserContext)
        return 1u;
    detached = true;
    return FFX_API_RETURN_OK;
}
ffxReturnCode_t destroy(ffxContext* context, const ffxAllocationCallbacks*)
{
    ++destroys;
    *context = nullptr;
    return failDestroy ? 1u : 0u;
}
}
#define REQUIRE(x) do { if (!(x)) { std::printf("FAIL line %d: %s\n", __LINE__, #x); return 1; } } while (false)
void bind()
{
    api.dispatch = drain;
    api.configure = detach;
    api.destroy = destroy;
    proxy = &proxy;
    s.generate = &s.generate;
    s.upscale = &s.upscale;
    s.bound = true;
    generationActive = Fsr;
    waits = destroys = 0;
    detached = false;
}

int delayed(bool suspend)
{
    bind();
    // The proxy already holds these two values when the renderer requests detachment.
    queued = generate;
    borrowed = &s.generate;
    const auto before = generated.load();
    REQUIRE(SUCCEEDED(suspend ? Suspend() : Shutdown()));
    REQUIRE(detached && !queued && !s.bound && generationActive == Off);
    REQUIRE(generated.load() == before + 1);
    if (suspend)
    {
        REQUIRE(!destroys && s.generate && s.upscale && proxy);
        REQUIRE(SUCCEEDED(Shutdown()));
    }
    REQUIRE(!s.generate && !s.upscale && !proxy && destroys == 3);
    REQUIRE(SUCCEEDED(Shutdown()) && destroys == 3);
    return 0;
}

int exercise()
{
    REQUIRE(delayed(true) == 0);
    REQUIRE(delayed(false) == 0);
    bind();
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
