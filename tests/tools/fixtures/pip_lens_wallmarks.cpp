// A body under the lens view and the main view of each frame (tests/tools/test_pip_lens_chain.py), run with the engine's own code
// pasted where the ACTUAL_ markers stand: the view's thresholds (CRender::Calculate), the dsgraph's add_Dynamic (both of its
// kinds), add_leafs_Dynamic and r_dsgraph_insert_dynamic (the culling of a body's parts), CalcSSA, calcLOD, the dynamic shader
// choice of the renderer, the skin's draw (CSkeletonX::_Render, which steps the body's motion history at its first draw of a
// frame, and the parts' Render), CSkeletonWallmark, CKinematics::AddWallmark (a hit replaces a similar queued one),
// CKinematics::CalculateWallmarks, CKinematics::RenderWallmark (which moves a mark's bounds to where it draws it), and
// CWallmarksEngine::AddSkeletonWallmark and CWallmarksEngine::Render. The lens view's state (xrEngine/coop/coop_lens_view.cpp)
// is built as it is. The DEBUG run also counts the wallmark engine's frame check failures for each view.
//
// Each frame runs a view as R4 does: its dsgraph (the body, its parts let through by the culling or its LOD), the end of the
// capture (scene_pass::Capture), the draw of the dsgraph's entries, the wallmarks, then its shadow map's dsgraph and draw. Each
// scene places a body frame by frame, moves its bones, hits it, and runs the frames with the lens view on and again without it.
// The main view draws as stock: in every frame it draws byte for byte what it draws without the lens view (the marks' vertices,
// the skin's last-frame inputs), and after the frame the body's queue, the engine's list, every mark's bounds and frame check
// and the body's motion history are the same. The lens view registers nothing: it draws the marks the main view registered
// before, of a body whose part its culling let through, and none on a body it draws as its LOD or whose parts it dropped.
//
// `dump` prints the frames without the lens view, byte for byte, for the test to set them against the stock code's.
#include "pip_lens_wallmarks.h"

#define USE_DX11
#define R_R1 1
#define R_R4 4
#define RENDER R_R4
#include "xrEngine/coop/coop_lens_view.h"

#include <array>
#include <cstdio>
#include <cstring>
#include <initializer_list>
#include <map>
#include <memory>
#include <set>
#include <string>
#include <utility>
#include <vector>

template <class T>
struct intrusive_ptr : std::shared_ptr<T>
{
	intrusive_ptr() = default;
	intrusive_ptr(T* p) : std::shared_ptr<T>(p) {}
};
template <class T>
using xr_vector = std::vector<T>;
template <class T, class... Args>
T* xr_new(Args&&... args)
{
	return new T(std::forward<Args>(args)...);
}
#define DEFINE_VECTOR(type, name, it) \
	using name = std::vector<type>; \
	using it = name::iterator

DeviceState Device;
const Fmatrix Fidentity;
Statistics g_statistics;
bool g_dedicated_server = false;

void Msg(const char*, ...) {}

struct xrCriticalSection
{
	int depth = 0;
	void Enter() { ++depth; }
	void Leave() { --depth; }
};
struct xrCriticalSectionGuard
{
	xrCriticalSection& lock;
	explicit xrCriticalSectionGuard(xrCriticalSection& cs) : lock(cs) { Enter(); }
	explicit xrCriticalSectionGuard(xrCriticalSection* cs) : xrCriticalSectionGuard(*cs) {}
	void Enter() { lock.Enter(); }
	void Leave() { lock.Leave(); }
	~xrCriticalSectionGuard() { Leave(); }
};
xrCriticalSection wallmarks_cs; // SkeletonCustom.cpp's

using ref_shader = int; // a wallmark's shader: its slot
using ref_geom = int;

namespace FVF
{
struct LIT
{
	Fvector p;
	Fvector2 t;
	u32 color = 0;
};
} // namespace FVF

// What a view drew in a frame: a part of the body in its own phase (`full`) or the body's LOD, the vertices of the wallmarks it
// drew (a mark's faces carry the number of its hit in their first texture coordinate), the last-frame inputs the skin's draws set
// (the previous world-view-projection matrix and the bones' previous transforms) and how many of the engine's checks failed.
struct Drawn
{
	bool full = false;
	bool lod = false;
	std::vector<FVF::LIT> verts;
	std::vector<float> motion;
	unsigned failed_checks = 0;
	bool operator==(const Drawn& o) const
	{
		return full == o.full && lod == o.lod && failed_checks == o.failed_checks && verts.size() == o.verts.size() &&
			(verts.empty() || std::memcmp(verts.data(), o.verts.data(), verts.size() * sizeof(FVF::LIT)) == 0) &&
			motion.size() == o.motion.size() &&
			(motion.empty() || std::memcmp(motion.data(), o.motion.data(), motion.size() * sizeof(float)) == 0);
	}
	std::multiset<int> marks() const
	{
		std::multiset<int> hits;
		for (size_t i = 0; i < verts.size(); i += 3)
			hits.insert(int(verts[i].t.x));
		return hits;
	}
};
Drawn* g_drawing_into = nullptr;

void verify_failed()
{
	if (g_drawing_into)
		++g_drawing_into->failed_checks;
}

// One axis of a view frustum is enough here.
struct Frustum
{
	float lo = 0.f;
	float hi = 0.f;
	BOOL testSphere_dirty(Fvector& p, float r) const { return p.x + r >= lo && p.x - r <= hi; }
};

class CKinematics;
struct intrusive_base
{
};
float ps_r__WallmarkTTL = 300.f;

#pragma warning(push)
// ACTUAL_WALLMARK_CLASS
#ifdef DEBUG
// ACTUAL_WALLMARK_GONE
#endif
using SkeletonWMVec = xr_vector<intrusive_ptr<CSkeletonWallmark>>;
using SkeletonWMVecIt = SkeletonWMVec::iterator;

int mark_number(const CSkeletonWallmark& wm)
{
	return int(wm.m_Faces[0].uv[0].x);
}

// ---------------------------------------------------------------- visuals and their shaders
enum
{
	MT_LOD = 10,
	MT_SKELETON_ANIM,
	MT_SKELETON_RIGID,
	MT_HIERRARHY,
	MT_PARTICLE_GROUP,
	MT_SKELETONX_PM,
	MT_SKELETONX_ST
};
enum IRenderVisualFlags
{
	eIgnoreOptimization = 1 << 0,
	eNoShadow = 1 << 1,
};
enum
{
	SE_R2_NORMAL_HQ = 0,
	SE_R2_NORMAL_LQ = 1,
	SE_R2_SHADOW = 2
};
struct SPass
{
};
struct ShaderElement
{
	struct
	{
		u32 iPriority = 0;
		bool bStrictB2F = false;
		bool bEmissive = false;
		bool bDistort = false;
		bool bWmark = false;
		u32 iScopeLense = 0;
	} flags;
	std::vector<SPass*> passes;
};
struct ElementRef
{
	ShaderElement* p = nullptr;
	ShaderElement& operator*() const { return *p; }
	ShaderElement* _get() const { return p; }
};
struct Shader
{
	ElementRef E[5];
};
struct VisualShader
{
	Shader* s = nullptr;
	Shader* operator->() const { return s; }
	Shader* _get() const { return s; }
};
SPass g_pass;
ShaderElement g_element;
Shader g_shader; // every element a plain one-pass element of the deferred priority

