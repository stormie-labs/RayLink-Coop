"""Static bump output, wrapper selection and the production package-cache decision."""
from pathlib import Path
import subprocess

from dx12_shader_fixture import CACHE
from native_slice import ROOT, build, scratch

R4 = ROOT / "engine/src/Layers/xrRenderPC_R4"
RULES = ROOT / "gamedata_gamma/shaders/r3"


def test_surface_rules():
    base = "deffer_base_bump.vs"
    wrappers = {
        "deffer_base_bump-hq.vs": base,
        "deffer_base_bump_d.vs": base,
        "deffer_base_bump_d-hq.vs": "deffer_base_bump_d.vs",
        "deffer_base_lmh_bump.vs": base,
        "deffer_base_lmh_bump_d.vs": "deffer_base_bump_d.vs",
        "deffer_base_lmh_bump-hq.vs": "deffer_base_lmh_bump.vs",
        "deffer_base_lmh_bump_d-hq.vs": "deffer_base_lmh_bump_d.vs",
        "deffer_impl_flat.vs": base,
        "deffer_impl_flat_d.vs": base,
    }
    for file in [base, *wrappers]:
        fields = (RULES / (file + ".dx12")).read_text(encoding="ascii").split()
        assert fields[0] == "surface1"
        if file == base:
            # Approved static producer, shared layout and winter consumer (LF digests).
            assert fields[1:] == [
                "55738511a19d48a6d44602ae9868db12da5aeb4ac9d6c54442a9d70537facd08",
                "4d27cb2d9b1e31f4e41969ee2a7a89c65efe764d07795dfe4bd13ed4b2dbcc3f",
                "863a5ad529d244ddc002553bf3c8c75a540440737f70f578da68aeec62683732",
            ]
        else:
            assert fields[2:] == [wrappers[file]]
            assert len(fields[1]) == 64 and int(fields[1], 16)


def test_tree_surface_rules():
    wrappers = {
        "flat_d": "flat", "s_flat_d": "s_flat", "s_bump-hq": "s_bump",
        "bump_d-hq": "bump", "s_bump_d-hq": "s_bump",
    }
    for leaf in ("flat", "s_flat", "bump", "bump-hq", "s_bump"):
        rule = RULES / f"deffer_tree_{leaf}.vs.dx12"
        tag, digest = rule.read_text().split()
        assert tag == "canopy1"
        consumer = ("b1d090416b4757506d5b1aa41c97144be45bf6bb71cfa984a459040aa0b5bfa8"
                    if "flat" in leaf else "863a5ad529d244ddc002553bf3c8c75a540440737f70f578da68aeec62683732")
        assert rule.with_suffix(".dx12.surface").read_text().split() == [
            "surface1", digest, "4d27cb2d9b1e31f4e41969ee2a7a89c65efe764d07795dfe4bd13ed4b2dbcc3f", consumer,
        ]
    for wrapper, leaf in wrappers.items():
        fields = (RULES / f"deffer_tree_{wrapper}.vs.dx12.surface").read_text().split()
        assert fields[0] == "surface1" and len(fields[1]) == 64
        assert fields[2:] == [f"deffer_tree_{leaf}.vs"]


def test_branch_variation_rule():
    fields = (RULES / "deffer_tree_branch_bump_d-hq.vs.dx12.surface").read_text().split()
    assert fields[0] == "branch1" and len(fields) == 6
    assert fields[2] == (RULES / "deffer_tree_bump.vs.dx12").read_text().split()[1]
    assert all(len(value) == 64 and int(value, 16) for value in fields[1:])


