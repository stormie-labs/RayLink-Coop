"""S rules of tools/check_static.py for copies, wrappers and hot paths of our Lua (docs/CODE_RULES.md section 14).

  S2, Lua part   copies of the registered helpers (coop_util, coop_mods_core, coop_menu), pcall(api.players)
                 (OWN-10, LUA-1)
  S3, Lua part   empty wrappers: a body that only returns a parameter or passes the same parameters on (OWN-11)
  S4             pcall(function, new tables and an engine call first in frame handlers and coop_route.every ticks
                 (HOT-3, HOT-4)
  S5             periodic registrations, per-object callbacks never unregistered (HOT-8, BUG-19)
  S6             the shared player list: engine calls outside its owners, sorts in place (HOT-7)
  S7             a pcall error thrown again without a level (BUG-17)
  S8             pcall(function() return coop_x end), a fallback for a module of our own package (LUA-5)
  S9             global test entries `_x` outside the one _test table (TEST-11)

The C++ parts of S2 and S3 are in static_rules/cpp.py. The scans read our scripts (Tree.lua) with comments and string
contents blanked (Source.code), and a function's head from Tree.lua_heads. Source.code_strings (strings kept) is read
where the text of a string matters: a callback's event (a literal, or a file-level constant holding one), the S5 row
of a registration (it names its event), and the S6 / S8 forms with `t["name"]` (check_layers.lua_norm). Code holds
every string literal as "" (or '') with its line breaks, so a literal's offset in code maps onto code_strings exactly
(literals()).
"""
from __future__ import annotations

import functools
import re
import weakref
from collections import defaultdict
from dataclasses import dataclass
from typing import Iterator

import check_layers
from .base import Hit, LuaHead, Tree, code_line, hit, line_of, metric, rule

UTIL = "gamedata/scripts/coop_util.script"
MODS_CORE = "gamedata/scripts/coop_mods_core.script"
MENU = "gamedata/scripts/coop_menu.script"
NPC_PLAYERS = "gamedata/scripts/coop_npc_players.script"
ROUTE = "gamedata/scripts/coop_route.script"

# ---- reading a script ------------------------------------------------------------------------------------------------

STRING = re.compile(r"""\[(=*)\[.*?(?:\]\1\]|\Z)|"(?:[^"\\\n]|\\.)*"?|'(?:[^'\\\n]|\\.)*'?""", re.S)
CONSTANT = re.compile(r"""^[ \t]*(?:local\s+)?([A-Za-z_]\w*)[ \t]*=[ \t]*(?P<lit>""|'')[ \t]*$""", re.M)
DEFINED = re.compile(r"\bfunction\s+$")


def literals(src: check_layers.Source) -> dict[int, str]:
    """Offset in Source.code of every string literal -> the literal as code_strings holds it (quotes included)."""
    out: dict[int, str] = {}
    shift = 0
    for m in STRING.finditer(src.code_strings):
        body = m.group(0)
        out[m.start() - shift] = body
        shift += len(body) - 2 - body.count("\n")
    return out


def text_of(literal: str) -> str:
    """The text of a quoted literal ("" for a long string or an unterminated one)."""
    if len(literal) >= 2 and literal[0] in "\"'" and literal[-1] == literal[0]:
        return literal[1:-1]
    return ""


def file_level(tree: Tree, src: check_layers.Source, offset: int) -> bool:
    return not any(span.start <= offset < span.end for span in tree.lua_functions(src))


def constants(tree: Tree, src: check_layers.Source, strings: dict[int, str]) -> dict[str, str]:
    """The file-level names bound to one string literal: `local EV = "actor_on_update"` (or a global `EV = ...`)."""
    seen: dict[str, set[str]] = defaultdict(set)
    for m in CONSTANT.finditer(src.code):
        if file_level(tree, src, m.start()):
            seen[m.group(1)].add(text_of(strings.get(m.start("lit"), "")))
    return {name: next(iter(values)) for name, values in seen.items() if len(values) == 1}


def kept_line(src: check_layers.Source, line: int) -> str:
    """Line `line` of the code with its strings kept."""
    lines = src.code_strings.split("\n")
    return lines[line - 1] if 0 < line <= len(lines) else ""


def by_head(fns: list[LuaHead]) -> dict[str, list[LuaHead]]:
    out: dict[str, list[LuaHead]] = defaultdict(list)
    for f in fns:
        if f.head:
            out[f.head].append(f)
    return out


