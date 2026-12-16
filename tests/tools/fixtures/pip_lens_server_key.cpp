// The start of a server's process (xrEngine/srv/coop_server_process.cpp coop_headless_read_key, pasted where ACTUAL_HEADLESS_KEY
// stands) for tests/tools/test_pip_lens_chain.py: its command line decides whether the process draws frames
// (g_dedicated_server, read by CRenderDevice::Begin). The process's power throttling is left alone.
#define NOMINMAX
#include <windows.h>

#include "xrCoop/srv/coop_dedicated_rules.h"

extern bool g_dedicated_server;
bool g_coop_dedicated = false;
int g_svDedicateServerUpdateReate = 0;

struct
{
	void set_silent_fatal() {}
} Debug;

namespace coop_console
{
void open() {}
}

#define GetProcAddress(module, name) ((FARPROC) nullptr)

// ACTUAL_HEADLESS_KEY
