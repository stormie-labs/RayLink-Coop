"""Transfers borrow both surfaces. Retained texture users still own a reference."""
import re
import subprocess

from native_slice import ROOT, TOKENS, build, declaration, definition, scratch

LAYERS = ROOT / "engine/src/Layers"


def test_transfer_arguments_do_not_acquire_references():
    offenders = []
    for folder in ("xrRender", "xrRenderPC_R4"):
        for path in (LAYERS / folder).glob("*rendertarget*.cpp"):
            code = TOKENS.sub(" ", path.read_text(encoding="utf-8-sig"))
            for call in re.findall(r"\b(?:CopyResource|ResolveSubresource)\s*\([^;]+;", code):
                if re.search(r"\bsurface_get\s*\(", call):
                    offenders.append(path.name)
    assert not offenders, offenders


def test_surface_reference_counts():
    header = LAYERS / "xrRender/SH_Texture.h"
    source = LAYERS / "xrRenderDX10/dx10SH_Texture.cpp"
    names = ("surface_borrow()", "surface_get()")
    methods = "\n".join(declaration(header, "ID3DBaseTexture* " + name) for name in names)
    bodies = "\n".join(definition(source, "ID3DBaseTexture* CTexture::" + name) for name in names)
    with scratch("transfer") as work:
        unit = work / "transfer.cpp"
        unit.write_text(STUB + methods + "\n};\n" + bodies + MAIN, encoding="utf-8")
        exe = build(work, "cl /nologo /EHsc /std:c++17 /W4 /WX", [unit], work / "transfer.exe")
        subprocess.run([exe], cwd=work, check=True, timeout=15)


STUB = r"""
struct ID3DBaseTexture {
    int refs = 1;
    void AddRef() { ++refs; }
};
struct CTexture {
    ID3DBaseTexture ready;
    ID3DBaseTexture* pSurface = nullptr;
    struct { bool bLoadedAsStaging = false; } flags;
    int waits = 0;
    void wait_for_loading() { if (++waits == 1) flags.bLoadedAsStaging = true; }
    void ProcessStaging() { flags.bLoadedAsStaging = false; pSurface = &ready; }
"""

MAIN = r"""
int main() {
    CTexture texture;
    for (int i = 0; i < 1000; ++i)
        if (texture.surface_borrow() != &texture.ready) return 1;
    if (texture.ready.refs != 1 || texture.waits != 1000) return 2;
    ID3DBaseTexture redirected;
    texture.pSurface = &redirected;
    if (texture.surface_borrow() != &redirected || redirected.refs != 1) return 3;
    if (texture.surface_get() != &redirected || redirected.refs != 2) return 4;
    texture.pSurface = nullptr;
    return texture.surface_get() || texture.surface_borrow();
}
"""
