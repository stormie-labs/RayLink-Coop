"""The Lua rules of tools/check_layers.py that read our scripts one by one (docs/CODE_RULES.md section 14).

  L2   (the Lua value part) a core script holds a role as a value: `api.is_client`, `coop.is_host`,
       `api.is_world_server` without a call (`pcall(api.is_client)`, `type(api.is_client)`); the calls, an alias
       `local c = coop.is_client` and the wrappers are check_layers' own L2 (LUA_ROLE, taint_lua), and a line it
       reports is not reported twice
  L13  a bridge or map-server number in any of our scripts: the literals 0x100..0x107, a comparison of from, peer,
       *_from or *_peer with 256 or 0x100 (LAYER-4)
  L14  a core script asks the level API (engine().levels, hook("levels.…"), split_mode(, api.levels.: not on a line L1
       reports) or api.is_player, or holds a pair of facade answers in one expression: an if / elseif / while / until
       condition, a return, or the right side of `=`, over its line breaks; leads_here() and decides_world()
       called and joined by and, or one of them under not (LAYER-1, BUG-11, LUA-11). `decides_world() or leads_here()`
       and a single guard pass; the facade coop_mode.script composes the pairs by role and is not read
  L15  a common script (core without the adapters, hostplay, srv) names a mod: a code token or a string equal to a
       script of tools/mod_names.txt (not its ignore rows), a string with coop_mods_ (MOD-2)
  L16  line 1 of our script is not the label of its layer (LUA-7, docs/MODES.md section 2)
  L17  an adapter's own network verbs, raw handlers (add_event_handler, on_level_request), callback swaps, identity
       swaps and reach-ins (upvalue, find_local, debug.getupvalue / setupvalue), and its wraps of mod functions: every
       use counts, through `core:on(`, `core["to_host"](`, `pcall(core.to_peer, …)` and a local alias
       (`local on = core.on`) too (MOD-3, MOD-4, LUA-3); coop_trust.guard / pass are no verbs; coop_mods_core.script,
       the owner of the verbs, is not read
  L18  source rewriting in our scripts: loadstring, setfenv, loadfile, dofile (a call, an alias and a call of the alias,
       _G["loadstring"]), load( (unless the file defines its own load), package.loaders / searchers (also indexed),
       gsub over a file's text (MOD-6)
  L19  an adapter's mod("x") / module("x") / module_of("x") (also `mod 'x'` and a name through a local) names no script
       of tools/mod_names.txt, no stock script (the stock copies of the tree, tools/stock_scripts.txt), none of ours
       (MOD-7)
  L20  one mod function wrapped from two of our files (MOD-3); a wrap of our module is L21
  L21  an adapter wraps one of our modules (a declared hook too), or assigns into one outside DECLARED_HOOKS (MOD-5,
       LUA-9)
  L22  a srv script calls the overloaded role api.is_host( (LAYER-5)

Our scripts are (modxml_)coop_*.script of gamedata/scripts and gamedata_gamma/scripts; a script's layer is the layer
map's (tools/layers.txt); an adapter is coop_mods_*.script, core by the mode rules. Patterns run on the code with
comments dropped and string contents blanked; a rule that needs a string's text reads it at the same offset. A wrap is
coop_mods_core.wrap(tbl, key, label, make, ...) with a make: without one it only probes that a script or a function is
there. A name is read through its binding at the line: the innermost local (to the end of the function that holds
it), a parameter of an enclosing function (no module), else the file's global. FROZEN_RULES and an L18 row of a file
outside the adapters with no L18 row yet admit no new row (refuses_new): only the run that names the rule with
--introduce takes today's rows. The module reads its inputs through the protocols below and imports nothing of
check_layers.
"""
from __future__ import annotations

import bisect
import pathlib
import re
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Callable, Iterable, Iterator, NamedTuple, Optional, Protocol, Sequence


class FunctionLike(Protocol):
    """check_layers.LuaFunction: a function body of SourceLike.code."""

    @property
    def line(self) -> int: ...   # the line of the body's start (after the parameter list)

    @property
    def body(self) -> str: ...

    @property
    def start(self) -> int: ...  # the offset of the body in SourceLike.code, just after the `)` of the parameters


class SourceLike(Protocol):
    """check_layers.Source as these rules read it."""

    @property
    def path(self) -> str: ...

    @property
    def lang(self) -> str: ...

    @property
    def raw(self) -> str: ...

    @property
    def code(self) -> str: ...  # comments removed, strings emptied (the offsets of lua_spans)

    @property
    def code_strings(self) -> str: ...  # comments removed (line breaks kept), strings kept

    @property
    def lua_spans(self) -> Sequence[FunctionLike]: ...  # every function, anonymous ones too


class ModRowLike(Protocol):
    """check_layers.ModRow: a row of tools/mod_names.txt."""

    @property
    def line(self) -> int: ...

    @property
    def kind(self) -> str: ...

    @property
    def token(self) -> str: ...


class FindingLike(Protocol):
    @property
    def rule(self) -> str: ...

    @property
    def path(self) -> str: ...

    @property
    def line(self) -> int: ...


class Hit(NamedTuple):
    """A finding in the field order of check_layers.Finding."""
    rule: str
    path: str
    line: int
    code: str
    note: str = ""


Key = tuple[str, str, str]  # an allow-list row: (rule, path, code)

OUR_LUA = re.compile(r"(?:gamedata|gamedata_gamma)/scripts/(?:modxml_)?coop_\w*\.script", re.I)
SCRIPT_DIRS = ("gamedata/scripts/", "gamedata_gamma/scripts/")
ADAPTER = "coop_mods_"
FACADE = "coop_mode"           # the facade composes the role questions (L14 does not read it)
VERB_OWNER = "coop_mods_core"  # defines the adapters' verbs (L17 does not read it)
STOCK_LIST = "tools/stock_scripts.txt"  # the stock Anomaly script stems (tools/gen_mod_names.py)
# refuse a new row: only the run that names the rule with --introduce takes today's rows (refuses_new)
FROZEN_RULES = frozenset({"L19", "L20", "L21"})
# hooks an owning module declares for the adapters (MOD-5): filling one is no patch of our module (L21); a wrap of one
# is a patch all the same
DECLARED_HOOKS = frozenset({
    "coop_mods_move_limits.add_rule",
    "coop_economy_mdata.register_world_key",
    "coop_economy_mdata.declare_item_key",
    "coop_economy_mdata.admit",
    "coop_mods_core.status_line",
    "coop_trade_window.before_pricing",
})
# the label of each layer (docs/MODES.md section 2): the core line exactly, a mode layer's prefix and a description
CORE_LABEL = "-- Ядро: без проверок режима (docs/MODES.md)"
MODE_LABELS = {"hostplay": "-- Кооп (hostplay): ", "srv": "-- Сервер (srv): "}

