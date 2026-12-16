"""Run the artefact patrol step with the host's local and remote detector states."""
import subprocess

from native_slice import ROOT, build, definition

GAME = ROOT / "engine/src/xrGame"


def test_revealed_artefact_stops_on_the_host(module_work):
    cpp = module_work / "patrol.cpp"
    cpp.write_text("\n".join([
        STUBS,
        definition(GAME, "void SArtefactDetectorsSupport::UpdateOnFrame("),
        definition(GAME / "coop", "struct Equip\n{") + ";",
        "std::map<u16, Equip> g_applied;",
        definition(GAME, "bool CAfList::feel_touch_contact("),
        definition(GAME / "coop", "struct CoopDetector : CCustomDetector\n{") + ";",
        "xr_vector<CObject*> g_detector_nearby;",
        definition(GAME / "coop", "void reveal_artefacts("),
        CHECKS,
    ]), encoding="utf-8")
    wire = GAME.parent / "xrCoop"
    exe = build(module_work, "cl /nologo /std:c++17 /EHsc /utf-8",
                [cpp, wire / "coop_wire.cpp"], module_work / "patrol.exe", includes=[wire])
    subprocess.run([str(exe)], check=True, timeout=15)


STUBS = r"""
#include <cmath>
#include <iterator>
using u32 = unsigned;
using s32 = int;
float _cos(float t) { return std::cos(t); }
float deg2rad(float t) { return t * .0174533f; }
struct Fvector {
    float x = 0, y = 0, z = 0;
    float distance_to(Fvector p) const { return std::abs(x - p.x); }
    Fvector& sub(Fvector a, Fvector b) { x = a.x - b.x; return *this; }
    Fvector& normalize_safe() { return *this; }
    void set(float, float, float) {}
    void mul(Fvector) {}
    float dotproduct(Fvector) const { return 0; }
    float square_magnitude() const { return 0; }
};
struct CPatrolPath {
    struct Point { Fvector position() const { return {}; } };
    struct CVertex { Point data() const { return {}; } };
    struct Link { int vertex_id() { return 0; } };
    using const_iterator = Link*;
    void begin(const CVertex*, Link*& first, Link*& last) const { first = last = nullptr; }
    CVertex* vertex(int) const { return nullptr; }
};
struct { int randI(int) { return 0; } } Random;
struct { u32 dwTimeGlobal = 10000; Fvector vCameraPosition; } Device;
namespace collide { struct rq_result { float range; }; enum { rqtBoth }; }
#include "coop_wire.h"
#include <map>
#include <string>
using namespace coop;
using u16 = uint16_t;
using u8 = uint8_t;
using xr_string = std::string;
template<class T> using xr_vector = std::vector<T>;
template<class T, class U> T smart_cast(U* obj) { return dynamic_cast<T>(obj); }
namespace coop { constexpr u16 kNoId = 65535; }
void Msg(const char*, ...) {}
bool visual_exists(const std::string&) { return true; }
constexpr size_t kMaxLightSection = 64;
unsigned g_visual_bad = 0;
struct CObject {
    virtual ~CObject() = default;
    virtual std::string cNameSect() const { return ""; }
    CObject* owner = nullptr;
    bool destroyed = false;
    bool getDestroy() const { return destroyed; }
    CObject* H_Parent() { return owner; }
};
struct CCustomDetector;
struct CGameObject : CObject {
    virtual CCustomDetector* cast_custom_detector() { return nullptr; }
};
namespace Feel {
struct Touch { virtual bool feel_touch_contact(CObject*) = 0; };
}
struct CAfList : Feel::Touch {
    using TypesMapIt = std::map<std::string, int>::iterator;
    std::map<std::string, int> m_TypesMap{{"af_dummy_glassbeads", 1}};
    int m_af_rank = 1;
protected:
    bool feel_touch_contact(CObject*) override;
};
struct CCustomDetector : CGameObject {
    explicit CCustomDetector(int rank) { m_artefacts.m_af_rank = rank; }
protected:
    CAfList m_artefacts;
    float m_fAfVisRadius = 3;
public:
    float m_fAfDetectRadius = 10;
    std::string cNameSect() const { return "test_detector"; }
    CCustomDetector* cast_custom_detector() override { return this; }
};

struct CAI_Stalker : CGameObject {
    Fvector pos;
    bool alive = true;
    bool g_Alive() const { return alive; }
    const Fvector& Position() const { return pos; }
} guest;
struct Mode {
    bool authority = true;
    bool decides_here() const { return authority; }
} role;
Mode& mode() { return role; }
CGameObject* current = nullptr;
namespace world {
    bool connected = true;
    bool is_player_proxy(u16 id) { return connected && id == 72; }
    CGameObject* object_here(u16 id) { return id == 27 ? current : nullptr; }
}
namespace npc_ai { bool down = false; bool player_down(CObject*) { return down; } }
namespace join { u16 to_local(u16 id) { return id + 2; } }
CAI_Stalker* avatar_here(u16 id) { return id == 72 ? &guest : nullptr; }
std::vector<CObject*> objects;
struct World {
    struct Space {
        float radius = 0;
        Fvector center;
        void GetNearest(std::vector<CObject*>& v, Fvector pos, float range, void*) {
            center = pos;
            radius = range;
            v = objects;
        }
        bool RayPick(...) { return false; } } ObjectSpace;
};
World& Level() { static World w; return w; }
struct Shell {
    unsigned pushes = 0;
    void applyGravityAccel(Fvector) { ++pushes; }
};
struct CArtefact : CObject {
    int rank = 1;
    std::string name = "af_dummy_glassbeads";
    u32 revealed = 0;
    bool canHide = true;
    bool CanBeInvisible() const { return canHide; }
    void SwitchVisibility(bool on) { visible = on; revealed = Device.dwTimeGlobal; }
    std::string cNameSect() const { return name; }
    Shell* m_pPhysicsShell;
    bool visible = false;
    bool getVisible() const { return visible; }
    Fvector Position() const { return {}; }
    int GetAfRank() const { return rank; }
    void PHGetLinearVell(Fvector&) {}
};
struct SArtefactDetectorsSupport {
    CArtefact* m_parent;
    const CPatrolPath* m_currPatrolPath;
    const CPatrolPath::CVertex* m_currPatrolVertex = nullptr;
    Fvector m_destPoint{10.f}, m_path_moving_force;
    u32 m_switchVisTime = 0;
    void SetVisible(bool b) { m_parent->visible = b; }
    void Blink() {}
    void UpdateOnFrame();
};
"""

