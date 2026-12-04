#include "test_util.h"

TEST(allocated_port)
{
	Node host("Boss", t::port(37210)), cl("Alice", t::port(37210));
	// a raw 37210 in a comment is not a port
	const char* text = "Node x(37210)";
	CHECK(t::port(37001) != 0);
	CHECK(join(host, cl, t::port(37210)));
	const uint32_t ms = 30000;
}
