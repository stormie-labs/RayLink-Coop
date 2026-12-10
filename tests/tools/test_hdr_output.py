"""Exercise the same DXGI negotiation used at startup and on reset."""
import subprocess

from native_slice import ROOT, build, scratch


def test_hdr_output():
    with scratch("hdr-output") as work:
        exe = build(work, "cl /nologo /EHsc /std:c++17 /W4 /WX",
                    [ROOT / "tests/tools/hdr_output.cpp"], work / "hdr.exe", [], [])
        subprocess.run([exe], cwd=work, check=True, timeout=60)


def test_output_before_views_and_scene():
    from native_slice import definition

    layers = ROOT / "engine/src/Layers"
    hw = layers / "xrRenderDX10/dx10HW.cpp"
    renderer = layers / "xrRenderPC_R4/r4.cpp"
    for method, hook in (("CreateDevice", "configure_output"), ("Reset", "resize_output")):
        body = definition(hw, f"void CHW::{method}(")
        assert body.index(f"coop_render::{hook}(*this);") < body.index("UpdateViews();")
    for method in ("create", "reset_end"):
        body = definition(renderer, f"void CRender::{method}(")
        assert body.index("o.dx11_hdr10 = coop_render::hdr10_active(HW)") < body.index("RayLinkFsr::Allocate()")
        assert "ps_r4_hdr10_on" not in body
