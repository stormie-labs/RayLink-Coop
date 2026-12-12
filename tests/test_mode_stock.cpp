#include "test_util.h"
#include "srv/coop_dedicated_rules.h"
#include "support/fake_mode.h"

#include <fstream>
#include <initializer_list>
#include <iterator>
#include <string_view>

namespace
{
// The native suite cannot link the stock engine translation units. Check the stock
// call sites and the actual mode overrides at that boundary.
std::string stock_source(const char* path)
{
	const std::string here = __FILE__;
	const auto slash = here.find_last_of("\\/");
	const auto root = slash == std::string::npos ? std::string(".") : here.substr(0, slash);
	std::ifstream file(root + "/../engine/src/" + path, std::ios::binary);
	REQUIRE(file.good());
	return {std::istreambuf_iterator<char>(file), {}};
}

bool contains(std::string_view src, std::string_view code)
{
	return src.find(code) != std::string_view::npos;
}

std::string_view block(std::string_view src, std::string_view start, std::string_view end)
{
	const auto first = src.find(start);
	REQUIRE(first != std::string_view::npos);
	const auto last = src.find(end, first + start.size());
	REQUIRE(last != std::string_view::npos);
	return src.substr(first, last - first);
}

void check_order(std::string_view source, std::initializer_list<std::string_view> steps)
{
	for (const auto step : steps)
	{
		const auto at = source.find(step);
		if (at == std::string_view::npos)
		{
			t::report_failure(__FILE__, __LINE__, std::string("missing or out of order: ") + std::string(step));
			return;
		}
		source.remove_prefix(at + step.size());
	}
}

void check_spawn_routes()
{
	const std::string alife = stock_source("xrGame/alife_simulator_script.cpp");
	const auto item2 = block(alife, "CSE_Abstract* CALifeSimulator__spawn_item2(", "\n}");
	const auto item3 = block(alife, "CSE_Abstract* CALifeSimulator__spawn_item3(", "\n}");
	const auto ammo = block(alife, "CSE_Abstract* CALifeSimulator__spawn_ammo(", "\n}");
	const std::string_view condition = "!object->m_bOnline || coop::mode().online_elsewhere(object->ID))";
	CHECK(contains(item2, std::string("if (") + std::string(condition)));
	CHECK(contains(item3, std::string("if (") + std::string(condition)));
	CHECK(contains(ammo, std::string("if (!object || ") + std::string(condition)));
}

struct StockCase
{
	const char* source;
	const char* mode;
	const char* command_line;
	bool console_boot;
	bool consults_transfer_book;
};

void check_stock_mode(const StockCase& kind)
{
	CHECK_EQ(coop::dedicated::has_key(kind.command_line), kind.console_boot);
	const std::string source = stock_source(kind.source);
	// both co-op modes answer it in their common base (CoopModeBase)
	const bool co = std::string_view(kind.mode).rfind("Coop", 0) == 0;
	if (co)
		CHECK(contains(source, std::string("class ") + kind.mode + " final : public CoopModeBase"));
	const auto mode = co ? block(source, "class CoopModeBase : public ModeWithAnswers", "\n};") :
	                       block(source, std::string("class ") + kind.mode + " final", "\n};");
	const auto answer = block(mode, "bool online_elsewhere(", "\n");
	CHECK(contains(answer,
	    kind.consults_transfer_book ? "return levels::online_at_server(id);" : "return false;"));
	check_spawn_routes();
}
} // namespace

#define STOCK_coop_host "xrGame/coop/hostplay/coop_hostplay_mode.cpp", "CoopHostMode", "-coop_host", false, false
#define STOCK_coop_client "xrGame/coop/hostplay/coop_hostplay_mode.cpp", "CoopClientMode", "-coop_connect", false, false
#define STOCK_world_server "xrGame/coop/srv/coop_srv_mode.cpp", "WorldServerMode", "-coop_dedicated 27960", true, true
#define STOCK_map_server "xrGame/coop/srv/coop_srv_mode.cpp", "MapServerMode", "-coop_mapserver 1 2 27960", false, false
#define STOCK_server_client "xrGame/coop/srv/coop_srv_mode.cpp", "ServerClientMode", "-coop_connect", false, false
#define STOCK_none "xrCoop/coop_mode.h", "NoneMode", "", false, false

