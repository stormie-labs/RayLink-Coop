#include <algorithm>
#include <cstdlib>
#include <cstdio>
#include <vector>

#define R_ASSERT(test) do { if (!(test)) { std::fprintf(stderr, "failed: %s\n", #test); std::exit(1); } } while (false)
#define R_ASSERT2(test, message) R_ASSERT(test)
static int logged = 0;
void Msg(const char*, ...) { ++logged; }

using u32 = unsigned;
struct Ivector2
{
    int x, y;
    Ivector2& set(int a, int b) { x = a; y = b; return *this; }
    Ivector2& add(Ivector2 p) { x += p.x; y += p.y; return *this; }
};
struct Irect
{
    int x1, y1, x2, y2;
    int width() const { return x2 - x1; }
    int height() const { return y2 - y1; }
};
struct CUICell
{
    void* m_item = nullptr;
    bool main = false;
    inline static unsigned checks = 0;
    bool Empty() { ++checks; return !m_item; }
    bool operator==(const CUICell& other) const { return m_item == other.m_item; }
};

struct UI_CELLS_VEC : std::vector<CUICell>
{
    void clear_not_free() { clear(); }
};

struct CUICellContainer
{
    Ivector2 m_cellsCapacity{3, 3};
    std::vector<CUICell> m_cells = std::vector<CUICell>(9);
    CUICellContainer* m_pParentDragDropList = this;
    bool vertical = false, grow = false;
    int rotations = 0, grows = 0, compacts = 0, reinits = 0;
    void ReinitSize() { ++reinits; }
    bool GetVerticalPlacement() { ++rotations; return vertical; }
    bool IsAutoGrow() { return grow; }
    void Grow() { ++grows; m_cells.resize(++m_cellsCapacity.y * m_cellsCapacity.x); }
    void Compact() { ++compacts; m_cells[4] = {}; }
    UI_CELLS_VEC m_cells_to_draw;
    int scroll_reads = 0;
    Ivector2 TopVisibleCell() { ++scroll_reads; return {0, 1}; }
    u32 GetCellsInRange(const Irect&, UI_CELLS_VEC&);
    void check_tiles(Irect tgt_cells)
    {
        GetCellsInRange(tgt_cells, m_cells_to_draw);
        for (int x = 0; x <= tgt_cells.width(); ++x)
            for (int y = 0; y <= tgt_cells.height(); ++y)
            {
#include "tile.inl"
                R_ASSERT(ui_cell.m_item == GetCellAt({x + tgt_cells.x1, y + tgt_cells.y1}).m_item);
            }
    }
    bool ValidCell(const Ivector2&) const;
    CUICell& GetCellAt(const Ivector2&);
    bool IsRoomFree(const Ivector2&, const Ivector2&);
    bool HasFreeSpace(const Ivector2&);
    Ivector2 FindFreeCell(const Ivector2&);
};

#include "grid.inl"

static void expect(Ivector2 actual, int x, int y)
{
    R_ASSERT(actual.x == x && actual.y == y);
}

// Compare with a direct rectangle test independent of the production scan.
static void rectangular_grid()
{
    CUICellContainer g;
    g.m_cellsCapacity = {4,3};
    g.m_cells.resize(12);
    for (int mask = 0; mask < 4096; ++mask)
    {
        for (int i = 0; i < 12; ++i)
            g.m_cells[i].m_item = mask & (1 << i) ? &g : nullptr;
        for (bool vertical : {false,true})
        {
            g.vertical = vertical;
            for (int w = 0; w <= 5; ++w)
                for (int h = 0; h <= 4; ++h)
                {
                    const Ivector2 size = vertical ? Ivector2{h,w} : Ivector2{w,h};
                    bool found = false;
                    for (int y = 0; !found && y + h <= 3; ++y)
                        for (int x = 0; !found && x + w <= 4; ++x)
                        {
                            bool clear = true;
                            for (int dy = 0; dy < h; ++dy)
                                for (int dx = 0; dx < w; ++dx)
                                    if (mask & (1 << ((y+dy)*4+x+dx))) clear = false;
                            if (!clear) continue;
                            expect(g.FindFreeCell(size), x, y);
                            found = true;
                        }
                    R_ASSERT(g.HasFreeSpace(size) == found);
                }
        }
    }
    R_ASSERT(!g.grows && !g.compacts);
    g.m_cellsCapacity = {0,0};
    g.m_cells.clear();
    R_ASSERT(!g.HasFreeSpace({1,1}));
}

static void overlapping_candidates()
{
    CUICellContainer g;
    g.m_cellsCapacity = {64,2};
    g.m_cells.resize(128);
    // One occupied cell rules out every start in columns 0 through 31.
    g.m_cells[64+31].m_item = &g;
    CUICell::checks = 0;
    expect(g.FindFreeCell({32,2}), 32, 0);
    R_ASSERT(CUICell::checks <= 128);
}

static void grow_in_display_orientation()
{
    CUICellContainer g;
    g.vertical = g.grow = true;
    for (auto& cell : g.m_cells) cell.m_item = &g;
    CUICell::checks = 0;
    const auto pos = g.FindFreeCell({2,1});
    expect(pos, 0, 3);
    R_ASSERT(g.grows == 2 && !g.compacts);
    R_ASSERT(g.rotations == 1);
    R_ASSERT(CUICell::checks <= 12);
    R_ASSERT(g.IsRoomFree(pos, {2,1}));

    // A free cell on the previous last row can begin the first new fit.
    CUICellContainer edge;
    edge.grow = true;
    for (auto& cell : edge.m_cells) cell.m_item = &edge;
    edge.m_cells[8].m_item = nullptr;
    expect(edge.FindFreeCell({1,2}), 2, 2);
    R_ASSERT(edge.grows == 1 && !edge.compacts);

    CUICellContainer tall;
    tall.grow = true;
    expect(tall.FindFreeCell({2,5}), 0, 0);
    R_ASSERT(tall.grows == 2 && !tall.compacts);

    CUICellContainer single;
    single.grow = true;
    for (auto& cell : single.m_cells) cell.m_item = &single;
    CUICell::checks = 0;
    expect(single.FindFreeCell({1,1}), 0, 3);
    R_ASSERT(CUICell::checks == 10);
}