def test_surface_link_and_cache():
    code = (R4 / "r4.cpp").read_text(encoding="utf-8-sig").split("HRESULT CRender::shader_compile(", 1)[1]
    selection = code[code.index("string_path folder_name, folder;"):code.index("_result = shader_cache::Read(")]
    # Share the engine slice and cache stubs. The nested rules need a path-keyed reader.
    fixture = CACHE.split("int main()")[0].replace("@SELECTION@", selection)
    unit = fixture[:fixture.index("struct {\n    int opens")] + FILES + fixture[fixture.index("    void update_path"):]
    with scratch("surface_payload") as work:
        source = work / "surface.cpp"
        source.write_text(unit + PROBE, encoding="utf-8")
        exe = build(work, "cl /nologo /std:c++17 /EHsc", [source], work / "surface.exe",
                    [R4], [Path("d3dcompiler.lib")])
        subprocess.run([exe], cwd=work, check=True, timeout=20)


FILES = r'''
#include <map>
#include <d3dcompiler.h>
#include <d3d11shader.h>
struct {
    int lists{};
    std::map<std::string, IReader> entries;
    IReader* r_open(const char*, const char* path) {
        assert(std::string(path).substr(0, 3) == "r3\\");
        const auto it = entries.find(path + 3);
        return it == entries.end() ? nullptr : &it->second;
    }
    void r_close(IReader*&) {}
'''

