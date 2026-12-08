"""S rules of tools/check_static.py, the lua_api family: the shape of our Lua modules, the shared API they call and dead
definitions.

  S11  dead definitions (OWN-12, TOOL-5; warn): a global function of our Lua that nothing names, a function of the coop
       C++ that only tests/ call, a tool at the top of tools/ that no file outside tests/ and the history names
  S24  identity by nick (BUG-4; warn): a comparison with a nick
  S25  Lua format (LUA-8; ceiling): an indent of spaces among tabs, a file indented with spaces (one row of its
       lines), a statement after `end` or before `if` on its line, `;` between statements
  S27  a function put into a foreign table outside coop_mods_core.wrap (LUA-9; ceiling)
  S28  a global that aliases a file-level local (LUA-4; warn)
  S29  how many of our scripts call send_event or hand it on (LUA-3; ceiling, one total for the tree)
  S30  own trust wrappers (BUG-20): `local function trust(`, `local trust = function(` and `(x)pcall(<x>.pass` are
       frozen; a coop_trust.pass whose verdict is thrown away (the next return ignores it, or the call is a statement)
       is a warning
  S37  the verbs, the identity stand-ins and `mod` of coop_mods_core in common Lua (LUA-1; ceiling)

What the rules read of a script: the code with comments dropped and strings emptied (check_layers.Source.code), its
function heads (Tree.lua_heads), and the layer rules' view (layers.lua_rules.Script: the code with strings blanked to
their length, Script.masked, beside the code with strings, Script.text, at the same offsets). A receiver (`core.on`,
`xe.foo =`) is named by lua_rules.Resolver: an alias, a getter, `mod("x")` / `coop_util.module("x")`, `_G.x`.
"""
from __future__ import annotations

import bisect
import pathlib
import re
import weakref
from collections import Counter, defaultdict
from dataclasses import dataclass
from typing import Iterator, Optional

import check_layers
from layers import lua_rules

from .base import ASSIGN_HEAD, NAMED_HEAD, Hit, LuaHead, Tree, code_line, hit, line_of, metric, rule

IDENT = re.compile(r"[A-Za-z_]\w*")
LOCAL_NAMES = re.compile(r"\blocal\s+(?!function\b)((?:[A-Za-z_]\w*\s*,\s*)*[A-Za-z_]\w*)")
LOCAL_FUNCTION = re.compile(r"\blocal\s+function\s+([A-Za-z_]\w*)")
FOR_NAMES = re.compile(r"\bfor\s+((?:[A-Za-z_]\w*\s*,\s*)*[A-Za-z_]\w*)\s*(?:=|\bin\b)")
BRACKET_OPEN = re.compile(r"[{(\[]")
BRACKET_CLOSE = re.compile(r"[})\]]")
ADAPTER = re.compile(r"(?:modxml_)?coop_mods_\w*")
# modules the rules name: read as modules even where the tree holds no script of that name (a fixture tree)
KNOWN_MODULES = frozenset({"coop_mods_core", "coop_trust"})


def names_of(group: str) -> list[str]:
    return [n.strip() for n in group.split(",")]


# ---- the Lua model: what a file defines, its top level and its scopes ------------------------------------------------

@dataclass
class Def:
    """A named function of a file, from its head: the name as written (`f`, `M.f`), whether it is a local."""
    name: str
    local: bool
    pos: int   # offset of the name in Source.code
    line: int
    head: LuaHead


class LuaFile:
    """What the Lua rules need of one script, computed once: its function heads and which of them sit at the top
    level, the file-level locals, the depth of brackets at an offset (a table constructor, a call's arguments), and the
    map from an offset of Source.code to the same place in Script.masked."""

    def __init__(self, tree: Tree, src: check_layers.Source, script: lua_rules.Script) -> None:
        self.src = src
        self.script = script
        self.module = pathlib.PurePosixPath(src.path).stem
        code = src.code
        self.starts = check_layers.line_starts(code)
        self.heads = tree.lua_heads(src)
        self.top: list[check_layers.LuaFunction] = []
        last_end = -1
        for span in sorted((h.span for h in self.heads), key=lambda f: (f.start, -f.end)):
            if span.start > last_end:
                self.top.append(span)
                last_end = span.end
        self.top_starts = [f.start for f in self.top]
        self.defs = [d for d in (self._def(h) for h in self.heads) if d is not None]
        self._opens = [m.start() for m in BRACKET_OPEN.finditer(code)]
        self._closes = [m.start() for m in BRACKET_CLOSE.finditer(code)]
        self.file_locals: list[tuple[str, int]] = []  # (name, offset of its declaration)
        for m in LOCAL_FUNCTION.finditer(code):
            if self.at_top(m.start()):
                self.file_locals.append((m.group(1), m.start()))
        for m in LOCAL_NAMES.finditer(code):
            if self.at_top(m.start()):
                self.file_locals.extend((n, m.start()) for n in names_of(m.group(1)))
        self._code_at, self._kept_at = shared_stretches(src)
        self._scopes: Optional[Scopes] = None

    def _def(self, h: LuaHead) -> Optional[Def]:
        if not h.head:
            return None
        code = self.src.code
        named = NAMED_HEAD.match(code, h.keyword + len("function"))
        if named:
            pos = named.start(1)
        else:
            assign = ASSIGN_HEAD.search(code, max(0, h.keyword - 200), h.keyword)
            if not assign:
                return None
            pos = assign.start(2)
        return Def(h.head, h.span.local, pos, line_of(self.starts, pos), h)

    def at_top(self, pos: int) -> bool:
        """pos lies outside every function body (the head of a top-level function is outside too)."""
        i = bisect.bisect_right(self.top_starts, pos) - 1
        return i < 0 or pos >= self.top[i].end

    def depth(self, pos: int) -> int:
        """Brackets open at pos: 0 at a statement of a block, more inside a table constructor or a call."""
        return bisect.bisect_left(self._opens, pos) - bisect.bisect_left(self._closes, pos)

    def local_before(self, name: str, pos: int) -> bool:
        return any(n == name and at < pos for n, at in self.file_locals)

    def to_masked(self, pos: int) -> int:
        """The offset in Script.masked of an offset of Source.code outside a string."""
        i = bisect.bisect_right(self._code_at, pos) - 1
        return self._kept_at[i] + pos - self._code_at[i]

    def scopes(self, model: "LuaModel") -> "Scopes":
        if self._scopes is None:
            self._scopes = Scopes(self, model)
        return self._scopes