static void scrolled_tiles()
{
    CUICellContainer g;
    // Repeated cells and holes must keep their positions in the visible rectangle.
    g.m_cells[3].m_item = g.m_cells[6].m_item = &g;
    g.m_cells[7].m_item = &g.m_cells[7];
    g.m_cells[5].m_item = &g.m_cells[5];
    g.check_tiles({0,1,2,2});
    R_ASSERT(g.scroll_reads == 0);
    g.m_cells[2].m_item = &g.m_cells[2];
    g.check_tiles({1,0,2,0});
    R_ASSERT(g.scroll_reads == 0);
}

// A list with no room left keeps the item past its frame: a fixed list after compacting, an item taller or wider
// than the list. Cells already placed stay where they were.
static void overflow_past_the_frame()
{
    CUICellContainer full;
    for (auto& cell : full.m_cells) cell.m_item = &full;
    expect(full.FindFreeCell({2,2}), 0, 3);
    R_ASSERT(full.compacts == 1 && full.grows == 2);
    R_ASSERT(full.m_cellsCapacity.x == 3 && full.m_cellsCapacity.y == 5);

    CUICellContainer slot; // a weapon slot: 2 columns, 6 rows, icons turned upright
    slot.vertical = true;
    slot.m_cellsCapacity = {2,6};
    slot.m_cells.assign(12, CUICell{});
    const auto upright = slot.FindFreeCell({7,2});
    expect(upright, 0, 0);
    R_ASSERT(slot.compacts == 1 && slot.grows == 1);
    R_ASSERT(slot.IsRoomFree(upright, {7,2}));

    for (bool grow : {false, true})
    {
        CUICellContainer narrow;
        narrow.grow = grow;
        int marks[9];
        for (int i = 0; i < 9; ++i) narrow.m_cells[i].m_item = &marks[i];
        logged = 0;
        const auto wide = narrow.FindFreeCell({5,1});
        expect(wide, 0, 3);
        R_ASSERT(narrow.m_cellsCapacity.x == 5 && narrow.reinits == 1);
        for (int y = 0; y < 3; ++y)
            for (int x = 0; x < 5; ++x)
            {
                const bool compacted = !grow && x == 1 && y == 1; // the stub's Compact frees cell 4
                R_ASSERT(narrow.GetCellAt({x,y}).m_item == (x < 3 && !compacted ? &marks[y * 3 + x] : nullptr));
            }
        R_ASSERT(narrow.IsRoomFree(wide, {5,1}));
        R_ASSERT(logged == 1);
    }

    // An empty fixed list wider than the item is widened without rows.
    CUICellContainer empty;
    expect(empty.FindFreeCell({4,1}), 0, 0);
    R_ASSERT(empty.m_cellsCapacity.x == 4 && empty.grows == 0);
}

int main()
{
    overflow_past_the_frame();
    scrolled_tiles();
    grow_in_display_orientation();
    rectangular_grid();
    overlapping_candidates();
    CUICellContainer g;
    R_ASSERT(!g.IsRoomFree({-1,0}, {1,1}));
    R_ASSERT(!g.IsRoomFree({0,3}, {1,1}));
    R_ASSERT(g.IsRoomFree({0,0}, {1,1}));
    g.rotations = 0;
    R_ASSERT(g.HasFreeSpace({1,1}) && g.rotations <= 1);
    for (bool vertical : {false, true})
    {
        g.vertical = vertical;
        for (int mask = 0; mask < 512; ++mask)
        {
            for (int i = 0; i < 9; ++i)
                g.m_cells[i].m_item = mask & (1 << i) ? &g : nullptr;
            for (Ivector2 size : {Ivector2{1,1}, {2,1}, {1,2}, {2,2}})
            {
                const int w = vertical ? size.y : size.x, h = vertical ? size.x : size.y;
                bool found = false;
                for (int i = 0; i < 9; ++i)
                {
                    if (i % 3 + w > 3 || i / 3 + h > 3) continue;
                    const int row = (1 << w) - 1;
                    if ((mask >> i) & (row | (h == 2 ? row << 3 : 0))) continue;
                    expect(g.FindFreeCell(size), i % 3, i / 3);
                    found = true;
                    break;
                }
                R_ASSERT(g.HasFreeSpace(size) == found);
            }
        }
    }
    expect(g.FindFreeCell({1,1}), 1, 1);
    g.m_cells[4].m_item = &g;
    g.grow = true;
    expect(g.FindFreeCell({1,1}), 0, 3);
    auto& held = g.GetCellAt({0,0});
    g.rotations = 0;
    expect(g.FindFreeCell({1,1}), 0, 3);
    R_ASSERT(g.rotations <= 1);
    held.m_item = nullptr;
    expect(g.FindFreeCell({1,1}), 0, 0);
    std::fill(g.m_cells.begin(), g.m_cells.end(), CUICell{});
    expect(g.FindFreeCell({2,1}), 0, 0);
    R_ASSERT(g.grows == 1 && g.compacts == 1);
}
