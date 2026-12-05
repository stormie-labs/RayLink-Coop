#include "coop_world_parent_rules.h"

int main()
{
	return coop::world_server::port_candidates(1) == 1 ? 0 : 1;
}
