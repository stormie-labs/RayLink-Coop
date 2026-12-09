#include <windows.h>
#include <d3dcompiler.h>
#include <d3d11shader.h>
#include <wrl/client.h>
#include <filesystem>
#include <fstream>
#include <map>
#include <cstdio>
#include <cstdlib>
#include <vector>
#include "ShaderAdapter.h"

using Microsoft::WRL::ComPtr;
using Shader = ComPtr<ID3D11ShaderReflection>;
using Param = D3D11_SIGNATURE_PARAMETER_DESC;
namespace fs = std::filesystem;
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "line %d: %s\n", __LINE__, #x); exit(1); } } while (0)

struct File {
    std::string text;
    size_t length() const { return text.size(); }
    const char* pointer() const { return text.data(); }
};

struct Sources : ID3DInclude {
    fs::path loose, stock, rules;
    std::map<std::string, File> files;

    File* r_open(const char*, const char* name) {
        if (auto i = files.find(name); i != files.end()) return &i->second;
        CHECK(!fs::path(name).has_root_path() && !strstr(name, ".."));
        const auto root = strstr(name, ".dx12") ? rules : fs::exists(loose / name) ? loose : stock;
        std::ifstream input(root / name, std::ios::binary);
        if (!input) return nullptr;
        auto& f = files[name];
        f.text.assign(std::istreambuf_iterator<char>(input), {});
        return &f;
    }
    void r_close(File*&) {}
    HRESULT STDMETHODCALLTYPE Open(D3D_INCLUDE_TYPE, LPCSTR name, LPCVOID, LPCVOID* data, UINT* size) override {
        auto* file = r_open("", name);
        if (!file) return E_FAIL;
        *data = file->pointer();
        *size = UINT(file->length());
        return S_OK;
    }
    HRESULT STDMETHODCALLTYPE Close(LPCVOID) override { return S_OK; }
};

Shader compile(Sources& fs, const std::string& name, const std::string& stage,
               const D3D_SHADER_MACRO* flags, bool original = false) {
    auto* file = fs.r_open("", (name.substr(0, name.find('(')) + "." + stage).c_str());
    CHECK(file);
    const auto selected = dx12::SelectShader(fs, "", name, stage, -1, file->text);
    const auto& source = original || selected.source.empty() ? file->text : selected.source;
    ComPtr<ID3DBlob> code, errors;
    auto hr = D3DCompile(source.data(), source.size(), name.c_str(), flags, &fs, "main",
                         (stage + "_5_0").c_str(), D3DCOMPILE_PACK_MATRIX_ROW_MAJOR, 0, &code, &errors);
    if (FAILED(hr) && errors) fputs(static_cast<const char*>(errors->GetBufferPointer()), stderr);
    CHECK(SUCCEEDED(hr));
    Shader shader;
    CHECK(SUCCEEDED(D3DReflect(code->GetBufferPointer(), code->GetBufferSize(), IID_PPV_ARGS(&shader))));
    return shader;
}

std::vector<Param> signature(const Shader& shader, bool output, bool patch) {
    D3D11_SHADER_DESC desc{};
    CHECK(SUCCEEDED(shader->GetDesc(&desc)));
    std::vector<Param> result(patch ? desc.PatchConstantParameters :
                              output ? desc.OutputParameters : desc.InputParameters);
    for (UINT i = 0; i < result.size(); ++i) {
        auto hr = patch ? shader->GetPatchConstantParameterDesc(i, &result[i]) :
                  output ? shader->GetOutputParameterDesc(i, &result[i]) :
                           shader->GetInputParameterDesc(i, &result[i]);
        CHECK(SUCCEEDED(hr));
    }
    return result;
}

unsigned written(const std::vector<Param>& outputs, const Param& input) {
    for (const auto& out : outputs)
        if (!_stricmp(out.SemanticName, input.SemanticName) && out.SemanticIndex == input.SemanticIndex &&
            out.Register == input.Register && out.ComponentType == input.ComponentType)
            return out.Mask & ~out.ReadWriteMask;
    return 0;
}

bool drops(const Param& p) {
    return !_stricmp(p.SemanticName, "TEXCOORD") && p.SemanticIndex == 7;
}

