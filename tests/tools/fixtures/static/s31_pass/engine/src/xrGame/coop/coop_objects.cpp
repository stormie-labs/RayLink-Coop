#include "stdafx.h"
#include "coop_mode.h"
#include "coop_net.h"
#ifdef COOP_SERVER_VIEW
#include "coop_server_view.h"
#else
#include "coop_server_view.h"
#endif
#define COOP_TABLE_ROW(name) void name();
#include "coop_table.inl"
#undef COOP_TABLE_ROW
#define COOP_TABLE_ROW(name) {#name, &name},
#include "coop_table.inl"
#undef COOP_TABLE_ROW
// #include "coop_mode.h"