struct vis_data
{
	Fsphere sphere;
	Fbox box;
};
struct IParticleCustom
{
};
struct IRenderVisual;
struct CDSGraphManager;
class IRenderable
{
public:
	struct
	{
		IRenderVisual* visual = nullptr;
		Fmatrix xform;
	} renderable;
	u32 hom_frame = 7;
	int crow = 0;
	int tracks = 3;
	int bone = 11;
	int attachment = 8;
	int light = 5;
	IRenderable* dcast_Renderable() { return this; }
	void renderable_Render(CDSGraphManager* graph);
	auto fingerprint() const { return std::array<int, 6>{int(hom_frame), crow, tracks, bone, attachment, light}; }
};
struct IRenderVisual
{
	Flags16 flags;
	virtual ~IRenderVisual() = default;
};
struct dxRender_Visual : IRenderVisual
{
	u32 Type = MT_LOD;
	vis_data vis;
	VisualShader shader{&g_shader};
	ref_geom rm_geom = 0;
	IRenderVisual* dcast_RenderVisual() { return this; }
	IParticleCustom* dcast_ParticleCustom() { return nullptr; }
	virtual void Render(float) {}
};
struct FHierrarhyVisual : dxRender_Visual
{
	xr_vector<IRenderVisual*> children;
};
namespace PS
{
struct CParticleGroup
{
	struct SItem
	{
		dxRender_Visual* _effect = nullptr;
		xr_vector<dxRender_Visual*> _children_related;
		xr_vector<dxRender_Visual*> _children_free;
	};
	xrCriticalSection onframe_lock;
	xr_vector<SItem> items;
};
} // namespace PS

// The body's LOD: its draw is only seen.
struct LodVisual : dxRender_Visual
{
	void Render(float) override;
};

// ---------------------------------------------------------------- the body: three bones, its parts
struct SBoneShape
{
	enum
	{
		sfNoPickable = 1
	};
	struct Flags
	{
		bool is(int) const { return false; }
	} flags;
};
struct Fobb
{
	void transform(const Fobb&, const Fmatrix&) {}
};
struct CBoneData
{
	SBoneShape shape;
	Fobb obb;
};
struct CBoneInstance
{
	Fmatrix mTransform;
	Fmatrix mRenderTransform;
	Fmatrix mRenderTransform_prev;
	Fmatrix mRenderTransform_temp;
};
namespace CDB
{
inline BOOL TestRayOBB(const Fvector&, const Fvector&, const Fobb&)
{
	return TRUE;
}
inline BOOL TestSphereOBB(const Fsphere&, const Fobb&)
{
	return TRUE;
}
} // namespace CDB
struct IKinematics
{
	struct pick_result
	{
		Fvector normal;
		float dist = 0.f;
	};
};
using U16Vec = std::vector<u16>;
using U16It = U16Vec::iterator;
struct CRandom
{
	float randF(float lo, float) { return lo; }
} Random;
void BuildMatrix(Fmatrix&, float, const Fvector, const Fvector&) {}

int g_hit = 0; // the number of the hit being made

// A skin part as SkeletonX.h keeps it. A ray hits its bone 1 m after its start (a hit starts 1 m before the point it marks); the
// part that takes the marks gives a mark one face there, on bone 0, its corners at the hit's point.
class CSkeletonX
{
public:
	void setup(CKinematics* parent, u16 mode, u32 bone_or_count, bool marks)
	{
		Parent = parent;
		RenderMode = mode;
		RMS_bonecount = bone_or_count;
		takes_marks = marks;
	}
	BOOL PickBone(IKinematics::pick_result& r, float, const Fvector&, const Fvector&, u16)
	{
		r.dist = 1.f;
		r.normal = {0.f, 0.f, -1.f};
		return TRUE;
	}
	void FillVertices(const Fmatrix&, CSkeletonWallmark& wm, const Fvector&, float, u16 bone)
	{
		if (!takes_marks || bone != 0)
			return;
		CSkeletonWallmark::WMFace face{};
		for (int k = 0; k < 3; ++k)
		{
			face.vert[k] = wm.ContactPoint();
			face.uv[k] = {float(g_hit), float(k)};
			for (int i = 0; i < 4; ++i)
				face.bone_id[k][i] = bone;
		}
		wm.m_Faces.push_back(face);
	}
	virtual ~CSkeletonX() = default;

	enum
	{
		RM_SKINNING_SOFT,
		RM_SINGLE,
		RM_SKINNING_1B,
		RM_SKINNING_2B,
		RM_SKINNING_3B,
		RM_SKINNING_4B
	};

protected:
	CKinematics* Parent = nullptr;
	u16 RenderMode = RM_SKINNING_2B;
	union
	{
		u32 RMS_boneid; // single-bone-rendering
		u32 RMS_bonecount; // skinning, maximal bone ID
	};
	bool takes_marks = false;
	void _Render_soft(ref_geom&, u32, u32, u32) {}
	void _Render(ref_geom& hGeom, u32 vCount, u32 iOffset, u32 pCount);
};

struct Fvisual : dxRender_Visual
{
	u32 vCount = 3;
	u32 dwPrimitives = 1;
};
struct FSlideWindow
{
	u32 offset = 0;
	u32 num_tris = 0;
	u32 num_verts = 0;
};
struct FSlideWindowItem
{
	FSlideWindow* sw = nullptr;
	u32 count = 0;
};
struct FProgressive : Fvisual
{
	FSlideWindowItem nSWI;
	int last_lod = 0;
};
class CSkeletonX_ST : public Fvisual, public CSkeletonX
{
	typedef Fvisual inherited1;

public:
	CSkeletonX_ST() { Type = MT_SKELETONX_ST; }
	void Render(float LOD) override;
};
class CSkeletonX_PM : public FProgressive, public CSkeletonX
{
	typedef FProgressive inherited1;
	FSlideWindow windows[3]{{0, 12, 24}, {0, 6, 12}, {0, 2, 6}};

public:
	CSkeletonX_PM()
	{
		Type = MT_SKELETONX_PM;
		nSWI = {windows, 3};
	}
	void Render(float LOD) override;
};

constexpr u16 kBones = 3;

