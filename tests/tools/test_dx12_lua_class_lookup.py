"""Exercise the shared luabind registry without running a VM or the game."""

import subprocess

from native_slice import ROOT, build, definition, scratch


def test_registry_reuses_type_lookups_and_preserves_registration():
    third_party = ROOT / "engine/src/3rd party"
    source = third_party / "luabind/luabind/src"
    functions = "\n".join(definition(source, signature) for signature in (
        "class_registry::class_registry(lua_State* L)",
        "void class_registry::add_class(",
        "class_rep* class_registry::find_class(",
    ))
    with scratch("lua_class_lookup") as work:
        # Use the real registry declaration. Stand in for Lua and the engine allocator.
        headers = work / "luabind"
        headers.mkdir()
        (headers / "config.hpp").write_text(CONFIG, encoding="utf-8")
        (headers / "open.hpp").write_text("", encoding="utf-8")
        unit = work / "lookup.cpp"
        unit.write_text(PROBE.replace("@FUNCTIONS@", functions), encoding="utf-8")
        exe = build(work, "cl /nologo /EHsc /O2 /std:c++17 /DNDEBUG", [unit],
                    work / "lookup.exe", [work, third_party])
        subprocess.run([exe], cwd=work, check=True, timeout=15)


CONFIG = r"""
#include <cassert>
#define LUABIND_API
#define LUABIND_TYPE_INFO const std::type_info*
#define map_class counting_map
struct lua_State {};
struct alias_type {};
int comparisons = 0;

// Model two distinct RTTI addresses that compare equivalent across modules.
template<class Compare>
struct counting_compare {
    bool operator()(const std::type_info* a, const std::type_info* b) const {
        ++comparisons;
        if (a == &typeid(alias_type)) a = &typeid(int);
        if (b == &typeid(alias_type)) b = &typeid(int);
        return Compare{}(a, b);
    }
};
template<class K, class V, class Compare>
using counting_map = std::map<K, V, counting_compare<Compare>>;
"""


PROBE = r"""
#include <luabind/detail/class_registry.hpp>
#include <array>
#include <cstdio>
#include <new>
#include <utility>
#include <vector>

namespace luabind::detail {
struct class_rep {};
int create_cpp_instance_metatable(lua_State*) { return 1; }
int create_cpp_class_metatable(lua_State*) { return 2; }
int create_lua_instance_metatable(lua_State*) { return 3; }
int create_lua_class_metatable(lua_State*) { return 4; }
int create_lua_function_metatable(lua_State*) { return 5; }
@FUNCTIONS@
}

using namespace luabind::detail;
#define CHECK(expr) do { if (!(expr)) { std::fprintf(stderr, "%s\n", #expr); return 1; } } while (false)

template<size_t I> struct tag {};
template<size_t... I> auto types(std::index_sequence<I...>) {
    return std::array{&typeid(tag<I>)...};
}

int main() {
    class_rep a, b;
    class_registry first(nullptr), second(nullptr);
    CHECK(first.find_class(&typeid(int)) == nullptr);
    first.add_class(&typeid(int), &a);
    second.add_class(&typeid(int), &b);
    CHECK(first.find_class(&typeid(int)) == &a);
    comparisons = 0;
    for (int i = 0; i != 128; ++i) CHECK(first.find_class(&typeid(int)) == &a);
    CHECK(comparisons == 0);
    CHECK(second.find_class(&typeid(int)) == &b);
    CHECK(first.find_class(&typeid(int)) == &a);
    CHECK(first.find_class(&typeid(alias_type)) == &a);
    // Release registration can replace the mapped value via an equivalent key.
    first.add_class(&typeid(alias_type), &b);
    CHECK(first.find_class(&typeid(int)) == &b);
    CHECK(first.find_class(&typeid(alias_type)) == &b);

    const auto keys = types(std::make_index_sequence<128>{});
    class_rep values[keys.size()];
    std::map<const std::type_info*, class_rep*, class_registry::cmp> ordered;
    ordered[&typeid(int)] = &b;
    for (size_t i = 0; i < keys.size(); ++i) {
        first.add_class(keys[i], &values[i]);
        ordered[keys[i]] = &values[i];
        CHECK(first.find_class(keys[i]) == &values[i]);
    }
    for (size_t i = keys.size(); i-- > 0;) CHECK(first.find_class(keys[i]) == &values[i]);
    std::vector<class_rep*> seen;
    first.iterate_classes(nullptr, [&](lua_State*, class_rep* p) { seen.push_back(p); });
    CHECK(seen.size() == ordered.size());
    size_t i = 0;
    for (const auto& entry : ordered) CHECK(seen[i++] == entry.second);

    alignas(class_registry) char storage[sizeof(class_registry)];
    auto* registry = new(storage) class_registry(nullptr);
    registry->add_class(&typeid(int), &a);
    CHECK(registry->find_class(&typeid(int)) == &a);
    registry->~class_registry();
    registry = new(storage) class_registry(nullptr);
    CHECK(registry->find_class(&typeid(int)) == nullptr);
    registry->~class_registry();
}
"""