unsigned linkMasks(const char* edge, const Shader& a, const Shader& b, bool patch = false) {
    auto outputs = signature(a, true, patch);
    unsigned rain = 0;
    for (const auto& input : signature(b, false, patch)) {
        const unsigned read = input.Mask & input.ReadWriteMask;
        const unsigned write = written(outputs, input);
        if (read & ~write) {
            fprintf(stderr, "%s %s%u r%u read=%x written=%x\n", edge, input.SemanticName,
                    input.SemanticIndex, input.Register, read, write);
            exit(1);
        }
        if (drops(input)) rain |= read;
    }
    return rain;
}

void chain(Sources& fs, const char* vertex, const char* pixel, const char* skin,
           std::initializer_list<const char*> options, bool shadow = false, bool reproduce = false) {
    std::vector<D3D_SHADER_MACRO> flags{{"SMAP_size", "2048"}, {"SM_5", "1"}, {skin, "1"}};
    std::string params = "(";
    for (auto option : options) {
        params += std::string(option) + ",";
        flags.push_back({option, "1"});
    }
    params += ")";
    if (strstr(pixel, "_atoc_")) {
        flags.push_back({"USE_MSAA", "1"});
        flags.push_back({"MSAA_SAMPLES", "4"});
        flags.push_back({"MSAA_ALPHATEST_DX10_0_ATOC", "1"});
        flags.push_back({"ISAMPLE", "0"});
    }
    flags.push_back({});
    const auto vsName = vertex + params + (strcmp(skin, "SKIN_NONE") ? std::string("_") + skin[5] : "");
    const std::string tess = reproduce ? "dx11\\tess" : "DX11\\tess";
    const auto dsName = tess + (shadow ? "_shadow" : "") + params;
    fprintf(stderr, "%s -> %s -> %s\n", vsName.c_str(), dsName.c_str(), pixel);
    auto vs = compile(fs, vsName, "vs", flags.data());
    auto hs = compile(fs, tess + params, "hs", flags.data());
    auto ds = compile(fs, dsName, "ds", flags.data());
    auto ps = compile(fs, shadow ? std::string(pixel) : pixel + params, "ps", flags.data());
    if (reproduce) {
        auto originalShader = compile(fs, dsName, "ds", flags.data(), true);
        auto original = signature(originalShader, true, false);
        bool failed = false;
        for (const auto& input : signature(ps, false, false))
            if (drops(input)) failed = (input.Mask & input.ReadWriteMask) == 15 && !written(original, input);
        CHECK(failed);
    }
    const auto pixelRain = linkMasks("DS -> PS", ds, ps);
    const auto domainRain = linkMasks("HS -> DS", hs, ds);
    const auto hullRain = linkMasks("VS -> HS", vs, hs);
    linkMasks("HS -> DS patch", hs, ds, true);
    CHECK(hullRain == 15);
    if (!shadow) CHECK(domainRain == 15);
    if (reproduce) CHECK(pixelRain == 15);
}

int main(int argc, char** argv) {
    CHECK(argc == 4);
    Sources fs;
    fs.loose = argv[1];
    fs.stock = argv[2];
    fs.rules = argv[3];
    chain(fs, "deffer_model_bump", "deffer_base_bump", "SKIN_2", {"TESS_PN"}, false, true);
    chain(fs, "deffer_model_bump", "deffer_base_aref_bump", "SKIN_0", {"TESS_HM", "USE_TDETAIL"});
    chain(fs, "deffer_model_hud_bump", "deffer_base_hud_bump", "SKIN_1", {"TESS_PN", "TESS_HM"});
    chain(fs, "deffer_model_hud_bump", "deffer_base_hud_aref_bump", "SKIN_3", {"TESS_PN"});
    chain(fs, "deffer_model_bump", "deffer_base_atoc_aref_bump", "SKIN_4", {"TESS_HM"});
    chain(fs, "deffer_base_bump", "deffer_base_bump", "SKIN_NONE", {"TESS_PN"});
    for (bool shadow : {false, true})
        chain(fs, "deffer_base_bump", shadow ? "dumb" : "deffer_base_bump", "SKIN_NONE",
              {"TESS_PN", "TESS_HM", "USE_LM_HEMI", "USE_TDETAIL", "USE_TDETAIL_BUMP"}, shadow);
}
