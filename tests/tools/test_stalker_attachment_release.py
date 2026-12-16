"""Run stalker release and attachment teardown in the order used by the object list."""
import subprocess

from native_slice import ROOT, build, definition, scratch


def test_stalker_forgets_destroyed_attachments_before_owner_teardown():
    game = ROOT / "engine/src/xrGame"
    with scratch("attachment_release") as work:
        source = work / "release.cpp"
        source.write_text(STUBS + "\n".join([
            definition(game, "void CAttachmentOwner::forget_destroyed_attachment("),
            definition(game, "void CAttachmentOwner::detach("),
            definition(game, "void CAI_Stalker::net_Relcase("),
            definition(game, "void CAI_Stalker::net_Destroy("),
        ]) + CASES, encoding="utf-8")
        exe = build(work, "cl /nologo /EHsc /std:c++17 /O2 /utf-8", [source], work / "release.exe")
        subprocess.run([exe], check=True)


STUBS = r"""
#include <vector>
#include <cstdlib>
#include <cstdio>
#define assert(x) do { if (!(x)) { std::fprintf(stderr, "%s\n", #x); std::exit(1); } } while (false)
#define VERIFY(x) assert(x)
#define xr_delete(x) ((void)0)
template<class T> struct xr_vector : std::vector<T> {
    using std::vector<T>::operator=;
    void erase_fast(typename std::vector<T>::iterator i) { *i = this->back(); this->pop_back(); }
};
struct CObject {
    int id = 0;
    int ID() const { return id; }
    int object_id() const { return id; }
    void setVisible(bool) {}
};
struct CGameObject : CObject {
    int removed = 0;
    bool Visual() { return true; }
    void remove_visual_callback(int) { ++removed; }
    void net_Relcase(CObject*) {}
    void net_Destroy() {}
};
constexpr int AttachmentCallback = 1;
template<class T, class U> T smart_cast(U* p) { return static_cast<T>(p); }
struct CInventoryItem : CObject {
    CObject& object() { return *this; }
};
struct CAttachableItem : CInventoryItem {
    bool destroyed = false;
    int deactivated = 0;
    CInventoryItem& item() { assert(!destroyed); return *this; }
    void afterDetach() { assert(!destroyed); ++deactivated; }
};
struct CAttachmentOwner : CGameObject {
    xr_vector<CAttachableItem*> m_attached_objects;
    auto& attached_objects() { return m_attached_objects; }
    CGameObject* cast_game_object() { return this; }
    void detach(CInventoryItem*);
    void forget_destroyed_attachment(CObject*);
};
struct CInventoryOwner : CAttachmentOwner {
    void net_Destroy() { assert(attached_objects().empty()); }
};
struct Links {
    void remove_links(CObject*) {}
    void in_NetRelcase(CObject*) {}
    void in_NetDestroy() {}
};
namespace coop::join {
    bool mirror = false;
    bool world_is_mirror() { return mirror; }
}
struct CAI_Stalker : CInventoryOwner {
    using inherited = CGameObject;
    Links links, *m_pPhysics_support = &links;
    Links& sight() { return links; }
    Links& movement() { return links; }
    Links& agent_manager() { return links; }
    CObject *m_throw_ignore_object = nullptr, *m_best_item_to_kill = nullptr;
    bool alive = true;
    bool g_Alive() { return alive; }
    void net_Relcase(CObject*);
    void net_Destroy();
};
"""

CASES = r"""
int main() {
    for (bool mirror : {false, true}) {
        coop::join::mirror = mirror;
        for (bool alive : {true, false}) {
            CAI_Stalker npc;
            npc.alive = alive;
            CAttachableItem torch, other, reused;
            torch.id = reused.id = 61739;
            other.id = 58896;
            npc.attached_objects() = {&torch, &other};
            npc.net_Relcase(&reused);
            assert(npc.attached_objects().size() == 2);
            npc.net_Relcase(&torch);
            assert(npc.attached_objects().size() == 1 && npc.attached_objects().front() == &other);
            assert(npc.removed == 0 && torch.deactivated == 0);
            torch.destroyed = true;
            npc.net_Relcase(&torch);
            if (mirror)
                npc.net_Destroy();
            else {
                npc.net_Relcase(&other);
                npc.net_Destroy();
            }
            assert(npc.removed == 1 && other.deactivated == int(mirror));
        }
    }
    CAI_Stalker npc;
    CAttachableItem live;
    npc.attached_objects() = {&live};
    npc.detach(&live);
    npc.net_Relcase(&live);
    assert(npc.removed == 1 && live.deactivated == 1);
}
"""
