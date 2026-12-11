// RayLink unit tests: a constant write that the GPU copy already holds leaves the buffer clean (engine/src/Layers/
// xrRenderDX10/dx10ConstantShadow.h). The constant buffer keeps a CPU shadow; Flush uploads it whole when the buffer is
// dirty. A write may skip only while the shadow equals the uploaded copy and the bytes are equal bitwise.
#include "test_util.h"

#include "../engine/src/Layers/xrRenderDX10/dx10ConstantShadow.h"

#include <cmath>
#include <cstring>
#include <limits>

namespace
{
struct Shadow
{
	float data[16] = {};
	static constexpr uint32_t size = sizeof(data);
};

bool unchanged(const Shadow& s, bool dirty, bool direct, uint32_t offset, const void* value, uint32_t bytes)
{
	return dx10_constant_shadow::unchanged(s.data, Shadow::size, dirty, direct, offset, value, bytes);
}

// The engine matrix keeps its elements as m[row][column].
struct FakeMatrix
{
	float m[4][4];
};
} // namespace

TEST(dx10_constant_shadow_equal_bytes_in_a_clean_buffer_skip)
{
	Shadow s;
	s.data[4] = 1.5f;
	s.data[5] = -2.0f;
	const float same[2] = {1.5f, -2.0f};
	CHECK(unchanged(s, false, false, 16, same, sizeof(same)));

	const float other[2] = {1.5f, -2.5f};
	CHECK(!unchanged(s, false, false, 16, other, sizeof(other)));
}

TEST(dx10_constant_shadow_a_dirty_buffer_or_an_escaped_pointer_never_skips)
{
	Shadow s;
	const float zero = 0.0f;
	CHECK(unchanged(s, false, false, 0, &zero, sizeof(zero)));
	CHECK(!unchanged(s, true, false, 0, &zero, sizeof(zero))); // the shadow is ahead of the GPU copy until Flush
	CHECK(!unchanged(s, false, true, 0, &zero, sizeof(zero))); // a writer may have changed the shadow unseen
}

TEST(dx10_constant_shadow_compares_bits_not_values)
{
	Shadow s;
	const float negative_zero = -0.0f;
	CHECK(!unchanged(s, false, false, 0, &negative_zero, sizeof(negative_zero))); // -0 == +0, yet other bits

	const float nan = std::numeric_limits<float>::quiet_NaN();
	std::memcpy(&s.data[1], &nan, sizeof(nan));
	CHECK(unchanged(s, false, false, 4, &nan, sizeof(nan))); // NaN != NaN, yet the same bits
}

TEST(dx10_constant_shadow_a_range_outside_the_buffer_never_skips)
{
	Shadow s;
	const float zeros[4] = {};
	CHECK(unchanged(s, false, false, Shadow::size - 16, zeros, 16));
	CHECK(!unchanged(s, false, false, Shadow::size - 8, zeros, 16));
	CHECK(!unchanged(s, false, false, Shadow::size + 4, zeros, 4));
	CHECK(!unchanged(s, false, false, 4, zeros, 0xFFFFFFFCu)); // offset + bytes wraps around
	CHECK(!unchanged(s, false, false, 0, zeros, 0)); // no bytes is no write to skip
}

TEST(dx10_constant_shadow_matrix_rows_are_the_columns_the_buffer_stores)
{
	FakeMatrix a;
	for (int r = 0; r < 4; ++r)
		for (int c = 0; c < 4; ++c)
			a.m[r][c] = static_cast<float>(10 * r + c);

	float rows[16];
	for (float& v : rows)
		v = -1.0f;
	const float* packed = dx10_constant_shadow::matrix_rows(a, 3, rows);
	CHECK(packed == rows);
	// row 0 = (_11, _21, _31, _41), as the stock writes it for a transposed matrix constant
	CHECK_EQ(rows[0], 0.0f);
	CHECK_EQ(rows[1], 10.0f);
	CHECK_EQ(rows[2], 20.0f);
	CHECK_EQ(rows[3], 30.0f);
	CHECK_EQ(rows[4], 1.0f);
	CHECK_EQ(rows[7], 31.0f);
	CHECK_EQ(rows[8], 2.0f);
	CHECK_EQ(rows[11], 32.0f);
	CHECK_EQ(rows[12], -1.0f); // a 3-row constant leaves the fourth row alone
}

