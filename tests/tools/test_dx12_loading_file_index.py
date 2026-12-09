"""Skipping repeated parent walks must preserve the complete ordered file index."""
import os
import subprocess

from native_slice import ROOT, build, declaration, definition, scratch


def test_registration_keeps_overlay_order_and_rescans():
    core = ROOT / "engine/src/xrCore"
    header, source = core / "LocatorAPI.h", core / "LocatorAPI.cpp"
    functions = ("void CLocatorAPI::file_delete(", "void CLocatorAPI::Register(", "const CLocatorAPI::file* CLocatorAPI::exist(const char* fn)",
                 "CLocatorAPI::files_it CLocatorAPI::file_find_it(", "int CLocatorAPI::file_length(",
                 "u32 CLocatorAPI::get_file_age(",
                 "IC bool pred_str_ff(", "bool ignore_name(", "bool ignore_path(", "bool CLocatorAPI::Recurse(")
    code = PROBE.replace("@FUNCTIONS@", "\n".join(definition(source, sig) for sig in functions))
    code = code.replace("@FILE@", definition(header, "struct file\n"))
    code = code.replace("@PRED@", definition(header, "struct file_pred"))
    code = code.replace("@REGISTER@", declaration(header, "void Register("))
    code = code.replace("@SET@", definition(core / "_stl_extensions.h",
                                             "template <typename K, class P = std::less<K>, typename allocator = xalloc<K>>\nclass xr_set "))
    archive = definition(source, "void CLocatorAPI::LoadArchive(")
    code = code.replace("@ARCHIVE@", archive.split("RStringVec fv;", 1)[1].split("hdr->close();", 1)[0])
    check = definition(source, "void CLocatorAPI::check_pathes()")
    code = code.replace("@CHECK@", check.replace("::check_pathes()", "::check_pending()"))
    crc = (core / "crc32.cpp").read_text(encoding="utf-8-sig").replace('#include "stdafx.h"', "")
    code = code.replace("@CRC@", crc)
    with scratch("file_registration") as work:
        for name in ("Root/a.txt", "Root/b.DB", "Root/c.txt", "Root/Deep/leaf", "Root/Deep/other",
                     "Root/skip/.xrignore", "Root/skip/hidden", "Root/.svn/ignored", "Root/Thumbs.db",
                     "Checked/Sub/ordinary.txt"):
            path = work / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"fixture")
        unit = work / "registration.cpp"
        # These keys live only in the simulated index. Exercise both cases of the checkout drive.
        drive = work.drive.replace("\\", "\\\\")
        code = code.replace("@drive@", drive.lower()).replace("@DRIVE@", drive.upper())
        unit.write_text(code, encoding="utf-8")
        exe = build(work, "cl /nologo /std:c++17 /EHsc /O2 /D_CRT_SECURE_NO_WARNINGS", [unit],
                    work / "registration.exe", [core])
        outputs = []
        for enabled in ("0", "1"):
            env = dict(os.environ, RAYLINK_FS_REUSE_PARENTS=enabled, RAYLINK_FS_INDEX_STATS="1")
            outputs.append(subprocess.check_output([exe, enabled], env=env, cwd=work, timeout=30))
        assert outputs[0] == outputs[1]


