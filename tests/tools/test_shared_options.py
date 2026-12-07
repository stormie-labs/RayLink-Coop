"""Read and write shared options through the production INI entry points in separate processes.

A writer pauses after truncating a real fixture file. A reader must wait for its complete
replacement, including case/slash aliases; other filenames must remain independent.
"""
from pathlib import Path
import subprocess

import pytest

from native_slice import ROOT, build, definition


@pytest.fixture(scope="module")
def options_runner(module_work: Path) -> Path:
    core = ROOT / "engine/src/xrCore"
    try:
        access = definition(core, "class OptionsFileAccess") + ";\n"
    except AssertionError as error:
        # The unmodified engine has no guard; keep that baseline executable for RED.
        if "0 file(s)" not in str(error):
            raise
        access = ""
    methods = "\n".join(definition(core, name) for name in (
        "CInifile::CInifile(LPCSTR", "bool CInifile::save_as(LPCSTR",
        "void CInifile::InvalidateCache(LPCSTR"))
    cpp = module_work / "shared_options.cpp"
    cpp.write_text(PRELUDE + "\n#define CreateMutexW tracked_mutex\n"
                   "#define WaitForSingleObject tracked_wait\n" + access
                   + "\n#undef CreateMutexW\n#undef WaitForSingleObject\n"
                   + methods + SCENARIOS, encoding="utf-8")
    return build(module_work, "cl /nologo /EHsc /std:c++17 /Od /utf-8 /W3", [cpp],
                 module_work / "shared_options.exe")


@pytest.mark.parametrize("scenario", [
    "shared", "shared-alias", "shared-save-as", "other-reader", "other-writer", "suffix-reader",
    "cache-refresh", "invalid-writer", "null-writer", "wait-timeout",
])
def test_options_file_access(options_runner: Path, work: Path, scenario: str) -> None:
    run = subprocess.run([str(options_runner), scenario, str(work)],
                         capture_output=True, text=True, timeout=30)
    assert run.returncode == 0, f"{scenario}: {run.stdout}\n{run.stderr}"


PRELUDE = r'''
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#define _EDITOR
#include <windows.h>
#include <algorithm>
#include <atomic>
#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <memory>
#include <mutex>
#include <stdexcept>
#include <string>
#include <unordered_map>
using LPCSTR = const char*;
using u32 = unsigned int;
using xr_string = std::string;
using string_path = char[4096];
using xrCriticalSection = std::mutex;
using xrCriticalSectionGuard = std::lock_guard<std::mutex>;
#define PROF_EVENT(name) ((void)0)
#define R_ASSERT2(value, reason) do { if (!(value)) throw std::runtime_error(reason); } while (false)
#define R_ASSERT(value) R_ASSERT2(value, #value)
void Msg(const char*, ...) {}
void toLowerCase(xr_string& text) {
    for (char& ch : text) ch = static_cast<char>(std::tolower(static_cast<unsigned char>(ch)));
}
void xr_strcpy(char* dst, size_t count, const char* src) { R_ASSERT(strcpy_s(dst, count, src) == 0); }
void xr_strcat(char* dst, size_t count, const char* src) { R_ASSERT(strcat_s(dst, count, src) == 0); }
void expect(bool value, const char* reason) { if (!value) throw std::runtime_error(reason); }
bool dltx_use_cache = true;
bool print_dltx_warnings = false;
std::string role, event_prefix;
HANDLE truncated_event = nullptr, release_event = nullptr, observed_event = nullptr;
HANDLE options_mutex = nullptr;
DWORD mutex_timeout = INFINITE;
HANDLE tracked_mutex(LPSECURITY_ATTRIBUTES security, BOOL owned, LPCWSTR name) {
    const std::wstring isolated = std::wstring(name) + L"."
        + std::wstring(event_prefix.begin(), event_prefix.end());
    options_mutex = ::CreateMutexW(security, owned, isolated.c_str());
    return options_mutex;
}
DWORD tracked_wait(HANDLE handle, DWORD timeout) {
    mutex_timeout = timeout;
    if (role == "wait-timeout") return WAIT_TIMEOUT;
    if (role == "read" && handle == options_mutex) SetEvent(observed_event);
    return ::WaitForSingleObject(handle, timeout);
}
struct IReader { std::string text; };
struct IWriter {
    HANDLE file = INVALID_HANDLE_VALUE;
    bool valid() const { return file != INVALID_HANDLE_VALUE; }
};
struct FileSystem {
    int failure = 0, closes = 0, saves = 0, reads = 0;
    IReader* r_open(const char* path) {
        ++reads;
        if (role == "read") SetEvent(observed_event);
        HANDLE file = CreateFileA(path, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE,
                                  nullptr, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
        if (file == INVALID_HANDLE_VALUE) return nullptr;
        DWORD size = GetFileSize(file, nullptr), count = 0;
        std::string text(size, '\0');
        const BOOL okay = ReadFile(file, text.data(), size, &count, nullptr);
        CloseHandle(file);
        expect(okay && count == size, "fixture read failed");
        expect(size != 0, "Size: reader opened options during truncation");
        return new IReader{std::move(text)};
    }
    void r_close(IReader* reader) { delete reader; }
    IWriter* w_open_ex(const char* path) {
        if (failure == 1) return nullptr;
        if (failure == 2) return new IWriter;
        HANDLE file = CreateFileA(path, GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE,
                                  nullptr, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
        expect(file != INVALID_HANDLE_VALUE, "fixture truncate failed");
        if (role == "paused-writer") {
            SetEvent(truncated_event);
            expect(WaitForSingleObject(release_event, 15000) == WAIT_OBJECT_0, "writer release timed out");
        }
        return new IWriter{file};
    }
    void w_close(IWriter* writer) {
        if (writer->valid()) CloseHandle(writer->file);
        delete writer;
        ++closes;
    }
} FS;
struct Flags {
    int value = 0;
    void zero() { value = 0; }
    void set(int bit, BOOL on) { if (on) value |= bit; else value &= ~bit; }
};
class CInifile {
public:
    struct Root : std::string { using std::string::string; Root(std::string value) : std::string(std::move(value)) {} };
    enum { eSaveAtEnd = 1, eReadOnly = 2 };
    string_path m_file_name{};
    Flags m_flags;
    Root DATA;
    std::shared_ptr<const Root> m_shared;
    std::atomic<const Root*> m_view{&DATA};
    inline static std::unordered_map<xr_string, std::shared_ptr<const Root>> CachedData;
    inline static xrCriticalSection CacheCS;
    CInifile(LPCSTR, BOOL = TRUE, BOOL = TRUE, BOOL = FALSE, u32 = 0);
    bool save_as(LPCSTR = nullptr);
    bool IsValidFileNameForCache() const { return m_file_name[0] != 0; }
    void LiveAdd() {}
    static void InvalidateCache(LPCSTR);
    void Load(IReader* reader, LPCSTR) {
        DATA = Root(reader->text);
        if (dltx_use_cache && IsValidFileNameForCache()) {
            std::string key = m_file_name; toLowerCase(key);
            std::lock_guard<std::mutex> lock(CacheCS);
            auto cached = std::make_shared<const Root>(DATA);
            CachedData.emplace(key, cached);
            m_shared = std::move(cached);
            m_view.store(m_shared.get());
        }
    }
    void save_as(IWriter& writer) {
        ++FS.saves;
        expect(writer.valid(), "save attempted through invalid writer");
        const auto& text = *m_view.load();
        DWORD count = 0;
        expect(WriteFile(writer.file, text.data(), static_cast<DWORD>(text.size()), &count, nullptr)
               && count == text.size(), "fixture write failed");
        FlushFileBuffers(writer.file);
    }
};
'''

