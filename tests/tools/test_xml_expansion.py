"""Count actual recursive ParseFile reads without caching mutable XML or running the game."""
import os
import subprocess

from native_slice import ROOT, build, definition, scratch


def test_xml_expansion_counts_each_read_and_keeps_nested_documents_separate() -> None:
    xml = ROOT / "engine/src/xrXMLParser"
    parser = xml / "xrXMLParser.cpp"
    include = '#include "XmlExpansion.h"'
    with scratch("xml_expansion") as work:
        unit = work / "probe.cpp"
        unit.write_text("\n".join((ADAPTERS, include, definition(parser, "void ParseFile("), CHECKS)), encoding="utf-8")
        exe = build(work, "cl /nologo /EHsc /std:c++17 /W3 /WX /utf-8", [unit], work / "probe.exe", [xml])
        for flag in ("0", "10", "1"):
            subprocess.run([exe, flag], cwd=work, env={**os.environ, "RAYLINK_XML_TIMINGS": flag},
                           check=True, timeout=15)


ADAPTERS = r"""
#define NOMINMAX
#include <windows.h>
#include <cassert>
#include <cstdarg>
#include <cstdio>
#include <cstring>
#include <functional>
#include <stdexcept>
#include <string>
#include <vector>
using string4096 = char[4096];
using string256 = char[256];
using string1024 = char[1024];
using string_path = char[260];
using shared_str = std::string;
#define xr_sprintf sprintf_s
#define R_ASSERT2(ok, message) do { if (!(ok)) throw std::runtime_error(message); } while(false)
std::vector<std::string> lines;
void Msg(LPCSTR format, ...) {
    va_list args;
    va_start(args,format);
    char text[1024];
    vsprintf_s(text,format,args);
    va_end(args);
    lines.emplace_back(text);
}
bool _GetItem(LPCSTR text,int,char* out,char) {
    return sscanf_s(text,"#include \"%255[^\"]\"",out,256u)==1;
}
void strconcat(size_t n,char* out,LPCSTR a,LPCSTR b) { sprintf_s(out,n,"%s%s",a,b); }
struct CXml {
    LPCSTR m_xml_file_name;
    shared_str correct_file_name(LPCSTR,LPCSTR name) { return name; }
};
int sizeQueries;
struct IReader {
    std::vector<std::string> data;
    size_t i = 0;
    bool eof() const { return i==data.size(); }
    int length() const { ++sizeQueries; return 100; }
    void r_string(char* dst,size_t n) { strcpy_s(dst,n,data.at(i++).c_str()); }
};
struct CMemoryWriter {
    std::string bytes;
    void w_string(LPCSTR text) { bytes+=text; bytes+="\r\n"; }
    unsigned tell() const { ++sizeQueries; return unsigned(bytes.size()); }
};
struct Entry { std::string name; };
using FS_FileSet = std::vector<Entry>;
constexpr int FS_ListFiles = 1;
std::function<void()> nested;
struct Files {
    void file_list(FS_FileSet& files,LPCSTR,int,LPCSTR) { files={{"ui\\a.xml"},{"b.xml"}}; }
    IReader* r_open(LPCSTR,LPCSTR name) {
        if (!strcmp(name,"missing.xml")) return nullptr;
        if (!strcmp(name,"nested.xml")) nested();
        return new IReader{{"x"}};
    }
    void r_close(IReader* reader) { delete reader; }
} FS;
"""

CHECKS = r"""
int main(int, char** argv) {
    const bool enabled=!strcmp(argv[1],"1");
    CXml outer{"ui\\outer.xml"},inner{"inner.xml"};
    CMemoryWriter w;
    w.bytes="preexisting";
    nested=[&] {
        IReader source{{"abc"}};
        CMemoryWriter other;
        ParseFile("cfg",other,&source,&inner);
        assert(other.bytes=="abc\r\n");
    };
    IReader source{{"#include \"*.xml\"","#include \"b.xml\"","#include \"nested.xml\"","tail"}};
    ParseFile("cfg",w,&source,&outer);
    assert(w.bytes=="preexistingx\r\nx\r\nx\r\nx\r\ntail\r\n");
    if (enabled) {
        if (lines.size()!=2) { fprintf(stderr,"expected two expansion reports, got %zu\n",lines.size()); return 1; }
        assert(lines[0].find("reads=1 source_bytes=100 expanded_bytes=5 ")!=std::string::npos);
        assert(lines[0].find("file=inner.xml")!=std::string::npos);
        assert(lines[1].find("reads=5 source_bytes=500 expanded_bytes=18 ")!=std::string::npos);
        assert(lines[1].find("expand_ms=")!=std::string::npos);
        assert(lines[1].find("file=ui\\outer.xml")!=std::string::npos);
    } else assert(lines.empty() && sizeQueries==0);
    lines.clear();
    IReader broken{{"#include \"missing.xml\""}};
    try { ParseFile("cfg",w,&broken,&outer); assert(false); }
    catch (const std::runtime_error&) {}
    assert(lines.empty());
    IReader again{{"ok"}};
    ParseFile("cfg",w,&again,&outer);
    if (enabled) {
        assert(lines.size()==1);
        assert(lines[0].find("reads=1 source_bytes=100 expanded_bytes=4 ")!=std::string::npos);
    } else assert(lines.empty() && sizeQueries==0);
}
"""
