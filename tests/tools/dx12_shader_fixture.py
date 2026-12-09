CACHE = r'''
#include <windows.h>
#ifdef NDEBUG
#undef NDEBUG
#endif
#include <cassert>
#include <cstring>
#include <string>
#include "ShaderAdapter.h"
using string_path = char[512];
using u32 = unsigned;
#define Msg(...) ((void)0)
#define xr_strcpy strcpy_s
#define xr_strcat strcat_s
constexpr int FS_ListFiles=1, FS_RootOnly=2, rsPrecompiledShaders=1, m_MSAASample=2;
const char* getShaderPath() { return "r3\\"; }
struct IReader {
    std::string text;
    void* pointer() { return text.data(); }
    bool invalid{};
    int length() { return invalid ? -1 : int(text.size()); }
} reader;
struct {
    int opens{}, lists{};
    IReader variants;
    IReader* r_open(const char*, const char* path) {
        if (std::string(path) == "r3\\example.ps.dx12.variants")
            return variants.text.empty() ? nullptr : &variants;
        const std::string expected = opens < 4 ? "r3\\example.ps.dx12" :
            opens == 4 ? "r3\\example_2.vs.dx12" : "r3\\shadow_direct_tree.vs.dx12";
        assert(std::string(path) == expected);
        ++opens;
        return reader.text.empty() ? nullptr : &reader;
    }
    unsigned closes{};
    void r_close(IReader*&) { ++closes; }
    void update_path(string_path& out, const char*, const char* path) { strcpy_s(out, path); }
    void file_list(std::string&, const char*, int, const char*) { ++lists; }
} FS;
struct { bool generated{}; bool test(int) { return generated; } } psDeviceFlags2;
bool match_shader_id(const char*, const char*, std::string&, string_path& file) {
    strcpy_s(file, "package");
    return true;
}
struct Renderer { const char* getShaderPath() { return ""; } } renderer, *Render = &renderer;
std::string hashed;
u32 getShaderSourceCrc32(const void* text, u32 size, const char*) {
    hashed.assign(static_cast<const char*>(text), size);
    return 1;
}
const char *name = "example_2", *sh_name = "options", *pTarget = "ps_5_0";
std::string m_file_set;
#define RAYLINK_DX12
std::string native(const DWORD* pSrcData, UINT SrcDataLen) {
    @SELECTION@
    return file_name;
}
#undef RAYLINK_DX12
std::string legacy(const DWORD* pSrcData, UINT SrcDataLen) {
    @SELECTION@
    return file_name;
}
int main() {
    const std::string source = R"(@SOURCE@)";
    const auto* data = reinterpret_cast<const DWORD*>(source.data());
    const UINT size = UINT(source.size());
    const char* package = "r3\\objects\\r4\\example_2.ps\\package";
    assert(native(data, size) == package);
    reader.text = "@HASH@\nfloat4\tposition_w\t: TEXCOORD2;\n";
    reader.invalid = true;
    try {
        if (native(data, size) != package || FS.closes != 1) return 16;
    } catch (const std::exception&) { return 17; }
    reader.invalid = false;
    --FS.opens;
    --FS.lists;
    assert(native(data, size-1) == package);
    assert(legacy(data, size) == package);
    assert(FS.opens == 2 && FS.lists == 3 && hashed.empty());
    assert(native(data, size) == "shaders_cache\\r4_dx12\\example_2.ps\\options");
    auto expected = source;
    expected[expected.find("float4\t")+5] = '3';
    assert(hashed == expected && FS.lists == 3);
    const auto primary = reader.text;
    reader.text.replace(0, 64, 64, '0');
    FS.variants.text = "@HASH@\r\n";
    assert(native(data, size) == "shaders_cache\\r4_dx12\\example_2.ps\\options");
    assert(hashed == expected);
    --FS.opens;
    reader.text = primary;
    FS.variants.text = "invalid";
    psDeviceFlags2.generated = true;
    assert(legacy(data, size) == "shaders_cache\\r4\\example_2.ps\\options" && hashed == source);
    assert(native(data, size) == "shaders_cache\\r4_dx12\\example_2.ps\\options" && hashed == expected);
    pTarget = "vs_5_0";
    assert(native(data, size) == "shaders_cache\\r4\\example_2.vs\\options" && hashed == source);
    assert(FS.opens == 5 && FS.lists == 3); // Generated variants never consult package lists.
    name = "shadow_direct_tree";
    const std::string tree = R"(@TREE@)";
    const auto* vs = reinterpret_cast<const DWORD*>(tree.data());
    const UINT length = UINT(tree.size());
    reader.text = "@TREE_HASH@\n";
    psDeviceFlags2.generated = false;
    const auto original = "r3\\objects\\r4\\shadow_direct_tree.vs\\package";
    assert(legacy(vs, length) == original);
    assert(native(vs, length-1) == original);
    assert(native(vs, length) == "shaders_cache\\r4_dx12\\shadow_direct_tree.vs\\options");
    assert(hashed == dx12::AdaptTreeShader(tree, reader.text) && !hashed.empty());
    reader.text.clear();
    assert(native(vs, length) == original);
}
'''
