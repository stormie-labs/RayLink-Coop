// Executes the engine's own CUIWindow::DetachChild, DetachAll, SetKeyboardCapture and OnKeyboardAction
// (xrGame/ui/UIWindow.cpp), cut out by tests/tools/test_ui_keyboard_capture.py into ui_keyboard_capture.inc, over a
// stand-in of the window class.
//
// An edit box that has the keyboard is named by every window above it (m_pKeyboardCapturer, parent by parent). A page that
// is built again (CUIScrollView::Clear -> DetachAll) detaches the rows, and an AutoDelete row is freed at the next Update
// (CollectGarbage). A window must never keep a detached child as its keyboard capturer: the next key goes to it
// (OnKeyboardAction) and the next field that takes the keyboard tells it so (SetKeyboardCapture -> SendMessage), both on
// freed memory. The options window of the game crashed so when a field had the keyboard and a tab was clicked.
// Freed windows are not deleted here: they are marked, and any call that reaches one is a failure.
// One scenario per run: ui_keyboard_capture.exe <scenario>.
#include <algorithm>
#include <cstdio>
#include <cstring>
#include <vector>

namespace
{
int g_failures = 0;
void check(bool ok, const char* what)
{
	if (!ok)
	{
		std::fprintf(stderr, "FAIL: %s\n", what);
		++g_failures;
	}
}
} // namespace

typedef short s16;
enum EUIMessages
{
	WINDOW_KEYBOARD_CAPTURE_LOST = 1,
	EDIT_TEXT_COMMIT,
};
#define R_ASSERT(x) check(!!(x), #x)
struct xrCriticalSection
{
};
struct xrCriticalSectionGuard
{
	explicit xrCriticalSectionGuard(xrCriticalSection&) {}
};

class CUIWindow
{
public:
	typedef std::vector<CUIWindow*> WINDOW_LIST;
	typedef WINDOW_LIST::iterator WINDOW_LIST_it;

	explicit CUIWindow(const char* name, bool auto_delete = false) : m_name(name), m_bAutoDelete(auto_delete) {}
	virtual ~CUIWindow() = default;

	void AttachChild(CUIWindow* child)
	{
		child->m_pParentWnd = this;
		m_ChildWndList.push_back(child);
	}
	virtual void DetachChild(CUIWindow* pChild);
	void DetachAll();
	void SetParent(CUIWindow* parent) { m_pParentWnd = parent; }
	CUIWindow* GetParent() const { return m_pParentWnd; }
	bool IsAutoDelete() { return m_bAutoDelete; }
	bool IsEnabled() { return true; }
	virtual bool OnKeyboardAction(int dik, EUIMessages keyboard_action);
	void SetKeyboardCapture(CUIWindow* pChildWindow, bool capture_status);
	virtual void SendMessage(CUIWindow* pWnd, s16 msg, void* pData = NULL)
	{
		touch("a message");
		xrCriticalSectionGuard guard(csUi);
		for (CUIWindow* child : m_ChildWndList)
			if (child->IsEnabled())
				child->SendMessage(pWnd, msg, pData);
	}

	// CollectGarbage frees the windows that DetachChild queued; here they are only marked.
	void CollectGarbage()
	{
		for (CUIWindow* w : m_ChildWndToDelete)
			w->free_tree();
		m_ChildWndToDelete.clear();
	}
	void free_tree()
	{
		m_freed = true;
		for (CUIWindow* child : m_ChildWndList)
			child->free_tree();
	}
	CUIWindow* capturer() const { return m_pKeyboardCapturer; }

protected:
	void touch(const char* what)
	{
		if (m_freed)
		{
			std::fprintf(stderr, "FAIL: %s reached the freed window %s\n", what, m_name);
			++g_failures;
		}
	}

	const char* m_name;
	xrCriticalSection csUi;
	WINDOW_LIST m_ChildWndList;
	WINDOW_LIST m_ChildWndToDelete;
	CUIWindow* m_pParentWnd = NULL;
	CUIWindow* m_pKeyboardCapturer = NULL;
	bool m_bAutoDelete;
	bool m_freed = false;
};

// UIWindow.cpp keeps the mouse capture in a static stack; nothing of it is in play here.
static void erase_capture_subtree(CUIWindow*) {}

#include "ui_keyboard_capture.inc"

// The edit box of the game (CUICustomEdit): it takes the keyboard through its parent, takes keys only while it has the
// focus, and counts them.
class Edit : public CUIWindow
{
public:
	explicit Edit(const char* name) : CUIWindow(name, true) {}
	void focus()
	{
		GetParent()->SetKeyboardCapture(this, true);
		focused = true;
	}
	bool OnKeyboardAction(int, EUIMessages) override
	{
		touch("a key");
		if (!focused)
			return false;
		++keys;
		return true;
	}
	void SendMessage(CUIWindow*, s16 msg, void*) override
	{
		touch("a message");
		if (msg == WINDOW_KEYBOARD_CAPTURE_LOST)
			focused = false;
	}
	bool focused = false;
	int keys = 0;
};

