"""coop.name_generation: built from the engine's own writers of a name by id, and the checks of the sources behind them:
the name is written only by set_name_replace; the registry's map is edited only by its add, remove and the load's clear,
and reached mutably from outside it only at audited places that edit no entry (the walk of
scripts\\coop_mods_item_state keeps its snapshot's names while the generation stands)."""
import re
import subprocess

import pytest

from native_slice import ROOT, build, definition
import check_gates

SRC = ROOT / "engine/src"
BASE = SRC / "xrServerEntities/xrServer_Object_Base.h"
REGISTRY = SRC / "xrGame/alife_object_registry_inline.h"
QUERY = SRC / "xrGame/coop/coop_inventory_query.h"


def engine_sources():
    for path in sorted(SRC.rglob("*")):
        if path.suffix in (".h", ".cpp", ".inl") and "3rd party" not in path.parts:
            yield path, path.read_text(encoding="utf-8-sig", errors="replace")


# The answer of actor_is_player() per process kind (tests/support/fake_mode.h MODE_CASES, xrCoop/coop_mode.h): the snapshot
# of the walk answers where it is true. In "none" it is true as well; there the walk itself does not run, since no session is
# active (tests/lua/test_mods_item_state_walk_p14.lua).
PLAYS = {"coop_host": True, "coop_client": True, "world_server": False, "map_server": False, "server_client": True,
         "none": True}


@pytest.fixture(scope="module")
def runner(module_work):
    fixture = ROOT / "tests/tools/fixtures/entity_name_generation.cpp"
    query = "\n".join(definition(QUERY, f"inline int {name}(") for name in
                      ("lua_current_name", "lua_item_names", "lua_name_generation"))
    source = (fixture.read_text(encoding="utf-8")
              .replace("// SET_NAME_REPLACE", definition(BASE, "virtual void __stdcall set_name_replace(LPCSTR s)"))
              .replace("// REGISTRY_ADD", definition(REGISTRY, "IC void CALifeObjectRegistry::add("))
              .replace("// REGISTRY_REMOVE", definition(REGISTRY, "IC void CALifeObjectRegistry::remove("))
              .replace("// INVENTORY_QUERY", query))
    code = module_work / "entity_name_generation.cpp"
    code.write_text(source, encoding="utf-8")
    lib = check_gates.lua51_lib(ROOT)
    assert lib.is_file(), f"missing {lib}: provide the engine's LuaJIT via LUA51_LIB"
    return build(module_work, "cl /nologo /EHsc /std:c++17 /W4 /O2 /utf-8 /MD", [code],
                 module_work / "entity_name_generation.exe",
                 includes=[ROOT / "tests", SRC / "xrCoop", SRC / "3rd party/luajit-2/src", SRC / "xrGame/coop"], libs=[lib])


def test_the_cases_are_the_six_process_kinds():
    cases = re.search(r"#define MODE_CASES\(X\)(.*)", (ROOT / "tests/support/fake_mode.h").read_text(encoding="utf-8"))
    assert re.findall(r"X\((\w+)\)", cases.group(1)) == list(PLAYS)