def resolve(named: dict[str, list[LuaHead]], name: str, at: int) -> list[LuaHead]:
    """The function a name used at offset `at` means: the nearest definition before the use, else the first global one
    after it (a local is visible only below its definition, a global from anywhere once the file has loaded)."""
    defs = named.get(name, [])
    before = [f for f in defs if f.keyword < at]
    if before:
        return [before[-1]]
    later = [f for f in defs if not f.span.local]
    return later[:1]


# ---- S2, copies of the registered helpers --------------------------------------------------------------------------

# helper -> its owner files: the owner's own definition is no copy (the LUA-1 registry)
COPY_OWNERS: dict[str, frozenset[str]] = {
    "C": frozenset(),
    "log": frozenset({UTIL, MODS_CORE}),
    "tr": frozenset({UTIL, MENU}),
    "start_step": frozenset({UTIL}),
    "module_of": frozenset({UTIL, MODS_CORE}),
    "players": frozenset({UTIL}),
}
COPY = re.compile(
    r"(?<![\w.:])(?:local\s+)?function\s+(?:(?P<shim>C)\s*\(\s*\)|(?P<helper>log|tr|start_step|module_of)\s*\()"
    r"|\blocal\s+(?:(?P<shim_v>C)\s*=\s*function\s*\(\s*\)|(?P<helper_v>log|tr|start_step|module_of)\s*=\s*function\b)"
    r"|\bx?pcall\s*\(\s*api\s*\.\s*(?P<players>players)\b")

S2_WHY = "a copy of a registered helper or constant: take it from its owner (CPP-1, LUA-1 registries; OWN-10)"


@rule("S2", "ceiling", S2_WHY)
def lua_copies(tree: Tree) -> Iterator[Hit]:
    """Lua copies of the registered helpers (OWN-10, LUA-1): `function C()` (a shim over coop_mods_core, also OWN-11),
    `function log(`, `tr(`, `start_step(` or `module_of(` (local or global) or `local log = function`, and
    pcall(api.players) beside coop_util.players. The owner of a helper may define it: coop_util; coop_mods_core for
    log and module_of; coop_menu for tr. A table field (`M.log = function`, `{ log = function }`) is no copy."""
    for src in tree.lua():
        starts: list[int] = []
        for m in COPY.finditer(src.code):
            name = next(g for g in m.group("shim", "helper", "shim_v", "helper_v", "players") if g)
            if src.path in COPY_OWNERS[name]:
                continue
            starts = starts or check_layers.line_starts(src.code)
            line = line_of(starts, m.start())
            yield hit("S2", src.path, line, code_line(src, line), note=name)


# ---- S3, empty wrappers ------------------------------------------------------------------------------------------

RETURN_ONLY = re.compile(r"\s*return\s+(.*?)\s*;?\s*", re.S)
FORWARD = re.compile(r"([A-Za-z_][\w.]*(?::[A-Za-z_]\w*)?)\s*\(([^()]*)\)")
REASON = re.compile(r"--.*?\b(?:late binding|public API|facade):", re.I)  # `test seam:` exempts C++ only
FINALIZE = re.compile(r"[.:]__finalize$")

S3_WHY = ("an empty wrapper adds a call and hides the callee: call the target, or say why on the line above (late "
          "binding:, public API:, facade:; test seam: in C++ only) (OWN-11)")


def wrapper_shape(fn: LuaHead) -> str:
    """Why the function is an empty wrapper ("" when it is not): it returns a parameter, passes its parameters on to
    one call in the same order, or is an empty __finalize. Other empty methods stay: a stand-in object answers the
    stock calls it receives, and an override with no body turns a stock handler off."""
    body = fn.body
    if not body.strip():
        return "empty __finalize" if FINALIZE.search(fn.head) else ""
    m = RETURN_ONLY.fullmatch(body)
    if not m:
        return ""
    expr = m.group(1)
    if expr in fn.params:
        return "returns its parameter"
    call = FORWARD.fullmatch(expr)
    if not call:
        return ""
    callee, args = call.group(1), tuple(a.strip() for a in call.group(2).split(",") if a.strip())
    if ":" in callee:
        args = (callee.split(":")[0],) + args
    return "passes its parameters on" if args == fn.params else ""


