#include "test_util.h"

TEST(log_stem_reads_any_drive)
{
	CHECK_EQ(log_keep::stem_of("C:\\Users\\a\\logs\\xray_bob.log"), std::string("xray_bob"));
	CHECK_EQ(log_keep::folder_of("D:/x/logs/xray_bob.log"), std::string("D:/x/logs/"));
}