@pytest.mark.parametrize("kind", list(PLAYS))
def test_every_writer_of_a_name_by_id_moves_the_generation(runner, kind):
    result = subprocess.run([str(runner), kind], capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stdout + result.stderr
    plays = int(PLAYS[kind])
    assert f"actor_is_player={plays} snapshot={plays}" in result.stdout, result.stdout


def test_the_name_by_id_has_no_other_writer():
    # name_replace is private to CSE_Abstract and written only by set_name_replace (the constructor starts it empty),
    # which nothing overrides.
    base = BASE.read_text(encoding="utf-8")
    assert re.search(r"private:\s*LPSTR s_name_replace;", base)
    writes, setters, readers = [], [], []
    for path, text in engine_sources():
        rel = path.relative_to(SRC).as_posix()
        for line in text.splitlines():
            code = line.split("//")[0]
            if re.search(r"\bs_name_replace\s*=[^=]", code):
                writes.append((rel, code.strip()))
            if re.search(r"\bset_name_replace\s*\(\s*LPCSTR", code):
                setters.append(rel)
            if re.search(r"\bname_replace\s*\(\s*\)\s*const", code):
                readers.append(rel)
    assert sorted(writes) == [("xrServerEntities/xrServer_Object_Base.cpp", "s_name_replace = 0;"),
                              ("xrServerEntities/xrServer_Object_Base.h", "s_name_replace = xr_strdup(s);")]
    assert sorted(setters) == ["xrServerEntities/xrServer_Object_Base.h", "xrServerEntities/xrServer_Objects_Abstract.h"]
    # name_replace() returns that field and nothing overrides it
    assert sorted(readers) == ["xrServerEntities/xrServer_Object_Base.cpp", "xrServerEntities/xrServer_Object_Base.h",
                               "xrServerEntities/xrServer_Objects_Abstract.h"]
    assert "coop::entity_names::changed();" in definition(BASE, "virtual void __stdcall set_name_replace(LPCSTR s)")


def test_the_registry_has_no_other_writer():
    # The entity at an id is the registry's: only add and remove change it at run time. load() clears it before it adds
    # every saved object (each add moves the generation) and the destructor ends the ALife; no script runs in between.
    for name in ("add(", "remove("):
        assert "coop::entity_names::changed();" in definition(REGISTRY, f"IC void CALifeObjectRegistry::{name}")
    edits = []
    for path, text in engine_sources():
        rel = path.relative_to(SRC).as_posix()
        for line in text.splitlines():
            code = line.split("//")[0]
            if re.search(r"\bm_objects\.(insert|erase|clear|emplace|swap)\b|\bm_objects\s*\[", code) \
                    and rel.startswith("xrGame/alife_object_registry"):
                edits.append((rel, code.strip()))
            if re.search(r"objects\(\)\.objects\(\)\s*(\.(insert|erase|clear|emplace|swap)\b|\[)", code):
                edits.append((rel, code.strip()))
    assert sorted(edits) == [("xrGame/alife_object_registry.cpp", "m_objects.clear();"),
                             ("xrGame/alife_object_registry_inline.h", "m_objects.erase(I);"),
                             ("xrGame/alife_object_registry_inline.h",
                              "m_objects.insert(std::make_pair(object->ID, object));")]


# The registry's map reached from outside its class: through the simulator (objects().objects()), through a variable of
# the registry (`objects.objects()`), or by its type. A use is read-only when the line or the variable is const.
ALIFE_MAP = re.compile(r"(?<!\]\.)\bobjects\(\)\s*\.\s*objects\(\)|CALifeObjectRegistry::OBJECT_REGISTRY")
REGISTRY_VARIABLE = re.compile(r"(const\s+)?CALifeObjectRegistry\s*&\s*(\w+)")
# Every place that reaches the map mutably, audited: none writes an entry or a pointer slot (below). The non-const
# accessor itself, the load's re-registration (it rewrites each entity's ID to the same id, VERIFY), the new game's
# on_register, the join's role swap (it moves parents between the actor and the proxy); level_script takes a copy of the
# map, so nothing it does reaches the registry.
MUTABLE_MAP_USES = [
    ("xrGame/alife_object_registry_inline.h", "IC CALifeObjectRegistry::OBJECT_REGISTRY& CALifeObjectRegistry::objects()"),
    ("xrGame/alife_storage_manager.cpp", "CALifeObjectRegistry::OBJECT_REGISTRY::iterator B = objects().objects().begin();"),
    ("xrGame/alife_storage_manager.cpp", "CALifeObjectRegistry::OBJECT_REGISTRY::iterator E = objects().objects().end();"),
    ("xrGame/alife_storage_manager.cpp", "CALifeObjectRegistry::OBJECT_REGISTRY::iterator I;"),
    ("xrGame/alife_update_manager.cpp", "CALifeObjectRegistry::OBJECT_REGISTRY::iterator I = objects().objects().begin();"),
    ("xrGame/alife_update_manager.cpp", "CALifeObjectRegistry::OBJECT_REGISTRY::iterator E = objects().objects().end();"),
    ("xrGame/coop/coop_join_swap.cpp", "for (auto& it : objects.objects())"),
    ("xrGame/level_script.cpp", "CALifeObjectRegistry::OBJECT_REGISTRY alobjs = ai().alife().objects().objects();"),
    ("xrGame/level_script.cpp", "CALifeObjectRegistry::OBJECT_REGISTRY::iterator it = alobjs.begin();"),
    ("xrGame/level_script.cpp", "CALifeObjectRegistry::OBJECT_REGISTRY::iterator it_e = alobjs.end();"),
]
AUDITED = [
    (SRC / "xrGame/alife_storage_manager.cpp", "void CALifeStorageManager::load(void* buffer, const u32& buffer_size, LPCSTR file_name)"),
    (SRC / "xrGame/alife_update_manager.cpp", "void CALifeUpdateManager::new_game(LPCSTR save_name)"),
    (SRC / "xrGame/coop/coop_join_swap.cpp", "void on_alife_objects_loaded(CALifeObjectRegistry& objects)"),
]
READ_ONLY = re.compile(r"\bconst(\b|_iterator\b)|\.size\(\)")
# a write of the map in an audited function: an entry's pointer slot assigned (also through std::swap), or the map's own
# edits through its accessor (the entities' fields and their own lists, swapped, set or cleared, are not the map)
MAP_WRITE = re.compile(r"(\.|->)second\s*=(?!=)|std::swap\([^;]*\bsecond\b"
                       r"|objects\(\)\s*(\.\s*(erase|insert|emplace|clear|swap)\b|\[)")


def mutable_map_uses(sources):
    found = []
    for rel, text in sources:
        lines = [line.split("//")[0] for line in text.splitlines()]
        declared = {}
        for code in lines:
            for const, name in REGISTRY_VARIABLE.findall(code):
                declared.setdefault(name, set()).add(bool(const))
        uses = re.compile(r"\b(" + "|".join(map(re.escape, declared)) + r")\s*(\.|->)\s*objects\(\)") if declared else None
        for code in lines:
            hit = ALIFE_MAP.search(code)
            via = uses.search(code) if uses else None
            if not (hit or via) or READ_ONLY.search(code):
                continue
            if via and not hit and declared.get(via.group(1)) == {True}:
                continue
            found.append((rel, code.strip()))
    return found


def test_the_registry_map_is_reached_mutably_only_where_audited():
    # What this guarantees: outside CALifeObjectRegistry, every way to the map of id -> entity that is not const (a
    # non-const iterator, a non-const reference kept or bound in a loop, the type named without const) is one of
    # MUTABLE_MAP_USES, and the functions that hold them assign no entry's pointer slot and edit the map through no
    # accessor, directly or through a saved reference or iterator. A new such way fails here until it is audited. Not
    # covered: a write through an entity's own pointer (its fields; its name has its own test above) and a map reached by
    # a cast or a pointer of another type.
    sources = ((path.relative_to(SRC).as_posix(), text) for path, text in engine_sources())
    assert sorted(mutable_map_uses(sources)) == sorted(MUTABLE_MAP_USES)
    for path, signature in AUDITED:
        body = "\n".join(line.split("//")[0] for line in definition(path, signature).splitlines())
        assert not MAP_WRITE.search(body), (signature, MAP_WRITE.search(body).group())


def test_the_audit_sees_new_ways_to_the_map():
    # a saved non-const reference, a non-const loop, a non-const registry variable: each is a new use; const ones are not
    source = """auto& map = ai().alife().objects().objects();
map[7] = nullptr;
void f(CALifeObjectRegistry& registry) { for (auto& it : registry.objects()) it.second = nullptr; }
void g(const CALifeObjectRegistry& seen) { for (auto& it : seen.objects()) {} }
for (const auto& it : ai().alife().objects().objects()) {}
"""
    assert [line for _, line in mutable_map_uses([("new.cpp", source)])] == [
        "auto& map = ai().alife().objects().objects();",
        "void f(CALifeObjectRegistry& registry) { for (auto& it : registry.objects()) it.second = nullptr; }"]
    assert MAP_WRITE.search("for (auto& it : objects.objects()) it.second = nullptr;")
    assert MAP_WRITE.search("std::swap(I->second, J->second);") and MAP_WRITE.search("objects.objects().erase(I);")
    assert not MAP_WRITE.search("std::swap(actor->o_Position, proxy->o_Position);")
    assert not MAP_WRITE.search("actor->children.clear();")


LOCKS = re.compile(r"mutex|lock_guard|unique_lock|scoped_lock|CriticalSection|\.Enter\(|\.lock\(")


def test_the_walks_counts_are_raw_and_lock_free():
    # The walk reads both counts once a frame and the generation once for each later item after a rider's code:
    # registered raw, and nothing on their path takes a lock.
    script = SRC / "xrGame/coop/coop_script.cpp"
    registration = definition(script, "void register_raw(")
    assert '{"name_generation", &inventory_query::lua_name_generation}' in registration
    assert '{"release_serial", &l_release_serial}' in registration
    bodies = {
        "coop_entity_names.h": (SRC / "xrGame/coop/coop_entity_names.h").read_text(encoding="utf-8"),
        "lua_name_generation": definition(QUERY, "inline int lua_name_generation("),
        "l_release_serial": definition(script, "int l_release_serial("),
    }
    assert "std::atomic<u64>" in bodies["coop_entity_names.h"]
    assert "g_release_serial.load()" in bodies["l_release_serial"]
    assert re.search(r"std::atomic<u64> g_release_serial\b", script.read_text(encoding="utf-8"))
    for name, body in bodies.items():
        code = "\n".join(line.split("//")[0] for line in body.splitlines())
        assert not LOCKS.search(code), name