// The stock queue, its frame mark and the motion history are protected, as in SkeletonCustom.h.
class CKinematics : public FHierrarhyVisual
{
	friend class CSkeletonX;

public:
	dxRender_Visual* m_lod = nullptr;
	xrCriticalSection UCalc_Mutex;
	void* bones = this;
	void* bone_instances = this;
	u16 LL_BoneCount() { return kBones; }
	CBoneData& LL_GetData(u16) { return m_bone_data; }
	BOOL LL_GetBoneVisible(u16) { return TRUE; }
	CBoneInstance& LL_GetBoneInstance(u16 b) { return m_bones[b]; }
	Fmatrix& LL_GetTransform_R(u16 b) { return m_bones[b].mRenderTransform; }
	CSkeletonX* LL_GetChild(u32 i) { return dynamic_cast<CSkeletonX*>(children[i]); }
	void AddWallmark(const Fmatrix* parent_xform, const Fvector3& start, const Fvector3& dir, ref_shader shader, float size,
		float ttl = 0.f);
	void CalculateWallmarks();
	void RenderWallmark(intrusive_ptr<CSkeletonWallmark> wm, FVF::LIT*& V);
	const SkeletonWMVec& queued() const { return wallmarks; }
	// The bytes of the motion history: the frame mark, the last and current world matrices, each bone's last and current
	// transforms.
	std::vector<unsigned char> history() const
	{
		std::vector<unsigned char> bytes;
		auto add = [&bytes](const void* p, size_t n) {
			const unsigned char* b = static_cast<const unsigned char*>(p);
			bytes.insert(bytes.end(), b, b + n);
		};
		add(&CurrentFrame, sizeof CurrentFrame);
		add(&Matrix_Prev, sizeof Matrix_Prev);
		add(&Matrix_Temp, sizeof Matrix_Temp);
		for (const CBoneInstance& bone : m_bones)
		{
			add(&bone.mRenderTransform_prev, sizeof bone.mRenderTransform_prev);
			add(&bone.mRenderTransform_temp, sizeof bone.mRenderTransform_temp);
		}
		return bytes;
	}

protected:
	SkeletonWMVec wallmarks;
	u32 wm_frame = u32(-1);
	u32 CurrentFrame = 0;
	Fmatrix Matrix_Prev;
	Fmatrix Matrix_Temp;

private:
	CBoneData m_bone_data;
	CBoneInstance m_bones[kBones];
};

// ACTUAL_ADD_WALLMARK

// ACTUAL_RENDER_WALLMARK

// ---------------------------------------------------------------- the renderer
struct CSector
{
};
struct static_wallmark
{
	Fsphere bounds;
	std::vector<FVF::LIT> verts;
};
float ps_r__WallmarkSHIFT = 0.0001f;
float ps_r__WallmarkSHIFT_V = 0.0001f;
float r_ssaDISCARD = 0.f;
float r_dtex_range = 50.f;
BOOL r_wallmarks_static = TRUE;
BOOL r_wallmarks_dynamic = TRUE;
constexpr const int MAX_TRIS = 1024 * 16;
FVF::LIT g_stream[MAX_TRIS * 3];
constexpr u32 RFLAG_HOM_DYNAMIC = 1 << 0;
Flags32 ps_r__common_flags; // r__hom_dynamic off, the console's default

void BeginStream(ref_geom, u32& w_offset, FVF::LIT*& w_verts, FVF::LIT*& w_start)
{
	w_offset = 0;
	w_verts = w_start = g_stream;
}
void FlushStream(ref_geom, ref_shader, u32&, FVF::LIT*& w_verts, FVF::LIT*& w_start, BOOL)
{
	if (g_drawing_into)
		g_drawing_into->verts.insert(g_drawing_into->verts.end(), w_start, w_verts);
}

struct CHOM
{
	bool visible(Fbox&) { return true; }
};
struct GraphMain
{
	bool is_sector_visible(CSector*) const { return true; }
	void r_dsgraph_render_wmarks() {}
};
class CWallmarksEngine;
std::unique_ptr<CWallmarksEngine> g_wallmarks;

// CRender: its phase, its view's frustum, its occlusion, its options, and add_SkeletonWallmark as r4.cpp has it (the engine's
// list takes the mark).
struct CRender
{
	enum
	{
		PHASE_NORMAL,
		PHASE_SMAP
	};
	u32 phase = PHASE_NORMAL;
	struct
	{
		bool ssfx_motionvectors = true;
		bool distortion_enabled = true;
	} o;
	Frustum ViewBase;
	GraphMain GMBase;
	CHOM HOM;
	void add_SkeletonWallmark(intrusive_ptr<CSkeletonWallmark> wm);
	ShaderElement* rimp_select_sh_dynamic(dxRender_Visual* pVisual, float cdist_sq);
} RImplementation;
CRender* Render = &RImplementation;

int scope_3D_fake_enabled = 0;
// ACTUAL_SELECT_SH_DYNAMIC

// The render backend: the world matrix a draw uses, the view's last-frame matrices, and the last-frame inputs a skin's draw sets,
// kept for the view drawing. A draw in the view's own phase marks the body as drawn in full.
struct R_constant
{
};
R_constant g_bones;
R_constant g_bones_prev;
const char* s_bones_array_const = "sbones_array";
const char* s_bones_array_prev_const = "sbones_array_prev";
enum
{
	D3DPT_TRIANGLELIST = 4
};
struct Stat
{
	void add(u32) {}
};
struct RenderCache
{
	struct
	{
		Fmatrix m_w;
		Fmatrix m_v_prev;
		Fmatrix m_p_prev;
	} xforms;
	struct
	{
		struct
		{
			Stat s_dynamic, s_dynamic_sw, s_dynamic_inst, s_dynamic_1B, s_dynamic_2B, s_dynamic_3B, s_dynamic_4B;
		} r;
	} stat;
	void set_xform_world(const Fmatrix& m) { xforms.m_w = m; }
	void set_xform_project(const Fmatrix&) {}
	void set_xform_view(const Fmatrix&) {}
	void set_c(const char*, const Fmatrix& m)
	{
		if (g_drawing_into)
			g_drawing_into->motion.insert(g_drawing_into->motion.end(), &m._11, &m._11 + 16);
	}
	R_constant* get_c(const char* name) { return name == s_bones_array_prev_const ? &g_bones_prev : &g_bones; }
	void set_ca(R_constant* c, u32 id, float a, float b, float d, float e)
	{
		if (c != &g_bones_prev || !g_drawing_into)
			return;
		g_drawing_into->motion.insert(g_drawing_into->motion.end(), {float(id), a, b, d, e});
	}
	void set_Geometry(ref_geom) {}
	void Render(int, u32, u32, u32, u32, u32)
	{
		if (g_drawing_into && RImplementation.phase == CRender::PHASE_NORMAL)
			g_drawing_into->full = true;
	}
} RCache;

void LodVisual::Render(float)
{
	if (g_drawing_into && RImplementation.phase == CRender::PHASE_NORMAL)
		g_drawing_into->lod = true;
}

// ACTUAL_SKIN_RENDER

// ACTUAL_SKIN_PARTS