#define STOCK_MODE_TEST(kind) TEST(mode_stock_##kind) { check_stock_mode({STOCK_##kind}); }
MODE_CASES(STOCK_MODE_TEST)
#undef STOCK_MODE_TEST

TEST(mode_stock_render_uses_the_flag_set_before_the_session)
{
	const std::string boot = stock_source("xrEngine/x_ray.cpp");
	const auto winmain = block(boot, "int APIENTRY WinMain_impl(", "\n}");
	check_order(winmain, {"coop_headless_read_key(lpCmdLine);", "#ifndef DEDICATED_SERVER", "if (!g_dedicated_server)",
	                         "CreateMutex(", "#else // DEDICATED_SERVER", "g_dedicated_server = true;", "#endif",
	                         "if (!g_dedicated_server)", "logoWindow = CreateDialog("});
	const auto startup = block(boot, "void Startup()", "\n}");
	CHECK(contains(startup, "use_reshade = !g_dedicated_server && EnableManualReShade();"));
	CHECK(!contains(boot, "init_reshade()"));
	// one flag: a server's process sets g_dedicated_server at its key, and every reader asks that flag
	for (const char* path : {"xrEngine/x_ray.cpp", "xrEngine/device.h", "xrEngine/IGame_Persistent.h", "xrEngine/Rain.cpp",
	         "xrEngine/imgui_base.cpp", "xrEngine/xr_object_list.cpp", "Layers/xrRenderDX10/dx10BufferUtils.cpp",
	         "Layers/xrRenderDX10/dx10HW.cpp", "Layers/xrRenderDX10/dx10SH_Texture.cpp", "xrGame/coop/srv/coop_mapserver_stats.cpp"})
	{
		if (contains(stock_source(path), "g_coop_headless"))
			t::report_failure(__FILE__, __LINE__, std::string(path) + " still reads g_coop_headless");
	}
	const std::string device = stock_source("xrEngine/device.cpp");
	CHECK(contains(device, "if (!m_hWnd || g_dedicated_server)"));
	const std::string window = stock_source("xrEngine/Device_Initialize.cpp");
	CHECK(contains(window, "g_dedicated_server ? (WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE) : WS_EX_TOPMOST"));
	const std::string renderer = stock_source("xrEngine/EngineAPI.cpp");
	CHECK(contains(renderer, "if (g_dedicated_server)"));
	const std::string level = stock_source("xrGame/Level.cpp");
	CHECK(contains(level, "if (spawn_antifreeze && g_bootComplete && (!g_dedicated_server || g_actor))"));
}

TEST(mode_stock_manual_reshade_stays_off_for_servers_and_dx12)
{
	const std::string policy = stock_source("Layers/xrRenderDX12/ReShade.h");
	const auto enable = block(policy, "inline bool EnableManualReShade()", "\n}");
	const auto dx12 = block(enable, "#ifdef RAYLINK_DX12", "#else");
	CHECK(contains(dx12, "return false;"));
	CHECK(!contains(dx12, "init_reshade()"));
	CHECK(contains(block(enable, "#else", "#endif"), "return init_reshade();"));

	const std::string device = stock_source("xrEngine/Device_destroy.cpp");
	CHECK(!contains(device, "init_reshade()"));
	const auto reset = block(device, "void CRenderDevice::Reset(", "\n}");
	check_order(reset, {"if (g_dedicated_server)", "return;", "use_reshade = EnableManualReShade();"});
	const auto change = block(device, "bool CRenderDevice::ChangeOutputMonitor(", "\n}");
	check_order(change, {"if (!b_is_Ready || g_dedicated_server)", "return false;", "if (!switched)",
	                       "use_reshade = EnableManualReShade();", "return false;", "use_reshade = EnableManualReShade();"});

	const std::string hw = stock_source("Layers/xrRenderDX10/dx10HW.cpp");
	CHECK(!contains(hw, "init_reshade()"));
	const auto activate = block(hw, "void CHW::OnAppActivate()", "\n}");
	check_order(activate, {"if (m_pSwapChain && !is_windowed)", "if (use_reshade)", "EnableManualReShade();"});
}