SCENARIOS = r'''
const char* initial = "[settings]\nvalue = initial\n";
const char* replacement = "[settings]\nvalue = replacement\nother = intact\n";
HANDLE named_event(const char* suffix, bool create) {
    const std::string name = "Local\\" + event_prefix + suffix;
    HANDLE event = create ? CreateEventA(nullptr, TRUE, FALSE, name.c_str())
                          : OpenEventA(EVENT_MODIFY_STATE | SYNCHRONIZE, FALSE, name.c_str());
    expect(event != nullptr, "fixture event open failed");
    return event;
}
struct Events {
    HANDLE warm = nullptr, refresh = nullptr;
    Events(bool create) {
        truncated_event = named_event("-truncated", create);
        release_event = named_event("-release", create);
        observed_event = named_event("-observed", create);
        warm = named_event("-warm", create);
        refresh = named_event("-refresh", create);
    }
    ~Events() {
        SetEvent(release_event);
        for (HANDLE event : {truncated_event, release_event, observed_event, warm, refresh}) CloseHandle(event);
    }
};
struct Child {
    PROCESS_INFORMATION process{};
    Child(const std::string& child_role, const std::string& path, const std::string& value = "new") {
        char executable[MAX_PATH];
        expect(GetModuleFileNameA(nullptr, executable, MAX_PATH) != 0, "fixture executable path failed");
        std::string command = '"' + std::string(executable) + "\" child " + child_role
            + " \"" + path + "\" " + value + " " + event_prefix;
        STARTUPINFOA startup{}; startup.cb = sizeof(startup);
        startup.dwFlags = STARTF_USESTDHANDLES;
        startup.hStdInput = GetStdHandle(STD_INPUT_HANDLE);
        startup.hStdOutput = GetStdHandle(STD_OUTPUT_HANDLE);
        startup.hStdError = GetStdHandle(STD_ERROR_HANDLE);
        expect(CreateProcessA(nullptr, command.data(), nullptr, nullptr, TRUE, CREATE_NO_WINDOW,
                              nullptr, nullptr, &startup, &process) != FALSE, "fixture child start failed");
    }
    ~Child() {
        if (WaitForSingleObject(process.hProcess, 0) == WAIT_TIMEOUT) {
            TerminateProcess(process.hProcess, 99);
            WaitForSingleObject(process.hProcess, 5000);
        }
        CloseHandle(process.hThread); CloseHandle(process.hProcess);
    }
    void success() {
        expect(WaitForSingleObject(process.hProcess, 5000) == WAIT_OBJECT_0, "child did not finish");
        DWORD code = 99; GetExitCodeProcess(process.hProcess, &code);
        expect(code == 0, "child failed");
    }
};
void put(const std::string& path, const char* text) {
    std::ofstream file(path, std::ios::binary | std::ios::trunc);
    file << text;
    expect(file.good(), "fixture file initialization failed");
}
void read_exact(const std::string& path, const char* expected) {
    CInifile ini(path.c_str());
    expect(*ini.m_view.load() == expected, "reader returned stale or incomplete options");
}
void child(int argc, char** argv) {
    expect(argc == 6, "child arguments");
    role = argv[2];
    const std::string path = argv[3];
    event_prefix = argv[5];
    Events events(false);
    if (role == "read") read_exact(path, !strcmp(argv[4], "initial") ? initial : replacement);
    else if (role == "refresh") {
        read_exact(path, initial);
        SetEvent(events.warm);
        expect(WaitForSingleObject(events.refresh, 10000) == WAIT_OBJECT_0, "refresh timed out");
        read_exact(path, replacement);
    } else {
        CInifile ini(!strcmp(argv[4], "rename") ? nullptr : path.c_str(), FALSE, FALSE);
        ini.DATA = CInifile::Root(replacement);
        expect(ini.save_as(path.c_str()), "save_as rejected valid writer");
    }
}
void race(const std::string& scenario, const std::string& options, const std::string& other) {
    Events events(true);
    Child writer("paused-writer", options, scenario == "shared-save-as" ? "rename" : "new");
    expect(WaitForSingleObject(truncated_event, 5000) == WAIT_OBJECT_0, "writer never truncated");
    expect(std::filesystem::file_size(options) == 0, "writer must pause on an empty real file");
    std::string read_path = options;
    if (scenario == "shared-alias") {
        std::replace(read_path.begin(), read_path.end(), '\\', '/');
        for (char& letter : read_path) letter = static_cast<char>(std::toupper(static_cast<unsigned char>(letter)));
    }
    const bool independent = scenario.find("reader") != std::string::npos || scenario == "other-writer";
    if (independent) read_path = other;
    Child reader(scenario == "other-writer" ? "write" : "read", read_path, independent ? "initial" : "new");
    if (scenario == "other-writer") reader.success();
    else {
        expect(WaitForSingleObject(observed_event, 5000) == WAIT_OBJECT_0, "reader never reached file access");
        if (independent) reader.success();
        else expect(WaitForSingleObject(reader.process.hProcess, 200) == WAIT_TIMEOUT,
                    "reader exited while writer held truncated options");
    }
    SetEvent(release_event);
    writer.success(); reader.success();
    read_exact(options, replacement);
}
int main(int argc, char** argv) {
    try {
        if (argc > 1 && !strcmp(argv[1], "child")) { child(argc, argv); return 0; }
        expect(argc == 3, "scenario and fixture folder required");
        event_prefix = "RayLink-options-test-" + std::to_string(GetCurrentProcessId());
        const std::string scenario = argv[1];
        const auto folder = std::filesystem::path(argv[2]) / "gamedata" / "configs";
        std::filesystem::create_directories(folder);
        const auto options = (folder / "axr_options.ltx").string();
        const auto other = (folder / (scenario == "suffix-reader" ? "axr_options.ltx.bak" : "other.ltx")).string();
        put(options, initial); put(other, initial);
        if (scenario == "cache-refresh") {
            Events events(true);
            Child reader("refresh", options);
            expect(WaitForSingleObject(events.warm, 5000) == WAIT_OBJECT_0, "reader cache not warmed");
            Child writer("write", options); writer.success();
            SetEvent(events.refresh); reader.success();
        } else if (scenario == "wait-timeout") {
            role = "wait-timeout";
            bool rejected = false;
            try { read_exact(options, initial); }
            catch (const std::runtime_error&) { rejected = true; }
            expect(mutex_timeout > 0 && mutex_timeout <= 30000, "mutex wait must be bounded");
            expect(rejected && FS.reads == 0, "mutex timeout must reject access before reading");
        } else if (scenario == "invalid-writer" || scenario == "null-writer") {
            FS.failure = scenario == "null-writer" ? 1 : 2;
            CInifile ini(options.c_str(), FALSE, FALSE);
            expect(!ini.save_as(), "invalid writer must return false");
            expect(FS.saves == 0, "invalid writer must not receive serialized data");
            expect(FS.closes == (FS.failure == 2 ? 1 : 0), "invalid writer must be closed exactly once");
            read_exact(options, initial);
        } else race(scenario, options, other);
        return 0;
    } catch (const std::exception& error) { std::cerr << error.what() << '\n'; return 1; }
}
'''
