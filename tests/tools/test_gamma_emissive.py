"""Run the shader adapter and its renderer registry against the engine's LuaJIT."""
import subprocess

import check_gates
from native_slice import ROOT, build, definition


def test_gamma_emissive_preserves_other_passes_and_mod_state(work):
    adapter = ROOT / "gamedata_gamma/shaders/r3/coop_gamma_emissive.s"
    assert adapter.is_file(), "GAMMA's emissive pass has no external shader adapter"
    header = ROOT / "engine/src/Layers/xrRender/coop/shader_adapters.h"
    assert header.is_file(), "renderer shader adapter registry is missing"
    fixture = work / "emissive.cpp"
    fixture.write_text(HARNESS, encoding="utf-8")
    lib = check_gates.lua51_lib(ROOT)
    assert lib.is_file(), f"the engine's lua51.lib is required (LUA51_LIB): {lib}"
    runner = build(work, "cl /nologo /MD /EHsc /std:c++17 /utf-8", [fixture], work / "emissive.exe",
                   includes=[ROOT / "engine/src/3rd party/luajit-2/src", header.parent], libs=[lib])
    result = subprocess.run([str(runner), str(adapter)], capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stdout + result.stderr


def test_renderer_installs_and_dispatches_shader_adapters():
    source = ROOT / "engine/src/Layers/xrRenderDX10/dx10ResourceManager_Scripting.cpp"
    load = definition(source, "void CResourceManager::LS_Load()")
    compile_pass = definition(source, "ShaderElement* CBlender_Compile::_lua_Compile(")
    assert "shader_adapters::install(LSVM)" in load
    assert load.index("shader_adapters::install(LSVM)") < load.index("// load shaders")
    assert "shader_adapters::compile(LSVM, namesp, name, ac, t_0, t_1, t_d)" in compile_pass
    dispatch = ROOT / "engine/src/Layers/xrRender/coop/shader_adapter_dispatch.h"
    call = definition(dispatch, "void compile(")
    assert "push(L, material, name)" in call
    assert "adapter(original, compiler, base, second, detail)" in call
    assert "element(compiler, base, second, detail)" in call


def test_shader_dispatch_compiles_with_the_installed_luabind_api(work):
    fixture = work / "dispatch.cpp"
    fixture.write_text(r'''
#include <cassert>
#include <luabind/error.hpp>
#include <luabind/luabind.hpp>
#include <luabind/object.hpp>
#include "shader_adapter_dispatch.h"
void instantiate(lua_State* L, luabind::object& compiler) {
    shader_adapters::compile(L,"material","element",compiler,"base","second","detail");
}
''', encoding="utf-8")
    build(work, "cl /nologo /c /MD /EHsc /std:c++17 /utf-8 /DLUABIND_NO_EXCEPTIONS", [fixture], work / "dispatch.exe",
          includes=[ROOT / "engine/src/3rd party/luajit-2/src", ROOT / "engine/src/3rd party",
                    ROOT / "engine/sdk/include", ROOT / "engine/src/Layers/xrRender/coop"])
    assert (work / "dispatch.obj").is_file()


HARNESS = r'''
#include <cassert>
#include <cstdlib>
#include <iostream>
extern "C" {
#include "lua.h"
#include "lauxlib.h"
#include "lualib.h"
}
#include "shader_adapters.h"
void check(lua_State* L, const char* text) {
    if (luaL_dostring(L,text)) { std::cerr << lua_tostring(L,-1) << '\n'; std::exit(1); }
}
int main(int argc, char** argv) {
    assert(argc == 2);
    lua_State* L = luaL_newstate(); luaL_openlibs(L);
    shader_adapters::install(L);
    assert(!shader_adapters::push(L,"models_selflight","l_special"));
    assert(lua_gettop(L)==0);
    if(luaL_dofile(L,argv[1])) { std::cerr << lua_tostring(L,-1) << '\n'; return 1; }
    assert(shader_adapters::push(L,"models_selflight","l_special"));
    lua_setglobal(L,"adapt");
    assert(!shader_adapters::push(L,"models_selflight","normal"));
    assert(!shader_adapters::push(L,"models_selflightl","l_special"));
    assert(lua_gettop(L)==0);
    check(L,R"lua(
        -- Ownership is exclusive, including accidental duplicate registration.
        assert(not pcall(register_shader_adapter, 'other', 'models_selflight', 'l_special', function() end))
        assert(not pcall(register_shader_adapter, '', 'x', 'y', function() end))
        assert(not pcall(register_shader_adapter, 'owner', 'x', 'y', {}))
        assert(not pcall(register_shader_adapter, 'owner', {}, 'y', function() end))
        function compiler()
            local c = {passes={}}
            function c:begin(vs,ps,...)
                self.pass={vs=vs,ps=ps,extra={...},textures={},samplers={}}
                self.passes[#self.passes+1]=self.pass
                return self
            end
            function c:dx10texture(name,tex) self.pass.textures[name]=tex; return self end
            function c:dx10sampler(name) self.pass.samplers[name]=true; return {clamp=function() return 'sampler' end} end
            function c:zb(a,b) self.pass.zb={a,b}; return self end
            function c:fog(a) self.pass.fog=a; return self end
            function c:emissive(a) self.pass.emissive=a; return self end
            function c:custom(a) self.pass.custom=a; return self end
            return c
        end
        function original(s,base,second,detail)
            assert(base=='base.dds' and second=='second.dds' and detail=='detail.dds')
            s:begin('models_selflight','accum_emissive'):zb(true,false):fog(false):emissive(true):custom(37)
        end
        local c=compiler()
        adapt(original,c,'base.dds','second.dds','detail.dds')
        assert(#c.passes==1)
        local p=c.pass
        assert(p.vs=='deffer_model_flat' and p.ps=='accum_emissive')
        assert(p.textures.s_base=='base.dds' and p.samplers.smp_base)
        assert(p.zb[1] and not p.zb[2] and p.fog==false and p.emissive and p.custom==37)
        -- Other shader pairs and the geometry overload pass through verbatim.
        for _,pair in ipairs({{'other_vs','accum_emissive'},{'models_selflight','custom_ps'},
                              {'deffer_model_flat','accum_emissive'}}) do
            local v=compiler()
            adapt(function(s) s:begin(pair[1],pair[2]):custom(91) end,v,'base')
            assert(v.pass.vs==pair[1] and v.pass.ps==pair[2] and v.pass.custom==91)
            assert(next(v.pass.textures)==nil and next(v.pass.samplers)==nil)
        end
        local g=compiler()
        adapt(function(s) s:begin('models_selflight','accum_emissive','geometry_pixel') end,g,'base')
        assert(g.pass.vs=='models_selflight' and g.pass.ps=='accum_emissive')
        assert(g.pass.extra[1]=='geometry_pixel' and next(g.pass.textures)==nil)
        -- The original still owns explicit textures/sampler state; later passes stay separate.
        local m=compiler()
        adapt(function(s)
            s:begin('models_selflight','accum_emissive'):dx10texture('s_base','custom.dds')
            assert(s:dx10sampler('smp_base'):clamp()=='sampler')
            s:begin('another','pixel'):custom(12)
        end,m,'base')
        assert(#m.passes==2 and m.passes[1].textures.s_base=='custom.dds')
        assert(m.pass.vs=='another' and next(m.pass.textures)==nil and m.pass.custom==12)
    )lua");
    lua_close(L);
    // A renderer reload owns a fresh registry, with no dangling callbacks.
    L=luaL_newstate(); luaL_openlibs(L); shader_adapters::install(L);
    assert(!shader_adapters::push(L,"models_selflight","l_special"));
    assert(lua_gettop(L)==0); lua_close(L);
}
'''