// ---------------------------------------------------------------- the wallmarks engine
class CWallmarksEngine
{
public:
	struct wm_slot
	{
		ref_shader shader = 0;
		std::map<void*, std::vector<static_wallmark*>> static_items;
		xr_vector<intrusive_ptr<CSkeletonWallmark>> skeleton_items;
	};
	std::vector<wm_slot*> marks;
	xrCriticalSection lock;
	ref_geom hGeom = 0;

	~CWallmarksEngine()
	{
		for (wm_slot* slot : marks)
			delete slot;
	}
	wm_slot* FindSlot(ref_shader shader)
	{
		for (wm_slot* slot : marks)
			if (slot->shader == shader)
				return slot;
		return nullptr;
	}
	wm_slot* AppendSlot(ref_shader shader)
	{
		marks.push_back(new wm_slot{shader});
		return marks.back();
	}
	void static_wm_render(static_wallmark*, FVF::LIT*&) {}
	void AddSkeletonWallmark(intrusive_ptr<CSkeletonWallmark> wm);
	void Render();
};

void CRender::add_SkeletonWallmark(intrusive_ptr<CSkeletonWallmark> wm)
{
	g_wallmarks->AddSkeletonWallmark(std::move(wm));
}

// ACTUAL_ADD_SKELETON_WALLMARK

// ACTUAL_WALLMARKS_SSA_K
// ACTUAL_WALLMARKS_RENDER

// ACTUAL_CALCULATE_WALLMARKS

// ---------------------------------------------------------------- the dsgraph
struct Screen
{
	u32 get_width() const { return 1920; }
	u32 get_height() const { return 1080; }
};
// ACTUAL_CONSOLE
float g_fSCREEN = 0.f;
float r_ssaLOD_A = 0.f;
float r_ssaGLOD_start = 0.f;
float r_ssaGLOD_end = 0.f;

void calculate(float fov_deg)
{
	Device.fFOV = fov_deg;
	const Screen screen;
	const Screen* T = &screen;
	ACTUAL_THRESHOLDS
}

// ACTUAL_CALC_SSA

// ACTUAL_CALC_LOD

// A dsgraph entry, as R_dsgraph keeps one.
struct GraphItem
{
	float distSQ;
	float ssa;
	IRenderable* pObject;
	dxRender_Visual* pVisual;
	Fmatrix* pMatrix;
	ShaderElement* pSE;
	bool hud;
	GraphItem(float d, float s, IRenderable* o, dxRender_Visual* v, Fmatrix* m, ShaderElement* e, bool h)
		: distSQ(d), ssa(s), pObject(o), pVisual(v), pMatrix(m), pSE(e), hud(h)
	{
	}
};
using Items = std::vector<GraphItem>;
constexpr int SHADER_PASSES_MAX = 2;
struct SortedItems
{
	Items Sorted, Wmark, Emissive, Distort;
};
struct DynamicSceneRgraph
{
	SortedItems mapDynamicSorted, mapHUDSorted, mapCamAttachedSorted;
	std::array<std::array<Items, SHADER_PASSES_MAX>, 2> mapDynamicPasses;
	Items mapHUD, mapCamAttached, mapScopeHUD, mapScopeHUDSorted;
};

class IDSGraphManager {};
struct CDSGraphManager : IDSGraphManager
{
	enum
	{
		fl_deffered,
		fl_forward,
		fl_wmarks,
		fl_normal,
		fl_shmap,
		fl_invisible,
		fl_hud,
		fl_cam,
		fl_max,
	};
	IRenderable* val_pObject = nullptr;
	bool i_mask[fl_max]{};
	DynamicSceneRgraph RGraph;

	explicit CDSGraphManager(std::initializer_list<bool> mask)
	{
		int i = 0;
		for (bool on : mask)
			i_mask[i++] = on;
	}
	void AddToRenderQueue(Items& queue, const GraphItem& item, const SPass&) { queue.push_back(item); }

	void add_Dynamic(IRenderVisual* piVisual, Fmatrix* xform);
	void add_Dynamic(dxRender_Visual* pVisual, Fmatrix* xform);
	void add_leafs_Dynamic(xr_vector<dxRender_Visual*>& children, Fmatrix* xform);
	void add_leafs_Dynamic(xr_vector<IRenderVisual*>& children, Fmatrix* xform);
	void r_dsgraph_insert_dynamic(dxRender_Visual* pVisual, Fmatrix* xform);
};

// ACTUAL_INSERT_DYNAMIC

// ACTUAL_ADD_DYNAMIC

// ACTUAL_ADD_LEAFS_DYNAMIC

// The draw of a dsgraph's entries, as R_dsgraph::DrawQueues draws each packet.
void draw(DynamicSceneRgraph& graph)
{
	auto draw_items = [](Items& items) {
		for (GraphItem& item : items)
		{
			RCache.set_xform_world(*item.pMatrix);
			item.pVisual->Render(calcLOD(item.ssa, item.pVisual->vis.sphere.R));
		}
	};
	for (auto& priority : graph.mapDynamicPasses)
		for (Items& pass : priority)
			draw_items(pass);
	draw_items(graph.mapDynamicSorted.Sorted);
}

// ---------------------------------------------------------------- the scenes
// A hit: the point it marks lies `x` m across from the body's centre; the mark's radius is twice `size` (AddWallmark).
struct Hit
{
	float x;
	float size;
};

// A body: its skeleton, its LOD (or none), two parts (a progressive one skinned on all bones, which takes the marks, and a
// static one on bone 1) with their radii.
struct Body
{
	CKinematics skeleton;
	LodVisual lod;
	CSkeletonX_PM skin;
	CSkeletonX_ST single;
	Fmatrix xform;
	Body(bool with_lod, float skin_r, float single_r)
	{
		g_element.passes = {&g_pass};
		for (ElementRef& e : g_shader.E)
			e.p = &g_element;
		skeleton.Type = MT_SKELETON_ANIM;
		skeleton.vis.sphere.R = 1.f;
		skeleton.m_lod = with_lod ? &lod : nullptr;
		lod.vis.sphere.R = 1.f;
		skin.vis.sphere.R = skin_r;
		single.vis.sphere.R = single_r;
		skin.setup(&skeleton, CSkeletonX::RM_SKINNING_2B, kBones, true);
		single.setup(&skeleton, CSkeletonX::RM_SINGLE, 1, false);
		skeleton.children = {&skin, &single};
	}
	void place(float distance, float shift) { xform.place({shift, 0.f, distance}); }
	// The bones of an animation: bone 0 stays (the marks lie on it), bones 1 and 2 move with the frame.
	void pose(u32 frame)
	{
		for (u16 b = 1; b < kBones; ++b)
			skeleton.LL_GetBoneInstance(b).mRenderTransform.place({0.01f * float(frame * b), 0.02f * float(b), 0.f});
	}
	// As CKinematics hides a body's parts when their bones go invisible (SkeletonCustom.cpp): the parts leave `children`.
	void hide_parts() { skeleton.children.clear(); }
	// As the game hits a body: a ray along the view, its shader the same for every hit.
	void hit(const Hit& h)
	{
		++g_hit;
		const Fvector at = xform.c();
		const Fvector start{at.x + h.x, 0.f, at.z - 1.f};
		skeleton.AddWallmark(&xform, start, Fvector{0.f, 0.f, 1.f}, 1, h.size);
	}
};

