// The game's declaration reader sees the same three files in both scenarios, in reverse directory order.
#include "coop_protocol.h"
#include "coop_text.h"

#include <algorithm>
#include <cstdarg>
#include <cstdio>
#include <map>

using namespace coop;
using u32 = uint32_t;

void Msg(const char* format, ...)
{
	va_list args;
	va_start(args, format);
	std::vprintf(format, args);
	va_end(args);
	std::puts("");
}

struct IReader
{
	std::string data;
	size_t length() const { return data.size(); }
	const void* pointer() const { return data.data(); }
};

enum { FS_ListFiles = 1, FS_RootOnly = 2 };
struct ConfigDirectory
{
	std::vector<const char*> names = {"coop_content_c.ltx", "coop_content_b.ltx", "coop_content_a.ltx"};
	std::map<std::string, IReader> files;
	auto* file_list_open(const char*, int) { return &names; }
	void file_list_close(std::vector<const char*>*) {}
	IReader* r_open(const char*, const char* file) { return &files.at(file); }
	void r_close(IReader*) {}
} FS;

#include "content_manager.inc"

int main(int argc, char** argv)
{
	const bool local = std::string(argv[argc - 1]) == "local";
	if (argc == 3)
	{
		RejectMsg reject;
		reject.reason = RejectReason::ContentMismatch;
		(local ? reject.rules.local : reject.rules.check).push_back("file");
		log_reject(reject, {});
		return 0;
	}

	const std::string section = local ? "[local]\n" : "[check]\n";
	const std::string other = local ? "[check]\n" : "[local]\n";
	std::string first = section;
	for (size_t i = 0; i < 896; ++i)
		first += "file_" + std::to_string(i) + "\n";
	FS.files["coop_content_a.ltx"].data = first;
	FS.files["coop_content_b.ltx"].data = section + "too_many\n" + other + "from_skipped\nscripts/\n";
	FS.files["coop_content_c.ltx"].data = section + "file_0\n" + other + "from_accepted\n";

	ContentRules rules;
	const auto names = read_content_declarations(rules);
	std::printf("accepted:");
	for (const auto& name : names)
		std::printf(" %s", name.c_str());
	std::printf("\nrules: %zu %zu\n", (local ? rules.local : rules.check).size(), (local ? rules.check : rules.local).size());
}