@rule("S3", "frozen", S3_WHY)
def lua_wrappers(tree: Tree) -> Iterator[Hit]:
    """Named Lua functions that only return a parameter or call one function with the same parameters, and empty
    __finalize methods (OWN-11); an entry point the engine calls by name (`on_world`) is one too. A comment line right
    above with `late binding:`, `public API:` or `facade:` gives the reason; a Lua test replaces the module before
    load_script or through _test, so `test seam:` exempts nothing here."""
    for src in tree.lua():
        raw: list[str] = []
        for fn in tree.lua_heads(src):
            if not fn.head:
                continue
            shape = wrapper_shape(fn)
            if not shape:
                continue
            raw = raw or src.raw.split("\n")
            above = fn.line - 1
            if above >= 1 and not code_line(src, above).strip() and REASON.search(raw[above - 1]):
                continue
            yield hit("S3", src.path, fn.line, code_line(src, fn.line), note=shape)


# ---- callbacks: RegisterScriptCallback / UnregisterScriptCallback, coop_route.every --------------------------------

# a call, or the function passed on as a value: pcall(RegisterScriptCallback, ev, f), start_step(tag, Register..., ...)
CALLBACK = re.compile(
    r"\b(?P<kind>Register|Unregister)ScriptCallback\s*[(,]\s*(?:(?P<lit>\"\"|'')|(?P<name>[A-Za-z_]\w*))"
    r"(?:\s*,\s*(?P<target>function\b|[A-Za-z_][\w.:]*))?")
EVERY_ALIAS = re.compile(r"^local\s+([A-Za-z_]\w*)\s*=\s*coop_route\s*\.\s*every[ \t]*$", re.M)
FRAME_EVENTS = frozenset({"actor_on_update", "npc_on_update", "monster_on_update"})
PER_OBJECT_EVENTS = frozenset({"npc_on_update", "monster_on_update"})


@dataclass(frozen=True)
class Callback:
    register: bool  # False: UnregisterScriptCallback
    event: str      # "" when it is neither a literal nor a file-level constant
    target: str     # "function" for a literal, the name as written, or "" (another expression)
    at: int         # offset in Source.code of the target (of the call's end when there is none)
    line: int


# per tree: path -> its callbacks (S4 and S5 read them; a tree lives for one run)
_CALLBACKS: weakref.WeakKeyDictionary[Tree, dict[str, list[Callback]]] = weakref.WeakKeyDictionary()


def callbacks(tree: Tree, src: check_layers.Source) -> list[Callback]:
    """Every (un)registration of the file, read from the code (text inside a string is no call); the event is the
    literal's text in code_strings, or the value of a file-level constant."""
    per_tree = _CALLBACKS.setdefault(tree, {})
    known = per_tree.get(src.path)
    if known is not None:
        return known
    out: list[Callback] = []
    code = src.code
    if "ScriptCallback" in code:
        strings = literals(src)
        names: dict[str, str] = {}
        named = False
        starts = check_layers.line_starts(code)
        for m in CALLBACK.finditer(code):
            if m.group("lit") is not None:
                event = text_of(strings.get(m.start("lit"), ""))
            else:
                if not named:
                    names, named = constants(tree, src, strings), True
                event = names.get(m.group("name"), "")
            target = m.group("target") or ""
            out.append(Callback(m.group("kind") == "Register", event, target,
                                m.start("target") if target else m.end(), line_of(starts, m.start())))
    per_tree[src.path] = out
    return out


def ticks(src: check_layers.Source) -> list[tuple[str, int]]:
    """(target as written, its offset) of every coop_route.every(ms, fn) of the file: the tick service runs fn as its
    own actor_on_update. coop_route calls it as every(), another file also through a file-level alias."""
    code = src.code
    if "every" not in code:
        return []
    names = [r"coop_route\s*\.\s*every", *(re.escape(a) for a in EVERY_ALIAS.findall(code))]
    if src.path == ROUTE:
        names.append("every")
    call = re.compile(r"(?<![\w.:])(?:" + "|".join(names) + r")\s*\(\s*[^,()]*(?:\([^()]*\)[^,()]*)*,\s*"
                      r"(function\b|[A-Za-z_][\w.:]*)")
    return [(m.group(1), m.start(1)) for m in call.finditer(code)
            if not DEFINED.search(code, max(0, m.start() - 20), m.start())]


# ---- S4, frame handlers --------------------------------------------------------------------------------------------

