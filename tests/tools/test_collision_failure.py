"""Exercise the actual crash dispatch with inert log, dump, UI and exit boundaries."""
import subprocess

from native_slice import ROOT, build, declaration, definition, scratch

SRC = ROOT / "engine/src"
CORE = SRC / "xrCore"
CONSOLE = SRC / "xrEngine"


def test_collision_diagnostics() -> None:
    init = definition(CONSOLE, "void CConsole::Initialize()")
    destroy = definition(CONSOLE, "void CConsole::Destroy()")
    assert init.index("s_console_owner = true") < init.index("Debug.set_crashhandler")
    assert destroy.index("s_console_owner = false") < destroy.index("Commands.clear()")
    source = PROBE.replace("// DISPATCH", "\n".join((
        declaration(CONSOLE, "static thread_local bool s_console_owner"),
        definition(CONSOLE, "static void DumpConsoleVariablesOnCrash()"),
        definition(CORE, "std::recursive_timed_mutex& dbghelp_walk_lock()\n{"),
        definition(CORE, "static void LogStackTraceImpl("),
        definition(CORE, "static void log_crash_header("),
        definition(CORE, "static LONG ReportFailure("),
        definition(CORE, "LONG WINAPI UnhandledFilter(_EXCEPTION_POINTERS* info)"),
        definition(CORE, "[[noreturn]] void worker_failure::Stop("),
    )))
    with scratch("collision_dispatch") as work:
        unit = work / "dispatch.cpp"
        # Synchronize immediately before the actual once gate. Neither consumer
        # can finish the process while the other has yet to reach dispatch.
        report = definition(CORE, "[[noreturn]] inline void Report(unsigned code,")
        assert report.count("std::call_once(") == 1
        source = source.replace("// REPORT", report.replace("std::call_once(", "observed_once("))
        unit.write_text(source, encoding="utf-8")
        exe = build(work, "cl /nologo /std:c++17 /EHsc /O2 /DNOMINMAX", [unit], work / "dispatch.exe", [CORE])
        for caller in ("owner", "worker", "absent", "competing"):
            for cause in ("indices", "tree", "generic", "ordinary", "same_indices", "same_tree"):
                if caller == "competing" and cause not in ("indices", "tree"):
                    continue
                for silent in ("0", "1"):
                    subprocess.run([exe, caller, cause, silent], cwd=work, check=True, timeout=10)


PROBE = r"""
#include <windows.h>
#include <psapi.h>
#include <chrono>
#include <atomic>
#include <mutex>
#include <thread>
#include <string>
#include <cstdio>
#include <cstdarg>
#include <cstdlib>
#define XRCORE_API
#define USE_OWN_MINI_DUMP
#define RAYLINK_ENGINE_VERSION "fixture"
using string256=char[256];
bool shared_str_initialized=true;
bool owner,ordinary,silent,immediate;
int reads,hooks,dumps,nativeStacks,luaStacks,dialogs,commands,flushes;
DWORD expected;
std::string logText;
void check(bool ok) { if (!ok) ExitProcess(90); }
void Msg(const char* fmt,...) {
    char text[1024];
    va_list args;
    va_start(args,fmt);
    vsnprintf(text,sizeof(text),fmt,args);
    va_end(args);
    logText+=text;
}
struct FakeConsole { void Execute(const char* s) { check(!strcmp(s,"dump_cvar")); ++commands; } } console,*Console=&console;
void chain();
struct { auto get_crashhandler() { ++reads; return &chain; } bool silent_fatal() { return silent; } } Debug;
struct xrLogger {
    static void SetImmediateMode(bool value) { immediate=value; }
    static void FlushLog() { ++flushes; }
};
bool competing=false;
std::atomic<unsigned> arrived{}, entered{};
template<class Action>
void observed_once(std::once_flag& flag, Action action) {
    ++arrived;
    if (competing) while (arrived.load()!=2) std::this_thread::yield();
    std::call_once(flag,action);
}
void silent_fatal_begin() { check(entered.fetch_add(1)==0); }
bool no_dialog() { return silent; }
void format_message(char* text,size_t) { check(ordinary); *text=0; }
void describe_code_address(const void*,char* text,size_t) { *text=0; }
void printLuaStack() { ++luaStacks; }
DWORD64 walked;
struct xr_StackWalker {
    void ShowCallstack(HANDLE = GetCurrentThread(), const CONTEXT* frame = nullptr) {
        walked = frame ? frame->Rip : 0;
        ++nativeStacks;
    }
};
namespace os_clipboard { void copy_to_clipboard(const char*) {} }
void save_mini_dump(_EXCEPTION_POINTERS* info) {
    check(info->ExceptionRecord->ExceptionCode==expected && info->ContextRecord->Rip!=0);
    check(info->ExceptionRecord->ExceptionAddress!=nullptr);
    check(walked == info->ContextRecord->Rip);
    ++dumps;
}
[[noreturn]] void finish();
#undef MessageBox
#define MessageBox(...) (++dialogs)
#define ShowCursor(...) ((void)0)
#define ShowWindow(...) ((void)0)
#define DebugBreak() ExitProcess(91)
#define IsDebuggerPresent() false
#define TerminateProcess(...) finish()
#define xr_strcat strcat_s
#include "WorkerFailure.h"
namespace worker_failure {
// REPORT
}
// DISPATCH
void chain() { ++hooks; DumpConsoleVariablesOnCrash(); }
[[noreturn]] void finish() {
    if (competing) check(arrived.load()==2 && entered.load()==1);
    check(immediate && reads==1 && hooks==1 && dumps==1 && nativeStacks==1 && flushes==1);
    check(commands==int(owner) && luaStacks==int(ordinary) && dialogs==int(!silent));
    check((logText.find("trusted worker description")!=std::string::npos)==!ordinary);
    ExitProcess(0);
}
int main(int,char** argv) {
    owner=!strcmp(argv[1],"owner");
    ordinary=!strcmp(argv[2],"ordinary") || !strncmp(argv[2],"same_",5);
    silent=*argv[3]=='1';
    s_console_owner=strcmp(argv[1],"absent")!=0;
    expected=!strcmp(argv[2],"generic") ? 0xE0123456u : !strcmp(argv[2],"ordinary") ? EXCEPTION_ACCESS_VIOLATION : strstr(argv[2],"indices") ? 0xE0524301u : 0xE0524302u;
    auto run=[] {
        if (!ordinary) worker_failure::Stop(expected,"trusted worker description");
        CONTEXT context{};
        RtlCaptureContext(&context);
        EXCEPTION_RECORD record{};
        record.ExceptionCode=expected;
        record.NumberParameters=1;
        record.ExceptionInformation[0]=1; // An unrelated SEH record need not contain a valid pointer.
        record.ExceptionAddress=reinterpret_cast<void*>(context.Rip);
        EXCEPTION_POINTERS info{&record,&context};
        UnhandledFilter(&info);
        finish();
    };
    competing=!strcmp(argv[1],"competing");
    if (competing) {
        std::thread a(run),b(run);
        a.join();
        b.join();
    }
    else if (!strcmp(argv[1],"worker")) std::thread(run).join();
    else run();
    return 92;
}
"""
