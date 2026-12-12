"""A graphics pipeline the driver refuses skips its draws instead of ending the game (engine/src/Layers/xrRenderDX12).

G.A.M.M.A. on DX12: CreateGraphicsPipelineState returned E_INVALIDARG for one static-mesh G-buffer state, the failure
went into the context's sticky fault and dxRenderDeviceRender::End stopped the game. The refused key is now kept with an
empty pipeline (no retry every frame), its description and shader bytes are written once, and the draws that need it are
skipped; every other draw of the frame goes on. This reads the code (comments cut out) and proves that path.
"""
from native_slice import ROOT, TOKENS, definition

SCENE = ROOT / "engine/src/Layers/xrRenderDX12/Scene"


def code(where, signature):
    return TOKENS.sub(lambda m: " " if m.group().startswith(("//", "/*")) else m.group(), definition(where, signature))


def test_a_refused_pipeline_is_kept_empty_and_reported_once():
    body = code(SCENE / "Material.cpp", "HRESULT Context::State::PreparePipeline(")
    refused = body.find("ReportGraphicsFailure")
    assert refused >= 0, "the refused description is no longer reported"
    after = body[refused:]
    assert "material.graphics.emplace(key, nullptr)" in after, "the refused key is not kept: it is created again every draw"
    before_keep = after.split("material.graphics.emplace(key, nullptr)")[0]
    assert "if (hr != E_INVALIDARG) return Trace(hr" in before_keep, \
        "a refused description still faults the context, or a lost device no longer does"
    assert "if (!cached->second)" in body and "return kSkipDraw" in body, "a kept refusal does not skip its draw"


def test_the_skip_reaches_the_draw_calls_and_faults_nothing():
    graphics = code(SCENE / "Material.cpp", "HRESULT Context::State::Graphics(")
    assert "== kSkipDraw" in graphics and "prepared.pipeline = nullptr" in graphics, \
        "Graphics() does not pass the skip on or keeps the last pipeline as prepared"
    prepare = code(SCENE / "Material.cpp", "HRESULT Context::State::Prepare(")
    assert "== kSkipDraw" in prepare, "Prepare() binds a material whose pipeline was refused"
    for name, signature in (("Draw", "void Context::Draw("), ("DrawIndexed", "void Context::DrawIndexed(")):
        body = code(SCENE / "Context.cpp", signature)
        check = body.find("kSkipDraw")
        draw = body.find("->Draw")
        assert 0 <= check < draw, f"{name} records the draw of a refused pipeline"


def test_our_own_malformed_description_is_no_driver_refusal():
    lookup = code(ROOT / "engine/src/Layers/xrRenderDX12/Native/Pipelines.cpp", "HRESULT Lookup(")
    rejected = lookup.split("if (!Key(hash, desc))", 1)[1].split("}", 2)
    rejection = rejected[0] + rejected[1]
    assert "E_INVALIDARG" not in rejection and "ERROR_INVALID_DATA" in rejection, \
        "our key check answers like a driver's refusal: its draws would be skipped instead of ending the frame"