UPDATE_FIELD = re.compile(r"(?<![\w.:])[A-Za-z_][\w.]*\.update\s*=\s*([A-Za-z_]\w*)\b(?!\s*[.:(\[])")
LOCAL_CALL = re.compile(r"(?<![\w.:])([A-Za-z_]\w*)\s*\(")
SELF_CALL = re.compile(r"(?<![\w.:])self\s*:\s*([A-Za-z_]\w*)\s*\(")
PCALL_FUNCTION = re.compile(r"\bx?pcall\s*\(\s*function\b")
TABLE = re.compile(r"\{")
ENGINE_HEADS = ("api", "coop_mode", "coop_mods_core")
ENGINE_ALIAS = re.compile(r"^local\s+([A-Za-z_]\w*)\s*=\s*(?:_G\s*\.\s*)?(?:api|coop_mode|coop_mods_core)[ \t]*$", re.M)

S4_WHY = ("a frame handler costs nothing when idle: pcall(f, ...) not pcall(function, no new table per frame, the "
          "cheap check before an engine call (HOT-3, HOT-4)")


@functools.lru_cache(maxsize=None)
def engine_first(aliases: tuple[str, ...]) -> re.Pattern[str]:
    """A first statement that calls the engine: api., coop_mode., coop_mods_core., C(). or a file-level alias of one
    of the three (`local core = coop_mods_core` -> core.active())."""
    heads = "|".join(re.escape(name) for name in (*ENGINE_HEADS, *aliases))
    return re.compile(
        r"(?:local\s+[A-Za-z_][\w\s,]*=\s*|(?:if|while|return)\s+"
        r"|[A-Za-z_][\w.]*(?:\s*,\s*[A-Za-z_][\w.]*)*\s*=(?!=)\s*)?"
        r"(?:not\s+)?\(?\s*(?:x?pcall\s*\(\s*)?(?:(?<![\w.:])(?:" + heads + r")\s*[.:]|C\s*\(\s*\)\s*[.:])")


def frame_handlers(tree: Tree, src: check_layers.Source, fns: list[LuaHead]) -> list[tuple[LuaHead, str]]:
    """(function, what it handles): the targets of actor / npc / monster on_update registrations (a literal, or a
    function of this file by its name as written), of coop_route.every, and the binder `update` methods (`function
    X:update`, `X.update = function`, `X.update = f`)."""
    at_keyword = {f.keyword: f for f in fns}
    named = by_head(fns)
    out: dict[int, tuple[LuaHead, str]] = {}

    def add(target: str, at: int, what: str) -> None:
        found = ([at_keyword[at]] if at in at_keyword else []) if target == "function" else resolve(named, target, at)
        for f in found:
            out.setdefault(f.keyword, (f, what))

    for cb in callbacks(tree, src):
        if cb.register and cb.target and cb.event in FRAME_EVENTS:
            add(cb.target, cb.at, f"{cb.event} handler")
    for target, at in ticks(src):
        add(target, at, "coop_route.every tick")
    for f in fns:
        if f.head != "update" and re.split(r"[.:]", f.head)[-1] == "update":
            out.setdefault(f.keyword, (f, "update method"))
    if ".update" in src.code:
        for m in UPDATE_FIELD.finditer(src.code):
            for f in resolve(named, m.group(1), m.start()):
                out.setdefault(f.keyword, (f, "update method"))
    return sorted(out.values(), key=lambda pair: pair[0].keyword)


def callees(handler: LuaHead, named: dict[str, list[LuaHead]]) -> list[LuaHead]:
    """The functions of this file the handler calls by name, or as `self:x()` in a method of the same class."""
    body = handler.body
    base = handler.span.start
    out: dict[int, LuaHead] = {}
    for m in LOCAL_CALL.finditer(body):
        name = m.group(1)
        if name in check_layers.LUA_KEYWORDS or name == "function":
            continue
        for f in resolve(named, name, base + m.start()):
            if f.keyword != handler.keyword:
                out[f.keyword] = f
    if handler.method:
        owner = handler.head.split(":")[0]
        for m in SELF_CALL.finditer(body):
            for f in named.get(f"{owner}:{m.group(1)}", []):
                if f.keyword != handler.keyword:
                    out[f.keyword] = f
    return list(out.values())