// A server's process (world or map server) must start where Windows gives it no display output: a disconnected session, a
// machine without a monitor. Asking the adapter for an output is fatal there, so its WARP device, which takes no adapter and
// no output, is made before CreateD3D (the only caller of the output enumeration), and the mode list it fills reads the
// output only when there is one. The player's game keeps the stock order.
TEST(mode_stock_headless_device_needs_no_display_output)
{
	const std::string hw = stock_source("Layers/xrRenderDX10/dx10HW.cpp");
	const auto create = block(hw, "void CHW::CreateDevice(HWND hwnd, bool move_window)", "\n}");
	check_order(create, {"m_move_window = move_window;", "if (g_dedicated_server)", "CreateHeadless();", "return;",
	                        "CreateD3D();", "R_CHK(m_pAdapter->GetDesc(&Desc));"});
	const auto headless_branch = create.substr(0, create.find("CreateHeadless();"));
	CHECK(!contains(headless_branch, "CreateD3D();"));
	const auto headless = block(hw, "void CHW::CreateHeadless()", "\n}");
	for (const char* display : {"CreateD3D(", "EnumOutputs(", "AcquireDefaultOutput(", "SelectAdapterAndOutput(", "m_pAdapter"})
	{
		if (contains(headless, display))
			t::report_failure(__FILE__, __LINE__, std::string("CHW::CreateHeadless asks for a display: ") + display);
	}
	check_order(headless, {"D3D11CreateDevice(nullptr, D3D_DRIVER_TYPE_WARP,", "fill_vid_mode_list(this);"});
	// the definition is the last mention: the declaration comes first
	const auto definition = hw.rfind("void fill_vid_mode_list(CHW* _hw)");
	REQUIRE(definition != std::string::npos);
	const auto modes = block(std::string_view(hw).substr(definition), "void fill_vid_mode_list(CHW* _hw)", "\n}");
	CHECK(!contains(modes, "VERIFY(_hw->m_pOutput);"));
	check_order(modes, {"coop_render::display_modes(_hw->m_pOutput, DXGI_FORMAT_R8G8B8A8_UNORM)",
	                       "vid_mode_token = xr_alloc<xr_token>(_cnt);", "vid_mode_token[_cnt - 1].name = NULL;"});
	const auto destroy = block(hw, "void CHW::DestroyDevice()", "\n}");
	check_order(destroy, {"if (m_pSwapChain && !is_windowed)", "m_pSwapChain->SetFullscreenState(FALSE, NULL);",
	                         "_RELEASE(m_pSwapChain);", "free_vid_mode_list();"});
	// the player's game: the output stays required, as in stock
	check_order(block(hw, "void CHW::AcquireDefaultOutput()", "\n}"), {"R_CHK(m_pAdapter->EnumOutputs(0, &m_pOutput));"});
}

TEST(mode_stock_coop_pump_joins_before_engine_teardown)
{
	const std::string boot = stock_source("xrEngine/x_ray.cpp");
	const auto winmain = block(boot, "int APIENTRY WinMain_impl(", "\n}");
	check_order(winmain, {"renderdoc_initialize();", "coop_process_configure_sound();", "if (!g_dedicated_server)",
	                         "coop_steam_overlay_start();", "InitSettings();"});
	CHECK(!contains(boot, "coop_steam_pump"));
	check_order(block(boot, "void destroyEngine()", "\n}"), {"coop_steam_overlay_stop();", "Device.Destroy();", "Engine.Destroy();"});
	const std::string steam = stock_source("xrEngine/hostplay/coop_steam_process.cpp");
	check_order(block(steam, "DWORD WINAPI coop_steam_pump(", "\n}"),
	    {"(overlay.run_callbacks)();", "while (WaitForSingleObject(overlay.stop, 100) == WAIT_TIMEOUT);"});
	check_order(block(steam, "void coop_steam_overlay_start()", "\n}"),
	    {"overlay.stop = CreateEventW(", "overlay.pump = CreateThread("});
	check_order(block(steam, "void coop_steam_overlay_stop()", "\n}"),
	    {"if (!overlay.pump)", "SetEvent(overlay.stop);", "WaitForSingleObject(overlay.pump, INFINITE);",
	        "CloseHandle(overlay.pump);", "CloseHandle(overlay.stop);"});
	const std::string project = stock_source("xrEngine/xrEngine.vcxproj");
	CHECK(contains(project, "<ClCompile Include=\"hostplay\\coop_steam_process.cpp\" />"));
}

