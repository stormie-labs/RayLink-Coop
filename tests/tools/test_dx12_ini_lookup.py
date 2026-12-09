"""Check section search work and legacy INI semantics with the real reader functions."""

import subprocess

import pytest

from native_slice import ROOT, build, definition, scratch


@pytest.fixture(scope="module")
def reader():
    core = ROOT / "engine/src/xrCore"
    ini = core / "Xr_ini.cpp"
    code = PROBE.replace("@PREDICATE@", definition(ini, "bool sect_pred("))
    code = code.replace("@READERS@", "\n".join(definition(ini, signature) for signature in (
        "BOOL CInifile::section_exist(LPCSTR S)",
        "BOOL CInifile::line_exist(LPCSTR S, LPCSTR L)",
        "CInifile::Sect& CInifile::r_section(LPCSTR S)",
    )))
    bridge = ROOT / "engine/src/xrServerEntities/script_ini_file.cpp"
    code = code.replace("@LUA@", definition(bridge, "bool CScriptIniFile::line_exist("))
    with scratch("ini_lookup") as work:
        unit = work / "lookup.cpp"
        unit.write_text(code, encoding="utf-8")
        exe = build(work, "cl /nologo /EHsc /O2 /std:c++17", [unit], work / "lookup.exe", [core])
        yield exe


def test_coop_shared_sections_and_private_writes(reader):
    subprocess.run([reader, "shared"], cwd=reader.parent, check=True, timeout=15)


def test_server_local_sections_and_validation(reader):
    subprocess.run([reader, "local"], cwd=reader.parent, check=True, timeout=15)


PROBE = r"""
#include <algorithm>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>
using BOOL = int;
using LPCSTR = const char*;
#define FALSE 0
#define CHECK(expr) do { if (!(expr)) { std::fprintf(stderr, "%s\n", #expr); return 1; } } while (false)
enum failure { empty_name, too_long, missing };
#define R_ASSERT2(expr, msg) do { if (!(expr)) throw empty_name; } while (false)
#define DEBUG_INFO 0
struct { void fatal(int, LPCSTR, LPCSTR) { throw missing; } } Debug;
void xr_strcpy(char* out, size_t n, LPCSTR in) {
    if (strlen(in) >= n) throw too_long;
    strcpy_s(out, n, in);
}
#define strlwr _strlwr
struct shared_str {
    std::string text;
    LPCSTR operator*() const { return text.c_str(); }
};
int comparisons;
int xr_strcmp(LPCSTR a, LPCSTR b) { return strcmp(a,b); }
int xr_strcmp(const shared_str& a, LPCSTR b) { ++comparisons; return strcmp(*a,b); }
struct CInifile {
    struct Item { shared_str first; };
    struct Sect { shared_str Name; std::vector<Item> Data; };
    using Root = std::vector<Sect>;
    using RootCIt = Root::const_iterator;
    struct item_comparator {
        bool operator()(const Item& item, LPCSTR key) const { return strcmp(*item.first,key)<0; }
    };
    const Root* view;
    const Root& data() const { return *view; }
    BOOL section_exist(LPCSTR) const;
    BOOL line_exist(LPCSTR,LPCSTR) const;
    Sect& r_section(LPCSTR) const;
};
@PREDICATE@
#include "xr_ini_lookup.inl"
@READERS@
struct CScriptIniFile : CInifile {
    using inherited = CInifile;
    bool line_exist(LPCSTR,LPCSTR);
};
@LUA@

bool fails(const CInifile& ini, LPCSTR name, failure expected) {
    try { ini.line_exist(name,"k"); }
    catch (failure actual) { return actual == expected; }
    return false;
}

int shared_sections() {
    CInifile::Root root;
    CScriptIniFile ini{{&root}};
    CHECK(!ini.line_exist("absent","k"));
    for (int i=0; i<10000; ++i) {
        root.push_back({{std::to_string(10000+i)}, {{{"k"}}}});
    }
    for (auto key : {"10000","15432","19999"}) {
        comparisons = 0;
        CHECK(ini.section_exist(key));
        const int one_search = comparisons;
        CHECK(one_search > 0);
        comparisons = 0;
        CHECK(ini.line_exist(key,"k"));
        CHECK(comparisons == one_search);
        CHECK(!ini.line_exist(key,"K"));
    }
    CHECK(!ini.line_exist("20000","k"));

    // A client and host can share parsed data until one takes a private copy.
    CInifile other{&root};
    auto own = root;
    ini.view = &own;
    own.front().Data.clear();
    CHECK(!ini.line_exist("10000","k"));
    CHECK(other.line_exist("10000","k"));
    return 0;
}

int local_sections() {
    // Exercise mixed-case and malformed data without assuming every source normalizes names.
    const std::string limit(255,'y'), oversized(256,'z');
    CInifile::Root local = {
        {{""},{}}, {{"Mixed"},{}}, {{"Orphan"},{}}, {{"mixed"},{{{"k"}}}},
        {{limit},{{{"k"}}}}, {{oversized},{}}
    };
    CScriptIniFile server{{&local}};
    CHECK(server.line_exist("Mixed","k"));
    CHECK(!server.line_exist("MIXED","k"));
    CHECK(&server.r_section("MIXED") == &local[3]);
    CHECK(fails(server,"Orphan",missing));
    CHECK(fails(server,"",empty_name));
    CHECK(server.line_exist(limit.c_str(),"k"));
    CHECK(fails(server,oversized.c_str(),too_long));
    CHECK(!server.line_exist((oversized+"z").c_str(),"k"));
    local[3].Data.clear();
    CHECK(!server.line_exist("Mixed","k"));
    return 0;
}

int main(int argc, char** argv) {
    CHECK(argc == 2);
    if (!strcmp(argv[1],"shared")) return shared_sections();
    CHECK(!strcmp(argv[1],"local"));
    return local_sections();
}
"""