struct View
{
	float fov;
	Frustum frustum; // across, at the body
	float k; // the view's last-frame matrices
};
const View kMain{80.f, {-10.f, 10.f}, 1.f};
const View kLens{13.f, {-1.f, 1.f}, 6.f};
const View kWideLens{120.f, {-20.f, 20.f}, 0.5f}; // a lens view wider than the main view: coop_pip_rules.h allows it
const View kLens40{40.f, {-30.f, 30.f}, 2.f};

// What the engine and the body hold after a frame: the engine's list (each mark's frame check with it), the body's queue, each
// mark's bounds, and the body's motion history.
struct Held
{
	std::vector<int> listed;
	std::vector<u32> checks;
	std::vector<int> queued;
	std::vector<Fsphere> bounds; // the listed marks', then the queued ones'
	std::vector<unsigned char> history;
	bool operator==(const Held& o) const
	{
		return listed == o.listed && checks == o.checks && queued == o.queued && history == o.history &&
			bounds.size() == o.bounds.size() &&
			(bounds.empty() || std::memcmp(bounds.data(), o.bounds.data(), bounds.size() * sizeof(Fsphere)) == 0);
	}
};

Held held(const Body& body)
{
	Held h;
	for (CWallmarksEngine::wm_slot* slot : g_wallmarks->marks)
		for (const auto& wm : slot->skeleton_items)
		{
			h.listed.push_back(mark_number(*wm));
#ifdef DEBUG
			h.checks.push_back(wm->used_in_render);
#endif
			h.bounds.push_back(wm->m_Bounds);
		}
	for (const auto& wm : body.skeleton.queued())
	{
		h.queued.push_back(mark_number(*wm));
		h.bounds.push_back(wm->m_Bounds);
	}
	h.history = body.skeleton.history();
	return h;
}

struct Step
{
	float distance;
	bool lens;
	float shift = 0.f; // the body's place across
	std::vector<Hit> hits; // made before the frame renders
	bool hide = false; // the body's parts go hidden before the frame renders
};
struct Frame
{
	Drawn lens;
	Drawn main;
	Held after;
	std::set<int> lens_wants; // what the lens view must draw: the listed marks in its frustum, of a body it draws in full
};

// One view of a frame: its thresholds; its dsgraph (the body where its frustum holds it), the end of its capture, the draw of the
// entries and the wallmarks; then its shadow map's dsgraph and draw (a shadow map holds the body wherever it stands).
Drawn view(Body& body, const View& v, float turn)
{
	Drawn d;
	calculate(v.fov);
	RImplementation.ViewBase = {v.frustum.lo + turn, v.frustum.hi + turn};
	RCache.xforms.m_v_prev._11 = v.k;
	RCache.xforms.m_p_prev._22 = v.k;
	g_drawing_into = &d;
	RImplementation.phase = CRender::PHASE_NORMAL;
	{
		CDSGraphManager graph{true, true, true, true, false, false, false, false};
		Fvector at = body.xform.c();
		if (RImplementation.ViewBase.testSphere_dirty(at, body.skeleton.vis.sphere.R))
		{
			if (Device.dwFrame & 1)
				graph.add_Dynamic(static_cast<IRenderVisual*>(&body.skeleton), &body.xform);
			else
				graph.add_Dynamic(static_cast<dxRender_Visual*>(&body.skeleton), &body.xform);
		}
		coop::lens_view::lens_dsgraph_built(); // scene_pass::Capture's end
		draw(graph.RGraph);
	}
	g_wallmarks->Render();
	RImplementation.phase = CRender::PHASE_SMAP;
	{
		CDSGraphManager shadow{true, false, false, false, true, false, false, false};
		shadow.add_Dynamic(static_cast<IRenderVisual*>(&body.skeleton), &body.xform);
		draw(shadow.RGraph);
	}
	RImplementation.phase = CRender::PHASE_NORMAL;
	g_drawing_into = nullptr;
	return d;
}

// The listed marks the lens view sees as CWallmarksEngine::Render tests them: in its frustum and not smaller than it draws.
std::set<int> lens_sees(const View& lens, float turn)
{
	std::set<int> seen;
	calculate(lens.fov);
	const Frustum frustum{lens.frustum.lo + turn, lens.frustum.hi + turn};
	const float clip = r_ssaDISCARD * r_wallmarks_ssa_k;
	for (CWallmarksEngine::wm_slot* slot : g_wallmarks->marks)
		for (const auto& wm : slot->skeleton_items)
			if (frustum.testSphere_dirty(wm->m_Bounds.P, wm->m_Bounds.R) &&
				wm->m_Bounds.R * wm->m_Bounds.R / Device.vCameraPosition.distance_to_sqr(wm->m_Bounds.P) >= clip)
				seen.insert(mark_number(*wm));
	return seen;
}

struct Scene
{
	const char* name;
	const View& lens;
	float turn; // the camera turned that many metres across at the body
	std::vector<Step> path;
	std::vector<bool> lens_full; // the model each view must choose
	std::vector<bool> main_full;
	std::vector<int> main_marks; // how many marks the main view draws (-1: any)
	bool with_lod = true;
	float skin_r = 1.f; // the parts' radii
	float single_r = 1.f;
};

// The renderer's frame: the game's hits and the body's pose, then the lens view first (lens_pass.h draw), then the main view.
void fail(const char* scene, size_t frame, const std::string& what);

std::vector<Frame> run(const Scene& s, bool lens_on)
{
	g_wallmarks = std::make_unique<CWallmarksEngine>();
	g_hit = 0;
	Device.dwFrame = 1;
	Device.fTimeGlobal = 10.f;
	std::vector<Frame> frames;
	{
		Body body(s.with_lod, s.skin_r, s.single_r);
		for (const Step& step : s.path)
		{
			++Device.dwFrame;
			Device.fTimeGlobal += 1.f / 60.f;
			body.place(step.distance, step.shift);
			body.pose(Device.dwFrame);
			if (step.hide)
				body.hide_parts();
			for (const Hit& h : step.hits)
				body.hit(h);
			Frame f;
			if (lens_on && step.lens)
			{
				const std::set<int> seen = lens_sees(s.lens, s.turn);
				const Held before = held(body);
				{
					coop::lens_view::LensKept<Fmatrix> history(coop::lens_view::motion_store<Fmatrix>());
					coop::lens_view::set_drawing(true);
					f.lens = view(body, s.lens, s.turn);
					coop::lens_view::set_drawing(false);
				}
				if (!(held(body) == before))
					fail(s.name, frames.size(), "pass fingerprint changed before the main view");
				if (f.lens.full)
					f.lens_wants = seen;
			}
			f.main = view(body, kMain, s.turn);
			f.after = held(body);
			frames.push_back(f);
		}
	}
	g_wallmarks.reset();
	return frames;
}

