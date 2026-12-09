"""The INI report must account for aliases without scanning shared roots repeatedly."""
import subprocess

from native_slice import ROOT, build, scratch


def test_reports_visit_shared_sections_once_per_snapshot():
    core = ROOT / "engine/src/xrCore"
    with scratch("ini-live") as work:
        unit = work / "live.cpp"
        unit.write_text(PROBE, encoding="utf-8")
        exe = build(work, "cl /nologo /EHsc /std:c++17 /W4 /WX /O2", [unit], work / "live.exe", [core])
        subprocess.run([exe], cwd=work, check=True, timeout=20)


PROBE = r"""
#include <algorithm>
#include <cassert>
#include <cctype>
#include <mutex>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>
using u64 = unsigned long long;
using xr_string = std::string;
using xrCriticalSection = std::mutex;
using xrCriticalSectionGuard = std::lock_guard<xrCriticalSection>;
template<class T> using xr_vector = std::vector<T>;
template<class T> using xr_unordered_flat_set = std::unordered_set<T>;
template<class K, class V> using xr_unordered_flat_map = std::unordered_map<K,V>;
void toLowerCase(xr_string& s) { for (char& c:s) c=char(std::tolower(static_cast<unsigned char>(c))); }

struct CInifile {
    struct Sect { std::vector<int> Data; };
    struct Root : std::vector<Sect> {
        mutable unsigned scans=0;
        auto begin() const { ++scans; return std::vector<Sect>::begin(); }
    };
    struct LiveRow { xr_string file; unsigned instances=0; u64 sections=0, items=0; };
    const char* m_file_name;
    const Root* root;
    const Root& data() const { return *root; }
    void LiveAdd();
    void LiveRemove();
    static void LiveStats(xr_vector<LiveRow>&,u64&,u64&,u64&,u64&);
};

#include "xr_ini_stats.inl"

int main() {
    CInifile::Root first, second;
    first.resize(2);
    first[0].Data.resize(3);
    second.resize(1);
    second[0].Data.resize(3);
    CInifile a{"MOD",&first}, b{"mod",&first}, c{"other",&first}, d{"",&second};
    a.LiveAdd(); b.LiveAdd(); c.LiveAdd(); d.LiveAdd();
    xr_vector<CInifile::LiveRow> rows;
    u64 instances, sections, items, distinct;
    auto report=[&] { CInifile::LiveStats(rows,instances,sections,items,distinct); };
    report();
    assert(instances==4 && sections==7 && items==12 && distinct==6);
    assert(rows.size()==3 && rows[0].file=="mod" && rows[0].instances==2 && rows[0].items==6);
    assert(rows[1].file=="<from memory>" && rows[2].file=="other");
    assert(first.scans==1 && second.scans==1);
    c.LiveRemove();
    first[1].Data.resize(2);
    report();
    assert(instances==3 && sections==5 && items==13 && distinct==8);
    assert(rows.size()==2 && rows[0].items==10 && first.scans==2);
    a.LiveRemove(); b.LiveRemove(); d.LiveRemove();
    report();
    assert(rows.empty() && !(instances || sections || items || distinct));
}
"""
