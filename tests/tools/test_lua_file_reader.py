"""Exercise file ownership at the Lua boundary with a counting locator."""
import subprocess

from native_slice import ROOT, build, code, definition


def test_file_reader_lifetime(module_work):
    source = ROOT / "engine/src/xrGame"
    bindings = code(source, "void fs_registrator::script_register(")
    for opener in ("open_script_file", "open_script_path"):
        assert f'.def("r_open", &{opener}, adopt<result>())' in bindings
    assert '.def("r_close", &close_script_file)' in bindings
    reader = definition(source, "class ScriptFileReader final") + ";"
    handlers = "\n".join([reader, definition(source, "IReader* open_script_file("),
                          definition(source, "IReader* open_script_path("),
                          definition(source, "void close_script_file(")])
    fixture = r"""
#include <cassert>
#include <cstring>
#include <utility>
using LPCSTR = const char*;
template<class T, class... A> T* xr_new(A&&... args) {return new T(std::forward<A>(args)...);}
struct IReader {
    char* data;
    int Pos=0, Size;
    IReader(void* ptr, int n):data(static_cast<char*>(ptr)),Size(n){}
    virtual ~IReader() = default;
    int elapsed() const { return Size-Pos; }
    void* pointer() const { return data+Pos; }
};
struct CLocatorAPI {
    char bytes[4]="abc";
    int count=0;
    IReader* r_open(LPCSTR path, LPCSTR name) {
        if (!strcmp(name,"missing")) return nullptr;
        assert(path ? !strcmp(name,"short") : !strcmp(name,"full"));
        ++count;
        return new IReader(bytes,3);
    }
    void r_close(IReader*& r) { assert(r && count>0); --count; delete r; r=nullptr; }
};
""" + handlers + r"""
int main() {
    CLocatorAPI fs;
    assert(!open_script_path(&fs,"missing"));
    IReader borrowed(fs.bytes,3);
    close_script_file(&fs,&borrowed);
    close_script_file(&fs,nullptr);
    assert(borrowed.elapsed()==3 && !fs.count);
    for(int i=0;i<1000;++i) {
        auto* one=open_script_path(&fs,"full");
        auto* two=open_script_file(&fs,"config","short");
        assert(fs.count==2 && !memcmp(one->pointer(),"abc",3));
        ++one->Pos;
        assert(one->elapsed()==2 && two->elapsed()==3);
        close_script_file(&fs,one);
        close_script_file(&fs,one);
        assert(one->elapsed()==0 && fs.count==1);
        delete one;
        assert(fs.count==1);
        delete two;
        assert(!fs.count);
    }
}
"""
    src = module_work / "reader.cpp"
    src.write_text(fixture, encoding="utf-8")
    runner = build(module_work, "cl /nologo /EHsc /std:c++17", [src], module_work / "reader.exe")
    subprocess.run([runner], check=True, timeout=30)