int g_failures = 0;

std::string text(const std::multiset<int>& marks)
{
	std::string s = "{";
	for (int hit : marks)
		s += " " + std::to_string(hit);
	return s + " }";
}

std::string text(const Drawn& d)
{
	return std::string(d.full ? "the body in full" : (d.lod ? "its LOD" : "nothing of it")) + " with marks " +
		text(d.marks()) + " (" + std::to_string(d.verts.size()) + " vertices, " + std::to_string(d.motion.size()) +
		" last-frame inputs, " + std::to_string(d.failed_checks) + " failed checks)";
}

std::string text(const Held& h)
{
	return "listed " + text(std::multiset<int>(h.listed.begin(), h.listed.end())) + ", queued " +
		text(std::multiset<int>(h.queued.begin(), h.queued.end()));
}

void fail(const char* scene, size_t frame, const std::string& what)
{
	std::printf("FAILED %s, frame %zu: %s\n", scene, frame + 1, what.c_str());
	++g_failures;
}

void check(const Scene& s)
{
	const std::vector<Frame> with = run(s, true);
	const std::vector<Frame> without = run(s, false);
	for (size_t i = 0; i < s.path.size(); ++i)
	{
		if (without[i].main.full != s.main_full[i])
			fail(s.name, i, "the main view draws " + text(without[i].main) + ", expected the other model");
		if (!s.main_marks.empty() && s.main_marks[i] >= 0 && without[i].main.marks().size() != size_t(s.main_marks[i]))
			fail(s.name, i, "the main view draws " + text(without[i].main) + ", expected " +
				std::to_string(s.main_marks[i]) + " mark(s)");
		if (!(with[i].main == without[i].main))
			fail(s.name, i, "the main view draws " + text(with[i].main) + ", without the lens view " + text(without[i].main) +
				(with[i].main.motion != without[i].main.motion ? " (other last-frame inputs)" : ""));
		if (with[i].after.history != without[i].after.history)
			fail(s.name, i, "after the frame the body's motion history differs from the one without the lens view");
		if (with[i].after.checks != without[i].after.checks)
			fail(s.name, i, "after the frame the marks' frame checks differ from the ones without the lens view");
		if (!(with[i].after == without[i].after))
			fail(s.name, i, "after the frame " + text(with[i].after) +
				" (bounds, frame checks and history included), without the lens view " + text(without[i].after));
		if (!s.path[i].lens)
			continue;
		if (with[i].lens.failed_checks != 0)
			fail(s.name, i, "unexpected DEBUG failure in the lens view");
		if (with[i].lens.full != s.lens_full[i])
			fail(s.name, i, "the lens view draws " + text(with[i].lens) + ", expected the other model");
		const std::multiset<int> wants(with[i].lens_wants.begin(), with[i].lens_wants.end());
		if (with[i].lens.marks() != wants)
			fail(s.name, i, "the lens view draws " + text(with[i].lens) + ", expected marks " + text(wants));
	}
}

void print_bytes(const void* data, size_t size)
{
	const unsigned char* bytes = static_cast<const unsigned char*>(data);
	for (size_t i = 0; i < size; ++i)
		std::printf("%02x", bytes[i]);
}

void dump(const Scene& s)
{
	const std::vector<Frame> without = run(s, false);
	std::printf("%s\n", s.name);
	for (const Frame& f : without)
	{
		std::printf("  %d %d %u verts ", int(f.main.full), int(f.main.lod), f.main.failed_checks);
		print_bytes(f.main.verts.data(), f.main.verts.size() * sizeof(FVF::LIT));
		std::printf(" motion ");
		print_bytes(f.main.motion.data(), f.main.motion.size() * sizeof(float));
		std::printf(" %s bounds ", text(f.after).c_str());
		print_bytes(f.after.bounds.data(), f.after.bounds.size() * sizeof(Fsphere));
		std::printf(" checks ");
		print_bytes(f.after.checks.data(), f.after.checks.size() * sizeof(u32));
		std::printf(" history ");
		print_bytes(f.after.history.data(), f.after.history.size());
		std::printf("\n");
	}
}

// Three marks of 0.2 m: one in the middle of the view (in the lens frustum too), one 3 m to its side (outside a narrow lens
// frustum) and one 15 m to its side (outside the main frustum, inside a wide lens's).
const std::vector<Hit> kThreeHits{{0.f, 0.1f}, {3.f, 0.1f}, {15.f, 0.1f}};

// A row of the matrix: the hits, three frames with the lens view at `distance`, three without it (pip_lens 1 -> 0), then the
// body comes to 4 m, one frame without the lens view and one with it. The body moves across a little every frame.
Scene row(const char* name, const View& lens, float distance, bool main_full, bool lens_full)
{
	Scene s{name, lens, 0.f, {}, std::vector<bool>(8, lens_full), std::vector<bool>(8, main_full), {}};
	for (int i = 0; i < 6; ++i)
		s.path.push_back({distance, i < 3, 0.05f * float(i), i == 0 ? kThreeHits : std::vector<Hit>{}});
	s.path.push_back({4.f, false, 0.3f});
	s.path.push_back({4.f, true, 0.35f});
	s.lens_full[6] = s.lens_full[7] = s.main_full[6] = s.main_full[7] = true;
	return s;
}