@rule("S4", "ceiling", S4_WHY)
def hot_handlers(tree: Tree) -> Iterator[Hit]:
    """In frame handlers (actor / npc / monster on_update, coop_route.every ticks, binder update methods) and the
    functions of the file they call by name (one level): pcall(function or xpcall(function (a closure per frame, HOT-4;
    refused for new lines), a table constructor (warn), and as the handler's first statement an engine call (HOT-3;
    warn). A table at file level is a constant upvalue and is not in a body. Every file also counts its
    pcall(function / xpcall(function (a ceiling)."""
    for src in tree.lua():
        n = len(PCALL_FUNCTION.findall(src.code))
        if n:
            yield metric("S4", src.path, "pcall_function", n)
        fns = tree.lua_heads(src)
        handlers = frame_handlers(tree, src, fns)
        if not handlers:
            continue
        named = by_head(fns)
        first = engine_first(tuple(sorted(set(ENGINE_ALIAS.findall(src.code)))))
        starts = check_layers.line_starts(src.code)
        closures: dict[int, str] = {}
        tables: dict[int, str] = {}
        firsts: dict[int, str] = {}
        for handler, what in handlers:
            body = handler.body
            lead = len(body) - len(body.lstrip())
            if first.match(body, lead):
                firsts.setdefault(handler.span.start + lead, f"engine call first in the {what}")
            for f in [handler, *callees(handler, named)]:
                where = what if f is handler else f"{what}, via {f.head}()"
                for m in PCALL_FUNCTION.finditer(f.body):
                    closures.setdefault(f.span.start + m.start(), f"pcall(function in the {where}")
                for m in TABLE.finditer(f.body):
                    tables.setdefault(f.span.start + m.start(), f"new table in the {where}")
        for found, kind in ((closures, "frozen"), (tables, "warn"), (firsts, "warn")):
            for offset, note in sorted(found.items()):
                line = line_of(starts, offset)
                yield hit("S4", src.path, line, code_line(src, line), note=note, kind=kind)


# ---- S5, periodic registrations ------------------------------------------------------------------------------------

# a call (env.CreateTimeEvent( of a sandbox passing it on counts too), or the function passed on as a value
TIME_EVENT = re.compile(r"\bCreateTimeEvent\s*\(|[(,]\s*CreateTimeEvent\s*,")
UNIQUE_CALL = re.compile(r"\bAddUniqueCall\s*\(|[(,]\s*AddUniqueCall\s*,")

S5_WHY = ("periodic work does not grow: a new tick joins coop_route.every; a per-object callback is unregistered when "
          "its work ends (HOT-8, BUG-19)")


def calls_of(pattern: re.Pattern[str], code: str) -> int:
    """Calls of a global, its own definition (`function CreateTimeEvent(`) left out."""
    return sum(1 for m in pattern.finditer(code) if not DEFINED.search(code, max(0, m.start() - 20), m.start()))


@rule("S5", "ceiling", S5_WHY)
def periodic(tree: Tree) -> Iterator[Hit]:
    """Three totals over our Lua (HOT-8): registrations of actor_on_update, CreateTimeEvent and AddUniqueCall, called or
    passed on as a value (pcall(RegisterScriptCallback, "actor_on_update", f)); each is periodic work and their number
    does not grow. Per line: an npc_on_update / monster_on_update registration with no UnregisterScriptCallback of the
    same event and function in the file (a callback on every object for the whole session; BUG-19); its row names the
    event. A literal function can never be unregistered."""
    totals = {"actor_on_update": 0, "CreateTimeEvent": 0, "AddUniqueCall": 0}
    for src in tree.lua():
        cbs = callbacks(tree, src)
        totals["actor_on_update"] += sum(1 for cb in cbs if cb.register and cb.event == "actor_on_update")
        if "CreateTimeEvent" in src.code:
            totals["CreateTimeEvent"] += calls_of(TIME_EVENT, src.code)
        if "AddUniqueCall" in src.code:
            totals["AddUniqueCall"] += calls_of(UNIQUE_CALL, src.code)
        dropped = {(cb.event, cb.target) for cb in cbs if not cb.register and cb.target}
        for cb in cbs:
            if not cb.register or cb.event not in PER_OBJECT_EVENTS:
                continue
            if cb.target and cb.target != "function" and (cb.event, cb.target) in dropped:
                continue
            note = f"{cb.event} never unregistered" + (" (a literal function)" if cb.target == "function" else "")
            yield hit("S5", src.path, cb.line, kept_line(src, cb.line), note=note)
    for name, n in totals.items():
        if n:
            yield metric("S5", "*", name, n)


# ---- S6, the shared player list ------------------------------------------------------------------------------------