STRING = re.compile(r'"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'|\[(=*)\[.*?\]\1\]', re.S)
NOT_NEWLINE = re.compile(r"[^\n]")
IDENT = re.compile(r"[A-Za-z_]\w*")
NAME = re.compile(r"[A-Za-z_]\w*")
QUAL = r"(?:[A-Za-z_]\w*\s*(?:\(\s*\))?\s*[.:]\s*)"  # `core.`, `C().`, `core:`

L2_VALUE = re.compile(r"\b(?:api|coop)\s*\.\s*(?:is_client|is_host|is_world_server)\b(?!\s*\()")

L13_LITERAL = re.compile(r"\b0[xX]0*10[0-7]\b")
L13_SIDE = r"(?:from|peer|\w+_peer|\w+_from)"
L13_BRIDGE = r"(?:256|0[xX]0*100)"
L13_COMPARE = re.compile(rf"\b{L13_SIDE}\s*(?:<=|>=|==|~=|<|>)\s*{L13_BRIDGE}\b"
                         rf"|\b{L13_BRIDGE}\s*(?:<=|>=|==|~=|<|>)\s*{L13_SIDE}\b")

L14_LEVEL_API = re.compile(r"\bengine\s*\(\s*\)\s*\.\s*levels\b|\bsplit_mode\s*\(")
L14_API_LEVELS = re.compile(r"\bapi\s*\.\s*levels\s*\.")  # L1 reads api.levels: L14 only where L1 does not
L14_IS_PLAYER = re.compile(r"\bapi\s*\.\s*is_player\b")
L14_HOOK = re.compile(r"\bhook\s*\(\s*\"")
L14_ELSEWHERE = "leads_for_world_elsewhere"
L14_ELSEWHERE_REF = re.compile(rf"({QUAL}*[A-Za-z_]\w*(?:\s*\(\s*\))?)\s*\.\s*{L14_ELSEWHERE}")
L14_ELSEWHERE_CALL = re.compile(rf"(?<![\w.:]){L14_ELSEWHERE_REF.pattern}\s*\(")
LEADS, DECIDES = "leads_here", "decides_world"
QUESTIONS = frozenset({LEADS, DECIDES})
COND_START = re.compile(r"(?<![\w.:])(if|elseif|while|return|until)\b")
# the right side of an assignment (a table field `{ k = v }` too): `local x = <expression>`
ASSIGN_RHS = re.compile(r"(?<![\w.:\]])(?:local\s+)?[A-Za-z_]\w*(?:\s*[.:]\s*[A-Za-z_]\w*|\s*\[[^\]\n]*\])*"
                        r"(?:\s*,\s*[A-Za-z_]\w*(?:\s*[.:]\s*[A-Za-z_]\w*)*)*\s*=(?!=)")
TOKEN = re.compile(r'[A-Za-z_]\w*|0[xX][0-9A-Fa-f]+|\d+(?:\.\d*)?(?:[eE][+-]?\d+)?|"[^"]*"'
                   r"|\.\.\.|\.\.|==|~=|<=|>=|::|\S")
STATEMENT_END = frozenset({"end", "else", "elseif", "until", ";", "then", "do"})
COND_STOP = {"if": frozenset({"then"}), "elseif": frozenset({"then"}), "while": frozenset({"do"}),
             "return": STATEMENT_END, "until": STATEMENT_END, "assign": STATEMENT_END}
STATEMENT_ENDED = frozenset({"return", "until", "assign"})  # no then / do: the next statement ends it
STATEMENT_WORDS = frozenset({"local", "if", "for", "while", "repeat", "return", "do", "break", "goto"})
OPEN, CLOSE = frozenset("([{"), frozenset(")]}")
BINARY = frozenset({"==", "~=", "<", "<=", ">", ">=", "..", "+", "-", "*", "/", "%", "^"})
SUFFIX_START = frozenset({".", ":", "(", "[", "{"})
COND_TOKENS_MAX = 600

L17_VERBS = ("on_big|to_host|to_peer|to_all|publish|send_big|send_event|as_player|with_identity|find_local|upvalue"
             "|getupvalue|setupvalue|add_event_handler|on_level_request|swap_callback")
L17_USE = re.compile(rf"[.:]\s*(on)\s*\(|\b({L17_VERBS})\s*\(")
L17_INDEXED = re.compile(rf"""\[\s*(["'])(on|{L17_VERBS})\1\s*\]\s*\(""")  # core["to_host"](…), on the text
L17_PCALL = re.compile(rf"\bx?pcall\s*\(\s*{QUAL}+(on|{L17_VERBS})\s*[,)]")  # a verb handed over as a value
VERB_REF = re.compile(rf"{QUAL}+(on|{L17_VERBS})")  # what an alias of a verb holds
L17_KIND = {"as_player": "an identity swap", "with_identity": "an identity swap", "find_local": "a reach-in",
            "upvalue": "a reach-in", "getupvalue": "a reach-in", "setupvalue": "a reach-in",
            "add_event_handler": "a raw handler", "on_level_request": "a raw handler",
            "swap_callback": "a callback swap"}
DEFINITION_BEFORE = re.compile(r"\bfunction\s+(?:[A-Za-z_]\w*\s*[.:]\s*)*$")
CALL_OF = r"(?<![\w.:]){}\s*\("

L18_NAMES = "loadstring|setfenv|loadfile|dofile"
L18_REF = re.compile(rf"\b({L18_NAMES})\b(?!\s*=(?!=))")  # a call or a reference (an alias)
L18_G_INDEX = re.compile(rf"""\b_G\s*\[\s*(["'])({L18_NAMES}|load)\1\s*\]"""
                         rf"""|\brawget\s*\(\s*_G\s*,\s*(["'])({L18_NAMES}|load)\3""")  # on the text
L18_LOAD = re.compile(r"(?<![\w.:])load\s*\(")
OWN_LOAD = re.compile(r"\bfunction\s+load\s*\(|(?<![\w.:])load\s*=(?!=)")
L18_LOADERS = re.compile(r"""\bpackage\s*\.\s*(?:loaders|searchers)\b|\bpackage\s*\[\s*(["'])(?:loaders|searchers)\1""")
L18_ALIAS = re.compile(rf"(?:_G\s*\.\s*)?({L18_NAMES})")  # what an alias of a rewriting function holds
L18_GSUB = re.compile(r"\bstring\s*\.\s*gsub\s*\(\s*([A-Za-z_]\w*)\b(?!\s*[.:\[(])"
                      r"|(?<![\w.:])([A-Za-z_]\w*)\s*:\s*gsub\s*\(")
SOURCE_NAMES = frozenset({"src", "source", "text", "code"})
IO_OPEN = re.compile(r"\bio\s*\.\s*open\s*\(")
READ_OF = re.compile(r"([A-Za-z_]\w*)\s*:\s*read\s*\(")

# mod("x"), core.mod 'x', coop_util.module("x"), module_of("x") on the masked text (a string is `"` blanks `"`)
MOD_NAME_CALL = re.compile(r"(?<![\w])(?:mod|module|module_of)\s*(\(\s*)?\"")
MOD_NAME_VAR = re.compile(r"(?<![\w])(?:mod|module|module_of)\s*\(\s*([A-Za-z_]\w*)\s*\)")
WRAP_CALL = re.compile(r"\.\s*wrap\s*\(")
WRAP_REF = re.compile(r"(?:[A-Za-z_]\w*\s*(?:\(\s*\))?\s*\.\s*)+wrap")  # what an alias of wrap holds
NIL_ARG = re.compile(r"\s*nil\s*$")
PROBE_KEY = "<script>"

L22_HOST = re.compile(r"\bapi\s*\.\s*is_host\s*\(")

# an assignment statement: at a line's start, or after then / do / else / ; / a function's head on the same line
ASSIGN = re.compile(r"(?:^[ \t]*|(?:\bthen|\bdo|\belse|;|\bfunction\b[^()\n]*\([^()\n]*\))[ \t]+)(local[ \t]+)?"
                    r"([A-Za-z_]\w*(?:[ \t]*,[ \t]*[A-Za-z_]\w*)*)[ \t]*=(?!=)[ \t]*([^\n]*?)[ \t]*$", re.M)
STATEMENT_CUT = re.compile(r"\bend\b|;")
GETTER = re.compile(r"\bfunction\s+([A-Za-z_]\w*)\s*\(\s*\)\s*return\s+([^\n;]*?)\s*;?\s*end\b")
FIELD_ASSIGN = re.compile(r"(?<![\w.:])([A-Za-z_]\w*)\s*(\.\s*[A-Za-z_]\w*|\[[^\]\n]*\])"
                          r"(?:\s*\.\s*[A-Za-z_]\w*|\s*\[[^\]\n]*\])*\s*=(?!=)")
FIELD_FUNCTION = re.compile(r"\bfunction\s+([A-Za-z_]\w*)\s*[.:]\s*([A-Za-z_]\w*)")
RAWSET = re.compile(r"\brawset\s*\(\s*([A-Za-z_]\w*)\s*,\s*")
MOD_CALL = re.compile(rf"""{QUAL}?(?:mod|module|module_of)\s*(?:\(\s*(["'])(\w+)\1\s*\)|(["'])(\w+)\3)""")
MOD_CALL_NAME = re.compile(rf"{QUAL}?(?:mod|module|module_of)\s*\(\s*([A-Za-z_]\w*)\s*\)")
G_NAME = re.compile(r"""_G\s*\.\s*(\w+)|_G\s*\[\s*(["'])(\w+)\2\s*\]|rawget\s*\(\s*_G\s*,\s*(["'])(\w+)\4\s*\)""")
GETTER_CALL = re.compile(r"([A-Za-z_]\w*)\s*\(\s*\)")
OR_SPLIT = re.compile(r"\s+or\s+")
AND_SPLIT = re.compile(r"\s+and\s+")
RESOLVE_DEPTH = 5


def norm(line: str) -> str:
    """check_layers.norm: white space collapsed."""
    return " ".join(line.split())


def blank_string(m: re.Match[str]) -> str:
    """A string token as `"` + blanks + `"` of the same length (line breaks kept)."""
    body = m.group(0)
    return '"' + NOT_NEWLINE.sub(" ", body[1:-1]) + '"'


def literal_body(token: str) -> str:
    """The text of a Lua string token (`"x"`, `'x'`, `[==[x]==]`)."""
    if token.startswith("["):
        cut = token.index("[", 1) + 1
        return token[cut:len(token) - cut]
    return token[1:-1]


def strip_parens(expr: str) -> str:
    """`((x))` as `x` when the outer parentheses enclose the whole expression."""
    while expr.startswith("(") and expr.endswith(")"):
        depth = 0
        for i, ch in enumerate(expr):
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0 and i != len(expr) - 1:
                    return expr
        expr = expr[1:-1].strip()
    return expr


def split_top(text: str, start: int, end: int) -> list[tuple[int, int]]:
    """Spans of the comma-separated parts of text[start:end] at bracket depth 0 (text has its strings blanked)."""
    spans: list[tuple[int, int]] = []
    depth = 0
    begin = start
    for i in range(start, end):
        ch = text[i]
        if ch in OPEN:
            depth += 1
        elif ch in CLOSE:
            depth -= 1
        elif ch == "," and depth == 0:
            spans.append((begin, i))
            begin = i + 1
    spans.append((begin, end))
    return spans


def call_args(masked: str, open_: int, wanted: int) -> tuple[list[tuple[int, int]], int, bool]:
    """The first `wanted` argument spans of the call whose `(` is at open_, the offset after them and whether the call
    closed there (no further argument)."""
    spans: list[tuple[int, int]] = []
    depth = 0
    begin = open_ + 1
    for i in range(open_ + 1, len(masked)):
        ch = masked[i]
        if ch in OPEN:
            depth += 1
        elif ch in CLOSE:
            if depth == 0:
                if masked[begin:i].strip():
                    spans.append((begin, i))
                return spans, i, True
            depth -= 1
        elif ch == "," and depth == 0:
            spans.append((begin, i))
            begin = i + 1
            if len(spans) == wanted:
                return spans, begin, False
    return spans, len(masked), True


class Scope(NamedTuple):
    """A function of a script: its first and last line and its parameters."""
    first: int
    last: int
    params: frozenset[str]


def scopes_of(src: SourceLike) -> list[Scope]:
    """The functions of a source (check_layers.parse_lua's spans) with the parameters read before each body."""
    code = src.code
    out = []
    for fn in src.lua_spans:
        close = fn.start - 1
        open_ = code.rfind("(", 0, close) if 0 < close < len(code) and code[close] == ")" else -1
        params: set[str] = set()
        first = fn.line
        if open_ >= 0:
            params = {p.strip() for p in code[open_ + 1:close].split(",") if NAME.fullmatch(p.strip())}
            head = code.rfind("function", 0, open_)
            if head >= 0 and ":" in code[head:open_]:
                params.add("self")
            first = code.count("\n", 0, open_) + 1
        out.append(Scope(first, fn.line + fn.body.count("\n"), frozenset(params)))
    return out


@dataclass
class Script:
    """One of our scripts: its text with comments removed (strings kept), the same text with strings blanked (same
    offsets), its layer, its functions."""
    path: str
    layer: str
    raw: str
    text: str
    masked: str
    starts: list[int]
    scopes: list[Scope] = field(default_factory=list)
    _text_lines: Optional[list[str]] = None
    _raw_lines: Optional[list[str]] = None
    _resolver: Optional["Resolver"] = None

    @property
    def stem(self) -> str:
        return self.path.rsplit("/", 1)[-1].rsplit(".", 1)[0]

    @property
    def adapter(self) -> bool:
        return self.stem.lower().startswith(ADAPTER)

    def line(self, pos: int) -> int:
        return bisect.bisect_right(self.starts, pos)

    def key(self, line: int) -> str:
        """The allow-list code of a line as check_layers.scan_model writes it: the code with strings, else the raw
        line."""
        if self._text_lines is None:
            self._text_lines = self.text.split("\n")
            self._raw_lines = self.raw.split("\n")
        text_lines, raw_lines = self._text_lines, self._raw_lines or []
        code = text_lines[line - 1] if 0 < line <= len(text_lines) else ""
        raw = raw_lines[line - 1] if 0 < line <= len(raw_lines) else ""
        return norm(code) or norm(raw)

    def hit_on(self, rule: str, line: int, note: str) -> Hit:
        return Hit(rule, self.path, line, self.key(line), note)

    def hit_at(self, rule: str, pos: int, note: str) -> Hit:
        return self.hit_on(rule, self.line(pos), note)

    def resolver(self, modules: frozenset[str]) -> "Resolver":
        if self._resolver is None:
            self._resolver = Resolver(self, modules)
        return self._resolver


def scripts_of(sources: Sequence[SourceLike], layer_of: Callable[[str], str]) -> list[Script]:
    out = []
    for src in sources:
        if src.lang != "lua" or not OUR_LUA.fullmatch(src.path):
            continue
        masked = STRING.sub(blank_string, src.code_strings)
        starts = [0] + [m.end() for m in re.finditer("\n", masked)]
        out.append(Script(src.path, layer_of(src.path), src.raw, src.code_strings, masked, starts, scopes_of(src)))
    return out


@dataclass
class Binding:
    """A name as one scope holds it: a local (from its line to the end of its function), a parameter (no value) or the
    file's global; the values assigned to it with their lines."""
    first: int
    last: int
    order: int
    values: list[tuple[int, str]] = field(default_factory=list)


class Resolver:
    """Which module a Lua expression of one script names: `core.mod("x")`, `coop_util.module("x")`, `module_of("x")`,
    `core.mod 'x'`, `core.mod(NAME)` with NAME a string, `_G.x`, `rawget(_G, "x")`, a known module name, a name holding
    one of those (its binding at the line, the nearest assignment above the line), a getter
    `local function P() return <one of those> end` called as `P()`. Module names are lower case."""

    def __init__(self, script: Script, modules: frozenset[str]) -> None:
        self.script = script
        self.modules = modules
        self.rows: list[tuple[str, int, str]] = []  # (name, line, expression) of every assignment
        self.assigns: dict[str, list[tuple[int, str]]] = defaultdict(list)
        self.bindings: dict[str, list[Binding]] = defaultdict(list)
        self.getters: dict[str, str] = {}
        masked, text = script.masked, script.text
        file_last = len(script.starts)
        order = 0
        for scope in script.scopes:
            for param in scope.params:
                order += 1
                self.bindings[param].append(Binding(scope.first, scope.last, order))
        for m in ASSIGN.finditer(masked):
            a, b = m.span(3)
            cut = STATEMENT_CUT.search(masked, a, b) if not masked.startswith("function", a) else None
            if cut:
                b = cut.start()
            names = [n.strip() for n in m.group(2).split(",")]
            line = script.line(m.start(2))
            for name, (x, y) in zip(names, split_top(masked, a, b)):
                expr = text[x:y].strip()
                self.rows.append((name, line, expr))
                self.assigns[name].append((line, expr))
                order += 1
                if m.group(1):
                    end = min((s.last for s in script.scopes if s.first <= line <= s.last), default=file_last)
                    self.bindings[name].append(Binding(line, end, order, [(line, expr)]))
                    continue
                held = self.binding(name, line)
                if held is None:
                    held = Binding(1, file_last, 0)
                    self.bindings[name].append(held)
                held.values.append((line, expr))
        for m in GETTER.finditer(masked):
            a, b = m.span(2)
            self.getters.setdefault(m.group(1), text[a:b].strip())

    def binding(self, name: str, line: int) -> Optional[Binding]:
        """The innermost binding of name that holds the line (a later declaration of the same scope wins)."""
        held = [b for b in self.bindings.get(name, ()) if b.first <= line <= b.last]
        return max(held, key=lambda b: (b.first, -b.last, b.order)) if held else None

    def assignment(self, name: str, line: int) -> Optional[tuple[int, str]]:
        held = self.binding(name, line)
        if held is None or not held.values:
            return None
        return next((row for row in reversed(held.values) if row[0] <= line), held.values[0])

    def assigned(self, name: str, line: int) -> Optional[str]:
        assignment = self.assignment(name, line)
        return assignment[1] if assignment is not None else None

    def literal(self, name: str, line: int) -> Optional[str]:
        """The text of the string literal a name holds at the line."""
        held = self.assigned(name, line)
        return literal_body(held) if held is not None and STRING.fullmatch(held) else None

    def resolve(self, expr: str, line: int, depth: int = 0) -> Optional[str]:
        if depth > RESOLVE_DEPTH:
            return None
        expr = strip_parens(expr.strip())
        either = OR_SPLIT.split(expr)
        if len(either) > 1:  # `a or b`: a when it holds a module, else b
            return next((r for r in (self.resolve(p, line, depth + 1) for p in either) if r), None)
        chain = AND_SPLIT.split(expr)
        if len(chain) > 1:  # `a and b` is b
            return self.resolve(chain[-1], line, depth + 1)
        m = MOD_CALL.fullmatch(expr)
        if m:
            return (m.group(2) or m.group(4)).lower()
        m = MOD_CALL_NAME.fullmatch(expr)
        if m:
            name = self.literal(m.group(1), line)
            return name.lower() if name and NAME.fullmatch(name) else None
        m = G_NAME.fullmatch(expr)
        if m:
            return (m.group(1) or m.group(3) or m.group(5)).lower()
        if NAME.fullmatch(expr):
            if self.binding(expr, line) is not None:
                value = self.assigned(expr, line)
                if value is None or value == expr:
                    return None  # a parameter, or a name assigned to itself
                return self.resolve(value, line, depth + 1)
            return expr.lower() if expr.lower() in self.modules else None
        m = GETTER_CALL.fullmatch(expr)
        if m and m.group(1) in self.getters:
            return self.resolve(self.getters[m.group(1)], line, depth + 1)
        return None

    def aliases(self, ref: re.Pattern[str], *, module: Optional[str] = None) -> dict[str, list[int]]:
        """Names an assignment gives a value matching ref (`local on = core.on`): the offsets of their calls whose
        binding holds that value there (a definition is no call). If module is given, group 1 is the receiver and
        must name that module at the assignment, where the function value is taken."""
        masked, starts = self.script.masked, self.script.starts
        out: dict[str, list[int]] = {}
        for name in sorted({name for name, _, expr in self.rows if ref.fullmatch(expr)}):
            for m in re.finditer(CALL_OF.format(re.escape(name)), masked):
                line = self.script.line(m.start())
                assignment = self.assignment(name, line)
                if assignment is None or DEFINITION_BEFORE.search(masked[starts[line - 1]:m.start()]):
                    continue
                at, expr = assignment
                match = ref.fullmatch(expr)
                if match and (module is None or self.resolve(match.group(1), at) == module):
                    out.setdefault(name, []).append(m.start())
        return out


@dataclass
class Wrap:
    """A coop_mods_core.wrap(tbl, key, label, make, ...) call with a make."""
    script: Script
    pos: int
    target: Optional[str]  # the module of tbl, lower case
    key: Optional[str]     # the literal key
    make: tuple[int, int] = (0, 0)  # the span of the make argument in Script.masked


def wraps_of(script: Script, modules: frozenset[str]) -> Iterator[Wrap]:
    """The wraps of a script (`core.wrap(`, a local alias `local w = core.wrap`); probes (no make, or `nil`, or the key
    "<script>") are not wraps."""
    masked, text = script.masked, script.text
    if "wrap" not in masked:
        return
    resolver = script.resolver(modules)
    calls = [(m.start(), m.end() - 1) for m in WRAP_CALL.finditer(masked)]
    for positions in resolver.aliases(WRAP_REF).values():
        calls += [(pos, masked.index("(", pos)) for pos in positions]
    for pos, open_ in sorted(calls):
        spans, after, closed = call_args(masked, open_, 3)
        if len(spans) < 2 or closed:
            continue  # no make: a probe (or not coop_mods_core.wrap at all)
        make_end = min(len(masked), after + 400)
        make_head = masked[after:make_end].split(",", 1)[0].split(")", 1)[0]
        if NIL_ARG.match(make_head):
            continue
        key_text = text[spans[1][0]:spans[1][1]].strip()
        key = literal_body(key_text) if STRING.fullmatch(key_text) else None
        if key == PROBE_KEY:
            continue
        line = script.line(pos)
        target = resolver.resolve(text[spans[0][0]:spans[0][1]], line)
        args, _, _ = call_args(masked, open_, 4)
        make = args[3] if len(args) > 3 else (after, after)
        yield Wrap(script, pos, target, key, make)


# ---- the rules ----------------------------------------------------------------------------------------------------

def l2_values(script: Script, reported: set[int]) -> Iterator[Hit]:
    """LAYER-1: a core script holds a role as a value (`pcall(api.is_client)`); lines check_layers reports as L2 (an
    alias, a call) are not reported twice."""
    if script.layer != "core":
        return
    lines: dict[int, str] = {}
    for m in L2_VALUE.finditer(script.masked):
        line = script.line(m.start())
        if line not in reported:
            lines.setdefault(line, f"the role '{''.join(m.group(0).split())}' as a value")
    for line, note in sorted(lines.items()):
        yield script.hit_on("L2", line, note)


def l13(script: Script) -> Iterator[Hit]:
    """LAYER-4: a bridge or map-server number written in Lua (any layer): coop_mode.from_level(from) asks the mode."""
    lines: dict[int, str] = {}
    for m in L13_LITERAL.finditer(script.masked):
        lines.setdefault(script.line(m.start()), f"the bridge number '{m.group(0)}'")
    for m in L13_COMPARE.finditer(script.masked):
        lines.setdefault(script.line(m.start()), f"a peer compared with the first bridge '{norm(m.group(0))}'")
    for line, note in sorted(lines.items()):
        yield script.hit_on("L13", line, note)


class Node(NamedTuple):
    kind: str                  # "or", "and", "not", "atom"
    parts: tuple["Node", ...]
    names: frozenset[str]      # the facade questions the subtree asks (called)
    word: str = ""             # a one-token atom: the token
    negated: bool = False      # an atom compared with false (`== false`, `~= true`)


class Condition:
    """A tolerant parser of one Lua condition into or / and / not / atom nodes (precedence as in Lua). A facade name
    is a question when it is called."""

    def __init__(self, tokens: list[str]) -> None:
        self.tokens = tokens
        self.i = 0

    def peek(self) -> str:
        return self.tokens[self.i] if self.i < len(self.tokens) else ""

    def take(self) -> str:
        tok = self.peek()
        self.i += 1
        return tok

    def parse(self) -> Node:
        return self.either()

    def joined(self, kind: str, parts: list[Node]) -> Node:
        if len(parts) == 1:
            return parts[0]
        return Node(kind, tuple(parts), frozenset[str]().union(*(p.names for p in parts)))

    def either(self) -> Node:
        parts = [self.both()]
        while self.peek() == "or":
            self.take()
            parts.append(self.both())
        return self.joined("or", parts)

    def both(self) -> Node:
        parts = [self.compare()]
        while self.peek() == "and":
            self.take()
            parts.append(self.compare())
        return self.joined("and", parts)

    def compare(self) -> Node:
        left = self.unary()
        while self.peek() in BINARY:
            op = self.take()
            right = self.unary()
            false_test = (op == "==" and "false" in (left.word, right.word)) or (
                op == "~=" and "true" in (left.word, right.word))
            left = Node("atom", (left, right), left.names | right.names,
                        negated=left.negated or right.negated or false_test)
        return left

    def unary(self) -> Node:
        tok = self.peek()
        if tok == "not":
            self.take()
            child = self.unary()
            return Node("not", (child,), child.names)
        if tok in ("-", "#"):
            self.take()
            child = self.unary()
            return Node("atom", (child,), child.names)
        return self.primary()

    def primary(self) -> Node:
        tok = self.peek()
        if not tok:
            return Node("atom", (), frozenset())
        if tok == "(":
            self.take()
            inner = self.either()
            if self.peek() == ")":
                self.take()
            if self.peek() in SUFFIX_START:
                return Node("atom", (inner,), inner.names | self.suffixes())
            return inner
        if tok == "{":
            return Node("atom", (), frozenset(self.balanced()))
        self.take()
        start = self.i
        called = self.peek() == "("
        names = self.suffixes()
        if tok in QUESTIONS and called:
            names.add(tok)
        return Node("atom", (), frozenset(names), tok if self.i == start else "")

    def suffixes(self) -> set[str]:
        names: set[str] = set()
        while True:
            tok = self.peek()
            if tok in (".", ":"):
                self.take()
                name = self.take()
                if name in QUESTIONS and self.peek() == "(":
                    names.add(name)
            elif tok in OPEN:
                names |= self.balanced()
            elif tok.startswith('"'):
                self.take()
            else:
                return names

    def balanced(self) -> set[str]:
        """Consumes a bracketed group from its opening token; the questions asked inside."""
        names: set[str] = set()
        depth = 0
        while self.i < len(self.tokens):
            tok = self.take()
            if tok in OPEN:
                depth += 1
            elif tok in CLOSE:
                depth -= 1
                if depth == 0:
                    break
            elif tok in QUESTIONS and self.peek() == "(":
                names.add(tok)
        return names


def pair_of(root: Node) -> Optional[str]:
    """Why a condition asking both leads_here and decides_world holds a pair: one expression holds both, `and` joins
    them, or one of them is negated. None for `decides_world() or leads_here()` (the allowed question)."""
    if not QUESTIONS <= root.names:
        return None
    negated = False
    stack = [root]
    while stack:
        node = stack.pop()
        if node.kind == "atom":
            if QUESTIONS <= node.names:
                return "one expression holds leads_here and decides_world"
            negated = negated or (node.negated and bool(node.names))
        elif node.kind == "and":
            if any(LEADS in a.names and DECIDES in b.names for a in node.parts for b in node.parts if a is not b):
                return "leads_here and decides_world joined by and"
        elif node.kind == "not":
            child = node.parts[0]
            negated = negated or (child.kind == "atom" and bool(child.names))
        stack.extend(node.parts)
    return "leads_here and decides_world with one of them negated" if negated else None


def condition_tokens(masked: str, start: int, kind: str) -> list[str]:
    """The tokens of the expression that starts at `start` (after its keyword or `=`), over line breaks: up to then /
    do, or to the end of a return / until / assignment (a statement word, end, ;). The parser reads the first
    expression of them: a next statement that starts with a name is no part of it."""
    stop = COND_STOP[kind]
    statement = kind in STATEMENT_ENDED
    out: list[str] = []
    depth = 0
    for m in TOKEN.finditer(masked, start):
        tok = m.group(0)
        if depth == 0 and (tok in stop or (statement and tok in STATEMENT_WORDS)):
            break
        if tok == "function" or len(out) >= COND_TOKENS_MAX:
            break
        if tok in OPEN:
            depth += 1
        elif tok in CLOSE:
            if depth == 0:
                break
            depth -= 1
        out.append(tok)
    return out


def l14(script: Script, l1_lines: set[int], modules: frozenset[str]) -> Iterator[Hit]:
    """LAYER-1, BUG-11, LUA-11: a core script reads the engine's level API or api.is_player, or holds a pair of facade
    answers that only one kind of process passes. l1_lines: the file's lines check_layers reports as L1."""
    if script.layer != "core" or script.stem.lower() == FACADE:
        return
    masked, text = script.masked, script.text
    lines: dict[int, str] = {}
    for m in L14_LEVEL_API.finditer(masked):
        lines.setdefault(script.line(m.start()), f"the level API '{norm(m.group(0))}'")
    for m in L14_API_LEVELS.finditer(masked):
        if script.line(m.start()) not in l1_lines:
            lines.setdefault(script.line(m.start()), f"the level API '{norm(m.group(0))}'")
    for m in L14_IS_PLAYER.finditer(masked):
        lines.setdefault(script.line(m.start()), "api.is_player: ask coop_mode.actor_is_player()")
    for m in L14_HOOK.finditer(masked):
        if text.startswith("levels.", m.end()):
            lines.setdefault(script.line(m.start()), "a hook of the level API (hook(\"levels.…\"))")
    if LEADS in masked and DECIDES in masked:
        starts = [(m.start(), m.end(), m.group(1)) for m in COND_START.finditer(masked)]
        starts += [(m.start(), m.end(), "assign") for m in ASSIGN_RHS.finditer(masked)]
        for at, end, kind in starts:
            tokens = condition_tokens(masked, end, kind)
            if LEADS not in tokens or DECIDES not in tokens:
                continue
            why = pair_of(Condition(tokens).parse())
            if why:
                lines.setdefault(script.line(at), f"a pair of facade answers: {why}")
    if L14_ELSEWHERE in masked:
        resolver = script.resolver(modules)
        note = "the facade's pair leads_here and not decides_world (a map server question)"
        for call in L14_ELSEWHERE_CALL.finditer(masked):
            line = script.line(call.start())
            if DEFINITION_BEFORE.search(masked[script.starts[line - 1]:call.start()]):
                continue
            if resolver.resolve(call.group(1), line) == FACADE:
                lines.setdefault(line, note)
        for positions in resolver.aliases(L14_ELSEWHERE_REF, module=FACADE).values():
            for pos in positions:
                lines.setdefault(script.line(pos), note)
    for line, note in sorted(lines.items()):
        yield script.hit_on("L14", line, note)


def l15(script: Script, mod_scripts: dict[str, ModRowLike], ignored: set[str]) -> Iterator[Hit]:
    """MOD-2: a common script (core without the adapters, hostplay, srv) names a mod. A code token of four letters or
    more equal to a mod script (as L12 counts them), a string equal to one, a string with coop_mods_. A stock script is
    no mod script: tools/gen_mod_names.py leaves them out of the list."""
    if not (script.layer in ("srv", "hostplay") or (script.layer == "core" and not script.adapter)):
        return
    lines: dict[int, str] = {}

    def named(word: str) -> Optional[ModRowLike]:
        low = word.lower()
        return None if low in ignored else mod_scripts.get(low)

    for m in IDENT.finditer(script.masked):
        word = m.group(0)
        if len(word) < 4:
            continue
        row = named(word)
        if row is not None:
            lines.setdefault(script.line(m.start()),
                             f"names the mod script '{row.token}' (tools/mod_names.txt:{row.line})")
    for m in STRING.finditer(script.text):
        body = literal_body(m.group(0))
        if ADAPTER in body:
            lines.setdefault(script.line(m.start()), f"a string names the adapter layer '{body[:60]}'")
            continue
        row = named(body)
        if row is not None:
            lines.setdefault(script.line(m.start()),
                             f"a string names the mod script '{row.token}' (tools/mod_names.txt:{row.line})")
    for line, note in sorted(lines.items()):
        yield script.hit_on("L15", line, note)


def l16(script: Script) -> Iterator[Hit]:
    """LUA-7: line 1 is the label of the file's layer (docs/MODES.md section 2)."""
    first = script.raw.split("\n", 1)[0]
    if script.layer == "core":
        if first != CORE_LABEL:
            yield script.hit_on("L16", 1, f"line 1 is not the core label '{CORE_LABEL}'")
    elif script.layer in MODE_LABELS:
        prefix = MODE_LABELS[script.layer]
        if not (first.startswith(prefix) and first[len(prefix):].strip()):
            yield script.hit_on("L16", 1, f"line 1 is not the {script.layer} label '{prefix}<what the file does>'")


def l17(script: Script, modules: frozenset[str], wraps: list[Wrap]) -> Iterator[Hit]:
    """MOD-3, MOD-4, LUA-3: an adapter's own network verbs, raw handlers, callback swaps, identity swaps and
    reach-ins, and wraps of a mod's (not our) functions; every use is counted. A definition is no use."""
    if not script.adapter or script.stem.lower() == VERB_OWNER:
        return
    masked = script.masked

    def kind(name: str) -> str:
        return L17_KIND.get(name, "an own verb")

    for m in L17_USE.finditer(masked):
        name = m.group(1) or m.group(2)
        at = m.start(1) if m.group(1) else m.start(2)
        line = script.line(at)
        if DEFINITION_BEFORE.search(masked[script.starts[line - 1]:at]):
            continue
        yield script.hit_at("L17", at, f"{kind(name)} {name}(")
    for m in L17_INDEXED.finditer(script.text):
        yield script.hit_at("L17", m.start(), f"{kind(m.group(2))} {m.group(2)}( through an index")
    for m in L17_PCALL.finditer(masked):
        yield script.hit_at("L17", m.start(1), f"{kind(m.group(1))} {m.group(1)} handed to pcall")
    resolver = script.resolver(modules)
    for alias, positions in resolver.aliases(VERB_REF).items():
        for pos in positions:
            verb = VERB_REF.fullmatch(resolver.assigned(alias, script.line(pos)) or "")
            name = verb.group(1) if verb else alias
            yield script.hit_at("L17", pos, f"{kind(name)} {name}( through the alias {alias}")
    for w in wraps:
        if w.target is not None and w.target.startswith("coop_"):
            continue  # one of our modules: L21
        what = f"{w.target}.{w.key}" if w.target and w.key else "a mod function"
        yield script.hit_at("L17", w.pos, f"wraps {what}")


def l18(script: Script, modules: frozenset[str]) -> Iterator[Hit]:
    """MOD-6: a script rewrites or reloads source: loadstring, setfenv, loadfile, dofile (a call, an alias and a call
    of it, _G["loadstring"]), load( unless the file defines its own load, package.loaders / searchers, gsub over a
    file's text (a value read from io.open, or src / source / text / code in a file that loads source)."""
    masked, text = script.masked, script.text
    lines: dict[int, str] = {}
    loads = False

    def add(pos: int, note: str) -> None:
        lines.setdefault(script.line(pos), note)

    for m in L18_REF.finditer(masked):
        loads = loads or m.group(1) == "loadstring"
        add(m.start(), f"'{m.group(1)}'")
    for m in L18_G_INDEX.finditer(text):
        loads = True
        add(m.start(), f"'_G[\"{m.group(2) or m.group(4)}\"]'")
    for m in L18_LOADERS.finditer(text):
        loads = True
        add(m.start(), f"'{norm(m.group(0))}'")
    if not OWN_LOAD.search(masked):
        for m in L18_LOAD.finditer(masked):
            loads = True
            add(m.start(), "'load('")
    if any(name in masked for name in L18_NAMES.split("|")):
        resolver = script.resolver(modules)
        for alias, positions in resolver.aliases(L18_ALIAS).items():
            for pos in positions:
                loads = True
                add(pos, f"calls {resolver.assigned(alias, script.line(pos))} through the alias {alias}")
    if "gsub" in masked:
        read: set[str] = set()
        if IO_OPEN.search(masked):
            resolver = script.resolver(modules)
            handles = {name for name, rows in resolver.assigns.items() if any(IO_OPEN.search(e) for _, e in rows)}
            for name, rows in resolver.assigns.items():
                for _, expr in rows:
                    r = READ_OF.search(expr)
                    if r and r.group(1) in handles:
                        read.add(name)
        for m in L18_GSUB.finditer(masked):
            var = m.group(1) or m.group(2)
            if var in read or (loads and var in SOURCE_NAMES):
                add(m.start(), f"gsub over source text '{var}'")
    for line, note in sorted(lines.items()):
        yield script.hit_on("L18", line, note)


def l19(script: Script, known_modules: frozenset[str]) -> Iterator[Hit]:
    """MOD-7: an adapter's mod("x") / module("x") / module_of("x") names a mod of tools/mod_names.txt, a stock script or
    ours (`mod 'x'` and `mod(NAME)` with NAME a string local too)."""
    if not script.adapter:
        return
    masked, text = script.masked, script.text
    names: list[tuple[int, str]] = []
    for m in MOD_NAME_CALL.finditer(masked):
        token = STRING.match(text, m.end() - 1)
        if not token:
            continue
        if m.group(1) and not re.match(r"\s*\)", masked[token.end():token.end() + 40]):
            continue  # a computed name, or a second argument (Lua's own module("x", package.seeall))
        names.append((m.start(), literal_body(token.group(0))))
    if MOD_NAME_VAR.search(masked):
        resolver = script.resolver(known_modules)
        for m in MOD_NAME_VAR.finditer(masked):
            name = resolver.literal(m.group(1), script.line(m.start()))
            if name is not None:
                names.append((m.start(), name))
    for pos, name in sorted(names):
        if name.lower() not in known_modules:
            yield script.hit_at("L19", pos, f"'{name}' is no script of tools/mod_names.txt, no stock script, none of "
                                            "ours")


def l20(wraps: list[Wrap]) -> Iterator[Hit]:
    """MOD-3: the same mod function (resolved table and literal key) wrapped from two of our files; a wrap of our
    module is L21's."""
    by_target: dict[tuple[str, str], list[Wrap]] = defaultdict(list)
    for w in wraps:
        if w.target and w.key and not w.target.startswith("coop_"):
            by_target[(w.target, w.key)].append(w)
    for (target, key), items in sorted(by_target.items()):
        paths = sorted({w.script.path for w in items})
        if len(paths) < 2:
            continue
        for w in items:
            others = ", ".join(p.rsplit("/", 1)[-1] for p in paths if p != w.script.path)
            yield w.script.hit_at("L20", w.pos, f"{target}.{key} is wrapped in {others} too")


def l21(script: Script, modules: frozenset[str], wraps: list[Wrap]) -> Iterator[Hit]:
    """MOD-5, LUA-9: an adapter wraps one of our modules (a declared hook too: it registers in it), or assigns into one
    (`coop_x.f =`, `function coop_x.f(`, rawset(coop_x, ...)) outside DECLARED_HOOKS; its own table aside."""
    if not script.adapter:
        return
    own = script.stem.lower()

    def ours(target: Optional[str]) -> bool:
        return target is not None and target.startswith("coop_") and target != own

    def patched(target: Optional[str], key: Optional[str]) -> bool:
        return ours(target) and f"{target}.{key}" not in DECLARED_HOOKS

    for w in wraps:
        if ours(w.target):
            yield script.hit_at("L21", w.pos, f"wraps our module's {w.target}.{w.key or '…'}")
    masked, text = script.masked, script.text
    resolver = script.resolver(modules)
    for m in FIELD_ASSIGN.finditer(masked):
        first = m.group(2).strip()
        if first.startswith("."):
            key: Optional[str] = first[1:].strip()
        else:
            inner = text[m.start(2) + 1:m.end(2) - 1].strip()
            key = literal_body(inner) if STRING.fullmatch(inner) else None
        line = script.line(m.start())
        target = resolver.resolve(m.group(1), line)
        if patched(target, key):
            yield script.hit_at("L21", m.start(), f"assigns into our module {target}.{key or '…'}")
    for m in FIELD_FUNCTION.finditer(masked):
        line = script.line(m.start())
        target = resolver.resolve(m.group(1), line)
        if patched(target, m.group(2)):
            yield script.hit_at("L21", m.start(), f"defines a function in our module {target}.{m.group(2)}")
    for m in RAWSET.finditer(masked):
        line = script.line(m.start())
        target = resolver.resolve(m.group(1), line)
        key_token = STRING.match(text, m.end())
        key = literal_body(key_token.group(0)) if key_token else None
        if patched(target, key):
            yield script.hit_at("L21", m.start(), f"rawset into our module {target}.{key or '…'}")


def l22(script: Script) -> Iterator[Hit]:
    """LAYER-5: a srv script asks api.is_host() instead of the facade (coop_mode.decides_world())."""
    if script.layer != "srv":
        return
    for m in L22_HOST.finditer(script.masked):
        yield script.hit_at("L22", m.start(), "api.is_host(: ask coop_mode.decides_world() or coop_srv_roles")


def stock_list(root: pathlib.Path) -> set[str]:
    """The stems of tools/stock_scripts.txt, lower case (none when the tree has no list: L19 then reports more, not
    less)."""
    path = root / STOCK_LIST
    if not path.is_file():
        return set()
    return {line.strip().lower() for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.startswith("#")}


def refuses_new(allowed: Iterable[Key]) -> Callable[[Key], bool]:
    """Which new or grown row --write-allow --reset-ceiling refuses (unless the run introduces its rule): a row of
    FROZEN_RULES, and an L18 row of a file outside the adapters that has no L18 row yet (MOD-6)."""
    l18_files = {path for rule, path, _ in allowed if rule == "L18"}

    def refused(key: Key) -> bool:
        rule, path, _ = key
        if rule in FROZEN_RULES:
            return True
        stem = path.rsplit("/", 1)[-1].lower()
        return rule == "L18" and not stem.startswith(ADAPTER) and path not in l18_files

    return refused


def scan(root: pathlib.Path, sources: Iterable[SourceLike], layer_of: Callable[[str], str],
         mods: Iterable[ModRowLike], stock_names: Iterable[str], known: Iterable[FindingLike]) -> list[Hit]:
    """Every hit of these rules. layer_of: the layer map's; mods: the rows of tools/mod_names.txt; stock_names: the
    stock script stems of the tree (check_layers.stock_script_names; tools/stock_scripts.txt is added here); known:
    the findings so far (an L2 line is not reported twice, L14 leaves api.levels to the L1 lines)."""
    sources = list(sources)
    rows = list(mods)
    stock = {name.lower() for name in stock_names} | stock_list(root)
    mod_scripts = {row.token.lower(): row for row in rows if row.kind == "script"}
    ignored = {row.token.lower() for row in rows if row.kind == "ignore"}
    ours = {src.path.rsplit("/", 1)[-1].rsplit(".", 1)[0].lower() for src in sources
            if src.lang == "lua" and src.path.startswith(SCRIPT_DIRS)}
    modules = frozenset(ours | stock | set(mod_scripts))
    reported: dict[tuple[str, str], set[int]] = defaultdict(set)
    for f in known:
        if f.rule in ("L1", "L2"):
            reported[(f.rule, f.path)].add(f.line)

    hits: list[Hit] = []
    all_wraps: list[Wrap] = []
    for script in scripts_of(sources, layer_of):
        wraps = list(wraps_of(script, modules))
        all_wraps += wraps
        hits += l2_values(script, reported.get(("L2", script.path), set()))
        hits += l13(script)
        hits += l14(script, reported.get(("L1", script.path), set()), modules)
        hits += l15(script, mod_scripts, ignored)
        hits += l16(script)
        hits += l17(script, modules, wraps)
        hits += l18(script, modules)
        hits += l19(script, modules)
        hits += l21(script, modules, wraps)
        hits += l22(script)
    hits += l20(all_wraps)
    return hits
