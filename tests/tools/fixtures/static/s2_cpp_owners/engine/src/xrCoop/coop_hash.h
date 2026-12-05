#pragma once

#include <cstdint>

namespace coop
{
constexpr uint32_t kFnv32Basis = 2166136261u;
constexpr uint32_t kFnv32Prime = 16777619u;

// A 32-bit hash as a 16-bit tag: its two halves xor-ed.
constexpr uint16_t fold16(uint32_t h) { return uint16_t((h >> 16) ^ (h & 0xffffu)); }
}