PLAYER_OWNERS = frozenset({NPC_PLAYERS, UTIL})  # coop_util.players is the frame's one list; coop_npc_players reads it
ENGINE_PLAYERS = re.compile(r"(?<![\w.:])(?:_G\s*\.\s*)?(?:api|coop)\s*\.\s*players\s*\(")  # on lua_norm text
SHARED_FN = r"(?:[A-Za-z_]\w*\s*[.:]\s*)*(?:players|others|everyone)"
SHARED_CALL = SHARED_FN + r"\s*\(\s*(?:true|false)?\s*\)"
SHARED_RESULT = re.compile(SHARED_CALL + r"(?!\s*[\[.:(])")
SHARED_PCALL = re.compile(r"x?pcall\s*\(\s*" + SHARED_FN + r"\s*[,)]")  # local ok, list = pcall(api.players)
SECOND_NAME = re.compile(r",\s*$")
NAME_RESULT = re.compile(r"([A-Za-z_]\w*)(?![\w\[.:(])")
ASSIGN = re.compile(r"(?<![\w.:])(?:local\s+)?([A-Za-z_]\w*)\s*=(?!=)[ \t]*")
SORT_ALIAS = re.compile(r"\blocal\s+([A-Za-z_]\w*)\s*=\s*table\s*\.\s*sort\b(?!\s*\()")
SORT_CALL = re.compile(r"(?<![\w.:])(table\s*\.\s*sort|[A-Za-z_]\w*)\s*\(\s*(?:(" + SHARED_CALL
                       + r")|([A-Za-z_]\w*)\s*[,)])")

S6_WHY = ("the shared player list is read only: take it from coop_util.players or coop_npc_players, and copy it "
          "before a sort (HOT-7)")


def shared_value(body: str, m: re.Match[str], shared: set[str]) -> bool:
    """Whether the assignment `m` gives its name the shared list: players(), others(true), api.players() ..., a plain
    alias of a shared name, or the second result of pcall(api.players)."""
    rest = body[m.end():]
    if SHARED_RESULT.match(rest):
        return True
    alias = NAME_RESULT.match(rest)
    if alias is not None and alias.group(1) in shared:
        return True
    return bool(SHARED_PCALL.match(rest)) and bool(SECOND_NAME.search(body, max(0, m.start() - 40), m.start()))


@rule("S6", "ceiling", S6_WHY)
def player_list(tree: Tree) -> Iterator[Hit]:
    """api.players( / coop.players( (also `_G.api.players(`, `api["players"](`) outside the list's owners (HOT-7: one
    list per frame, coop_util.players; a ceiling per file), and a table.sort of the shared list in place (refused): a
    name assigned from players(), others(), everyone() or api.players(), or the second result of pcall(api.players),
    (or a plain alias of such a name) earlier in the same function with no copy since, or the call itself as the sorted
    table. A local alias of table.sort counts as table.sort."""
    for src in tree.lua():
        code = src.code
        if src.path not in PLAYER_OWNERS and "players" in src.code_strings:
            text = check_layers.lua_norm(src.code_strings)  # api["players"] reads as api.players, strings emptied
            text_starts: list[int] = []
            for m in ENGINE_PLAYERS.finditer(text):
                text_starts = text_starts or check_layers.line_starts(text)
                line = line_of(text_starts, m.start())
                yield hit("S6", src.path, line, code_line(src, line), note="the engine's player list")
        if "sort" not in code:
            continue
        sorters = {"table.sort", *(m.group(1) for m in SORT_ALIAS.finditer(code))}
        refused: set[int] = set()
        for fn in tree.lua_heads(src):
            body = fn.body
            events = [(m.start(), "sort", m) for m in SORT_CALL.finditer(body)
                      if re.sub(r"\s+", "", m.group(1)) in sorters]
            if not events:
                continue
            events += [(m.start(), "assign", m) for m in ASSIGN.finditer(body)]
            shared: set[str] = set()
            for _, what, m in sorted(events, key=lambda e: e[0]):
                if what == "assign":
                    if shared_value(body, m, shared):
                        shared.add(m.group(1))
                    else:
                        shared.discard(m.group(1))
                elif m.group(2) or m.group(3) in shared:
                    refused.add(fn.span.start + m.start())
        starts: list[int] = []
        for offset in sorted(refused):
            starts = starts or check_layers.line_starts(code)
            line = line_of(starts, offset)
            yield hit("S6", src.path, line, code_line(src, line), note="sorts the shared player list", kind="refuse")


