-- Screen Space Shaders' position-only selflight VS cannot feed Enhanced Shaders' textured PS.
-- Keep both mods' files and all original element state; adapt only this exact begin pair.
local function emissive(original, shader, t_base, t_second, t_detail)
    local proxy = {}
    setmetatable(proxy, { __index = function(_, key)
        if key == "begin" then
            return function(_, vs, ps, ...)
                if select("#", ...) == 0 and vs == "models_selflight" and ps == "accum_emissive" then
                    shader:begin("deffer_model_flat", ps)
                    shader:dx10texture("s_base", t_base)
                    shader:dx10sampler("smp_base")
                else
                    shader:begin(vs, ps, ...)
                end
                return proxy
            end
        end
        local method = shader[key]
        if type(method) ~= "function" then return method end
        return function(_, ...)
            local result = method(shader, ...)
            if result == shader then return proxy end
            return result
        end
    end })
    original(proxy, t_base, t_second, t_detail)
end

register_shader_adapter("coop_gamma_emissive", "models_selflight", "l_special", emissive)
