#include "coop_s11_rules.h"

int main()
{
	return coop::s11::tested_only(1) == 2 ? 0 : 1;
}
