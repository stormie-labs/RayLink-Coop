"""The gamma ramp is set only on an output the swap chain really reports (engine/src/Layers/xrRender/xr_effgamma.cpp).

GetContainingOutput fails while the window is on no output (a remote desktop session, a display being reconfigured, a
minimised window), and a release build's CHK_DX does not look at the HRESULT: the stock code then reads through an unset
pointer (an access violation in CGammaControl::Update at the end of a frame, seen on a stand client). This reads the code
(comments cut out) and proves the lookup's result is checked before the output is used.
"""
import re

from native_slice import ROOT, TOKENS, definition

GAMMA = ROOT / "engine/src/Layers/xrRender/xr_effgamma.cpp"


def test_the_output_is_used_only_when_the_swap_chain_reported_one():
    body = TOKENS.sub(lambda m: " " if m.group().startswith(("//", "/*")) else m.group(),
                      definition(GAMMA, "void CGammaControl::Update("))
    assert "CHK_DX(HW.m_pSwapChain->GetContainingOutput" not in body, "the lookup's HRESULT is dropped in a release build"
    lookup = re.search(r"GetContainingOutput\(&pOutput\)", body)
    use = re.search(r"pOutput->", body)
    assert lookup and use
    guard = body[:use.start()]
    assert re.search(r"SUCCEEDED\(HW\.m_pSwapChain->GetContainingOutput\(&pOutput\)\)\s*&&\s*pOutput", guard) or (
        re.search(r"FAILED\(HW\.m_pSwapChain->GetContainingOutput", guard)), "no check of the lookup before use"
