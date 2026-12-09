#include <algorithm>
#include <cstdlib>
#include <cstdio>
#include <vector>

#define R_ASSERT(test) do { if (!(test)) { std::fprintf(stderr, "failed: %s\n", #test); std::exit(1); } } while (false)
#define R_ASSERT2(test, message) R_ASSERT(test)

struct Ivector2 { int x, y; };
struct CUICell
{
    void* m_item = nullptr;
    bool main = false;
    bool Empty() { return !m_item; }
};

struct CUICellContainer
{
    Ivector2 m_cellsCapacity{3, 3};
    std::vector<CUICell> m_cells = std::vector<CUICell>(9);
    CUICellContainer* m_pParentDragDropList = this;
    bool vertical = false, grow = false;
    int rotations = 0, grows = 0, compacts = 0;
    bool GetVerticalPlacement() { ++rotations; return vertical; }
    bool IsAutoGrow() { return grow; }
    void Grow() { ++grows; m_cells.resize(++m_cellsCapacity.y * m_cellsCapacity.x); }
    void Compact() { ++compacts; m_cells[4] = {}; }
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

int main()
{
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
