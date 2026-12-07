#include "../engine/src/Layers/RayLinkFsr/MipBias.h"
#include "test_util.h"
#include <cmath>

TEST(fsr_bias_preserves_user_settings_and_tracks_render_resolution)
{
    const auto MaterialBias = [](float configured, unsigned render, unsigned display)
    {
        return RayLinkFsr::MaterialBias(configured, RayLinkFsr::RecommendedBias(render, display));
    };
    CHECK(RayLinkFsr::MaterialBias(0.5f, 0.f) == 0.5f);
    const float quality = MaterialBias(-0.5f, 842, 1264);
    CHECK(std::abs(quality + 1.586f) < 0.002f);
    CHECK(MaterialBias(quality, 842, 1264) == quality);
    CHECK(MaterialBias(-2.f, 842, 1264) == -2.f);
    CHECK(MaterialBias(0.f, 632, 1264) == -2.f);
    CHECK(MaterialBias(-0.5f, 1264, 1264) == -0.5f);
    CHECK(MaterialBias(-0.5f, 0, 1264) == -0.5f);
    CHECK(MaterialBias(-0.5f, 842, 0) == -0.5f);
}
