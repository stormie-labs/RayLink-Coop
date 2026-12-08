"""The scope camera uses stable render target aliases through post-processing."""

import re

from conftest import ROOT


def test_post_chain_swaps_only_main_targets():
    source = (ROOT / "engine/src/Layers/xrRenderPC_R4/r4_rendertarget.cpp").read_text(encoding="utf-8")
    assignment = re.search(r"void CRenderTarget::post_chain_begin\(\)\s*\{\s*(?:\/\/[^\n]*\s*)*m_post_chain = ([^;]+);",
                           source).group(1)
    assert re.match(r"this == RImplementation\.TargetMain\s*&&", assignment)