std::vector<Scene> scenes()
{
	std::vector<Scene> all{
		row("4 m, 80 and 13 degrees", kLens, 4.f, true, true),
		row("40 m, 80 and 13 degrees", kLens, 40.f, false, true),
		row("250 m, 80 and 13 degrees", kLens, 250.f, false, false),
		row("25 m, 80 and 120 degrees", kWideLens, 25.f, true, false),
	};
	// The body walks away from 4 m to 40 m with the lens view on: the main view keeps drawing the marks it registered, on the
	// LOD too, as it does without the lens view; the lens view draws them while it draws the body in full.
	all.push_back({"from 4 m to 40 m", kLens, 0.f,
		{{4.f, true, 0.f, kThreeHits}, {4.f, true}, {40.f, true}, {40.f, true}, {40.f, false}},
		{true, true, true, true, true}, {true, true, false, false, false}, {}});
	// The wide lens view draws the body in full at 4 m and as its LOD at 25 m: the body's marks only while it draws it in full.
	all.push_back({"from 4 m to 25 m, 120 degrees", kWideLens, 0.f,
		{{4.f, true, 0.f, kThreeHits}, {4.f, true}, {25.f, true}, {25.f, true}},
		{true, true, false, false}, {true, true, true, true}, {}});
	// A mark of 0.07 m on a body that steps from 19.8 m to 19.9 m: the main view tests a mark where it last drew it, so it still
	// draws it at the step (19.8 m: just above the smallest size it draws) and no more after it (19.9 m: just below).
	all.push_back({"0.07 m mark, 19.8 m to 19.9 m", kLens, 0.f,
		{{19.8f, true, 0.f, {{0.f, 0.035f}}}, {19.8f, true}, {19.9f, true}, {19.9f, true}, {19.9f, false}},
		{true, true, true, true, true}, {true, true, true, true, true}, {1, 1, 1, 0, 0}});
	// The same mark at 4 m on a body that steps across the edge of the main frustum (the camera turned so that the edge stands
	// 0.1 m to the right of the body).
	all.push_back({"0.07 m mark across the frustum's edge", kWideLens, -9.9f,
		{{4.f, true, 0.f, {{0.f, 0.035f}}}, {4.f, true, 0.f}, {4.f, true, 0.2f}, {4.f, true, 0.2f}},
		{true, true, true, true}, {true, true, true, true}, {1, 1, 1, 0}});
	// Two hits 0.01 m apart while the main view draws the body's LOD and the lens view the body: the second replaces the first in
	// the body's queue, as stock; pip_lens 1 -> 0, then the body comes close and the main view draws the one mark.
	all.push_back({"two similar hits", kLens, 0.f,
		{{40.f, true, 0.f, {{0.f, 0.1f}}}, {40.f, true}, {40.f, true, 0.f, {{0.01f, 0.1f}}}, {40.f, true}, {40.f, false},
			{40.f, false}, {4.f, false}, {4.f, false}},
		std::vector<bool>(8, true), {false, false, false, false, false, false, true, true}, {0, 0, 0, 0, 0, 0, 1, 1}});

	// Once the first mark has left the queue, a similar hit cannot replace it. The lens sees each mark
	// only on its next pass after registration.
	all.push_back({"similar hit after registration", kLens, 0.f,
		{{4.f, true, 0.f, {{0.f, 0.1f}}}, {4.f, true, 0.f, {{0.01f, 0.1f}}}, {4.f, true}},
		{true, true, true}, {true, true, true}, {1, 2, 2}});

	// A 40 degree lens view, 1920x1080, a body without a LOD at 105 m. Its parts (0.25 m and 0.1 m) fall
	// below the smallest size the lens view draws, so its culling drops them; a mark of 0.2 m stays above the smallest mark it
	// draws. The lens view draws no part of the body, so it draws none of its marks.
	Scene culled{"40 degrees, 105 m, every part culled", kLens40, 0.f,
		{{105.f, true, 0.f, {{0.f, 0.1f}}}, {105.f, true}, {105.f, true}, {105.f, false}},
		std::vector<bool>(4, false), std::vector<bool>(4, false), {}};
	culled.with_lod = false;
	culled.skin_r = 0.25f;
	culled.single_r = 0.1f;
	all.push_back(culled);
	// The same body with one part of 0.5 m: that part gets through, the body counts, its mark is drawn.
	Scene one_through = culled;
	one_through.name = "40 degrees, 105 m, one part through";
	one_through.single_r = 0.5f;
	one_through.lens_full = std::vector<bool>(4, true);
	all.push_back(one_through);
	// A body hit at 4 m whose parts then go hidden (no children left): the main view still registers and draws its mark, as
	// stock; the lens view lets no part through and draws none.
	all.push_back({"4 m, the parts hidden", kLens, 0.f,
		{{4.f, true, 0.f, {{0.f, 0.1f}}}, {4.f, true, 0.f, {}, true}, {4.f, true}, {4.f, false}},
		{true, false, false, false}, {true, false, false, false}, {1, 1, 1, 1}});

	// The motion history: a body that moves across at 40 m, drawn as its LOD by the main view and in full by the lens view, its
	// bones moving; pip_lens 1 -> 0, then it comes to 4 m. The lens view's draws leave the history as the main view steps it.
	Scene moving{"moving at 40 m, the main view's LOD and the lens view's body", kLens, 0.f, {}, std::vector<bool>(8, true),
		{false, false, false, false, false, false, true, true}, {}};
	for (int i = 0; i < 6; ++i)
		moving.path.push_back({40.f, i < 3, 0.3f * float(i)});
	moving.path.push_back({4.f, false, 0.f});
	moving.path.push_back({4.f, true, 0.1f});
	all.push_back(moving);
	// The body outside the lens frustum (3 m across at 40 m), so the lens view draws it only into its shadow map, in full; the
	// main view draws its LOD there.
	all.push_back({"at 40 m, only the lens view's shadow map draws the body", kLens, 0.f,
		{{40.f, true, 3.f}, {40.f, true, 3.2f}, {40.f, false, 3.4f}, {4.f, false, 3.f}, {4.f, true, 3.1f}},
		std::vector<bool>(5, false), {false, false, false, true, true}, {}});
	return all;
}

// Called at the entry to the engine's membership query. Model a removal between snapshot and draw:
// the second parent takes the first slot, so an unchecked mask would suppress the surviving mark.
// ACTUAL_CAMERA

struct FTreeVisual_setup
{
	u32 dwFrame = 0;
	u32 wind = 0;
	u32 wave = 0;
	void calculate()
	{
		dwFrame = Device.dwFrame;
		wind = dwFrame * 7;
		wave = dwFrame * 11;
	}
};
std::array<u32, 4> tree()
{
	// ACTUAL_TREE
	return {tvs.wind, tvs.wave, prev_tvs.wind, prev_tvs.wave};
}

void IRenderable::renderable_Render(CDSGraphManager* graph)
{
	++crow;
	graph->add_Dynamic(renderable.visual, &renderable.xform);
	hom_frame = Device.dwFrame;
	attachment = bone + 1;
	light = attachment + bone;
	bone += ++tracks;
}

struct TestLevel
{
	IRenderable* CurrentViewEntity() { return nullptr; }
};
TestLevel level;
TestLevel* g_pGameLevel = &level;

void submit(IRenderable* renderable, CDSGraphManager* graph)
{
	const auto dcast_IPortalTraverser = [graph] { return graph; };
	// ACTUAL_SUBMISSION
}

void check_passive()
{
	Device.dwFrame = 51;
	const auto main = tree();
	++Device.dwFrame;
	Body body(false, 1.f, 1.f);
	IRenderable object;
	object.renderable.visual = &body.skeleton;
	object.renderable.xform.place({0.f, 0.f, 40.f});
	IRenderable control = object;
	CDSGraphManager graph{true, true, true, true, false, false, false, false};
	const auto before = object.fingerprint();
	coop::lens_view::set_drawing(true);
	calculate(kLens.fov);
	submit(&object, &graph); // only the unoccluded view reaches this object
	const auto lens = tree();
	coop::lens_view::set_drawing(false);
	if (graph.RGraph.mapDynamicPasses[0][0].empty())
		fail("occluded", 0, "passive geometry missing");
	const auto after = object.fingerprint();
	if (before[0] != after[0] || before[1] != after[1])
		fail("occluded", 0, "hom_frame or next UpdateCL set changed");
	if (before != after)
		fail("attachment", 0, "pass fingerprint changed");
	if (lens[0] != 52 * 7 || lens[1] != 52 * 11)
		fail("tree", 0, "lens did not calculate its wind");
	++Device.dwFrame;
	const auto next = tree();
	if (next[2] != main[0] || next[3] != main[1])
		fail("tree", 1, "wrong prev_wind or prev_wave after lens only");
	CDSGraphManager stock{true, true, true, true, false, false, false, false};
	submit(&object, &stock);
	control.renderable_Render(&stock);
	if (object.fingerprint() != control.fingerprint())
		fail("attachment", 1, "next main light or animation differs");
}

