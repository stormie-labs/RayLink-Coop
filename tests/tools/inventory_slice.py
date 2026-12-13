"""Inventory ownership checks shared by the two Release dispatch fixtures."""
from pathlib import Path

from native_slice import definition


def inventory_lifetime(coop: Path) -> str:
    lifetime = definition(coop, "struct InventoryLifetime")
    visit = definition(coop, "template <class Visit> void visit_registered_objects(")
    lookup = definition(coop, "CInventoryOwner* InventoryLifetime::registered_owner(")
    actions = [definition(coop, signature) for signature in (
        "bool holds_item(", "void release_from_holder(", "void detach_destroyed_item(", "bool prepare_transfer(",
    )]
    prepare = definition(coop, "bool prepare_inventory_event(CGameObject& target, u16 type, NET_Packet& packet)\n{")
    return "\n".join([
        "namespace coop {", lifetime + ";", "namespace {", visit, "}", lookup,
        "namespace events {", "namespace {", *actions, "}", prepare, "}", "}",
    ])