# ---- S7, a rethrow keeps the level ---------------------------------------------------------------------------------

PCALL_ERROR = re.compile(
    r"(?<![\w.:])(?:local\s+)?[A-Za-z_]\w*\s*,\s*([A-Za-z_]\w*)(?:\s*,\s*[A-Za-z_]\w*)*\s*=\s*x?pcall\s*\(")
# error(e), error(e, 1), error(e, 2), error(tostring(e)) (and with a level 1 or 2): each names this line
RETHROW = re.compile(
    r"(?<![\w.:])error\s*\(\s*(?:tostring\s*\(\s*([A-Za-z_]\w*)\s*\)|([A-Za-z_]\w*))\s*(?:,\s*[12]\s*)?\)")

S7_WHY = "a pcall error thrown again keeps its level: error(e, 0), so the report names the failing code (BUG-17)"


@rule("S7", "refuse", S7_WHY)
def rethrow(tree: Tree) -> Iterator[Hit]:
    """error(e), error(e, 1), error(e, 2) or error(tostring(e)) where e is the second result of a pcall / xpcall
    earlier in the same function: the report then points at this line instead of the code that failed (BUG-17;
    error(e, 0) keeps it)."""
    for src in tree.lua():
        if "error" not in src.code or "pcall" not in src.code:
            continue
        found: set[int] = set()
        for fn in tree.lua_heads(src):
            body = fn.body
            caught = [(m.start(), m.group(1)) for m in PCALL_ERROR.finditer(body)]
            if not caught:
                continue
            for m in RETHROW.finditer(body):
                name = m.group(1) or m.group(2)
                if any(at < m.start() and caught_name == name for at, caught_name in caught):
                    found.add(fn.span.start + m.start())
        if found:
            starts = check_layers.line_starts(src.code)
            for offset in sorted(found):
                line = line_of(starts, offset)
                yield hit("S7", src.path, line, code_line(src, line), note="rethrown without a level")


# ---- S8, module-presence fallbacks ---------------------------------------------------------------------------------

PRESENCE = re.compile(
    r"\bx?pcall\s*\(\s*function\s*\(\s*\)\s*return\s+(?:_G\s*\.\s*)?coop_\w+(?:\s*\.\s*\w+)*\s*end\b")

S8_WHY = "no fallback for a module of our own package: it ships with this code, call it directly (LUA-5)"


@rule("S8", "refuse", S8_WHY)
def presence_fallback(tree: Tree) -> Iterator[Hit]:
    """pcall(function() return coop_x end) (also `_G.coop_x`, `_G["coop_x"]`, a field `coop_x.y`, xpcall, over several
    lines): a branch for one of our modules being absent, which never runs or lets everything through (LUA-5). A call
    inside (`return coop_x.f()`) is no presence test."""
    for src in tree.lua():
        if "pcall" not in src.code or "coop_" not in src.code_strings:
            continue
        text = check_layers.lua_norm(src.code_strings)  # _G["coop_x"] reads as _G.coop_x, other strings emptied
        starts: list[int] = []
        for m in PRESENCE.finditer(text):
            starts = starts or check_layers.line_starts(text)
            line = line_of(starts, m.start())
            yield hit("S8", src.path, line, code_line(src, line), note="presence fallback")


# ---- S9, Lua test entries ------------------------------------------------------------------------------------------

TEST_FUNCTION = re.compile(r"^[ \t]*function\s+(_\w+)\s*\(", re.M)
TEST_GLOBAL = re.compile(r"^(_\w+)\s*=(?!=)", re.M)

S9_WHY = "a Lua test entry lives in the one _test table, and a live function does not start with _ (TEST-11)"


@rule("S9", "frozen", S9_WHY)
def test_entries(tree: Tree) -> Iterator[Hit]:
    """A global function `function _x(` or a file-level global `_x = ` other than the _test table (TEST-11): the
    prefix means a test entry in one file and a live callback in another, so a cleanup of test entries removes live
    code."""
    for src in tree.lua():
        starts: list[int] = []
        for pattern in (TEST_FUNCTION, TEST_GLOBAL):
            for m in pattern.finditer(src.code):
                if m.group(1) == "_test":
                    continue
                starts = starts or check_layers.line_starts(src.code)
                line = line_of(starts, m.start(1))
                yield hit("S9", src.path, line, code_line(src, line), note=m.group(1))
