// The sorted scope-lens list as xrRender/coop/lens_scene.h magnifies reads it, for tests/tools/test_pip_scope_lens.py: the test
// pastes the function where MAGNIFIES stands. A 3D scope's lens samples generic_temp and reads ogse_c_screen, a see-through
// material samples generic_temp without the angle, a reticle samples only its own texture.
#include <cstdio>
#include <string>
#include <utility>
#include <vector>

struct shared_str
{
	std::string s;
	shared_str(const char* t) : s(t) {}
};
struct CTexture
{
};
struct ref_texture
{
	CTexture* p = nullptr;
	CTexture* _get() const { return p; }
};
struct R_constant
{
};
struct R_constant_table
{
	std::vector<std::string> names;
	R_constant found;
	R_constant* get(shared_str& name)
	{
		for (const auto& n : names)
			if (n == name.s)
				return &found;
		return nullptr;
	}
};
struct STextureList : std::vector<std::pair<unsigned, ref_texture>>
{
};
struct SPass
{
	STextureList* T = nullptr;
	R_constant_table* constants = nullptr;
};
struct ShaderElement
{
	std::vector<SPass*> passes;
};
struct Item
{
	ShaderElement* pSE = nullptr;
};

// MAGNIFIES

CTexture generic_temp, base, tonemap;
int failures = 0;
void check(bool ok, const char* what)
{
	if (!ok)
	{
		std::printf("FAILED %s\n", what);
		++failures;
	}
}

int main()
{
	STextureList scope_textures, see_through_textures, reticle_textures;
	scope_textures.push_back({0, {&base}});
	scope_textures.push_back({1, {&generic_temp}});
	scope_textures.push_back({2, {&tonemap}});
	see_through_textures.push_back({0, {&base}});
	see_through_textures.push_back({1, {&generic_temp}});
	reticle_textures.push_back({0, {&base}});
	R_constant_table angle{{"m_WVP", "ogse_c_screen"}}, no_angle{{"m_WVP", "screen_res"}};
	SPass scope{&scope_textures, &angle}, see_through{&see_through_textures, &no_angle}, reticle{&reticle_textures, &angle};
	SPass bare;
	ShaderElement scope_se{{&scope}}, see_through_se{{&see_through}}, reticle_se{{&reticle}}, bare_se{{&bare}};
	using Items = std::vector<Item>;
	check(coop_render::lens_scene::magnifies(Items{{&scope_se}}, &generic_temp), "a 3D scope's lens magnifies the frame");
	check(!coop_render::lens_scene::magnifies(Items{{&see_through_se}}, &generic_temp),
		"a see-through material (the frame without the angle) magnifies");
	check(!coop_render::lens_scene::magnifies(Items{{&reticle_se}}, &generic_temp), "a reticle (no frame) magnifies");
	check(!coop_render::lens_scene::magnifies(Items{{&bare_se}}, &generic_temp), "a pass without textures or constants");
	check(!coop_render::lens_scene::magnifies(Items{}, &generic_temp), "no scope lens");
	check(coop_render::lens_scene::magnifies(Items{{&reticle_se}, {&see_through_se}, {&bare_se}, {&scope_se}}, &generic_temp),
		"a 3D scope's lens among the reticle, the see-through housing and a bare pass");
	std::printf("%d failure(s)\n", failures);
	return failures ? 1 : 0;
}
