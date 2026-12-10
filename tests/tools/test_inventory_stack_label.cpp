#include <algorithm>
#define CHECK(expr) do { if (!(expr)) { std::fprintf(stderr, "failed: %s\n", #expr); return 1; } } while (false)
#include <cstdio>
#include <string>
#include <vector>

using u32 = unsigned;
using string32 = char[32];
static unsigned formats, visits;

template<class... Args>
void xr_sprintf(string32& out, const char* format, Args... args)
{
    ++formats;
    sprintf_s(out, format, args...);
}

struct Label
{
    std::string text;
    bool shown{};
    Label* TextItemControl() { return this; }
    void SetText(const char* value) { text = value; }
    void Show(bool value) { shown = value; }
};

struct Icon
{
    u32 color{}, writes{};
    void SetTextureColor(u32 value) { color = value; ++writes; }
    u32 GetTextureColor() const { return color; }
};

struct SIconLayer
{
    Icon* m_icon{};
    int m_name{}, offset{}, m_scale{};
};
template<class T> using xr_vector = std::vector<T>;

struct CUICellItem
{
    bool helper{};
    bool IsHelper() { ++visits; return helper; }
    Icon tint;
    void Update() {}
    void UpdateConditionProgressBar() {}
    bool Heading() const { return false; }
    void SetTextureColor(u32 value) { tint.SetTextureColor(value); }
    u32 GetTextureColor() const { return tint.color; }
};

struct CUIInventoryCellItem : CUICellItem
{
    using inherited = CUICellItem;
    xr_vector<SIconLayer*> m_layers;
    Icon created;
    Icon* InitLayer(Icon* icon, int, int, bool, int)
    {
        if (icon) return icon;
        created.SetTextureColor(GetTextureColor());
        return &created;
    }
    void Update();
    void SetTextureColor(u32 color);
    Label* m_text{};
    std::vector<CUICellItem*> m_childs;
    u32 ChildsCount() const { return static_cast<u32>(m_childs.size()); }
    bool IsHelperOrHasHelperChild();
    void UpdateItemText();
};

#include "label.inl"

int main()
{
    Label label;
    CUIInventoryCellItem stack;
    stack.m_text = &label;
    CUICellItem ordinary, helper{true};
    stack.m_childs.assign(300, &ordinary);
    stack.UpdateItemText();
    CHECK(label.shown && label.text == "x301");
    stack.m_childs.front() = stack.m_childs.back() = &helper;
    visits = 0;
    stack.UpdateItemText();
    CHECK(label.shown && label.text == "x300" && visits <= 2);
    stack.helper = true;
    visits = 0;
    CHECK(stack.IsHelperOrHasHelperChild() && visits == 1);
    stack.m_childs.clear();
    stack.UpdateItemText();
    CHECK(label.shown && label.text == "x0");
    stack.helper = false;
    formats = 0;
    stack.UpdateItemText();
    CHECK(!label.shown && label.text.empty() && formats == 0);
    stack.m_childs.push_back(&ordinary);
    stack.UpdateItemText();
    CHECK(label.shown && label.text == "x2");

    Icon existing;
    SIconLayer oldLayer{&existing}, newLayer;
    stack.m_layers = {&oldLayer, &newLayer};
    stack.tint.color = 0xff123456;
    stack.Update();
    CHECK(newLayer.m_icon == &stack.created);
    CHECK(existing.color == stack.tint.color && stack.created.color == stack.tint.color);
    CHECK(existing.writes == 1 && stack.created.writes == 1);
    stack.m_childs = {&helper};
    stack.Update();
    CHECK(existing.color == 0xffffffff && stack.created.color == 0xffffffff);
    stack.m_childs.clear();
    stack.helper = true;
    stack.Update();
    CHECK(existing.color == 0xbbbbbbbb && stack.created.color == 0xbbbbbbbb);
    CHECK(existing.writes == 3 && stack.created.writes == 3);
}