PROBE = r"""
#include <windows.h>
#include <io.h>
#include <intrin.h>
#include <cstdarg>
#include <sys/stat.h>
#include <algorithm>
#include <cassert>
#include <chrono>
#include <cstdio>
#include <cstring>
#include <map>
#include <mutex>
#include <set>
#include <string>
#include <type_traits>
#include <vector>
using u32 = unsigned;
using u64 = unsigned long long;
using string256 = char[256];
using string_path = char[512];
using string1024 = char[1024];
#define IC inline
#define VERIFY assert
#define R_ASSERT assert
#define xr_strcpy strcpy_s
#define xr_strcat strcat_s
#define xr_strlen strlen
#define xr_strlwr _strlwr_s
#define xr_strdup _strdup
#define xr_free free
#define unlink(path) ((void)0)
#define strext(s) strrchr(s,'.')
using xrCriticalSection=std::recursive_mutex;
thread_local unsigned depth{};
thread_local unsigned acquisitions{};
struct xrCriticalSectionGuard {
    xrCriticalSection& lock;
    explicit xrCriticalSectionGuard(xrCriticalSection& cs):lock(cs) { lock.lock(); ++depth; ++acquisitions; }
    ~xrCriticalSectionGuard() { --depth; lock.unlock(); }
};
static size_t comparisons{};
bool requireLockedCompare{};
int xr_strcmp(const char* a, const char* b) {
    if (requireLockedCompare) assert(depth);
    ++comparisons;
    return strcmp(a,b);
}
template<class T> using xalloc = std::allocator<T>;
@SET@;
using u8 = unsigned char;
using u16 = unsigned short;
constexpr int _CPU_FEATURE_SSE4_2 = 1;
namespace CPU { struct { int feature{}; } ID; }
@CRC@
std::string report;
void Msg(const char* fmt, ...) {
    assert(depth);
    char text[512];
    va_list args;
    va_start(args,fmt);
    vsnprintf(text,sizeof(text),fmt,args);
    va_end(args);
    report=text;
}
struct { void mem_copy(void* dst,const void* src,size_t n) { memcpy(dst,src,n); } } Memory;
void strconcat(size_t size,char* dst,const char* root,const char* name) {
    strcpy_s(dst,size,root);
    strcat_s(dst,size,name);
}
struct Header {
    std::vector<u8> bytes;
    size_t pos{};
    template<class T> void append(T value) {
        auto p=reinterpret_cast<const u8*>(&value);
        bytes.insert(bytes.end(),p,p+sizeof(value));
    }
    void add(const std::string& path,u32 size,u32 packed,u32 crc,u32 offset) {
        append(u16(path.size()+4*sizeof(u32)));
        append(size);
        append(packed);
        append(crc);
        bytes.insert(bytes.end(),path.begin(),path.end());
        append(offset);
    }
    bool eof() const { return pos==bytes.size(); }
    void r(void* dst,size_t n) {
        assert(pos+n<=bytes.size());
        memcpy(dst,bytes.data()+pos,n);
        pos+=n;
    }
    u16 r_u16() { u16 n; r(&n,sizeof(n)); return n; }
};
#include "FileRegistration.h"
struct CLocatorAPI {
    @FILE@;
    @PRED@;
    using files_set = xr_set<file,file_pred>;
    using files_it = files_set::iterator;
    files_set m_files;
    std::vector<_finddata_t> rec_files;
    bool bNoRecurse{};
    enum { flNeedRescan=1, flReady=4, flNeedCheck=256 };
    struct {
        unsigned bits{};
        bool test(unsigned f) const { return (bits & f)!=0; }
        bool is(unsigned f) const { assert(depth); return test(f); }
    } m_Flags;
    int m_iLockRescan{};
    void lock_rescan() { ++m_iLockRescan; }
    void unlock_rescan() { --m_iLockRescan; }
    void rescan_pathes() { assert(depth && m_iLockRescan); ++rescans; m_Flags.bits &= ~flNeedRescan; }
    void check_pending();
    unsigned checks{}, rescans{};
    bool interruptLookup{};
    unsigned removeAt{};
    void check_pathes() {
        assert(depth);
        ++checks;
        if (checks==removeAt) file_delete(nullptr,"@drive@\\nested\\child\\");
        if (interruptLookup) { interruptLookup=false; throw 1; }
        check_pending();
    }
    @REGISTER@
    bool Recurse(LPCSTR);
    files_it file_find_it(LPCSTR);
    const file* exist(const char*);
    int file_length(LPCSTR);
    u32 get_file_age(LPCSTR);
    void file_delete(LPCSTR,LPCSTR);
    void update_path(string_path&, LPCSTR, LPCSTR) { assert(false); }
    void remove(const char* path) {
        auto it=m_files.find(file{path});
        assert(it!=m_files.end());
        auto key=it->name;
        m_files.erase(it);
        free((void*)key);
    }
    void ProcessArchive(LPCSTR path) {
        if (!strcmp(path,"root\\failed.db")) throw 2;
        Header data;
        data.add("a.TXT",2048,987,0xAA,41);
        data.add("deep\\leaf",128,99,0xAB,51);
        data.add("deep\\archive_only",64,31,0xAC,57);
        auto* hdr=&data;
        struct { u32 vfs_idx; } A{9};
        const char* fs_entry_point="ROOT\\";
        @ARCHIVE@
        remove("root\\"); // Even a nested index change must not leave the outer proof valid.
    }
    ~CLocatorAPI() { for (auto& f:m_files) free((void*)f.name); }
};
@FUNCTIONS@
@CHECK@
using FS = CLocatorAPI;
// Directory batching belongs to enumeration, not the locator's single-file ABI.
using RegisterOne = void (FS::*)(LPCSTR,u32,u32,u32,u32,u32,u32);
static_assert(std::is_same_v<decltype(&FS::Register),RegisterOne>);
void checkedLookup() {
    FS fs;
    fs.m_Flags.bits=FS::flNeedCheck;
    assert(ignore_path("Checked\\Sub"));
    assert(ignore_path("Checked\\Sub\\absent.txt"));
    assert(!ignore_path("Checked\\Sub\\ordinary.txt"));
    assert(fs.Recurse("Checked\\"));
    acquisitions=0;
    requireLockedCompare=true;
    const char* name="checked\\sub\\ordinary.txt";
    assert(fs.exist(name));
    // The caller must hold the index through iterator use. Neither private
    // lookup nor the no-rescan path needs to acquire that same lock again.
    assert(!depth && acquisitions==1);
    assert(fs.file_length(name)==7 && fs.file_length("missing")==-1);
    assert(fs.get_file_age(name)!=~0u && fs.get_file_age("missing")==~0u);
    assert(!depth && acquisitions==5);
    fs.interruptLookup=true;
    try { fs.exist(name); assert(false); } catch (int error) { assert(error==1); }
    assert(!depth && fs.exist(name));
    requireLockedCompare=false;
}
void nestedTraversal() {
    FS fs;
    FileIndexGuard lock;
    FileRegistrationBatch batch;
    auto add=[&](const char* path) { FileRegistrationBatch::Register(fs,fs.m_files,{path,7,9,0,1,1,0},&batch); };
    add("root\\seed");
    _finddata_t entry{};
    auto process=[&] {
        batch.ScanEntry(fs,fs.m_files,"root\\",entry,fs.bNoRecurse,
            [&](LPCSTR name) { fs.ProcessArchive(name); }, [&](LPCSTR name) { fs.Recurse(name); });
    };
    strcpy_s(entry.name,"b.DB");
    process();
    assert(!fs.exist("root\\"));
    add("root\\sibling");
    assert(fs.exist("root\\"));
    strcpy_s(entry.name,"failed.DB");
    try { process(); assert(false); } catch (int error) { assert(error==2); }
    const unsigned afterFailure=fs.checks;
    add("root\\after_failed_archive");
    assert(fs.checks>afterFailure);
    entry.attrib=_A_SUBDIR;
    strcpy_s(entry.name,"absent");
    process();
    const unsigned before=fs.checks;
    add("root\\after_missing_directory");
    assert(fs.checks>before);
}
void entryKinds() {
    FS fs;
    FileIndexGuard lock;
    FileRegistrationBatch batch;
    std::vector<std::string> archives,children;
    auto visit=[&](const char* name,unsigned attributes,bool shallow=false) {
        _finddata_t entry{};
        strcpy_s(entry.name,name);
        entry.attrib=attributes;
        entry.time_write=35;
        entry.size=37;
        batch.ScanEntry(fs,fs.m_files,"Mixed\\",entry,shallow,
            [&](LPCSTR path) { archives.emplace_back(path); },
            [&](LPCSTR path) {
                assert(fs.exist(path)); // directory is visible before descending
                children.emplace_back(path);
            });
    };
    visit(".",_A_SUBDIR);
    visit("..",_A_SUBDIR);
    visit("Skip",_A_SUBDIR,true);
    visit("Hidden.DB",_A_HIDDEN);
    assert(fs.m_files.empty() && archives.empty() && children.empty());
    visit("Pack.DB12",0);
    visit("Other.XdBz",0);
    visit("Folder.DB",_A_SUBDIR);
    visit("Backup.db.Txt",0,true);
    assert(archives.size()==2 && archives[0]=="mixed\\pack.db12" && archives[1]=="mixed\\other.xdbz");
    assert(children.size()==1 && children[0]=="mixed\\folder.db\\");
    const auto* file=fs.exist("mixed\\backup.db.txt");
    assert(file && file->vfs==~0u && file->modif==32 && file->size_real==37 && file->size_compressed==37);
}
void print(const FS& fs) {
    for (auto& f:fs.m_files)
        printf("%s %u %u %u %u %u %u\n",f.name,f.vfs,f.crc,f.ptr,f.size_real,f.size_compressed,f.modif);
}
void fingerprints(FS& fs) {
    struct Archive { std::string path; u32 vfs_idx; };
    std::vector<Archive> archives{{"base.db",0},{"override.db",9}};
    struct Root { const char* m_Path; } root{"root\\"};
    std::map<std::string,Root*> aliases;
    FileRegistrationBatch::Report(fs.m_files,archives,aliases);
    assert(report.find("game_files=0 ")!=std::string::npos);
    aliases.emplace("$game_data$",&root);
    auto digest=[&] {
        FileRegistrationBatch::Report(fs.m_files,archives,aliases);
        return report.substr(report.find("game_metadata_crc="));
    };
    auto game=digest(), full=report;
    fs.Register("logs\\volatile.log",~0u,0,0,17,17,8);
    assert(digest()==game && report!=full);
    fs.Register("root\\a.txt",9,0xAA,42,2048,987,0);
    assert(digest()!=game);
    game=digest();
    std::swap(archives[0].path,archives[1].path);
    assert(digest()!=game);
}
void overlays() {
    FS fs;
    assert(!fs.Recurse("missing\\"));
    assert(fs.Recurse("root\\"));
    auto* a=fs.exist("root\\a.txt");
    assert(a && a->vfs==9 && a->crc==0xAA && a->ptr==41 && a->size_real==2048 &&
           a->size_compressed==987 && a->modif==0);
    assert(fs.exist("root\\deep\\leaf")->vfs==9); // Uppercase Deep sorts before b.DB.
    assert(!fs.exist("root\\skip\\hidden") && !fs.exist("root\\.svn\\ignored"));
    print(fs);
    fingerprints(fs);
    FileRegistrationBatch batch;
    auto put=[&](const char* path,u32 vfs) {
        FileRegistrationBatch::Register(fs,fs.m_files,{path,vfs,vfs+1,vfs+2,71,31,17},&batch);
    };
    // A failed walk cannot certify its parent for the next sibling.
    fs.interruptLookup=true;
    try { put("@drive@\\interrupted\\one",2); assert(false); }
    catch (int error) { assert(error==1); }
    put("x",2); // A one-character key performs no parent walk.
    put("@drive@\\interrupted\\two",2);
    assert(fs.exist("@drive@\\interrupted\\"));
    // A reentrant delete after creating the first parent invalidates the walk in progress.
    fs.removeAt=fs.checks+2;
    put("@drive@\\nested\\child\\one",3);
    assert(!fs.exist("@drive@\\nested\\child\\"));
    put("@drive@\\nested\\child\\two",4);
    assert(fs.exist("@drive@\\nested\\child\\"));
    put("@drive@\\a\\b\\one",3);
    put("@DRIVE@\\A\\B\\TWO",4);
    const auto* direct=fs.exist("@drive@\\a\\b\\");
    const auto* ancestor=fs.exist("@drive@\\a\\");
    assert(direct && direct->vfs==3 && direct->crc==4 && direct->modif==~0u &&
           !direct->ptr && !direct->size_real && !direct->size_compressed);
    assert(ancestor && ancestor->vfs==~0u && ancestor->crc==4);
    fs.remove("@drive@\\a\\");
    fs.m_Flags.bits=FS::flNeedRescan;
    put("@drive@\\a\\b\\three",5);
    assert(fs.rescans==1 && fs.exist("@drive@\\a\\"));
    fs.remove("@drive@\\a\\b\\two");
    put("@DRIVE@\\a\\b\\TWO",7);
    const auto* original=fs.exist("@drive@\\a\\b\\two");
    const auto* key=original->name;
    put("@drive@\\a\\b\\two",1);
    const auto* replaced=fs.exist("@drive@\\a\\b\\two");
    assert(replaced==original && replaced->name==key && replaced->vfs==1 && replaced->modif==16);
    put("@drive@\\a\\other\\",9);
    put("@drive@\\a\\other\\x",2);
    put("@drive@/a/b/forward",2);
    put("@drive@\\a\\b\\four",6);
    fs.file_delete(nullptr,"@drive@\\a\\");
    put("@drive@\\a\\b\\after_delete",7);
    assert(fs.exist("@drive@\\a\\"));
    fs.m_Flags.bits=FS::flReady;
    fs.remove("@drive@\\a\\");
    put("@drive@\\a\\b\\five",8);
    assert(fs.exist("@drive@\\a\\"));
    print(fs);
}
struct Run {
    FS fs;
    size_t probes{};
    double ms{};
    void fill(const std::vector<std::string>& names, bool batchEnabled) {
        FileRegistrationBatch batch;
        comparisons=0;
        auto start=std::chrono::steady_clock::now();
        for (u32 i=0;i<names.size();++i)
            FileRegistrationBatch::Register(fs,fs.m_files,
                {names[i].c_str(),i%73,31*i,17*i,1024+i,333+i,i},batchEnabled ? &batch : nullptr);
        ms=std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-start).count();
        probes=comparisons;
    }
};
int main(int, char** argv) {
    entryKinds();
    nestedTraversal();
    checkedLookup();
    FileRegistrationBatch::BeginIndex();
    overlays();
    assert((report.find(" reused=0 ") == std::string::npos) == (*argv[1]=='1'));
    if (*argv[1]!='1') return 0;
    std::vector<std::string> names;
    for (u32 i=0;i<100000;++i) {
        char path[256];
        sprintf_s(path,"@drive@\\profile\\gamedata\\textures\\group%04u\\material%03u.dds",i/100,i%100);
        names.emplace_back(path);
        if (!(i%13)) names.emplace_back(path); // Last registration wins.
    }
    Run old, fast;
    old.fill(names,false);
    fast.fill(names,true);
    assert(old.fs.m_files.size()==fast.fs.m_files.size());
    auto j=fast.fs.m_files.begin();
    for (auto& f:old.fs.m_files) {
        auto& g=*j++;
        assert(!strcmp(f.name,g.name) && f.vfs==g.vfs && f.crc==g.crc && f.ptr==g.ptr &&
               f.size_real==g.size_real && f.size_compressed==g.size_compressed && f.modif==g.modif);
    }
    fprintf(stderr,"index=%u walks=%u/%u comparisons=%zu/%zu ms=%.3f/%.3f\n",
        old.fs.m_files.size(),old.fs.checks,fast.fs.checks,old.probes,fast.probes,old.ms,fast.ms);
    assert(fast.fs.checks<old.fs.checks/10 && fast.probes<old.probes);
}
"""
