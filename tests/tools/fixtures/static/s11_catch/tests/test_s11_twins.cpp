#include "coop_s11_twin_a.h"
#include "coop_s11_twin_b.h"

int main()
{
	return coop::s11a::twin_rule(1) + coop::s11b::twin_rule(1) == 7 ? 0 : 1;
}