PROBE = r'''
// DXBC output ReadWriteMask marks components never written. Input bits mark reads.
unsigned mask(const std::string& code, bool vertex, const char* semantic = "TEXCOORD", unsigned index = 7) {
    ID3DBlob* blob{};
    assert(SUCCEEDED(D3DCompile(code.data(), code.size(), nullptr, nullptr, nullptr, "main",
                               vertex ? "vs_5_0" : "ps_5_0", 0, 0, &blob, nullptr)));
    ID3D11ShaderReflection* shader{};
    assert(SUCCEEDED(D3DReflect(blob->GetBufferPointer(), blob->GetBufferSize(),
                                __uuidof(ID3D11ShaderReflection), (void**)&shader)));
    D3D11_SHADER_DESC desc{};
    shader->GetDesc(&desc);
    unsigned used{};
    for (unsigned i = 0; i < (vertex ? desc.OutputParameters : desc.InputParameters); ++i) {
        D3D11_SIGNATURE_PARAMETER_DESC p{};
        if (vertex) shader->GetOutputParameterDesc(i, &p);
        else shader->GetInputParameterDesc(i, &p);
        if (!_stricmp(p.SemanticName, semantic) && p.SemanticIndex == index)
            used = p.Mask & (vertex ? ~p.ReadWriteMask : p.ReadWriteMask);
    }
    shader->Release();
    blob->Release();
    return used;
}

void branch() {
    std::map<std::string, std::string> files;
    const std::string file = "deffer_tree_branch_bump_d-hq.vs";
    const std::string base = "deffer_tree_bump.vs";
    const std::string io = "struct V {float4 p:SV_Position;\n#ifdef USE_TDETAIL\n"
        "float2 unused:TEXCOORD5;\n#endif\nfloat4 sss_extra:SSS_EXTRA;};\n";
    const std::string defines = "#define DETAIL 1\n#define USE_TDETAIL\n";
    const auto source = defines + "#include \"" + base + "\"\n";
    files[base] = io + "uniform float3x4 m_xform;\nfloat hash12(float2 v){return frac(v.x+v.y);}\n"
        "V main(float4 p:POSITION){\n V O;\n O.p=p*DETAIL;\n#ifdef USE_TDETAIL\n"
        "O.unused=p.xy;\n#endif\n\treturn O;\n}";
    const std::string wrapper = "deffer_tree_branch_aref_bump_db-hq.ps";
    const std::string pixel = "deffer_tree_branch_aref_bump-hq.ps";
    files[wrapper] = "#include \"" + pixel + "\"\n";
    files[pixel] = io + "float4 main(V i):SV_Target {return i.sss_extra.z;}";
    files["common_iostructs.h"] = io;
    auto& rule = files[file + ".dx12.surface"];
    rule = "branch1 " + dx12::ShaderDigest(source);
    for (auto path : {base, wrapper, pixel, std::string("common_iostructs.h")})
        rule += " " + dx12::ShaderDigest(files[path]);
    rule += "\r\n";
    files[file] = source;
    for (auto& item : files) FS.entries[item.first].text = item.second;
    auto adapt = [&] { return dx12::SelectShader(FS, "r3\\", "deffer_tree_branch_bump_d-hq", "vs", -1, source).source; };
    auto pixelSource = [&] { return dx12::SelectShader(FS, "r3\\", "deffer_tree_branch_aref_bump_db-hq_2",
                                                      "ps", 2, files[wrapper]).source; };
    const auto fixed = adapt();
    assert(!fixed.empty() && pixelSource() == files[wrapper]);
    name = "deffer_tree_branch_aref_bump_db-hq";
    pTarget = "ps_5_0";
    auto cache = [&](const std::string& data) {
        return native(reinterpret_cast<const DWORD*>(data.data()), UINT(data.size()));
    };
    assert(cache(files[wrapper]).find("shaders_cache\\r4_dx12\\") == 0 && hashed == files[wrapper]);
    name = "deffer_tree_branch_bump_d-hq";
    pTarget = "vs_5_0";
    assert(cache(source).find("shaders_cache\\r4_dx12\\") == 0 && hashed == fixed && FS.lists == 0);
    assert(fixed.find("O.p=p*DETAIL") != fixed.npos && fixed.find("RDrops") == fixed.npos);
    assert(mask(defines + files[base], true, "SSS_EXTRA", 0) == 0);
    assert(mask(files[pixel], false, "SSS_EXTRA", 0) == 4);
    assert(mask(fixed, true, "SSS_EXTRA", 0) == 4);
    assert(mask(defines + files[base], true, "TEXCOORD", 5) != 0);
    assert(mask("#define USE_R2_STATIC_SUN\n" + fixed, true, "TEXCOORD", 5) == 0);
    assert(dx12::SelectShader(FS, "r3\\", name, "vs", -1, source + " ").source.empty());
    for (auto path : {file, base, wrapper, pixel, std::string("common_iostructs.h"), file + ".dx12.surface"}) {
        FS.entries[path].text += "!";
        assert(adapt().empty() && pixelSource().empty());
        FS.entries[path].text.pop_back();
    }
    for (auto path : {file + ".dx12", wrapper + ".dx12"}) {
        for (auto conflict : {"", "\n", "unknown"}) {
            FS.entries[path].text = conflict;
            assert(adapt().empty() && pixelSource().empty());
        }
        FS.entries.erase(path);
    }
    FS.entries.clear();
}

void trees() {
    using dx12::ShaderDigest;
    std::map<std::string, std::string> files;
    auto read = [&](const std::string& path) { return files[path]; };
    const std::string io = "struct v_tree {float4 p:POSITION;};\n"
        "struct V {float4 p:SV_Position; float4 RDrops:TEXCOORD7;};\n";
    files["common_iostructs.h"] = io;
    for (std::string leaf : {"flat", "s_flat", "bump", "s_bump", "bump-hq"}) {
        const auto file = "deffer_tree_" + leaf + ".vs";
        const std::string ps = leaf.find("flat") == leaf.npos ? "deffer_base_bump.ps" : "deffer_base_flat.ps";
        const std::string out = leaf == "flat" ? "o" : "O";
        const auto source = io + "uniform float3x4 m_xform,m_xform_v;\n"
            "uniform float4 c_scale,c_bias; uniform float2 c_sun;\n"
            "V main(v_tree I) {\n V " + out + ";\n " + out + ".p=I.p+c_scale;\n\treturn " + out + ";\n}";
        files[file] = source;
        files[ps] = "winter " + ps;
        files[file + ".dx12"] = "canopy1 " + ShaderDigest(source);
        files[file + ".dx12.surface"] = "surface1 " + ShaderDigest(source) + " " +
            ShaderDigest(io) + " " + ShaderDigest(files[ps]) + "\r\n";
        auto adapt = [&](bool canopy) { return dx12::AdaptVertexShader(file, source, read, canopy); };
        const auto fixed = adapt(false);
        assert(!fixed.empty() && fixed.find(out + ".RDrops = 0;") != fixed.npos);
        assert(mask(fixed, true) == 15);
        assert(adapt(true) == dx12::AdaptCanopy(fixed) && mask(adapt(true), true) == 15);
        if (leaf == "flat") {
            const auto wrapper = "deffer_tree_flat_d.vs";
            const auto define = std::string("#define DETAIL\n");
            const auto body = define + "#include \"" + file + "\"";
            files[std::string(wrapper) + ".dx12.surface"] = "surface1 " + ShaderDigest(body) + " " + file;
            for (bool canopy : {false, true})
                assert(dx12::AdaptVertexShader(wrapper, body, read, canopy) == define + fixed);
            for (auto& item : files) FS.entries[item.first].text = item.second;
            auto select = [&] { return dx12::SelectShader(FS, "r3\\", "deffer_tree_flat_d", "vs", -1, body); };
            const auto primary = std::string(wrapper) + ".dx12";
            FS.entries.erase(primary);
            assert(select().source == define + fixed);
            FS.entries[primary].text = "";
            assert(select().source.empty() && select().rule == primary);
            FS.entries.clear();
            files[file] += "!";
            assert(dx12::AdaptVertexShader(wrapper, body, read, true).empty());
            files[file] = source;
        }
        files[ps] += "!";
        assert(adapt(false).empty() && adapt(true) == dx12::AdaptCanopy(source));
        files[ps].pop_back();
        files[file + ".dx12"] += "!";
        assert(adapt(false).empty() && adapt(true).empty());
    }
}

int main() {
    branch();
    trees();
    using dx12::ShaderDigest;
    const std::string io = "struct v2p_bumped { float4 p:SV_Position; float4 RDrops:TEXCOORD7; };\n";
    const std::string ps = io + "float4 main(v2p_bumped i):SV_Target {return i.RDrops;}";
    const std::string base = "deffer_base_bump.vs";
    const std::string body = io + "v2p_bumped main(float4 p:POSITION){\n\tv2p_bumped O;\n"
                                  "\tO.p=p;\n\treturn\tO;\n}\n";
    const std::string inner = "deffer_base_bump_d.vs", middle = "deffer_base_lmh_bump_d.vs";
    const std::string outer = "deffer_base_lmh_bump_d-hq.vs";
    const std::string source = "#define P 1\r\n#include \"" + middle + "\"\r\n";
    auto& files = FS.entries;
    files["common_iostructs.h"].text = io;
    files["deffer_base_bump.ps"].text = ps;
    files[base].text = body;
    files[inner].text = "#define D 1\n#include\t\"" + base + "\"\n\n";
    files[middle].text = "#define L 1\n#include \"" + inner + "\"\n";
    files[outer].text = source;
    auto rule = [&](std::string file, std::string next) {
        files[file + ".dx12"].text = "surface1 " + ShaderDigest(files[file].text) + " " + next + "\r\n";
    };
    rule(outer, middle);
    rule(middle, inner);
    rule(inner, base);
    rule(base, ShaderDigest(io) + " " + ShaderDigest(ps));
    auto select = [&](const char* n, const std::string& s) {
        return dx12::SelectShader(FS, "r3\\", n, "vs", -1, s).source;
    };
    // A shared hull shader is also used by the shadow pass. Both stages must
    // agree on the material payload, including when either source is stale.
    {
        const std::string hs = "\touput.tcdh\t= ip[i].tcdh;\r\n";
        const std::string ds = "\toutput.tcdh\t    = bp[0].tcdh*w + bp[1].tcdh*v + bp[2].tcdh*u;\n";
        files["dx11\\tess.hs"].text = hs;
        files["dx11\\tess.ds"].text = ds;
        files["tess.dx12"].text = "tess_surface1 " + ShaderDigest(hs) + " " + ShaderDigest(ds) +
            " " + ShaderDigest(io) + " " + ShaderDigest(ps) + "\r\n";
        auto hull = [&] { return dx12::SelectShader(FS, "r3\\", "DX11\\tess(TESS_PN,)", "hs", -1, hs); };
        auto domain = [&] { return dx12::SelectShader(FS, "r3\\", "dx11\\tess(TESS_HM,USE_TDETAIL,)", "ds", 2, ds); };
        if (hull().source.empty() || domain().source.empty()) {
            fprintf(stderr, "missing tessellation payload\n");
            return 9;
        }
        assert(hull().rule == "tess.dx12" && domain().rule == hull().rule);
        assert(hull().source.find("ouput.RDrops = ip[i].RDrops;") != std::string::npos);
        assert(domain().source.find("bp[0].RDrops*w + bp[1].RDrops*v + bp[2].RDrops*u") != std::string::npos);
        assert(dx12::SelectShader(FS,"r3\\","DX11\\tess_shadow(TESS_PN,)","ds",-1,ds).source.empty());
        assert(dx12::SelectShader(FS,"r3\\","DX11\\tess","ds",-1,ds+"!").source.empty());
        for (const char* path : {"dx11\\tess.hs","dx11\\tess.ds","common_iostructs.h",
                                 "deffer_base_bump.ps","deffer_base_bump.vs","deffer_base_bump.vs.dx12","tess.dx12"}) {
            files[path].text += "!";
            assert(hull().source.empty() && domain().source.empty());
            files[path].text.pop_back();
        }
        files.erase("tess.dx12");
        assert(hull().rule.empty() && domain().rule.empty());
    }
    const auto fixed = select("deffer_base_bump", body);
    auto expected = body;
    expected.insert(expected.find("\treturn\tO;"), "\tO.RDrops = 0;\n");
    assert(fixed == expected);
    assert(mask(body, true) == 0 && mask(ps, false) == 15 && mask(fixed, true) == 15);
    const auto expanded = select("deffer_base_lmh_bump_d-hq(options)", source);
    assert(expanded == "#define P 1\r\n#define L 1\n#define D 1\n" + fixed);
    assert(mask(expanded, true) == 15);
    assert(select("deffer_model_bump", body).empty());
    files["deffer_model_bump.vs.dx12"] = files[base + ".dx12"];
    assert(select("deffer_model_bump", body).empty());
    name = "deffer_base_lmh_bump_d-hq";
    pTarget = "vs_5_0";
    const auto* data = reinterpret_cast<const DWORD*>(source.data());
    assert(native(data, UINT(source.size())).find("shaders_cache\\r4_dx12\\") == 0);
    assert(hashed == expanded && FS.lists == 0);
    const std::string package = "r3\\objects\\r4\\deffer_base_lmh_bump_d-hq.vs\\package";
    assert(legacy(data, UINT(source.size())) == package);
    assert(select(name, source + " ").empty());
    assert(!select(name, "#define P 1\n#include \"" + middle + "\"\n").empty());
    for (auto file : {base, inner, middle, base + ".dx12", inner + ".dx12", middle + ".dx12",
                      std::string("common_iostructs.h"), std::string("deffer_base_bump.ps")}) {
        auto& value = files[file].text;
        const auto saved = value;
        value += "!";
        assert(native(data, UINT(source.size())) == package);
        value.clear();
        assert(native(data, UINT(source.size())) == package);
        value = saved;
    }
    rule(middle, "../" + inner);
    assert(select(name, source).empty());
    rule(middle, base);
    assert(select(name, source).empty());
    files[middle].text = "#include \"" + inner + "\"\n#error unexpected";
    rule(middle, inner);
    assert(select(name, source).empty());
    files[base].text = fixed;
    rule(base, ShaderDigest(io) + " " + ShaderDigest(ps));
    assert(select("deffer_base_bump", fixed).empty());
}
'''
