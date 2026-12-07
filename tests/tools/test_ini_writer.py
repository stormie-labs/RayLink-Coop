"""Run the game writer against actual Windows sharing rules and failed opens."""
from pathlib import Path
import subprocess

import pytest

from native_slice import ROOT, build, definition


@pytest.mark.native
def test_writer_sharing_and_failure(module_work: Path) -> None:
    source = ROOT / "engine/src/xrCore/FS_internal.h"
    cpp = module_work / "writer.cpp"
    cpp.write_text(PRELUDE + definition(source, "class CFileWriter : public IWriter") + ";\n" + MAIN,
                   encoding="utf-8")
    exe = build(module_work, "cl /nologo /EHsc /std:c++17 /Od /utf-8 /W3", [cpp], module_work / "writer.exe")
    subprocess.run([str(exe)], cwd=module_work, check=True, timeout=15)


PRELUDE = r"""
#include <windows.h>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <new>
#include <string>
#include <fcntl.h>
#include <share.h>
#include <io.h>
#include <sys/stat.h>
using u32 = unsigned int;
using u8 = unsigned char;
struct IWriter { std::string fName; };
#define R_ASSERT(x) do { if (!(x)) std::abort(); } while (false)
#define R_ASSERT3(x, ...) R_ASSERT(x)
#define Msg(...) ((void)0)
void VerifyPath(const char*) {}
"""
MAIN = r"""
int main()
{
    const char* path = "shared.ltx";
    {
        CFileWriter first(path, true);
        if (!first.valid()) return 1;
        first.w("abc", 3);
        first.flush();
        // A failed open must leave a destructible, invalid writer even in reused storage.
        alignas(CFileWriter) unsigned char bytes[sizeof(CFileWriter)];
        std::memset(bytes, 0xa5, sizeof(bytes));
        auto* denied = new (bytes) CFileWriter(path, true);
        if (denied->valid()) return 2;
        denied->~CFileWriter();
        FILE* reader = _fsopen(path, "rb", _SH_DENYNO);
        if (!reader || std::fgetc(reader) != 'a') return 3;
        std::fclose(reader);
    }
    {
        CFileWriter reopened(path, true);
        if (!reopened.valid() || reopened.tell() != 0) return 4;
    }
    CFileWriter normal(path, false);
    CFileWriter other(path, false);
    if (!normal.valid() || !other.valid()) return 5;
}
"""
