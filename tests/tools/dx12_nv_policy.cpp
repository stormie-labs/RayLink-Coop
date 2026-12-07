#include "Policy.h"
using namespace RayLinkNv;
static_assert(MaxMultiplier(false, true, 5) == 0);
static_assert(MaxMultiplier(true, false, 5) == 0);
static_assert(MaxMultiplier(true, true, 0) == 0);
static_assert(MaxMultiplier(true, true, 1) == 2);
static_assert(MaxMultiplier(true, true, 5) == 6);
static_assert(MaxMultiplier(true, true, 99) == 6);
static_assert(GeneratedFrames(5, 6) == 4);
static_assert(GeneratedFrames(6, 2) == 1);
static_assert(GeneratedFrames(0, 2) == 0);
static_assert(GeneratedFrames(2, 0) == 0);
int main() {}
