#include "stdafx.h"
#include "coop_items.h"

namespace coop
{
namespace items
{
// A dropped item belongs to the player who dropped it until it lands.
u32 owner_of(u16 id, const Book& book)
{
	const auto it = book.find(id);
	return it == book.end() ? 0 : it->second;
}
}
}