void check_queues()
{
	g_wallmarks = std::make_unique<CWallmarksEngine>();
	Body body(false, 1.f, 1.f);
	body.place(4.f, 0.f);
	g_hit = 0;
	body.hit({0.f, 0.1f});
	view(body, kMain, 0.f);
	if (g_wallmarks->marks.size() != 1 || g_wallmarks->marks.front()->skeleton_items.size() != 1)
	{
		fail("server", 0, "missing main registration prerequisite");
		g_wallmarks.reset();
		return;
	}
	auto wm = g_wallmarks->marks.front()->skeleton_items.front();
	g_dedicated_server = true;
	g_wallmarks->AddSkeletonWallmark(wm);
	g_dedicated_server = false;
	if (g_wallmarks->marks.front()->skeleton_items.size() != 1)
		fail("server", 0, "registered a mark on the dedicated server");
	for (int kind : {0, 1, 2, 3})
		for (bool enabled : {false, true})
		{
			ShaderElement special;
			special.flags.bDistort = kind == 0;
			special.passes = {&g_pass};
			g_shader.E[4].p = &special;
			for (int i = 0; i < 4; ++i)
				g_shader.E[i].p = kind == 0 ? nullptr : &g_element;
			g_element.flags.iScopeLense = kind;
			scope_3D_fake_enabled = enabled;
			RImplementation.o.distortion_enabled = enabled;
			CDSGraphManager graph{true, true, true, true, false, false, false, false};
			coop::lens_view::set_drawing(true);
			graph.add_Dynamic(static_cast<IRenderVisual*>(&body.skeleton), &body.xform);
			coop::lens_view::lens_dsgraph_built();
			const bool admitted = coop::lens_view::lens_drew_body(&body.skeleton);
			coop::lens_view::set_drawing(false);
			if (admitted != (kind == 1 || enabled))
				fail(kind == 0 ? "Distort only" : kind == 2 ? "ScopeHUD" : kind == 3 ? "ScopeHUDSorted" : "HUD", enabled,
					"body admission disagrees with queue execution");
		}
	for (auto& e : g_shader.E)
		e.p = &g_element;
	g_element.flags.iScopeLense = scope_3D_fake_enabled = 0;
	g_wallmarks.reset();
}

bool interrupt_query = false;
int churn = 0;
bool remove_first = false;
namespace coop::lens_view
{
void check_lookup()
{
	if (g_wallmarks->lock.depth != 0)
		fail("membership", 0, "body lookup under the wallmark lock");
	if (churn)
	{
		if (++churn > 10)
			throw 2;
		xrCriticalSectionGuard guard(g_wallmarks->lock);
		auto& items = g_wallmarks->marks.front()->skeleton_items;
		if ((churn & 1) == 0)
			std::swap(items.front(), items.back());
	}
	if (interrupt_query)
		throw 1;
	if (remove_first)
	{
		remove_first = false;
		xrCriticalSectionGuard guard(g_wallmarks->lock);
		auto& items = g_wallmarks->marks.front()->skeleton_items;
		items.erase(items.begin());
	}
}
}

void check_removal()
{
	g_wallmarks = std::make_unique<CWallmarksEngine>();
	Body a(false, 1.f, 1.f), b(false, 1.f, 1.f);
	g_hit = 0;
	++Device.dwFrame;
	for (Body* body : {&a, &b})
	{
		body->place(4.f, 0.f);
		body->hit({0.f, 0.1f});
		view(*body, kMain, 0.f);
	}
	if (g_wallmarks->marks.size() != 1 || g_wallmarks->marks.front()->skeleton_items.size() != 2)
	{
		fail("removal", 0, "the main view did not register the two marks");
		g_wallmarks.reset();
		return;
	}
#ifdef DEBUG
	auto surviving = g_wallmarks->marks.front()->skeleton_items.back();
	surviving->used_in_render = Device.dwFrame;
#endif
	auto first = g_wallmarks->marks.front()->skeleton_items.front();
	remove_first = true;
	coop::lens_view::LensKept<Fmatrix> history(coop::lens_view::motion_store<Fmatrix>());
	coop::lens_view::set_drawing(true);
	const Drawn drawn = view(b, kLens, 0.f);
	const auto camera = main_camera();
	const Fmatrix saved_view = Device.mView;
	interrupt_query = true;
	try
	{
		g_wallmarks->Render();
		fail("lookup", 0, "missing query");
	}
	catch (int)
	{
		if (g_wallmarks->lock.depth != 0)
			fail("lookup", 0, "interrupted lookup unbalanced the stock guard");
	}
	use_camera(camera);
	if (std::memcmp(&saved_view, &Device.mView, sizeof(Fmatrix)) != 0)
		fail("exception", 0, "shifted view survived unwinding");
	interrupt_query = false;
	g_wallmarks->marks.front()->skeleton_items.push_back(first);
	Drawn skipped;
	g_drawing_into = &skipped;
	churn = 1;
	try
	{
		g_wallmarks->Render();
	}
	catch (int)
	{
		fail("churn", 0, "unbounded parent retries");
	}
	if (churn <= 1 || churn > 7 || !skipped.verts.empty() || g_wallmarks->lock.depth != 0)
		fail("churn", 0, "retry limit, stale draw or lock imbalance");
	churn = 0;
	g_drawing_into = nullptr;
	coop::lens_view::set_drawing(false);
#ifdef DEBUG
	if (surviving->used_in_render != Device.dwFrame)
		fail("removal", 0, "the lens consumed the surviving mark's frame check");
	surviving->used_in_render = u32(-1);
#endif
	if (remove_first || drawn.marks() != std::multiset<int>{2} || g_wallmarks->lock.depth != 0)
		fail("removal", 0, "the remaining parent lost its mark or the lock was not released");
	g_wallmarks.reset();
}

int main(int argc, char** argv)
{
	Device.Statistic = &g_statistics;
	const bool dumping = argc > 1 && std::strcmp(argv[1], "dump") == 0;
	for (const Scene& s : scenes())
		dumping ? dump(s) : check(s);
	if (dumping)
		return 0;
	check_passive();
	check_queues();
	check_removal();
	RImplementation.o.ssfx_motionvectors = false;
	for (const Scene& s : scenes())
		check(s);
	std::printf("wallmarks: %d failure(s)\n", g_failures);
	return g_failures ? 1 : 0;
}
