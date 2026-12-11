"""DX12 frames wait for room in the display queue at their start, before input and game logic.

Without the frame latency waitable object the CPU learns that the queue is full only inside Present, after it sampled
input and simulated the next frame, so that frame shows older input. Kenzu's renderer creates the swap chain with
DXGI_SWAP_CHAIN_FLAG_FRAME_LATENCY_WAITABLE_OBJECT and waits on it at the frame start. Ours does the same on all three
chains (plain, Streamline proxy, FSR frame generation proxy), and no wait can stall the game: each is bounded, repeated
timeouts pause the waits, a failed wait ends them. The WARP device test (test_dx12_contract) creates real chains with
the object and without it (r4_frame_latency 0), resizes them and waits between Presents; these checks keep the wiring."""
import re

from native_slice import ROOT, TOKENS, definition

SRC = ROOT / "engine/src"
DX12 = SRC / "Layers/xrRenderDX12"
LATENCY = DX12 / "FrameLatency.h"


def code(where, signature):
    return TOKENS.sub(lambda m: " " if m.group().startswith(("//", "/*")) else m.group(), definition(where, signature))


def test_every_swap_chain_gets_the_object_and_keeps_it_through_resizes():
    create = code(DX12 / "Device.cpp", "HRESULT CreateSwapChain(")
    assert create.index("latency::Detach()") < create.index("desc.Flags |= latency::Flag()")
    assert create.index("desc.Flags |= latency::Flag()") < create.index("RayLinkNv::CreateSwapChain")
    nv = create[create.index("RayLinkNv::CreateSwapChain"):create.index("RayLinkFsr::CreateSwapChain")]
    assert "nv != S_FALSE) waitable(false)" in nv, "the Streamline chain is not attached"
    fsr = create[create.index("RayLinkFsr::CreateSwapChain"):create.index("#endif", create.index("RayLinkFsr"))]
    assert "waitable(true)" in fsr, "the FSR proxy's own object must be duplicated, it never closes it for us"
    plain = create[create.rindex("CreateSwapChainForHwnd"):]
    assert "waitable(false)" in plain
    # a system that refuses the flag still gets a chain, limited inside Present as before
    assert create.count("CreateSwapChainForHwnd") == 2 and "&= ~UINT(DXGI_SWAP_CHAIN_FLAG_FRAME_LATENCY_WAITABLE_OBJECT)" in create
    # ResizeBuffers cannot add or remove the flag: every DX12 resize passes the creation flags
    coop = SRC / "Layers/xrRender/coop"
    for name in ("device_output.h", "device_output_chain.h", "device_output_hdr.h"):
        for line in (coop / name).read_text(encoding="utf-8").splitlines():
            if "ResizeBuffers(" in line and "resize_back_buffers" not in line:
                assert line.rstrip().endswith(("cd.Flags));", "cd.Flags);", "flags);")), (name, line)
    # the helper with its own flags serves DX11 only
    assert not dx12_lines(SRC / "Layers/xrRenderDX10/dx10HW.cpp", "resize_back_buffers(")
    assert not dx12_lines(SRC / "Layers/xrRenderDX10/dx10HW.cpp", "ResizeBuffers(")


def dx12_lines(path, needle):
    """Lines containing needle that a RAYLINK_DX12 build may compile, by the conditionals around them."""
    stack, found = [], []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        head = line.strip()
        if head.startswith("#if"):
            stack.append({"#ifdef RAYLINK_DX12": True, "#ifndef RAYLINK_DX12": False}.get(head.split("//")[0].strip()))
        elif head.startswith("#elif") and stack:
            # the DX12 renderer is built on the DX11 configuration, never the DX10 one
            stack[-1] = False if "USE_DX10" in head else None
        elif head.startswith("#else") and stack:
            stack[-1] = None if stack[-1] is None else not stack[-1]
        elif head.startswith("#endif") and stack:
            stack.pop()
        elif needle in line and False not in stack:
            found.append(line.strip())
    return found


def test_the_wait_is_bounded_and_counts_only_presents_that_entered_the_queue():
    text = LATENCY.read_text(encoding="utf-8")
    wait = code(LATENCY, "inline Outcome Wait()")
    assert "WaitForSingleObjectEx(state.handle, kTimeoutMs, FALSE)" in wait and "INFINITE" not in text
    assert re.search(r"constexpr DWORD kTimeoutMs = (\d+);", text) and int(re.search(r"kTimeoutMs = (\d+)", text).group(1)) <= 250
    assert wait.index("state.owed = false") < wait.index("WaitForSingleObjectEx"), "one wait per Present"
    assert "state.paused = kPause" in wait and "state.failed = true" in wait
    present = code(DX12 / "Device.cpp", "HRESULT Present(IDXGISwapChain1* chain, UINT interval, UINT flags)")
    assert "if (status == S_OK && !(flags & DXGI_PRESENT_TEST)) latency::Presented();" in present
    attach = code(LATENCY, "inline HRESULT Attach(IDXGISwapChain1* chain, bool borrowed)")
    assert "SetMaximumFrameLatency(limit)" in attach and "DuplicateHandle" in attach
    shutdown = code(DX12 / "Device.cpp", "HRESULT Shutdown()")
    assert shutdown.index("latency::Detach()") < shutdown.index("if (!gpu)")


def test_the_engine_waits_at_the_frame_start_and_dx11_does_nothing():
    device = (SRC / "xrEngine/device.cpp").read_text(encoding="utf-8")
    hook = "\tframe_latency::Wait(); // coop: the display queue has room before input and game logic (DX12)\n"
    assert device.count("frame_latency::Wait()") == 1 and hook in device
    on_idle = device[device.index("void CRenderDevice::on_idle()"):]
    assert on_idle.index("frame_latency::Wait()") < on_idle.index("const u32 FrameStartTime")
    assert '#include "coop/frame_latency.h" // coop:' in device
    engine = (SRC / "xrEngine/coop/frame_latency.h").read_text(encoding="utf-8")
    dx11 = engine[engine.index("#else", engine.index("namespace frame_latency")):]
    assert "inline void Wait() {}" in dx11
    console = (SRC / "Layers/RayLinkFsr/Console.h").read_text(encoding="utf-8")
    assert 'CMD4(CCC_Integer, "r4_frame_latency", &dx12::latency::frames, 0, 3);' in console
