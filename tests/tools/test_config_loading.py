"""Exercise config reads with the real TinyXML parser and count work, independent of CPU speed."""
from pathlib import Path
import subprocess

import pytest

from native_slice import ROOT, build, definition


@pytest.fixture(scope="module")
def config_exe(module_work: Path) -> Path:
    src = ROOT / "engine/src"
    xml = src / "xrXMLParser"
    lua = src / "xrGame/ScriptXMLInit.cpp"
    parser = xml / "xrXMLParser.cpp"
    # Compile the shipped parser with a counted xr_new and in-memory file/Lua adapters.
    tiny = [
        (xml / f"{name}.cpp").read_text(encoding="utf-8-sig").replace('#include "stdafx.h"', '')
        for name in ("tinyxml", "tinyxmlerror", "tinyxmlparser")
    ]
    cpp = module_work / "config.cpp"
    cpp.write_text("\n".join([
        PRELUDE, *tiny, definition(xml / "xrXMLParser.h", "class XRXMLPARSER_API CXml") + ";",
        ADAPTERS, definition(lua, "LPCSTR clearBOM("), definition(lua, "void XMLLuaCallback("),
        *(definition(parser, signature) for signature in (
            "XRXMLPARSER_API CXml::CXml(", "XRXMLPARSER_API CXml::~CXml(",
            "void CXml::ClearInternal(", "void CXml::Load(LPCSTR path_alias,",
            "void CXml::Load(LPCSTR path,", "void CXml::LoadFromString(",
        )),
        definition(src / "xrCore/Xr_ini.cpp", "BOOL CInifile::r_line(LPCSTR S,"),
        MAIN,
    ]), encoding="utf-8")
    return build(module_work, "cl /nologo /EHsc /std:c++17 /O2 /utf-8 /W3",
                 [cpp], module_work / "config.exe", includes=[xml])


@pytest.mark.native
@pytest.mark.parametrize("case", ["ini", "xml"])
def test_config_loading(config_exe: Path, case: str) -> None:
    subprocess.run([str(config_exe), case], cwd=config_exe.parent, check=True, timeout=15)


PRELUDE = r"""
#include <cassert>
#include <cstring>
#include <string>
#include <vector>
#include <functional>
#include <stdexcept>
#include <utility>
#define XRXMLPARSER_API
#define xr_strlen strlen
#define xr_strcmp strcmp
#define xr_sprintf sprintf_s
#define xr_strcpy strcpy_s
#define R_ASSERT2(ok, msg) do { if (!(ok)) throw std::runtime_error(msg); } while (false)
using LPCSTR = const char*;
using xr_string = std::string;
using string_path = char[260];
using string1024 = char[1024];
struct shared_str {
    LPCSTR p;
    shared_str(LPCSTR s) : p(s) {}
    LPCSTR operator*() const { return p; }
};
int allocations;
template<class T, class... Args> T* xr_new(Args&&... args) {
    ++allocations;
    return new T(std::forward<Args>(args)...);
}
#include "tinyxml.h"
using XML_NODE = TiXmlNode;
using XML_ATTRIBUTE = TiXmlAttribute;
"""

ADAPTERS = r"""
struct IReader {} reader;
struct {
    IReader* r_open(LPCSTR, LPCSTR) { return &reader; }
    void r_close(IReader*) {}
} FS;
std::string source;
struct CMemoryWriter {
    std::string bytes;
    void w_stringZ(LPCSTR) {}
    LPCSTR pointer() { return bytes.c_str(); }
};
void ParseFile(LPCSTR, CMemoryWriter& w, IReader*, CXml*) { w.bytes = source; }
namespace luabind {
    template<class T> using functor = std::function<T(LPCSTR, LPCSTR)>;
}
luabind::functor<LPCSTR> callback;
struct Engine {
    Engine& script_engine() { return *this; }
    bool functor(LPCSTR, luabind::functor<LPCSTR>& f) { f = callback; return !!f; }
};
Engine& ai() { static Engine engine; return engine; }

using BOOL = bool;
constexpr bool TRUE = true, FALSE = false;
int steps;
struct CInifile {
    struct Item { shared_str first, second; };
    struct SectCIt {
        const Item* p;
        bool operator!=(SectCIt other) const { return p != other.p; }
        const Item* operator->() const { return p; }
        void operator++(int) { ++steps; ++p; }
    };
    struct Items : std::vector<Item> {
        SectCIt begin() const { return {data()}; }
        SectCIt end() const { return {data() + size()}; }
    };
    struct Sect { Items Data; };
    mutable Sect section;
    Sect& r_section(LPCSTR) const { return section; }
    BOOL r_line(LPCSTR, int, LPCSTR*, LPCSTR*) const;
};
"""

MAIN = r"""
void ini_test() {
    CInifile ini;
    auto& rows = ini.section.Data;
    rows.resize(1024, {"key", "value"});
    rows.back() = {"last", nullptr};
    LPCSTR k = nullptr, v = nullptr;
    for (int i = 0; i < 1024; ++i) {
        assert(ini.r_line("s", i, &k, &v));
        if (i < 1023) assert(!strcmp(k, "key") && !strcmp(v, "value"));
        else assert(!strcmp(k, "last") && !v);
    }
    assert(steps <= 1024);
    rows.erase(rows.cbegin());
    rows.front() = {"new", "edited"};
    assert(ini.r_line("s", 0, &k, &v) && !strcmp(k, "new") && !strcmp(v, "edited"));
    assert(!ini.r_line("s", -1, &k, &v) && !ini.r_line("s", 1023, &k, &v));
    assert(!strcmp(k, "new") && !strcmp(v, "edited"));
}

void xml_test() {
    CXml doc;
    auto load = [&](LPCSTR bytes) { source = bytes; doc.Load("cfg", "ui", "test.xml"); };
    auto root = [&](LPCSTR name) { assert(doc.GetRoot() && !strcmp(doc.GetRoot()->Value(), name)); };
    load("<first/>");
    const int one_parse = allocations;
    assert(one_parse > 0);
    doc.ClearInternal();
    std::string copy;
    callback = [&](LPCSTR, LPCSTR text) { copy = text; return copy.c_str(); };
    allocations = 0;
    load("<same/>");
    root("same");
    assert(copy == "<same/>" && allocations == one_parse);
    doc.SetLocalRoot(doc.GetRoot());
    load("<next/>"); // TinyXML appends on Parse. Lua's result must replace both roots.
    root("next");
    assert(!doc.GetLocalRoot());
    doc.ClearInternal();
    allocations = 0;
    load("\xef\xbb\xbf<bom/>");
    assert(copy == "<bom/>" && allocations == 2 * one_parse);
    doc.ClearInternal();
    callback = [](LPCSTR, LPCSTR) { return "<edited/>"; };
    load("<raw/>");
    root("edited");
    doc.ClearInternal();
    callback = [&](LPCSTR, LPCSTR text) {
        callback = {};
        load("<nested/>");
        return text;
    };
    load("<outer/>");
    root("outer");
    assert(!doc.GetRoot()->NextSibling());
    int calls = 0;
    callback = [&](LPCSTR, LPCSTR) { ++calls; return "<bad>"; };
    try { load("<broken>"); assert(false); } catch (const std::runtime_error&) {}
    assert(calls == 0);
    doc.ClearInternal();
    try { load("<valid/>"); assert(false); } catch (const std::runtime_error&) {}
    assert(calls == 1);
}

int main(int, char** argv) {
    if (!strcmp(argv[1], "ini")) ini_test();
    else xml_test();
}
"""