def shared_stretches(src: check_layers.Source) -> tuple[list[int], list[int]]:
    """Where each stretch Source.code and Source.code_strings share starts, in each text (Script.masked keeps the
    offsets of code_strings). The texts differ only at a string token, kept whole in one and emptied in the other, the
    split check_layers.strip_both makes."""
    code_at, kept_at = [0], [0]
    c = k = r = 0
    for m in check_layers.LUA_TOKENS.finditer(src.raw):
        c += m.start() - r
        k += m.start() - r
        body = m.group(0)
        breaks = body.count("\n")
        if body.startswith("--"):
            c += 1 + breaks
            k += 1 + breaks
        else:
            c += 2 + breaks
            k += len(body)
        r = m.end()
        code_at.append(c)
        kept_at.append(k)
    return code_at, kept_at


class LuaModel:
    """Our scripts as the Lua rules read them, built once per tree."""

    def __init__(self, tree: Tree) -> None:
        self.tree = tree
        self.modules = frozenset({pathlib.PurePosixPath(s.path).stem.lower() for s in tree.sources if s.lang == "lua"}
                                 | KNOWN_MODULES)
        sources = tree.lua()
        self.ours = frozenset(pathlib.PurePosixPath(s.path).stem.lower() for s in sources)
        self.scripts = {s.path: s for s in lua_rules.scripts_of(sources, tree.layer_of)}
        self._files: dict[str, LuaFile] = {}
        self._sources = {s.path: s for s in sources}

    def script(self, src: check_layers.Source) -> lua_rules.Script:
        return self.scripts[src.path]

    def resolver(self, src: check_layers.Source) -> lua_rules.Resolver:
        return self.scripts[src.path].resolver(self.modules)

    def file(self, src: check_layers.Source) -> LuaFile:
        lf = self._files.get(src.path)
        if lf is None:
            lf = LuaFile(self.tree, src, self.scripts[src.path])
            self._files[src.path] = lf
        return lf

    def files(self) -> list[LuaFile]:
        return [self.file(src) for src in self._sources.values()]


_MODELS: "weakref.WeakKeyDictionary[Tree, LuaModel]" = weakref.WeakKeyDictionary()


def lua_model(tree: Tree) -> LuaModel:
    model = _MODELS.get(tree)
    if model is None:
        model = LuaModel(tree)
        _MODELS[tree] = model
    return model


@dataclass
class Scope:
    """A function body in Script.masked offsets, with its parameters."""
    start: int
    end: int
    params: tuple[str, ...]


@dataclass
class Decl:
    """A declaration of names in Script.masked: `local a, b = ...` (kind "local", init: the expression of the name),
    `local function f` ("function"), `for k, v` ("for"); owner: the innermost function it stands in (None: the file)."""
    pos: int
    names: tuple[str, ...]
    kind: str
    inits: tuple[Optional[str], ...]
    owner: Optional[int]


class Scopes:
    """The lexical view S27 needs: which function bodies enclose an offset, and the nearest declaration of a name in the
    innermost of them that declares it (its parameters first), else at the file level."""

    def __init__(self, lf: LuaFile, model: LuaModel) -> None:
        masked, text = lf.script.masked, lf.script.text
        self.funcs = sorted((Scope(lf.to_masked(h.span.start), lf.to_masked(h.span.end), h.params) for h in lf.heads),
                            key=lambda f: (f.start, -f.end))
        self._starts = [f.start for f in self.funcs]
        self.decls: list[Decl] = []
        for m in LOCAL_FUNCTION.finditer(masked):
            self._add(m.start(), (m.group(1),), "function", (None,))
        for m in FOR_NAMES.finditer(masked):
            names = tuple(names_of(m.group(1)))
            self._add(m.start(), names, "for", (None,) * len(names))
        for m in LOCAL_NAMES.finditer(masked):
            names = tuple(names_of(m.group(1)))
            inits: list[Optional[str]] = [None] * len(names)
            eq = re.match(r"[ \t]*=(?!=)", masked[m.end():])
            if eq:
                start = m.end() + eq.end()
                stop = masked.find("\n", start)
                stop = len(masked) if stop < 0 else stop
                for i, (a, b) in enumerate(lua_rules.split_top(masked, start, stop)[:len(names)]):
                    inits[i] = text[a:b].strip()
            self._add(m.start(), names, "local", tuple(inits))
        self.decls.sort(key=lambda d: d.pos)

    def enclosing(self, pos: int) -> list[int]:
        """The functions whose body holds pos, innermost first."""
        funcs = self.funcs
        found = [i for i in range(bisect.bisect_right(self._starts, pos)) if funcs[i].start <= pos < funcs[i].end]
        return sorted(found, key=lambda i: funcs[i].end - funcs[i].start)

    def innermost(self, pos: int) -> Optional[int]:
        """The function whose body holds pos and starts last: a body nested in another starts after it."""
        for i in range(bisect.bisect_right(self._starts, pos) - 1, -1, -1):
            if pos < self.funcs[i].end:
                return i
        return None

    def _add(self, pos: int, names: tuple[str, ...], kind: str, inits: tuple[Optional[str], ...]) -> None:
        self.decls.append(Decl(pos, names, kind, inits, self.innermost(pos)))

    def lookup(self, name: str, pos: int) -> Optional[tuple[str, Optional[str]]]:
        """(kind, init) of the declaration of name that pos sees: "param", "for", "function" or "local" with its
        expression; None for a global."""
        for owner in [*self.enclosing(pos), None]:
            if owner is not None and name in self.funcs[owner].params:
                return "param", None
            found: Optional[tuple[str, Optional[str]]] = None
            for d in self.decls:
                if d.pos >= pos:
                    break
                if d.owner == owner and name in d.names:
                    found = d.kind, d.inits[d.names.index(name)] if d.kind == "local" else None
            if found:
                return found
        return None


def lua_files(tree: Tree) -> list[LuaFile]:
    """The LuaFile of each of our scripts, built once per tree."""
    return lua_model(tree).files()


# ---- dead definitions (S11) ------------------------------------------------------------------------------------------

S11_WHY = ("a definition nothing uses (OWN-12, TOOL-5): a Lua global goes, or PUBLIC_LUA_API names it; a C++ helper "
           "only the tests call moves to tests/support, or PUBLIC_CPP_API names it; a tool goes with its tests and "
           "mentions")