TEST(mode_stock_world_server_opens_console_before_registering_its_logger)
{
	const std::string boot = stock_source("xrEngine/x_ray.cpp");
	const auto winmain = block(boot, "int APIENTRY WinMain_impl(", "\n}");
	check_order(winmain, {"Debug._initialize(false);", "coop_headless_read_key(lpCmdLine);", "compute_build_id();",
	                         "Core._initialize(\"xray\", coop_process_log_callback(), TRUE,", "renderdoc_initialize();",
	                         "coop_process_configure_sound();"});
	CHECK(!contains(boot, "coop_console::"));
	const std::string server = stock_source("xrEngine/srv/coop_server_process.cpp");
	const auto keys = block(server, "void coop_headless_read_key(", "\n}");
	check_order(keys, {"g_coop_dedicated = !map_server && coop::dedicated::has_key(command_line);",
	                      "g_dedicated_server = true;", "g_svDedicateServerUpdateReate = 30;", "Debug.set_silent_fatal();",
	                      "if (g_coop_dedicated)", "coop_console::open();", "SetProcessInformation"});
	CHECK(contains(server, "return g_coop_dedicated ? coop_console::log_line : nullptr;"));
	check_order(block(server, "void coop_process_configure_sound()", "\n}"),
	    {"if (g_coop_dedicated)", "Core.ParamsData.set(ECoreParams::nosound);"});
	const std::string project = stock_source("xrEngine/xrEngine.vcxproj");
	CHECK(contains(project, "<ClCompile Include=\"srv\\coop_host_console.cpp\" />"));
	CHECK(contains(project, "<ClCompile Include=\"srv\\coop_server_process.cpp\" />"));
	CHECK(!contains(project, "..\\xrGame\\coop\\srv\\coop_host_console"));
}

TEST(mode_stock_map_server_is_headless_without_a_console)
{
	const std::string server = stock_source("xrEngine/srv/coop_server_process.cpp");
	const auto keys = block(server, "void coop_headless_read_key(", "\n}");
	check_order(keys, {"key[] = \"-coop_mapserver\";", "found == command_line || found[-1] == ' '",
	                      "after == ' ' || after == '\\0'", "g_coop_dedicated = !map_server &&",
	                      "if (!map_server && !g_coop_dedicated)", "return;", "g_dedicated_server = true;",
	                      "if (g_coop_dedicated)", "coop_console::open();"});
	CHECK(!contains(keys, "g_coop_headless"));
	check_order(block(server, "void coop_process_configure_sound()", "\n}"),
	    {"if (g_coop_dedicated)", "else if (g_dedicated_server)", "psSoundSilent = true;"});
}

TEST(mode_stock_ai_and_scripts_run_in_windowless_processes)
{
	const char* const simulation_files[] = {
	    "xrGame/Actor.cpp", "xrGame/Actor_Network.cpp", "xrGame/GameObject.cpp", "xrGame/Level.cpp",
	    "xrGame/Level_network.cpp", "xrGame/ai_space.cpp", "xrGame/game_sv_base.cpp",
	};
	for (const char* path : simulation_files)
	{
		const std::string code = stock_source(path);
		if (contains(code, "!g_dedicated_server || g_coop_headless") ||
		    contains(code, "g_dedicated_server && !g_coop_headless"))
			t::report_failure(__FILE__, __LINE__, std::string(path) + " still gates stock simulation");
	}
}
