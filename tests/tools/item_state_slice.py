"""Extract the native inventory sender by definition, independent of its translation unit."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from native_slice import ROOT, definition

SIGNATURES = (
    "void put(Writer& w, Tag tag, const Writer& payload)",
    "void write_data(const ItemData& d, Blob& out)",
    "bool read_data(const u8* data, size_t size, ItemData& d)",
    "void capture_blob(CInventoryItem* item, Blob& out)",
    "void attach_versions(ItemData& d, const itemtags::FieldVersions& v)",
    "itemtags::FieldVersions versions_in(const xr_map<u16, itemtags::FieldVersions>& m, u16 id)",
    "void capture_report(u16 id, CInventoryItem* item, Blob& out)",
    "void write_state(Writer& w, u16 host_id, const char* section, u8 flags, const Blob& blob)",
    "void send_state(CInventoryItem* item, const Blob& blob)",
    "void scan_local(bool send_all)",
    "void send_foreign(xr_vector<u16>& touched)",
    "void send_spawns(xr_vector<SpawnReq>& spawns)",
    "void touch(CInventoryItem* item)",
    "bool client_spawn_ammo(CWeapon* weapon, u32 box_curr, const char* ammo_sect, u32 parent_id)",
    "void writer_set_staged(CInventoryItem* item, u8 before, u8 uses)",
    "void apply_staged_uses()",
    'void frame()\n{\n\tPROF_EVENT("coop/coop_items/frame',
    "void stage_uses(u16 id, u8 uses)",
    "void item_versions_arrive(u16 id, const itemtags::FieldVersions& v, u32 mask)",
)

if __name__ == "__main__":
    core = ROOT / "engine/src/xrGame/coop"
    methods = (definition(core, signature if "\n" in signature else signature + "\n{") for signature in SIGNATURES)
    (Path(sys.argv[1]) / "item_state_methods.inc").write_text("\n".join(methods), encoding="utf-8")