# The Lua functions docs/COOP_API.md and docs/contracts/ name for mods: S11 asks no caller of them.
PUBLIC_LUA_API = frozenset({
    ("coop_game_settings", "creator"),
    ("coop_main", "add_event_handler"),
    ("coop_main", "add_level_handler"),
    ("coop_main", "on_event"),
    ("coop_main", "remove_event_handler"),  # the header of coop_main.script lists it "For addons"
    ("coop_mode", "add_death_listener"),
    ("coop_mode", "facts_of"),
    ("coop_mode", "hook"),
    ("coop_mode", "install"),
    ("coop_mode", "when_srv"),
    ("coop_mode", "writes"),
    ("coop_mods_core", "on"),
    ("coop_mods_core", "publish"),
    ("coop_quests_core", "part"),
    ("coop_route", "print_timing_frames"),  # docs/COOP_API.md, per-frame diagnostics for add-ons
    ("coop_route", "timing_frames"),
    ("coop_quests_core", "set_part"),
    ("coop_srv_levels", "elsewhere_text"),
    ("coop_srv_levels_brain", "caches_now"),
    ("coop_srv_storyline", "client_may_write"),
    ("coop_srv_storyline", "may_take"),
    ("coop_srv_task_audience", "sees_character"),
    ("coop_trust", "pass"),
})
# C++ functions a contract outside the engine holds: the header of coop_world_parent_rules.h says the launcher's port
# (rl-core) follows it and the unit tests pin it, so the tests are its only callers in this tree.
WORLD_PARENT = "engine/src/xrCoop/srv/coop_world_parent_rules.h"
PUBLIC_CPP_API = frozenset({
    (WORLD_PARENT, "filter_environment"),
    (WORLD_PARENT, "port_candidates"),
    (WORLD_PARENT, "utf8_to_cp1251"),
    (WORLD_PARENT, "world_fsgame"),
})
# A handler: the stock loader calls every script's on_game_start / on_game_load by its name, the binders and the event
# tables call on_<event>; such a name has no caller to find.
HANDLER = re.compile(r"on_\w+")
LUA_MEMBER = re.compile(r"([A-Za-z_]\w*|[\])}])\s*[.:]\s*([A-Za-z_]\w*)")
LUA_LITERAL = re.compile(r'"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'|\[(=*)\[.*?\]\1\]', re.S)
CPP_LITERAL = re.compile(r'"(?:[^"\\\n]|\\.)*"')
XML_COMMENT = re.compile(r"<!--.*?(?:-->|\Z)", re.S)
LTX_COMMENT = re.compile(r";[^\n]*")
CPP_CALL_AFTER = re.compile(r"\s*\(")
CPP_MEMBER_BEFORE = re.compile(r"(?:->|\.)\s*$")
CPP_TEST_SUFFIXES = (".cpp", ".h", ".hpp", ".inl", ".inc")
HEADER_SUFFIXES = (".h", ".hpp", ".inl")
TOOL_SUFFIXES = (".ps1", ".py", ".cmd")
TOOL_EXT = re.compile(r"\.(?:ps1|py|cmd)\b", re.I)
PY_IMPORT = re.compile(r"^[ \t]*(?:from[ \t]+([\w.]+)[ \t]+import\b|import[ \t]+([\w.]+(?:[ \t]*,[ \t]*[\w.]+)*))",
                       re.M)
PY_LOAD = re.compile(r"""(?:import_module|__import__)\s*\(\s*["']([\w.]+)["']|\s-m\s+([\w.]+)""")
# where a tool's name counts as a use: the root files, the documents, tools, packaging and the game data. Not tests/
# (TOOL-5: a tool only its tests run is dead), not the history (archived reports, dated plans and reports name tools
# that are gone or going), not an allow list (it names the debt of a tool, not a use of it)
TOOL_REF_FOLDERS = ("docs", "tools", "packaging", "fomod", ".github")
TOOL_HISTORY = ("docs/archive/", "docs/plans/", "docs/reports/")
ALLOW_LIST = re.compile(r"tools/\w+_allow\.txt")


def lua_name_index(tree: Tree) -> tuple[set[tuple[str, str]], set[str], set[str]]:
    """Over every Lua source of the model (ours and stock): `module.name` pairs, names reached as a member of anything
    else (`m.name` of a loaded module, `self:name`), and the words of string literals (`t["name"]`, dispatch tables)."""
    modules = {pathlib.PurePosixPath(s.path).stem for s in tree.sources if s.lang == "lua"}
    qualified: set[tuple[str, str]] = set()
    members: set[str] = set()
    words: set[str] = set()
    for s in tree.sources:
        if s.lang != "lua":
            continue
        pairs = set(LUA_MEMBER.findall(s.code))
        qualified.update(p for p in pairs if p[0] in modules)
        members.update(p[1] for p in pairs if p[0] not in modules)
        words.update(IDENT.findall(" ".join(m.group(0) for m in LUA_LITERAL.finditer(s.code_strings))))
    return qualified, members, words


def config_words(tree: Tree) -> set[str]:
    """The words of the configs (dialog preconditions, condlists, binder sections), comments dropped."""
    out: set[str] = set()
    for folder in check_layers.CONFIG_ROOTS:
        for tf in tree.files(folder, ".ltx", ".xml"):
            text = XML_COMMENT.sub("", tf.raw) if tf.path.lower().endswith(".xml") else LTX_COMMENT.sub("", tf.raw)
            out.update(IDENT.findall(text))
    return out


def cpp_string_words(tree: Tree) -> set[str]:
    """The words of the engine's string literals: a call of Lua by name (`call_named(L, "coop_x", "fn")`,
    `functor("coop_x.fn")`, `lua_getfield(L, -1, "fn")`, a constant that holds the name)."""
    out: set[str] = set()
    for s in tree.sources:
        if s.lang == "cpp" and s.code and not s.data and '"' in s.code_strings:
            for lit in CPP_LITERAL.findall(s.code_strings):
                out.update(IDENT.findall(lit))
    return out


@rule("S11", "warn", S11_WHY)
def s11_lua(tree: Tree) -> Iterator[Hit]:
    """A global function of our Lua that no script, config or engine string names besides its own definition (OWN-12:
    code without a caller is deleted). Its own file may call it bare; another file reaches it as `coop_x.f`, through a
    loaded module (`m.f`) or by its name in a string. tests/lua do not count: a global only the tests call is dead too.
    Locals, fields of a table constructor, test entries (`_x`, S9) and handlers (`on_x`) are not asked.

    The index is by name, so it errs towards silence: a name any Lua names as a member of something else (`x.f`,
    `self:f`), any word of a Lua string, an engine string or a config keeps the global, though the use may be another
    table's field or another module's function of the same name."""
    model = lua_model(tree)
    qualified, members, words = lua_name_index(tree)
    engine = cpp_string_words(tree)
    configs = config_words(tree)
    for lf in model.files():
        found = [d for d in lf.defs if not d.local and "." not in d.name and ":" not in d.name
                 and lf.at_top(d.pos) and lf.depth(d.pos) == 0 and not lf.local_before(d.name, d.pos)]
        if not found:
            continue
        own = Counter(IDENT.findall(lf.src.code_strings))
        defined = Counter(d.name for d in found)
        for d in found:
            name = d.name
            if name.startswith("_") or HANDLER.fullmatch(name) or (lf.module, name) in PUBLIC_LUA_API:
                continue
            if own[name] > defined[name] or (lf.module, name) in qualified:
                continue
            if name in members or name in words or name in engine or name in configs:
                continue
            yield hit("S11", lf.src.path, d.line, code_line(lf.src, d.line),
                      note=f"nothing names {lf.module}.{name}: delete it, or name it in PUBLIC_LUA_API")


def identifiers_in_tests(tree: Tree) -> set[str]:
    """Every identifier of the C++ under tests/, comments dropped."""
    out: set[str] = set()
    for tf in tree.files("tests", *CPP_TEST_SUFFIXES):
        out.update(IDENT.findall(check_layers.cpp_code(tf.raw, False)))
    return out


def file_name(path: str) -> str:
    return path.replace("\\", "/").rsplit("/", 1)[-1].lower()


class Includers:
    """Which C++ sources include a file, by its file name, directly or through the files they include."""

    def __init__(self, tree: Tree) -> None:
        self.by_include: dict[str, list[str]] = defaultdict(list)  # file name -> paths of the sources including it
        for s in tree.sources:
            if s.lang == "cpp":
                for inc in s.includes:
                    self.by_include[file_name(inc)].append(s.path)
        self._memo: dict[str, frozenset[str]] = {}

    def of(self, path: str) -> frozenset[str]:
        """The paths of the sources that reach the file at path through their #include lines."""
        name = file_name(path)
        known = self._memo.get(name)
        if known is not None:
            return known
        seen: set[str] = set()
        todo = [name]
        while todo:
            for user in self.by_include.get(todo.pop(), ()):
                if user not in seen:
                    seen.add(user)
                    todo.append(file_name(user))
        out = frozenset(seen)
        self._memo[name] = out
        return out


@rule("S11", "warn", S11_WHY)
def s11_cpp(tree: Tree) -> Iterator[Hit]:
    """A free function of a namespace of the coop C++ that only tests/ call (OWN-12: a helper only the tests call lives
    in tests/support). Only the files tests can include are asked: the headers of the coop folders and
    engine/src/xrCoop. A use is any naming of it in the engine's C++ that is not its definition or declaration. A
    definition is its file and its name: when two files define one name, a use counts for the file it stands in and the
    files it includes (directly or not). PUBLIC_CPP_API names the functions a contract outside the engine holds."""
    tested = identifiers_in_tests(tree)
    defs: dict[str, list[tuple[check_layers.Source, int]]] = defaultdict(list)
    for src in tree.coop_cpp():
        if not (src.path.startswith("engine/src/xrCoop/") or src.path.lower().endswith(HEADER_SUFFIXES)):
            continue
        cpp = src.cpp or check_layers.parse_cpp(src.path, check_layers.blank_preprocessor(src.code))
        for fn in cpp.functions:
            if (fn.qualifier and fn.qualifier in cpp.namespaces and fn.name in tested
                    and not fn.name.startswith(("~", "operator")) and (src.path, fn.name) not in PUBLIC_CPP_API):
                if all(s.path != src.path for s, _ in defs[fn.name]):
                    defs[fn.name].append((src, fn.head_line or fn.line))
    if not defs:
        return
    includers = Includers(tree)
    named = re.compile(r"(?<![\w])(?:" + check_layers.trie_regex(defs) + r")(?![\w])")
    used: set[tuple[str, str]] = set()  # (path of the definition, name)
    for s in tree.sources:
        if s.lang != "cpp" or s.data or not s.code:
            continue
        code = s.code
        for m in named.finditer(code):
            name = m.group(0)
            owners = defs[name]
            if all((p.path, name) in used for p, _ in owners):
                continue
            before = code[code.rfind("\n", 0, m.start()) + 1:m.start()]
            if (CPP_CALL_AFTER.match(code, m.end()) and not CPP_MEMBER_BEFORE.search(before)
                    and check_layers.is_definition(before)):
                continue
            if len(owners) == 1:
                used.add((owners[0][0].path, name))
                continue
            for p, _ in owners:
                if p.path == s.path or s.path in includers.of(p.path):
                    used.add((p.path, name))
    for name in sorted(defs):
        for src, line in defs[name]:
            if (src.path, name) not in used:
                yield hit("S11", src.path, line, code_line(src, line),
                          note=f"only tests/ call {name}: move it to tests/support, or name it in PUBLIC_CPP_API")


@dataclass
class Named:
    """A text that may name a tool, with its path."""
    path: str
    raw: str


def tool_references(tree: Tree) -> dict[str, set[str]]:
    """Lower-case file name of a tool -> the files that name it (a path, `import x`, `import_module("x")`, `-m x`)."""
    refs: dict[str, set[str]] = defaultdict(set)
    corpus = [p.name for p in sorted(tree.root.iterdir()) if p.is_file()]
    for folder in TOOL_REF_FOLDERS:
        corpus.extend(rel for rel in tree.walk(folder)
                      if not rel.startswith(TOOL_HISTORY) and not ALLOW_LIST.fullmatch(rel))
    for folder in check_layers.CONFIG_ROOTS:
        corpus.extend(tree.walk(folder))
    texts: list[Named] = []
    for rel in corpus:
        tf = tree.text(rel)
        if tf is not None:
            texts.append(Named(tf.path, tf.raw))
    texts.extend(Named(s.path, s.raw) for s in tree.sources if s.lang == "lua")
    for text in texts:
        raw = text.raw
        if ".ps1" in raw or ".py" in raw or ".cmd" in raw or ".PS1" in raw or ".PY" in raw or ".CMD" in raw:
            for m in TOOL_EXT.finditer(raw):  # the name runs back from its extension
                j = m.start()
                while j > 0 and (raw[j - 1].isalnum() or raw[j - 1] in "_.-"):
                    j -= 1
                name = raw[j:m.end()].lstrip(".-").lower()
                if len(name) > len(m.group(0)):
                    refs[name].add(text.path)
        if text.path.endswith(".py") and "import" in raw:
            for m in PY_IMPORT.finditer(raw):
                for part in re.split(r"[\s,]+", m.group(1) or m.group(2)):
                    if part:
                        refs[part.split(".")[0].lower() + ".py"].add(text.path)
        if "import" in raw or "-m " in raw:
            for m in PY_LOAD.finditer(raw):
                refs[(m.group(1) or m.group(2)).split(".")[0].lower() + ".py"].add(text.path)
    return refs


@rule("S11", "warn", S11_WHY)
def s11_tools(tree: Tree) -> Iterator[Hit]:
    """A .ps1, .py or .cmd at the top of tools/ that no other file names (TOOL-5: a tool nobody runs is deleted with
    its tests and its mentions). Its own text, tests/, the archived reports and the dated plans do not count."""
    tools = [rel for rel in tree.walk("tools") if rel.count("/") == 1 and rel.lower().endswith(TOOL_SUFFIXES)]
    if not tools:
        return
    refs = tool_references(tree)
    for rel in tools:
        if not refs.get(rel.split("/")[-1].lower(), set()) - {rel}:
            yield metric("S11", rel, "unnamed", 1,
                         note="no file outside tests/ and the history names this tool: delete it with its tests")


# ---- identity by nick (S24) ------------------------------------------------------------------------------------------

# On Script.masked: `nick == x`, `x ~= p.nick`, `x == nick_of(...)`; the other side is read from Script.text
NICK_LEFT = re.compile(r"\b\w*nick\w*\s*[=~]=\s*")
NICK_RIGHT = re.compile(r"[=~]=\s*(?:[A-Za-z_]\w*\s*\.\s*)*\w*nick\w*\b")
# the other side of a test whether a nick is there at all
PRESENCE_AFTER = re.compile(r"nil\b|\"\"|''")
PRESENCE_BEFORE = re.compile(r"(?:\bnil|\"\"|'')\s*$")


@rule("S24", "warn", "a player is known by his peer or avatar id, an object by its id; the nick only shows (BUG-4)")
def s24(tree: Tree) -> Iterator[Hit]:
    """A comparison (`==`, `~=`) with a nick in our Lua (BUG-4: nicks repeat and change; a line of another player with
    my nick is drawn as mine). A comparison with nil or with the empty string tests whether a nick is there and is not
    counted; one with any other string (`nick == "Admin"`) is."""
    model = lua_model(tree)
    for src in tree.lua():
        if "nick" not in src.code:
            continue
        script = model.script(src)
        masked, text = script.masked, script.text
        lines: set[int] = set()
        for m in NICK_LEFT.finditer(masked):
            if not PRESENCE_AFTER.match(text, m.end()):
                lines.add(script.line(m.start()))
        for m in NICK_RIGHT.finditer(masked):
            start = masked.rfind("\n", 0, m.start()) + 1
            if not PRESENCE_BEFORE.search(text, start, m.start()):
                lines.add(script.line(m.start()))
        for number in sorted(lines):
            yield hit("S24", src.path, number, code_line(src, number))


# ---- the format of our Lua (S25) -------------------------------------------------------------------------------------

SPACE_INDENT = re.compile(r"^ {2,}\S")
AFTER_END = re.compile(r"\bend\s+(?:local\b|return\b"
                       r"|(?!(?:and|or|not|then|do|in|until|else|elseif|end)\b)[A-Za-z_][\w.]*\s*[=(:])")
SEMICOLON = re.compile(r";\s*\S")
BEFORE_IF = re.compile(r"(?:\b([A-Za-z_]\w*)|([)\]}\"'0-9]))\s+if\b")
# words after which an `if` opens a nested block or goes on with an expression: no second statement
OPENS = frozenset({"do", "then", "else", "elseif", "repeat", "and", "or", "not", "in", "return", "local", "function",
                   "while", "for", "if", "until", "goto"})
FUNCTION_BEFORE = re.compile(r"\bfunction\s*[\w.:]*\s*$")
FUNCTION_WORD = re.compile(r"\bfunction\b")


def statement_before_if(line: str) -> bool:
    """A statement ends right before an `if` of the line: `pcall(f) if not ok then ... end`, the end of a call that
    began on a line above. An `if` after `do`, `then`, `else` or the parameters of `function(...)` opens a block."""
    for m in BEFORE_IF.finditer(line):
        word, mark = m.group(1), m.group(2)
        if word is not None:
            if word not in OPENS:
                return True
            continue
        if mark == ")":
            depth = 0
            for i in range(m.start(2), -1, -1):
                if line[i] == ")":
                    depth += 1
                elif line[i] == "(":
                    depth -= 1
                    if depth == 0:
                        if not FUNCTION_BEFORE.search(line[:i]):
                            return True
                        break
            else:
                return True  # the `(` is on a line above: a call ends here
            continue
        return True
    return False


def in_table(line: str, at: int) -> bool:
    """The `;` at `at` separates the fields of a table constructor written on the line (`{ 1; 2 }`): the innermost
    bracket open before it is a `{` with no function between."""
    stack: list[int] = []
    for i, c in enumerate(line[:at]):
        if c in "({[":
            stack.append(i)
        elif c in ")}]" and stack:
            stack.pop()
    return bool(stack) and line[stack[-1]] == "{" and not FUNCTION_WORD.search(line, stack[-1], at)


@rule("S25", "ceiling", "one statement a line, tabs for the indent: split the line, indent with tabs (LUA-8)")
def s25(tree: Tree) -> Iterator[Hit]:
    """Our Lua's format while the project has no stylua.toml (LUA-8): a line indented with spaces in a file that indents
    with tabs, a statement after `end` on its line (`end local`, `end return`, `end r:go()`), a statement before an `if`
    on its line, and `;` between two statements. A file without tabs whose lines are indented with spaces is one row,
    `@space_indent`, of its number of such lines."""
    for src in tree.lua():
        lines = src.lines()
        tabs = any(line.startswith("\t") for line in lines)
        spaced = 0
        for number, line in enumerate(lines, 1):
            if SPACE_INDENT.match(line):
                if tabs:
                    yield hit("S25", src.path, number, line, note="indented with spaces among tabs")
                else:
                    spaced += 1
            if "end" in line and AFTER_END.search(line):
                yield hit("S25", src.path, number, line, note="a statement after end")
            if "if" in line and statement_before_if(line):
                yield hit("S25", src.path, number, line, note="a statement before if")
            if ";" in line and any(not in_table(line, m.start()) for m in SEMICOLON.finditer(line)):
                yield hit("S25", src.path, number, line, note="; between statements")
        if spaced:
            yield metric("S25", src.path, "space_indent", spaced, note="lines indented with spaces, no tab in the file")


# ---- foreign function assignment outside wrap (S27) ------------------------------------------------------------------

# the value put in: a function, or the name of one this file defines (not followed by a member, a call or an index)
FUNCTION_VALUE = re.compile(r"[ \t]*(?:(function)\b|([A-Za-z_]\w*)(?![ \t]*(?!(?:end|else|elseif)\b)[\w.:(\[{\"']))")
CLASS = re.compile(r"""\bclass\s*\(?\s*["'](\w+)["']""")
LOADS_MODULE = re.compile(r"(?:^|[.:\s(])(?:mod|module|module_of)\s*\(|\brawget\s*\(\s*_G\b|\b_G\s*[\[.]")
NAME_PATH = re.compile(r"([A-Za-z_]\w*)(?:\s*\.\s*[A-Za-z_]\w*)*")
SELF_NAMES = frozenset({"self", "_test"})
BUILT = re.compile(r"\{|setmetatable\s*\(")


class Foreign:
    """Whether a table one script puts a function into is foreign to it: a stock or mod module, _G, a global it does not
    build, an alias of one, a module loaded by name. A table built here (`{}`, a constructor's result), one of our
    modules or a table of one (`B.host` of `local B = coop_tasks_base`: the split of one module into files, no stock
    function), `self`, a class it declares, a parameter or a loop variable is not."""

    def __init__(self, lf: LuaFile, model: LuaModel) -> None:
        self.lf = lf
        self.ours = model.ours
        self.scopes = lf.scopes(model)
        self.resolver = model.resolver(lf.src)
        script = lf.script
        self.line = script.line
        self.classes = set(CLASS.findall(script.text))
        # the names a statement of the file sets to a new table (`t = {}`, `t = t or {}`, `t = setmetatable(`)
        self.built = {name for name, rows in self.resolver.assigns.items()
                      if any(BUILT.match(expr) or expr.startswith(name + " or {") for _, expr in rows)}

    def name(self, recv: str, pos: int, depth: int = 0) -> bool:
        if recv == self.lf.module or recv in SELF_NAMES or recv in self.classes:
            return False
        if recv == "_G":
            return True
        found = self.scopes.lookup(recv, pos)
        line = self.line(pos)
        if found is not None:
            kind, init = found
            if kind != "local":
                return False
            if init is None:  # `local xe` and `xe = xr_effects` below it
                init = self.resolver.assigned(recv, line)
            return init is not None and self.value(init, pos, depth)
        if recv.lower() in self.ours:
            return False
        target = self.resolver.resolve(recv, line)
        if target is not None and target != recv.lower():
            return target not in self.ours
        return recv not in self.built

    def value(self, init: str, pos: int, depth: int) -> bool:
        """The expression a local is set to holds a foreign table."""
        init = init.strip()
        if not init or init.startswith(("{", "setmetatable", "function")) or init in ("nil", "true", "false"):
            return False
        if LOADS_MODULE.search(init):
            return True
        target = self.resolver.resolve(init, self.line(pos))
        if target is not None:
            return target not in self.ours
        path = NAME_PATH.fullmatch(init)
        return path is not None and depth < lua_rules.RESOLVE_DEPTH and self.name(path.group(1), pos, depth + 1)


def make_spans(lf: LuaFile, model: LuaModel) -> list[tuple[int, int]]:
    """The make functions given to coop_mods_core.wrap, in Script.masked offsets: a function written as the argument,
    or the function of this file the argument names."""
    masked = lf.script.masked
    out: list[tuple[int, int]] = []
    for w in lua_rules.wraps_of(lf.script, model.modules):
        a, b = w.make
        arg = masked[a:b].strip()
        if arg.startswith("function"):
            out.append((a, b))
        elif IDENT.fullmatch(arg):
            out.extend((lf.to_masked(d.head.span.start), lf.to_masked(d.head.span.end)) for d in lf.defs
                       if d.name == arg)
    return out


def key_of(expr: str) -> str:
    """How a note writes an index after its table: `.name` for a string that is a name, `[expr]` otherwise."""
    expr = expr.strip()
    if lua_rules.STRING.fullmatch(expr) and IDENT.fullmatch(lua_rules.literal_body(expr)):
        return "." + lua_rules.literal_body(expr)
    return f"[{expr}]"


def assignments(lf: LuaFile) -> Iterator[tuple[int, str, str]]:
    """(offset of the receiver, receiver, key as a note writes it) of every function put into a table field:
    `t.k = function`, `t[k] = f`, `a.b.c = function`, `function t.k(`, `function t:k(`, `rawset(t, k, function`; f a
    function of this file. Offsets are of Script.masked."""
    masked, text = lf.script.masked, lf.script.text
    functions = {d.name for d in lf.defs if "." not in d.name and ":" not in d.name}

    def is_function(start: int) -> bool:
        v = FUNCTION_VALUE.match(masked, start)
        return v is not None and (v.group(1) is not None or v.group(2) in functions)

    for m in lua_rules.FIELD_ASSIGN.finditer(masked):
        if is_function(m.end()):
            first = text[m.start(2):m.end(2)].strip()
            yield m.start(1), m.group(1), "." + first[1:].strip() if first.startswith(".") else key_of(first[1:-1])
    for m in lua_rules.FIELD_FUNCTION.finditer(masked):
        yield m.start(1), m.group(1), "." + m.group(2)
    for m in lua_rules.RAWSET.finditer(masked):
        open_ = masked.index("(", m.start())
        args = lua_rules.call_args(masked, open_, 3)[0]
        if len(args) == 3 and is_function(args[2][0]):
            yield m.start(1), m.group(1), key_of(text[args[1][0]:args[1][1]])


@rule("S27", "ceiling", "a stock function changes once, at its entry: coop_mods_core.wrap, a binder rule or a route "
      "(LUA-9)")
def s27(tree: Tree) -> Iterator[Hit]:
    """A function put into a table this file did not build (LUA-9: a direct assignment is invisible in coop_status; the
    change goes through coop_mods_core.wrap): `t.k = function`, `t[k] = f`, `a.b.c = function` (after `then` on a line
    too), `function t.k(`, `rawset(t, k, function`, where f is a function of the file. The receiver is looked up in the
    innermost enclosing function that declares it, its nearest declaration first. The make function given to wrap,
    the own module, `_test`, `self`, the classes the file declares and the tables it builds are not counted."""
    model = lua_model(tree)
    for lf in model.files():
        masked = lf.script.masked
        if "=" not in masked and "function" not in masked:
            continue
        found = sorted(assignments(lf))
        if not found:
            continue
        makes = make_spans(lf, model)
        foreign = Foreign(lf, model)
        for pos, recv, key in found:
            if any(a <= pos < b for a, b in makes) or not foreign.name(recv, pos):
                continue
            line = lf.script.line(pos)
            yield hit("S27", lf.src.path, line, code_line(lf.src, line), note=f"{recv}{key} outside wrap")


# ---- globals exposed for access (S28) --------------------------------------------------------------------------------

# on Source.code (strings emptied): `name = l`, `_G.name = l` / `_G[""] = l`, `rawset(_G, "", l)`
GLOBAL_ALIAS = re.compile(r"^[ \t]*([A-Za-z_]\w*)[ \t]*=[ \t]*([A-Za-z_]\w*)[ \t]*;?[ \t]*$", re.M)
G_ALIAS = re.compile(r"^[ \t]*_G[ \t]*(?:\.[ \t]*([A-Za-z_]\w*)|\[[^\]\n]*\])"
                     r"[ \t]*=[ \t]*([A-Za-z_]\w*)[ \t]*;?[ \t]*$", re.M)
RAWSET_ALIAS = re.compile(r"^[ \t]*rawset[ \t]*\([ \t]*_G[ \t]*,[^,\n]*,[ \t]*([A-Za-z_]\w*)[ \t]*\)[ \t]*;?[ \t]*$",
                          re.M)
STRING_WORD = re.compile(r"""["']([^"'\n]*)["']""")
INDENT = re.compile(r"[ \t]*")


@rule("S28", "warn", "a private function stays local: declare `local f` up front and assign it below, never expose it "
      "as a global (LUA-4)")
def s28(tree: Tree) -> Iterator[Hit]:
    """`name = l`, `_G.name = l`, `_G["name"] = l` or `rawset(_G, "name", l)` at the file level, where l is a file-level
    local declared above and name is no local (LUA-4: a global alias of a private function turns it into an API other
    files start to call)."""
    for lf in lua_files(tree):
        if not lf.file_locals:
            continue
        code = lf.src.code
        found: list[tuple[int, Optional[str], str]] = []  # (offset, the global's name if the code holds it, the local)
        for m in GLOBAL_ALIAS.finditer(code):
            if m.group(1) != m.group(2) and not lf.local_before(m.group(1), m.start(1)):
                found.append((m.start(1), m.group(1), m.group(2)))
        if "_G" in code:
            for m in G_ALIAS.finditer(code):
                found.append((m.start(), m.group(1), m.group(2)))
            for m in RAWSET_ALIAS.finditer(code):
                found.append((m.start(), None, m.group(1)))
        for at, name, value in sorted(found):
            indent = INDENT.match(code, at)
            pos = indent.end() if indent else at
            if not lf.at_top(pos) or lf.depth(pos) != 0 or not lf.local_before(value, pos):
                continue
            line = line_of(lf.starts, pos)
            if name is None:
                word = STRING_WORD.search(lf.src.code_strings.split("\n")[line - 1])
                name = word.group(1) if word else "…"
            yield hit("S28", lf.src.path, line, code_line(lf.src, line),
                      note=f"the global {name} aliases the local {value}")


# ---- scripts that call send_event (S29) ------------------------------------------------------------------------------

# a call, a member call, or the function handed on (`pcall(api.send_event, ...)`)
SEND_EVENT = re.compile(r"[.:]\s*send_event\b|(?<![\w.:])send_event\s*\(")


@rule("S29", "ceiling", "shared state goes through the engine (coop.sync); no new script sends raw events (LUA-3)")
def s29(tree: Tree) -> Iterator[Hit]:
    """The number of our scripts whose code calls send_event (`send_event(`, `api.send_event(`) or hands it on
    (`pcall(api.send_event, ...)`): one total for the tree, it only goes down (LUA-3: new shared state goes through
    coop.sync, not a protocol of raw events)."""
    n = sum(1 for src in tree.lua() if "send_event" in src.code and SEND_EVENT.search(src.code))
    if n:
        yield metric("S29", "*", "send_event_files", n, note="scripts that call send_event")


# ---- own trust wrappers (S30) ----------------------------------------------------------------------------------------

TRUST_FUNCTION = re.compile(r"\blocal\s+function\s+trust\s*\(|\blocal\s+trust\s*=\s*function\b")
PCALL_PASS = re.compile(r"\bx?pcall\s*\(\s*[A-Za-z_]\w*\s*\.\s*pass\b")
# on Script.masked
CHECK_PASS = re.compile(r"\bif\b[^\n]*?\bnot\s+([A-Za-z_]\w*)\s*\.\s*pass\s*\(")
CHECK_TAIL = re.compile(r"\s*then\s+return\s+false\s+end\b[ \t]*\n")
RETURN_LINE = re.compile(r"[ \t]*return\s+([A-Za-z_]\w*)[ \t]*")
STATEMENT_PASS = re.compile(r"(?:^|\b(?:then|do|else|end)\b|;)[ \t]*([A-Za-z_]\w*)\s*\.\s*pass\s*\(", re.M)


def ignored_checks(script: lua_rules.Script, resolver: lua_rules.Resolver) -> Iterator[int]:
    """Lines of `if ... not coop_trust.pass(name, ok, ...) then return false end` whose next statement is
    `return false` or `return <the checked value>`: the verdict changes nothing, so in trust log mode the log says
    "let through" of a request that is dropped anyway."""
    masked, text = script.masked, script.text
    for m in CHECK_PASS.finditer(masked):
        if resolver.resolve(m.group(1), script.line(m.start())) != "coop_trust":
            continue
        open_ = m.end() - 1
        args, close, _ = lua_rules.call_args(masked, open_, 1 << 30)
        tail = CHECK_TAIL.match(masked, close + 1)
        if not tail:
            continue
        checked = text[args[1][0]:args[1][1]].strip() if len(args) > 1 else ""
        nxt = tail.end()  # the next statement: the first line after the check that is not blank
        while True:
            end = masked.find("\n", nxt)
            end = len(masked) if end < 0 else end
            if masked[nxt:end].strip() or end >= len(masked):
                break
            nxt = end + 1
        ret = RETURN_LINE.fullmatch(masked, nxt, end)
        if ret and ret.group(1) in ("false", checked):
            yield script.line(open_)


@rule("S30", "ceiling", "a client's request is checked by coop_trust.pass / guard directly and its verdict decides; no "
      "own wrapper lets it through when the check fails (BUG-20)")
def s30(tree: Tree) -> Iterator[Hit]:
    """Own trust wrappers in our Lua (BUG-20): `local function trust(`, `local trust = function(` and
    `pcall(<x>.pass` / `xpcall(<x>.pass` (a wrapper that lets the request through when the check raises) are frozen. A
    coop_trust.pass (or an alias of it) whose verdict is thrown away is a warning: the check is the condition of an
    `if ... then return false end` the next return ignores, or the call is a statement of its own."""
    model = lua_model(tree)
    for src in tree.lua():
        if "pass" not in src.code and "trust" not in src.code:
            continue
        for number, line in enumerate(src.lines(), 1):
            if "trust" in line and TRUST_FUNCTION.search(line):
                yield hit("S30", src.path, number, line, note="own trust wrapper", kind="frozen")
            if "pass" in line and PCALL_PASS.search(line):
                yield hit("S30", src.path, number, line, note="pcall of a pass", kind="frozen")
        if ".pass" not in src.code and ". pass" not in src.code:
            continue
        script = model.script(src)
        resolver = model.resolver(src)
        warned = {n: "the next return ignores the check" for n in ignored_checks(script, resolver)}
        for m in STATEMENT_PASS.finditer(script.masked):
            if resolver.resolve(m.group(1), script.line(m.start(1))) == "coop_trust":
                warned.setdefault(script.line(m.start(1)), "the verdict of the check is thrown away")
        for number, note in sorted(warned.items()):
            yield hit("S30", src.path, number, code_line(src, number), note=note, kind="warn")


# ---- adapter verbs in common Lua (S37) -------------------------------------------------------------------------------

# the verbs, the identity stand-ins, and mod (coop_util.module replaces it)
ADAPTER_VERBS = ("on", "on_big", "to_host", "to_peer", "to_all", "publish", "send_big", "find_local", "upvalue",
                 "identity_obj", "as_player", "mod")
# a receiver, on Script.masked: a name or a getter call, `_G.x`, `_G["x"]`, `rawget(_G, "x")`, `m.module("x")`
RECEIVER = (r"[A-Za-z_]\w*(?:\s*\(\s*\))?|_G\s*\.\s*[A-Za-z_]\w*|_G\s*\[[^\]\n]*\]|rawget\s*\(\s*_G\s*,[^()\n]*\)"
            r"|(?:[A-Za-z_]\w*\s*[.:]\s*)?(?:mod|module|module_of)\s*\(\s*\"[^\"\n]*\"\s*\)")
VERB_CALL = re.compile(r"(?<![\w.:])(" + RECEIVER + r")\s*[.:]\s*(" + "|".join(ADAPTER_VERBS) + r")\b(?!\s*=[^=])")
ANON_GETTER = re.compile(r"function\s*\(\s*\)\s*return\s+(.+?)\s*;?\s*end")


@rule("S37", "ceiling", "common Lua calls no adapter verb or identity stand-in: the mode facade and coop.sync serve "
      "it; coop_util.module replaces mod (LUA-1)")
def s37(tree: Tree) -> Iterator[Hit]:
    """coop_mods_core's verbs (`on`, `to_host`, `publish` ...), stand-ins (`find_local`, `upvalue`, `identity_obj`,
    `as_player`) and `mod` (coop_util.module replaces it) named in common Lua, every script but the adapters (LUA-1:
    coop_mods_core is the adapters' helper). The receiver is whatever lua_rules.Resolver reads as coop_mods_core: the
    name, an alias (`local core = coop_mods_core`, `C, P = coop_mods_core, ...`), a getter (`C()`), `_G.coop_mods_core`,
    `rawget(_G, "coop_mods_core")`, `coop_util.module("coop_mods_core")`. `wrap` (the MOD rules L15 and L21 own it),
    `report`, `status_line`, `hid` and `lid` (no replacement that behaves the same) are not counted."""
    model = lua_model(tree)
    for src in tree.lua():
        if "coop_mods_core" not in src.code_strings or ADAPTER.fullmatch(pathlib.PurePosixPath(src.path).stem):
            continue
        script = model.script(src)
        resolver = model.resolver(src)
        for m in VERB_CALL.finditer(script.masked):
            line = script.line(m.start())
            if receiver_of(resolver, script.text[m.start(1):m.end(1)], line) == "coop_mods_core":
                yield hit("S37", src.path, line, code_line(src, line), note=f"coop_mods_core.{m.group(2)}")


def receiver_of(resolver: lua_rules.Resolver, expr: str, line: int) -> Optional[str]:
    """The module a receiver names (lua_rules.Resolver), a getter assigned as `local C = function() return x end`
    too."""
    call = lua_rules.GETTER_CALL.fullmatch(expr.strip())
    if call:
        held = resolver.assigned(call.group(1), line)
        body = ANON_GETTER.fullmatch(held) if held else None
        if body:
            return resolver.resolve(body.group(1), line)
    return resolver.resolve(expr, line)
