#include "test_util.h"

#include "coop_map_heading_rules.h"

#include <cmath>

TEST(map_heading_yaw_points_along_the_cardinal_axes)
{
	constexpr float pi = 3.14159265f;
	constexpr float tolerance = 1e-6f;
	using coop::map_heading::direction_from_yaw;

	const auto plus_z = direction_from_yaw(0.f);
	CHECK(std::abs(plus_z.x) < tolerance);
	CHECK(std::abs(plus_z.z - 1.f) < tolerance);

	const auto plus_x = direction_from_yaw(-pi / 2.f);
	CHECK(std::abs(plus_x.x - 1.f) < tolerance);
	CHECK(std::abs(plus_x.z) < tolerance);

	const auto minus_z = direction_from_yaw(pi);
	CHECK(std::abs(minus_z.x) < tolerance);
	CHECK(std::abs(minus_z.z + 1.f) < tolerance);

	const auto minus_x = direction_from_yaw(pi / 2.f);
	CHECK(std::abs(minus_x.x + 1.f) < tolerance);
	CHECK(std::abs(minus_x.z) < tolerance);
}
