#include "test_util.h"

#include "../engine/src/3rd party/luabind/detail/generation_cache.hpp"

namespace
{
struct registry_tag
{
};
struct type_tag
{
};
struct class_rep_tag
{
};

using cache_type = luabind::detail::generation_cache<registry_tag, const type_tag*, class_rep_tag*, 512>;

registry_tag shared_registry;
type_tag shared_type;
class_rep_tag first_rep;
class_rep_tag second_rep;
} // namespace

TEST(luabind_find_cache_matches_registry_type_and_generation)
{
	cache_type cache;
	registry_tag first_registry;
	registry_tag second_registry;
	type_tag first_type;
	type_tag second_type;
	class_rep_tag rep;
	class_rep_tag* found = nullptr;

	CHECK(!cache.find(&first_registry, &first_type, 1, found));
	cache.store(&first_registry, &first_type, 1, &rep);
	CHECK(cache.find(&first_registry, &first_type, 1, found) && found == &rep);
	CHECK(!cache.find(&second_registry, &first_type, 1, found));
	CHECK(!cache.find(&first_registry, &second_type, 1, found));
	CHECK(!cache.find(&first_registry, &first_type, 2, found));

	cache.store(&first_registry, &second_type, 2, nullptr);
	CHECK(cache.find(&first_registry, &second_type, 2, found) && found == nullptr);
}

TEST(luabind_find_cache_is_thread_local)
{
	cache_type& main_cache = cache_type::for_current_thread();
	main_cache.store(&shared_registry, &shared_type, 17, &first_rep);

	bool worker_hit = true;
	std::thread worker([&] {
		class_rep_tag* found = nullptr;
		cache_type& worker_cache = cache_type::for_current_thread();
		worker_hit = worker_cache.find(&shared_registry, &shared_type, 17, found);
		worker_cache.store(&shared_registry, &shared_type, 17, &second_rep);
	});
	worker.join();

	class_rep_tag* found = nullptr;
	CHECK(!worker_hit);
	CHECK(main_cache.find(&shared_registry, &shared_type, 17, found) && found == &first_rep);
}