namespace
{
const int KEY = 14; // DIK_BACK: the player deletes a letter of the name

// The options window: dialog -> scroll view -> pad -> rows (AutoDelete) -> one edit box each.
struct Page
{
	CUIWindow dialog{"dialog"};
	CUIWindow scroll{"scroll"};
	CUIWindow pad{"pad"};
	std::vector<CUIWindow*> rows;
	std::vector<Edit*> edits;
	Page()
	{
		dialog.AttachChild(&scroll);
		scroll.AttachChild(&pad);
	}
	Edit* add_row(const char* row_name, const char* edit_name)
	{
		CUIWindow* row = new CUIWindow(row_name, true);
		Edit* edit = new Edit(edit_name);
		row->AttachChild(edit);
		pad.AttachChild(row);
		rows.push_back(row);
		edits.push_back(edit);
		return edit;
	}
	// The next Update of the window: what was detached is freed.
	void update() { pad.CollectGarbage(); }
	bool names(const CUIWindow* w) const
	{
		const CUIWindow* chain[] = {&dialog, &scroll, &pad};
		for (const CUIWindow* c : chain)
			if (c->capturer() == w)
				return true;
		return false;
	}
	~Page()
	{
		for (Edit* e : edits)
			delete e;
		for (CUIWindow* r : rows)
			delete r;
	}
};

// A field has the keyboard, a tab rebuilds the page, the player presses a key.
void key_after_rebuild()
{
	Page p;
	Edit* nick = p.add_row("row_nick", "edit_nick");
	nick->focus();
	check(p.pad.capturer() == p.rows[0] && p.dialog.capturer() == &p.scroll, "the field has the keyboard through the chain");
	p.pad.DetachAll();
	check(!p.names(p.rows[0]), "the rebuilt page names no detached row as its keyboard capturer");
	p.update();
	p.add_row("row_port", "edit_port");
	p.dialog.OnKeyboardAction(KEY, EUIMessages(0));
}

// A field has the keyboard, a tab rebuilds the page, the player clicks a field of the new page.
void focus_after_rebuild()
{
	Page p;
	p.add_row("row_nick", "edit_nick")->focus();
	p.pad.DetachAll();
	p.update();
	Edit* port = p.add_row("row_port", "edit_port");
	port->focus();
	check(p.pad.capturer() == p.rows[1], "the new field has the keyboard");
	p.dialog.OnKeyboardAction(KEY, EUIMessages(0));
	check(port->keys == 1, "and gets the key");
}

// One row is taken out of the page (CUIScrollView::RemoveWindow): the one that has the keyboard.
void remove_focused_row()
{
	Page p;
	p.add_row("row_nick", "edit_nick")->focus();
	Edit* port = p.add_row("row_port", "edit_port");
	p.pad.DetachChild(p.rows[0]);
	check(!p.names(p.rows[0]), "the removed row is no keyboard capturer");
	p.update();
	p.dialog.OnKeyboardAction(KEY, EUIMessages(0));
	port->focus();
	p.dialog.OnKeyboardAction(KEY, EUIMessages(0));
	check(port->keys == 1, "the other field takes the keyboard and the key");
}

// Another row goes: the field that has the keyboard keeps it.
void remove_other_row()
{
	Page p;
	Edit* nick = p.add_row("row_nick", "edit_nick");
	p.add_row("row_port", "edit_port");
	nick->focus();
	p.pad.DetachChild(p.rows[1]);
	p.update();
	check(p.pad.capturer() == p.rows[0] && p.dialog.capturer() == &p.scroll, "the chain of the field stays");
	p.dialog.OnKeyboardAction(KEY, EUIMessages(0));
	check(nick->keys == 1, "the field still gets the keys");
}
} // namespace

int main(int argc, char** argv)
{
	const char* scenario = argc > 1 ? argv[1] : "";
	if (!std::strcmp(scenario, "key_after_rebuild"))
		key_after_rebuild();
	else if (!std::strcmp(scenario, "focus_after_rebuild"))
		focus_after_rebuild();
	else if (!std::strcmp(scenario, "remove_focused_row"))
		remove_focused_row();
	else if (!std::strcmp(scenario, "remove_other_row"))
		remove_other_row();
	else
	{
		std::fprintf(stderr, "unknown scenario '%s'\n", scenario);
		return 2;
	}
	std::printf("%s: %d failure(s)\n", scenario, g_failures);
	return g_failures == 0 ? 0 : 1;
}