CHECKS = r"""
int main() {
    Shell body;
    CArtefact item;
    item.m_pPhysicsShell = &body;
    item.rank = 2;
    objects.push_back(&item);
    CPatrolPath path;
    SArtefactDetectorsSupport support{&item, &path};
    CCustomDetector basic(1), advanced(2), elite(3);
    CGameObject other;
    for (CGameObject* obj : {static_cast<CGameObject*>(&basic), static_cast<CGameObject*>(&advanced),
        static_cast<CGameObject*>(&elite), &other}) obj->owner = &guest;
    current = &advanced;
    Equip e;
    e.visual = "model";
    e.torch = true;
    e.safemode = true;
    e.active_item = 31;
    e.detector = 25;
    Writer w;
    e.write(w);
    const u8 expected[] = {5, 'm', 'o', 'd', 'e', 'l', 31, 0, 25, 0, 1, 2, 0};
    if (w.size() != sizeof(expected)) return 25;
    for (size_t i = 0; i < sizeof(expected); ++i)
        if (w.ptr()[i] != expected[i]) return 26;
    Reader packet(w.ptr(), w.size());
    Equip copy;
    if (!copy.read(packet) || !(copy == e) || packet.remaining()) return 10;
    for (size_t length = 0; length < w.size(); ++length) {
        Reader truncated(w.ptr(), length);
        Equip invalid;
        if (invalid.read(truncated)) return 23;
    }
    copy.detector = kNoId;
    if (copy == e) return 11;
    g_applied[72] = copy;
    reveal_artefacts();
    support.UpdateOnFrame();
    if (body.pushes != 1 || item.visible) return 1;
    g_applied[72] = e;
    auto hidden = [&] { reveal_artefacts(); return !item.visible; };
    role.authority = false;
    if (!hidden()) return 12;
    role.authority = true;
    guest.pos.x = 3;
    if (!hidden()) return 13;
    guest.pos.x = 2;
    advanced.m_fAfDetectRadius = 1;
    if (!hidden()) return 24;
    advanced.m_fAfDetectRadius = 10;
    world::connected = false;
    if (!hidden()) return 14;
    world::connected = true;
    current = &other;
    if (!hidden()) return 15;
    current = &basic;
    if (!hidden()) return 16;
    current = &advanced;
    current->owner = &other;
    if (!hidden()) return 17;
    current->owner = &guest;
    npc_ai::down = true;
    if (!hidden()) return 18;
    npc_ai::down = false;
    guest.alive = false;
    if (!hidden()) return 27;
    guest.alive = true;
    item.destroyed = true;
    if (!hidden()) return 28;
    item.destroyed = false;
    item.canHide = false;
    if (!hidden()) return 29;
    item.canHide = true;
    item.owner = &guest;
    if (!hidden()) return 19;
    item.owner = nullptr;
    item.name = "not_listed";
    if (!hidden()) return 20;
    item.name = "af_dummy_glassbeads";
    current->destroyed = true;
    if (!hidden()) return 21;
    current->destroyed = false;
    reveal_artefacts();
    support.m_switchVisTime = item.revealed;
    support.UpdateOnFrame();
    if (body.pushes != 1 || !item.visible) return 2;
    g_applied[72].detector = kNoId;
    Device.dwTimeGlobal += 4900;
    reveal_artefacts();
    support.UpdateOnFrame();
    if (body.pushes != 1 || !item.visible) return 3;
    Device.dwTimeGlobal += 101;
    support.UpdateOnFrame();
    support.UpdateOnFrame();
    if (body.pushes != 2 || item.visible) return 4;
    item.visible = true;
    support.m_switchVisTime = Device.dwTimeGlobal;
    support.UpdateOnFrame();
    if (body.pushes != 2 || !item.visible) return 5;
    item.visible = false;
    item.rank = 3;
    current = &elite;
    g_applied[72] = e;
    if (hidden()) return 22;
    const auto& query = Level().ObjectSpace;
    if (query.radius != 3 || query.center.x != guest.pos.x) return 31;
    item.visible = false;
    elite.m_fAfDetectRadius = 2;
    if (hidden()) return 30;
    return 0;
}
"""
