#include <cassert>
#include <cstdio>
#include <vector>

constexpr int TRUE = 1;
struct Settings
{
    bool blocked = false;
    unsigned lookups = 0;
    bool line_exist(int, const char*) { ++lookups; return blocked; }
    int r_bool(int, const char*) { return TRUE; }
} settings;
auto* pSettings = &settings;
struct Item;
using PIItem = Item*;
struct Inventory
{
    PIItem equipped = nullptr;
    PIItem ItemFromSlot(int) { return equipped; }
};
struct Item
{
    Inventory* m_pInventory;
    int m_section_id = 0;
    int BaseSlot() { return 1; }
};
struct List
{
    bool grouping = true;
    bool IsGrouping() { return grouping; }
};
struct CUICellItem
{
    void* m_pData = nullptr;
    List* owner = nullptr;
    unsigned children = 0;
    bool matches = false;
    bool changeIncoming = false;
    inline static unsigned comparisons = 0;
    unsigned ChildsCount() { return children; }
    bool EqualTo(CUICellItem* incoming)
    {
        ++comparisons;
        if (changeIncoming) ++incoming->children;
        return matches;
    }
    void PushChild(CUICellItem* incoming) { assert(!incoming->children); ++children; }
    void SetOwnerList(List* list) { owner = list; }
};
struct xrCriticalSectionGuard { explicit xrCriticalSectionGuard(int) {} };
using WINDOW_LIST_it = std::vector<CUICellItem*>::iterator;
struct CUICellContainer
{
    List* m_pParentDragDropList;
    std::vector<CUICellItem*> m_ChildWndList;
    int csUi = 0;
    bool AddSimilar(CUICellItem*);
    CUICellItem* FindSimilar(CUICellItem*);
};

#include "coop_inventory_stacks.h"
#include "stacks.inl"

int main()
{
    List list;
    CUICellContainer grid{&list};
    std::vector<CUICellItem> entries(512);
    Inventory inventory;
    Item item{&inventory};
    for (auto& entry : entries)
    {
        entry.m_pData = &item;
        grid.m_ChildWndList.push_back(&entry);
    }
    CUICellItem incoming;
    incoming.children = 1;
    // Count the same comparisons the previous unconditional lookup performed.
    assert(!grid.FindSimilar(&incoming));
    assert(settings.lookups == 0);
    const auto baseline = CUICellItem::comparisons;
    CUICellItem::comparisons = 0;
    assert(!grid.AddSimilar(&incoming));
    std::printf("512 unmatched roots, one grouping attempt: %u -> %u comparisons\n",
                baseline, CUICellItem::comparisons);
    assert(baseline == entries.size() && CUICellItem::comparisons == 0);
    assert(!incoming.owner);

    // Re-evaluate the incoming stack and the destination after every change.
    entries.back().matches = true;
    assert(grid.FindSimilar(&incoming) == &entries.back());
    assert(settings.lookups == 1);
    incoming.children = 0;
    inventory.equipped = &item;
    assert(!grid.AddSimilar(&incoming));
    inventory.equipped = nullptr;
    settings.blocked = true;
    assert(!grid.AddSimilar(&incoming));
    incoming.m_pData = &item;
    entries.back().m_pData = nullptr;
    assert(!grid.AddSimilar(&incoming));
    settings.blocked = false;
    inventory.equipped = &item;
    assert(!grid.AddSimilar(&incoming));
    inventory.equipped = nullptr;
    list.grouping = false;
    assert(!grid.AddSimilar(&incoming));
    list.grouping = true;
    entries.back().changeIncoming = true;
    assert(!grid.AddSimilar(&incoming));
    assert(!incoming.owner && incoming.children == 1);
    incoming.children = 0;
    entries.back().changeIncoming = false;
    entries.front().matches = true;
    entries.front().children = 2;
    incoming.matches = true;
    grid.m_ChildWndList.insert(grid.m_ChildWndList.begin(), &incoming);
    assert(grid.AddSimilar(&incoming));
    assert(incoming.owner == &list && entries.front().children == 3 && !entries.back().children);
}
