#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <assert.h>
#include <stdio.h>
#include <string.h>
#include "xr_alloc.h"

// The allocator acquires the reservation through the function supplied by LuaJIT.
typedef long (*Reserve)(HANDLE, void**, ULONG, size_t*, ULONG, ULONG);
static long reserve(HANDLE h, void** addr, ULONG bits, size_t* size, ULONG flags, ULONG protection)
{
	assert(flags == MEM_RESERVE);
	*addr = VirtualAlloc(NULL, *size, flags, protection);
	return *addr ? 0 : -1;
}
Reserve ntavm = reserve;
static unsigned lines;
static char last_line[512];

static void capture(const char* line)
{
	++lines;
	snprintf(last_line, sizeof(last_line), "%s", line);
}

int main(void)
{
	const size_t chunk = 64 * 1024;
	void* blocks[8];
	XR_ARENA_STATS st;
	XR_SET_LOG(capture);
	XR_STATS(&st);
	assert(st.chunks == 0 && st.used_chunks == 0 && st.free_chunks == 0 && st.longest_free == 0);
	XR_INIT();
	XR_STATS(&st);
	assert(st.chunks == 8 && st.chunk_kb == 64 && st.free_chunks == 8 && st.longest_free == 8);
	for (int i = 0; i < 8; ++i)
	{
		blocks[i] = XR_MMAP(chunk);
		assert(blocks[i] != (void*)-1);
	}
	XR_STATS(&st);
	assert(st.used_chunks == 8 && st.free_chunks == 0 && st.longest_free == 0);
	// Two isolated holes and a two-chunk run at the end cannot satisfy a three-chunk request.
	XR_DESTROY(blocks[1], chunk);
	XR_DESTROY(blocks[4], chunk);
	XR_DESTROY(blocks[6], 2 * chunk);
	assert(lines == 0);
	for (unsigned n = 1; n <= 2 * XR_ARENA_LOG_EVERY + 1; ++n)
	{
		assert(XR_MMAP(3 * chunk - 1) == (void*)-1);
		assert(lines == 1 + n / XR_ARENA_LOG_EVERY);
		XR_STATS(&st);
		assert(st.failures == n && st.last_failed_bytes == 3 * chunk - 1);
		assert(st.used_chunks == 4 && st.free_chunks == 4 && st.longest_free == 2);
	}
	if (strstr(last_line, "! [lua] arena: no free run for 196607 bytes (3 chunks)") != last_line)
	{
		fprintf(stderr, "expected the exact failed request size, got: %s\n", last_line);
		return 1;
	}
	assert(strstr(last_line, "4 of 8 chunks used, 4 free, the longest free run 2 chunks"));
	assert(!strchr(last_line, '\n'));
	assert(XR_MMAP(2 * chunk) == blocks[6]);
	XR_STATS(&st);
	assert(st.used_chunks == 6 && st.free_chunks == 2 && st.longest_free == 1);
	return 0;
}
