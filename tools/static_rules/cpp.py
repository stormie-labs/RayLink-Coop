"""The engine C++ rules of tools/check_static.py (docs/CODE_RULES.md section 14):
  S2    the C++ part of the copies of registered helpers: kNoId, a bare 0xffff, FNV-1a, now_ms, object_here, LogBudget
  S3    the C++ part of the empty wrappers
  S12   the C++ form: a guard over START_PROFILE without braces, a source not in UTF-8, std::uintN_t and bare unsigned
  S13   raw Lua calls and traceback handlers outside the bridge
  S14   dynamic profiler zones
  S20   player text literals in the HUD calls of xrGame/coop
  S21   test console commands registered outside DEBUG and outside a debug switch
  S22   declarations of coop functions and globals in a .cpp that does not own them
  S23   copies of the peer list in xrGame/coop
  S26   the number of lines our commits added to each stock file
  S31   one header included twice in one branch of the preprocessor
  S34   process state in the pure headers of xrCoop
  S35   full walks of the level's objects in xrGame/coop
  S36   "do I decide here" spelled out in xrGame/coop

Scope is engine/src without "3rd party", as the layer model holds it. A rule of our folders reads Tree.coop_cpp (or
one of the two folders); S2, S3 and S22 read every C++ file of ours (_ours: our folders and our files elsewhere, such
as xrEngine/srv). A rule that reads stock files too reads a stock file held as bytes only when its bytes hold the word
the rule looks for (_having), so a run does not decode 4000 stock files for one macro. S2 and S21 read only the lines
our commits added to a stock file (Tree.stock_added): GSC code is not ours to dedupe, and without git that part is
silent. Function spans come from check_layers.parse_cpp, parsed once per file and kept on the source (the model of
tools/check_gates.py arrives with them parsed).
"""
from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import dataclass
from typing import Iterator, Optional

import check_layers
from check_layers import CppFunction, Source

from .base import Hit, Tree, code_line, hit, line_of, metric, rule
from .base import close_of

CORE = "engine/src/xrCoop/"
GAME = "engine/src/xrGame/coop/"
IDS_H = CORE + "coop_ids.h"
HASH_H = CORE + "coop_hash.h"
LUA_ERRORS_H = CORE + "coop_lua_errors.h"
LUA_FN_H = CORE + "coop_lua_fn.h"
MODE_H = CORE + "coop_mode.h"
MODE_CPP = GAME + "coop_mode.cpp"
WORLD_CPP = GAME + "coop_world.cpp"
PROFILER_H = "engine/src/xrCore/profiler.h"

Arm = tuple[int, int, str, str]  # a preprocessor arm around a line: (group, arm index, directive, condition)


# ---- shared readers -----------------------------------------------------------------------------------------------

def _functions(src: Source) -> list[CppFunction]:
    """The function definitions of one of our files: check_layers.parse_cpp, once, kept on the source."""
    if src.cpp is None:
        src.cpp = check_layers.parse_cpp(src.path, check_layers.blank_preprocessor(src.code))
    return src.cpp.functions


def _head_line(fn: CppFunction) -> int:
    return fn.head_line or fn.line


def _having(tree: Tree, *words: str) -> list[Source]:
    """Every engine C++ file whose text holds one of the words; a stock file held as bytes is read only then."""
    raw = tuple(w.encode() for w in words)
    out: list[Source] = []
    for src in tree.sources:
        if src.lang != "cpp":
            continue
        if src.data:
            if not any(w in src.data for w in raw):
                continue
            src.read()
        elif not any(w in src.raw for w in words):
            continue
        out.append(src)
    return out


def _stock_additions(tree: Tree) -> Iterator[tuple[Source, frozenset[int]]]:
    """(stock file, the lines our commits added to it), the file read; nothing without git."""
    added = tree.stock_added() or {}
    for path in sorted(added):
        src = tree.by_path.get(path)
        if src is not None:
            src.read()
            yield src, frozenset(number for number, _ in added[path])


def _ours(tree: Tree) -> list[Source]:
    """Every engine C++ file that is not stock (our folders, and our files elsewhere such as xrEngine/srv), read."""
    out = [s for s in tree.sources if s.lang == "cpp" and s.layer != "stock"]
    for src in out:
        src.read()
    return out


PP_LINE = re.compile(r"^\s*#\s*(if|ifdef|ifndef|elif|else|endif)\b(.*)$")
DEBUG_WORD = re.compile(r"\b_?DEBUG\b")


@dataclass
class _Open:
    group: int
    arm: int
    directive: str
    condition: str


def _arms(rows: list[str]) -> list[tuple[Arm, ...]]:
    """For every line: the preprocessor arms around it, outermost first. `#elif` and `#else` open the next arm of the
    same group, so two lines in two arms of one group never compile together."""
    stack: list[_Open] = []
    out: list[tuple[Arm, ...]] = []
    group = 0
    for row in rows:
        m = PP_LINE.match(row)
        if m:
            directive = m.group(1)
            if directive in ("if", "ifdef", "ifndef"):
                group += 1
                stack.append(_Open(group, 0, directive, m.group(2).strip()))
            elif directive in ("elif", "else"):
                if stack:
                    stack[-1].arm += 1
            elif stack:
                stack.pop()
        out.append(tuple((o.group, o.arm, o.directive, o.condition) for o in stack))
    return out


def _debug_only(arms: tuple[Arm, ...]) -> bool:
    """The line compiles only in a DEBUG build: an `#ifdef DEBUG` arm, or the `#else` of an `#ifndef DEBUG`."""
    for _, index, directive, condition in arms:
        if DEBUG_WORD.search(condition):
            negative = directive == "ifndef" or "!" in condition
            if (index == 0) != negative:
                return True
    return False


SCOPE_TOKEN = re.compile(r"[{};]")
NAMESPACE_HEAD = re.compile(r"\bnamespace\s*((?:[A-Za-z_]\w*\s*(?:::\s*)?)*)$")
EXTERN_C_HEAD = re.compile(r"\bextern\s*\"\"\s*$")
CLASS_HEAD = re.compile(r"\b(?:class|struct|union)\s+[A-Za-z_]\w*[^;()]*$")
ATTRIBUTE = re.compile(r"\[\[[^\[\]]*\]\]")
TEMPLATE_ARGS = re.compile(r"<[^<>]*>")


def _without_template_args(text: str) -> str:
    while TEMPLATE_ARGS.search(text):
        text = TEMPLATE_ARGS.sub("", text)
    return text


@dataclass(frozen=True)
class _Statement:
    path: tuple[str, ...]  # the namespaces around it, outermost first ("" = an anonymous one)
    offset: int
    text: str
    scope: str             # "ns": at namespace scope; "class": in a class body there; "block": in a function


Span = tuple[int, int, tuple[str, ...]]  # a namespace: (open brace, close brace, path)


def _scopes(code: str) -> tuple[list[_Statement], list[Span]]:
    """Every statement of code (preprocessor lines blank, attributes blank) with the namespaces around it and its scope,
    and the spans of the namespaces. A function and an initializer are blocks: a class body inside one is a block too.
    The head of a brace initializer (`inline std::atomic<int> g{0};`) is a statement of its own: no parenthesis
    before the brace tells it from a function body."""
    code = ATTRIBUTE.sub(lambda m: " " * len(m.group()), code)
    stack: list[tuple[str, tuple[str, ...], int]] = []  # (ns | extern | class | block, path, open offset)
    statements: list[_Statement] = []
    spans: list[Span] = []
    seg = 0
    for m in SCOPE_TOKEN.finditer(code):
        i = m.start()
        kinds = [kind for kind, _, _ in stack]
        scope = "block" if "block" in kinds else "class" if kinds and kinds[-1] == "class" else "ns"
        path = stack[-1][1] if stack else ()
        if m.group() == "{":
            kind, inner = "block", path
            if scope != "block":
                head = code[seg:i].rstrip()
                ns = NAMESPACE_HEAD.search(head)
                if ns and scope == "ns":
                    parts = tuple(p.strip() for p in ns.group(1).split("::") if p.strip())
                    kind, inner = "ns", path + (parts or ("",))
                elif EXTERN_C_HEAD.search(head) and scope == "ns":
                    kind = "extern"
                elif CLASS_HEAD.search(head):
                    kind = "class"
                elif head.strip() and "(" not in _without_template_args(head):
                    statements.append(_Statement(path, seg, code[seg:i], scope))
            stack.append((kind, inner, i))
        elif m.group() == "}":
            if stack:
                kind, inner, open_ = stack.pop()
                if kind == "ns":
                    spans.append((open_, i, inner))
        else:
            statements.append(_Statement(path, seg, code[seg:i], scope))
        seg = i + 1
    return statements, spans


# ---- S2 - copies of registered helpers (C++ part) ------------------------------------------------------------------

# kNoId defined anew: any constant type, the value 0xffff, 65535 or -1 (bare or cast), on one line or two
KNO_ID = re.compile(r"\b(?:constexpr|const)\b[^;=(){}]*?\bkNoId\s*(?:=|\{|\()\s*"
                    r"(?:[\w:]+(?:\s*<[^<>;]*>)?\s*\(\s*)?(?:0[xX][fF]{4}|65535|-\s*1)[uU]?(?![\w.])")
SENTINEL = re.compile(r"(?<![\w.])0[xX][fF]{4}[uUlL]*(?![\w.])")
MASK_BEFORE = re.compile(r"(?:(?<![&|])[&|^]|<<|>>)=?\s*\(*\s*$")
MASK_AFTER = re.compile(r"\s*\)*\s*(?:[&|^](?![&|])|<<|>>)")
FNV = re.compile(r"(?<![\w.])(?:2166136261|16777619|14695981039346656037|1099511628211|0[xX]811[cC]9[dD][cC]5"
                 r"|0[xX]0*1000193|0[xX][cC][bB][fF]29[cC][eE]484222325|0[xX]0*100000001[bB]3)[uUlL]*(?![\w.])")
NOW_CALL = (r"(?:coop\s*::\s*)?(?:mgr\s*\(\s*\)|Manager\s*::\s*get\s*\(\s*\))\s*\.\s*now_ms\s*\(\s*\)")
NOW_BODY = re.compile(r"\s*return\s+" + NOW_CALL + r"\s*;\s*")
NOW_DEF = re.compile(r"\)\s*(?:(?:const|noexcept|override|final)\b\s*)*\{\s*return\s+" + NOW_CALL + r"\s*;\s*\}")
NOW_ANYWHERE = re.compile(r"\{\s*return\s+" + NOW_CALL + r"\s*;\s*\}")  # the body, whatever stands before its brace
# the log budget `++n <= N || n % 100 == 0` in its other shapes: reversed, `<`, brackets, `!(n % 100)`, `0 == n % 100`,
# the owner's kLineEvery, an element or a member as the counter
_LV = r"[A-Za-z_]\w*(?:\s*(?:\.|->)\s*[A-Za-z_]\w*|\s*\[[^\]\[]*\])*"
_EVERY = r"(?:100[uU]?|(?:[\w:]*::)?kLineEvery)"
_MOD0 = (r"(?:\(?\s*(?P=n)\s*%\s*" + _EVERY + r"\s*\)?\s*==\s*0|0\s*==\s*\(?\s*(?P=n)\s*%\s*" + _EVERY
         + r"\s*\)?|!\s*\(\s*(?P=n)\s*%\s*" + _EVERY + r"\s*\))")
BUDGET = re.compile(
    r"(?<![\w.>])\(?\s*(?:\+\+\s*)?(?P<n>" + _LV + r")\s*<=?\s*[\w:]+\s*\)?\s*\|\|\s*\(?\s*" + _MOD0 + r"(?![\w.])"
    r"|(?<![\w.>])\(?\s*(?P<m>" + _LV + r")\s*%\s*" + _EVERY + r"\s*\)?\s*==\s*0\s*\)?\s*\|\|\s*\(?\s*(?:\+\+\s*)?"
    r"(?P=m)\s*<=?\s*[\w:]+")
LOG_BUDGET_CLASS = re.compile(r"\bclass\s+LogBudget\b")
_NONE = r"(?:nullptr|NULL|0|false)"
# the body of world::object_here, whatever the names: guards that return nothing (braced or not), the object of the id
# from the level's list (Level().Objects or g_pGameLevel->Objects, any pointer or auto), and that object (or a cast of
# it) when it is there and not being destroyed, in one condition or two
_VAR = r"(?:const\s+)?(?:auto\s*\*?|[A-Za-z_][\w:]*\s*\*\s*(?:const\s+)?)\s*(?P<v>[A-Za-z_]\w*)"
_RETURN_NONE = r"(?:\{\s*return\s+" + _NONE + r"\s*;\s*\}|return\s+" + _NONE + r"\s*;)"
_GUARD = r"(?:if\s*\([^;{}]*\)\s*" + _RETURN_NONE + r"\s*)"
_FIND = (r"(?:smart_cast\s*<[^<>;]*>\s*\(\s*)?(?:Level\s*\(\s*\)\s*\.|g_pGameLevel\s*->\s*)\s*Objects\s*\.\s*"
         r"net_Find\s*\([^;]*;\s*")
_DEAD = r"(?:!\s*(?P=v)|(?P=v)\s*==\s*(?:nullptr|NULL|0))"
LOOKUP = re.compile(
    r"\s*" + _GUARD + r"{0,2}" + _VAR + r"\s*=\s*(?:[^;?]*\?\s*)?" + _FIND
    + r"(?:return\s+\(?\s*(?P=v)\s*(?:!=\s*nullptr\s*)?&&\s*!\s*(?P=v)\s*->\s*getDestroy\s*\(\s*\)\s*\)?\s*"
      r"(?:\?[^;]*:\s*" + _NONE + r"\s*)?;"
    r"|if\s*\(\s*" + _DEAD + r"\s*\|\|\s*(?P=v)\s*->\s*getDestroy\s*\(\s*\)\s*\)\s*" + _RETURN_NONE + r"\s*"
    r"return\s+[^;]*\b(?P=v)\b[^;]*;"
    r"|if\s*\(\s*" + _DEAD + r"\s*\)\s*return\s+" + _NONE + r"\s*;\s*if\s*\(\s*(?P=v)\s*->\s*getDestroy\s*\(\s*\)\s*\)"
    r"\s*return\s+" + _NONE + r"\s*;\s*return\s+[^;]*\b(?P=v)\b[^;]*;)\s*")


def _owned(present: bool) -> str:
    """A copy of a constant whose owner is in the tree is refused; while the owner is absent it is a ceiling."""
    return "refuse" if present else "ceiling"


def _replaced(present: bool) -> str:
    """A copy of a function whose owner is in the tree is frozen (today's rows only go down, CPP-8): a call to the
    owner replaces it one by one; while the owner is absent it is a ceiling."""
    return "frozen" if present else "ceiling"


@dataclass(frozen=True)
class _Owners:
    """Which owners of the CPP-1 registry this tree has."""
    ids: bool     # xrCoop/coop_ids.h defines kNoId
    fnv: bool     # xrCoop/coop_hash.h holds the FNV-1a constants
    lookup: bool  # xrGame/coop/coop_world.cpp defines world::object_here
    budget: bool  # xrCoop/coop_lua_errors.h defines LogBudget


def _owners(tree: Tree) -> _Owners:
    def code(path: str) -> str:
        src = tree.by_path.get(path)
        return src.code if src is not None and src.layer != "stock" else ""

    world = tree.by_path.get(WORLD_CPP)
    has_lookup = (world is not None and world.layer != "stock"
                  and any(f.name == "object_here" for f in _functions(world)))
    return _Owners(bool(KNO_ID.search(code(IDS_H))), bool(FNV.search(code(HASH_H))), has_lookup,
                   bool(LOG_BUDGET_CLASS.search(code(LUA_ERRORS_H))))


def _is_mask(code: str, m: re.Match[str]) -> bool:
    """0xffff as a bit mask (`h & 0xffff`, `x >> 16 ^ 0xffff`) is arithmetic, not the "no object" mark."""
    start = code.rfind("\n", 0, m.start()) + 1
    end = code.find("\n", m.end())
    after = code[m.end():end] if end >= 0 else code[m.end():]
    return bool(MASK_BEFORE.search(code[start:m.start()]) or MASK_AFTER.match(after))


def _s2_text(src: Source, code: str, numbers: Optional[list[int]], owners: _Owners) -> Iterator[Hit]:
    """The line patterns of S2 in code, the code of one file; with numbers, code holds only some lines of the file (our
    additions to a stock file), line k of code being line numbers[k - 1] of the file."""
    starts = check_layers.line_starts(code)

    def at(offset: int) -> int:
        n = line_of(starts, offset)
        return numbers[n - 1] if numbers is not None else n

    path = src.path
    if path != IDS_H:
        marks: set[int] = set()
        for m in KNO_ID.finditer(code) if "kNoId" in code else ():
            first, last = at(m.start()), at(m.end() - 1)
            marks.update(range(first, last + 1))  # the value on the next line is the same copy
            yield hit("S2", path, first, code_line(src, first), "kNoId is xrCoop/coop_ids.h's: using coop::kNoId",
                      _owned(owners.ids))
        for m in SENTINEL.finditer(code) if "0x" in code or "0X" in code else ():
            n = at(m.start())
            if n not in marks and not _is_mask(code, m):
                yield hit("S2", path, n, code_line(src, n), "a bare 0xffff: kNoId of xrCoop/coop_ids.h names it")
    if path != HASH_H:
        seen: set[int] = set()
        for m in FNV.finditer(code):
            n = at(m.start())
            if n not in seen:
                seen.add(n)
                yield hit("S2", path, n, code_line(src, n), "FNV-1a is xrCoop/coop_hash.h's: fnv1a32 / fnv1a64",
                          _owned(owners.fnv))
    if path != LUA_ERRORS_H and "%" in code:
        for m in BUDGET.finditer(code):
            n = at(m.start())
            yield hit("S2", path, n, code_line(src, n),
                      "a log budget: lua_errors::line_allowed(n, burst) or a lua_errors::LogBudget",
                      _replaced(owners.budget))


@rule("S2", "ceiling", "a copy of a registered helper or constant: take it from its owner "
                       "(CPP-1, LUA-1 registries; OWN-10)")
def s2_cpp_copies(tree: Tree) -> Iterator[Hit]:
    """Copies of the helpers and constants of the CPP-1 registry in C++ (CPP-1, CPP-2, CPP-8, OWN-10, OWN-11): a
    kNoId constant (0xffff, 65535 or -1, any spelling) outside xrCoop/coop_ids.h, a bare 0xffff (not a bit mask), the
    FNV-1a basis and prime outside xrCoop/coop_hash.h, a function whose body is `return mgr().now_ms();` (frozen), a
    function with the body of world::object_here outside xrGame/coop/coop_world.cpp, and the log budget `++n <= N ||
    n % 100 == 0` (in its other shapes too) outside lua_errors. A copy of a constant whose owner the tree has is
    refused, a copy of a function is frozen (the owner's call replaces it); while the owner is absent either is a
    ceiling. Our C++ files are read whole, a stock file only in the lines our commits added to it."""
    owners = _owners(tree)
    for src in _ours(tree):
        yield from _s2_text(src, src.code, None, owners)
        if not ("now_ms" in src.code and NOW_ANYWHERE.search(src.code)) and not (
                "net_Find" in src.code and "getDestroy" in src.code):
            continue  # no body here can be a copy: the file is not parsed for S2
        for fn in _functions(src):
            n = _head_line(fn)
            if "now_ms" in fn.body and NOW_BODY.fullmatch(fn.body):
                yield hit("S2", src.path, n, code_line(src, n), "call mgr().now_ms() itself", "frozen")
            elif (src.path != WORLD_CPP and "net_Find" in fn.body and "getDestroy" in fn.body
                  and LOOKUP.fullmatch(fn.body)):
                yield hit("S2", src.path, n, code_line(src, n),
                          "the body of world::object_here: smart_cast<T*>(world::object_here(id))",
                          _replaced(owners.lookup))
    for src, only in _stock_additions(tree):
        rows = src.lines()
        numbers = sorted(n for n in only if n <= len(rows))
        added = "\n".join(rows[n - 1] for n in numbers)
        yield from _s2_text(src, added, numbers, owners)
        for k, line in enumerate(added.split("\n"), 1):
            if "now_ms" in line and NOW_DEF.search(line):
                yield hit("S2", src.path, numbers[k - 1], line, "call mgr().now_ms() itself", "frozen")


# ---- S3 - empty wrappers (C++ part) --------------------------------------------------------------------------------

_NAME = r"[A-Za-z_]\w*"
_QUALIFIED = r"(?:::\s*)?" + _NAME + r"(?:\s*::\s*" + _NAME + r")*"
FORWARD = re.compile(
    r"(?<![\w:.>~])(?P<name>" + _NAME + r"(?:\s*::\s*~?" + _NAME + r")*)\s*\((?P<params>[^()]*)\)\s*"
    r"(?P<quals>(?:(?:const|noexcept|override|final)\b\s*)*)(?:->\s*[^{};()]+?\s*)?"
    r"\{\s*(?P<ret>return\s+)?(?P<expr>[^;{}]*?)\s*;\s*\}")
# a free or qualified callee, after any chain of calls without arguments (`mgr().is_host`, `mode().leads_level`)
CALLEE = re.compile(r"(?P<callee>(?:" + _QUALIFIED + r"\s*\(\s*\)\s*(?:\.|->)\s*)*" + _QUALIFIED
                    + r"(?:\s*<[^<>()]*>)?)\s*\((?P<args>[^()]*)\)")
NOW_EXPR = re.compile(NOW_CALL)
REASON = re.compile(r"\b(?:late binding|public API|facade|test seam):", re.I)
CASTS = frozenset({"static_cast", "reinterpret_cast", "const_cast", "dynamic_cast", "smart_cast"})
HEAD_WORDS = frozenset({"const", "static", "inline", "constexpr", "virtual", "explicit", "friend", "extern"})
OVERRIDES = re.compile(r"\b(?:override|final)\b")


def _param_names(params: str) -> Optional[list[str]]:
    """The names of a parameter list; None when one has no name (such a list is not passed on as it is)."""
    text = params.strip()
    if not text or text == "void":
        return []
    names = []
    for _, part in check_layers.split_top(text):
        idents = check_layers.IDENT.findall(part.split("=", 1)[0])
        if len(idents) < 2:
            return None
        names.append(idents[-1])
    return names


def _passes_on(name: str, returns: str, params: str, expr: str, value: bool) -> bool:
    """The body returns a parameter (value), or calls one function with the same parameters in the same order (a cast,
    and a value of the return type built in place, `T make() { return T(); }`, are not calls)."""
    names = _param_names(params)
    if names is None:
        return False
    expr = expr.strip()
    if value and expr in names:
        return True
    m = CALLEE.fullmatch(expr)
    if not m:
        return False
    callee = re.sub(r"\s+", "", m.group("callee"))
    last = re.split(r"::|\.|->", re.sub(r"<.*", "", callee).replace("()", ""))[-1]
    if last in CASTS or last == returns or callee == re.sub(r"\s+", "", name):
        return False
    args = m.group("args").strip()
    return [a.strip() for _, a in check_layers.split_top(args)] == names if args else not names


def _return_type(code: str, start: int) -> str:
    """The last word of the declaration before the name at start (its return type; "" for a constructor)."""
    head = re.split(r"[;{}]", code[max(0, start - 300):start])[-1]
    words = [w for w in check_layers.IDENT.findall(head) if w not in HEAD_WORDS]
    return words[-1] if words else ""


def _first_line(code_rows: list[str], number: int) -> int:
    """The first line of the definition whose name is on line number (its return type or template head above)."""
    while number > 1:
        above = code_rows[number - 2].strip()
        if not above or above.startswith("#") or above.endswith((";", "{", "}", ":")):
            break
        number -= 1
    return number


def _reason_above(raw_rows: list[str], code_rows: list[str], number: int) -> bool:
    """The comment block right above line number gives the reason of a wrapper (late binding:, public API:, facade:,
    test seam:)."""
    number -= 1
    while number >= 1 and not code_rows[number - 1].strip() and raw_rows[number - 1].strip():
        if REASON.search(raw_rows[number - 1]):
            return True
        number -= 1
    return False


def _s3_file(src: Source) -> Iterator[Hit]:
    code = src.code
    if "{" not in code:
        return
    starts = check_layers.line_starts(code)
    raw_rows: Optional[list[str]] = None
    for m in FORWARD.finditer(code):
        name = m.group("name")
        if (re.split(r"\s*::\s*", name)[-1] in check_layers.CONTROL or "operator" in name
                or OVERRIDES.search(m.group("quals"))):
            continue
        value = m.group("ret") is not None
        returns = _return_type(code, m.start())
        if not value and returns != "void":
            continue  # `{ g(x); }` passes the call on only in a void function: a constructor builds an object
        if value and NOW_EXPR.fullmatch(m.group("expr").strip()):
            continue  # `return mgr().now_ms();` is S2's copy of a registered helper
        if not _passes_on(name, returns, m.group("params"), m.group("expr"), value):
            continue
        n = line_of(starts, m.start("name"))
        if raw_rows is None:
            raw_rows = src.raw.split("\n")
        if _reason_above(raw_rows, src.lines(), _first_line(src.lines(), n)):
            continue
        yield hit("S3", src.path, n, code_line(src, n), "it passes the call on as it is")


@rule("S3", "frozen", "an empty wrapper adds a call and hides the callee: call the target, or say why on the line "
                      "above (late binding:, public API:, facade:; test seam: in C++ only) (OWN-11)")
def s3_cpp_wrappers(tree: Tree) -> Iterator[Hit]:
    """C++ functions of ours whose body is one `return <parameter>;`, `return f(<the same parameters in the same
    order>);` or, in a void function, `f(<the same parameters>);` (OWN-11). The callee is free or qualified, after any
    chain of calls without arguments (`mgr().is_host()`); a call on a member or a parameter is a method of its own, a
    cast converts, and an `override` binds an interface its callers reach only through it. The comment block right
    above the definition may name the reason (late binding:, public API:, facade:, test seam:). Stock files are not
    read: a stock hook is a one-line call into coop/ by CPP-14."""
    for src in _ours(tree):
        yield from _s3_file(src)


# ---- S12 - C++ form ------------------------------------------------------------------------------------------------

PROFILE_GUARD = re.compile(r"\b(?:if|for|while)\s*\(|\belse\b")
PROFILE_NEXT = re.compile(r"\s*START_PROFILE\b")
STD_UINT = re.compile(r"\bstd\s*::\s*uint(?:8|16|32|64)_t\b")
BARE_UNSIGNED = re.compile(r"\bunsigned\b(?!\s+(?:char|short|int|long)\b)")


def _unbraced_profiles(code: str) -> Iterator[int]:
    """The offsets of the `if (...)`, `for (...)`, `while (...)` and `else` whose statement is a START_PROFILE without
    a brace (a preprocessor `#if (...)` / `#else` is none of them)."""
    for m in PROFILE_GUARD.finditer(code):
        if code[code.rfind("\n", 0, m.start()) + 1:m.start()].lstrip().startswith("#"):
            continue
        end = close_of(code, m.end() - 1) + 1 if m.group().endswith("(") else m.end()
        if PROFILE_NEXT.match(code, end):
            yield m.start()


@rule("S12", "ceiling", "C++ form: braces around a guarded START_PROFILE, sources in UTF-8, the integer names of the "
                        "folder (CPP-13)")
def s12_cpp_form(tree: Tree) -> Iterator[Hit]:
    """CPP-13: an `if (...)`, `for (...)`, `while (...)` or `else` followed by START_PROFILE without a brace (the macro
    opens a block: the guard covers one line) and a source that does not decode as UTF-8 are refused, in every file of
    engine/src; in our folders the number of `std::uintN_t` and bare `unsigned` per file is a ceiling (xrCoop spells
    `uint16_t`, xrGame/coop `u16`)."""
    for src in _having(tree, "START_PROFILE"):
        starts = check_layers.line_starts(src.code)
        for offset in _unbraced_profiles(src.code):
            n = line_of(starts, offset)
            yield hit("S12", src.path, n, code_line(src, n), "START_PROFILE opens a block: brace the guard", "refuse")
    for src in tree.sources:
        if src.lang != "cpp":
            continue
        data = src.data
        if not data:
            if src.raw.isascii():
                continue
            data = tree.data(src.path) or b""
        try:
            data.decode("utf-8")
        except UnicodeDecodeError as error:
            n = data.count(b"\n", 0, error.start) + 1
            line = data.split(b"\n")[n - 1].decode("utf-8", "replace")
            yield hit("S12", src.path, n, line, f"byte 0x{data[error.start]:02X} is not UTF-8", "refuse")
    for src in tree.coop_cpp():
        count = len(STD_UINT.findall(src.code)) + len(BARE_UNSIGNED.findall(src.code))
        if count:
            yield metric("S12", src.path, "int_names", count, "std::uintN_t and bare unsigned")


# ---- S13 - the C++ -> Lua bridge -----------------------------------------------------------------------------------

RAW_LUA = re.compile(r"\b(?:luaL_loadbuffer|luaL_loadstring|luaL_dostring|lua_pcall|lua_call)\s*\(")
TRACEBACK = re.compile(r"\"traceback\"|\bluaL_traceback\s*\(")


@rule("S13", "ceiling", "C++ calls Lua only through xrCoop/coop_lua_fn.h: one traceback and one error budget per call "
                        "(CPP-16)")
def s13_lua_bridge(tree: Tree) -> Iterator[Hit]:
    """CPP-16: a call into Lua of its own (`luaL_loadbuffer(`, `luaL_loadstring(`, `luaL_dostring(`, `lua_pcall(`,
    the unprotected `lua_call(`) and a function that pushes debug.traceback (an error handler of its own) in our
    folders outside xrCoop/coop_lua_fn.h."""
    for src in tree.coop_cpp():
        if src.path == LUA_FN_H or "lua" not in src.code:
            continue
        starts = check_layers.line_starts(src.code)
        for m in RAW_LUA.finditer(src.code):
            n = line_of(starts, m.start())
            yield hit("S13", src.path, n, code_line(src, n), "luafn::call holds the protected call")
        if "traceback" not in src.code_strings:
            continue
        strings = src.code_strings.split("\n")
        for fn in _functions(src):
            last = min(fn.body_line + fn.body.count("\n"), len(strings))
            if any(TRACEBACK.search(strings[i - 1]) for i in range(fn.body_line, last + 1)):
                n = _head_line(fn)
                yield hit("S13", src.path, n, code_line(src, n), "a traceback handler of its own: luafn::traceback")


# ---- S14 - profiler zones ------------------------------------------------------------------------------------------

PROF_DYNAMIC = re.compile(r"\bPROF_EVENT_DYNAMIC\b")


@rule("S14", "refuse", "a profiler zone has a static name, PROF_EVENT(\"coop <name>\"): PROF_EVENT_DYNAMIC builds its "
                       "description on every pass (HOT-2)")
def s14_dynamic_zones(tree: Tree) -> Iterator[Hit]:
    """HOT-2: PROF_EVENT_DYNAMIC in code anywhere in engine/src outside xrCore/profiler.h, its definition."""
    for src in _having(tree, "PROF_EVENT_DYNAMIC"):
        if src.path == PROFILER_H:
            continue
        starts = check_layers.line_starts(src.code)
        for m in PROF_DYNAMIC.finditer(src.code):
            n = line_of(starts, m.start())
            yield hit("S14", src.path, n, code_line(src, n), "PROF_EVENT(\"coop <name>\")")


# ---- S20 - player text in HUD calls --------------------------------------------------------------------------------

HUD_CALL = re.compile(r"(?<![\w])(?:xr_sprintf|hud_message\w*|line|feed|toast)\s*\(")
# two Latin words, the second may be a format field: "Reviving %s..." is a sentence with a name in it
TWO_WORDS = re.compile(r"[A-Za-z]{2,}\s+(?:[A-Za-z]{2,}|%)")


def _literal_end(text: str, i: int) -> int:
    """The offset after the string or character literal that starts at i."""
    quote = text[i]
    i += 1
    while i < len(text):
        c = text[i]
        if c == "\\":
            i += 2
            continue
        if c == quote or c == "\n":
            return i + 1
        i += 1
    return i


def _top_literals(text: str, open_: int) -> list[tuple[int, str]]:
    """(offset, contents) of the string literals that are arguments of the call whose parenthesis opens at open_
    (a literal inside a nested call, such as the fallback of tr(), is not one)."""
    out: list[tuple[int, str]] = []
    depth = 0
    i = open_
    while i < len(text):
        c = text[i]
        if c in "\"'":
            end = _literal_end(text, i)
            if c == '"' and depth == 1:
                out.append((i, text[i + 1:end - 1]))
            i = end
            continue
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
            if depth == 0:
                return out
        elif c == ";" and depth <= 1:
            return out
        i += 1
    return out


BUFFER = re.compile(r"[A-Za-z_][\w.\->\[\]]*")


def _first_argument(text: str, open_: int) -> str:
    """The first argument of the call whose parenthesis opens at open_ in text with its strings, white space dropped."""
    depth = 0
    i = open_
    while i < len(text):
        c = text[i]
        if c in "\"'":
            i = _literal_end(text, i)
            continue
        if c in "([{":
            depth += 1
        elif c in ")]}":
            depth -= 1
            if depth == 0:
                break
        elif c == "," and depth == 1:
            break
        i += 1
    return re.sub(r"\s+", "", text[open_ + 1:i])


def _shown_later(src: Source, text: str, starts: list[int], start: int, buffer: str) -> bool:
    """The buffer an xr_sprintf at offset start writes is shown: a HUD call takes it later in the same function."""
    if not BUFFER.fullmatch(buffer):
        return False
    n = line_of(starts, start)
    last = next((fn.body_line + fn.body.count("\n") for fn in _functions(src)
                 if fn.body_line <= n <= fn.body_line + fn.body.count("\n")), n)
    end = starts[last] if last < len(starts) else len(text)
    shown = re.compile(r"(?<![\w])(?:hud_message\w*|line|feed|toast)\s*\(\s*&?\s*" + re.escape(buffer) + r"(?![\w.\[])")
    return bool(shown.search(text, start, end))


@rule("S20", "ceiling", "text the player sees goes through tr(\"st_coop_...\", \"fallback\") or tr_format: an English "
                        "literal shows on every language (OWN-16)")
def s20_hud_literals(tree: Tree) -> Iterator[Hit]:
    """OWN-16: in xrGame/coop, a string literal of at least two Latin words (or a word and a format field) passed
    straight to hud_message*, line, feed or toast, or written by xr_sprintf into a buffer that such a call shows later
    in the same function (xr_sprintf builds log lines and reasons far more often than player text). The fallback of
    tr() / tr_format() sits inside that nested call and is not one, and a log call (Msg) is none of these calls. The
    row keeps its literal (the code with its strings): the text is what tells two rows apart."""
    for src in tree.cpp(GAME):
        text = src.code_strings
        if '"' not in text:
            continue
        starts = check_layers.line_starts(text)
        rows = text.split("\n")
        for m in HUD_CALL.finditer(text):
            found = [(offset, literal) for offset, literal in _top_literals(text, m.end() - 1)
                     if TWO_WORDS.search(literal)]
            if not found:
                continue
            if m.group().startswith("xr_sprintf") and not _shown_later(
                    src, text, starts, m.start(), _first_argument(text, m.end() - 1)):
                continue
            for offset, _ in found:
                n = line_of(starts, offset)
                yield hit("S20", src.path, n, rows[n - 1], "tr(\"st_coop_...\", \"fallback\")")


# ---- S21 - test console commands -----------------------------------------------------------------------------------

CONSOLE_CLASS = re.compile(r"\b(?:class|struct)\s+(?P<name>[A-Za-z_]\w*)\s*(?:final\s*)?:(?P<bases>[^{;]*)\{")
CONSOLE_BASE = re.compile(r"\bIConsole_Command\b|\bCCC_\w+")
TEST_NAME = re.compile(r"Test|Wound")
REGISTER = re.compile(r"\bCMD[134]\s*\(\s*(?P<a>[A-Za-z_]\w*)"
                      r"|\bAddCommand\s*\(\s*(?:xr_new\s*<\s*(?P<b>[A-Za-z_]\w*)\s*>|new\s+(?P<c>[A-Za-z_]\w*))")
BRACE = re.compile(r"[{}]")
DEBUG_GUARD = re.compile(r"\bif\s*\((?P<cond>[^;]*)\)", re.S)


def _test_commands(sources: list[Source]) -> set[str]:
    """Our console command classes that are tests: Info() starts with "test:", or the name says Test or Wound."""
    names: set[str] = set()
    for src in sources:
        if "IConsole_Command" not in src.code and "CCC_" not in src.code:
            continue
        starts: list[int] = []
        strings: list[str] = []
        for m in CONSOLE_CLASS.finditer(src.code):
            if not CONSOLE_BASE.search(m.group("bases")):
                continue
            name = m.group("name")
            if TEST_NAME.search(name):
                names.add(name)
                continue
            if not starts:
                starts = check_layers.line_starts(src.code)
                strings = src.code_strings.split("\n")
            first = line_of(starts, m.start())
            last = min(line_of(starts, close_of(src.code, m.end() - 1)), len(strings))
            if any('"test:' in strings[i - 1] for i in range(first, last + 1)):
                names.add(name)
    return names


def _debug_switch(code: str, pos: int) -> bool:
    """The statement at pos runs under `if (... debug ...)`: a block it sits in, or its own unbraced guard."""
    stack: list[int] = []
    for m in BRACE.finditer(code, 0, pos):
        if m.group() == "{":
            stack.append(m.start())
        elif stack:
            stack.pop()
    for end in [*stack, pos]:
        start = max(code.rfind(";", 0, end), code.rfind("{", 0, end), code.rfind("}", 0, end)) + 1
        if any("debug" in g.group("cond").lower() for g in DEBUG_GUARD.finditer(code, start, end)):
            return True
    return False


def _s21_file(src: Source, tests: set[str], only: Optional[frozenset[int]]) -> Iterator[Hit]:
    if "CMD" not in src.code and "AddCommand" not in src.code:
        return
    starts = check_layers.line_starts(src.code)
    arms: Optional[list[tuple[Arm, ...]]] = None
    for m in REGISTER.finditer(src.code):
        name = m.group("a") or m.group("b") or m.group("c")
        n = line_of(starts, m.start())
        if name not in tests or (only is not None and n not in only):
            continue
        if arms is None:
            arms = _arms(src.lines())
        if _debug_only(arms[n - 1]) or _debug_switch(src.code, m.start()):
            continue
        yield hit("S21", src.path, n, code_line(src, n), f"{name} is a test command: #ifdef DEBUG or a debug switch")


@rule("S21", "frozen", "a test console command is registered only under DEBUG or behind a debug switch (OWN-17)")
def s21_test_commands(tree: Tree) -> Iterator[Hit]:
    """OWN-17: a registration (CMD1/CMD3/CMD4, Console->AddCommand) of a console command class of ours whose Info()
    text starts with "test:" or whose name says Test or Wound, outside `#ifdef DEBUG` and outside an `if` on a debug
    switch. Today's rows only go down; a new one is refused."""
    coop = tree.coop_cpp()
    tests = _test_commands(coop)
    if not tests:
        return
    for src in coop:
        yield from _s21_file(src, tests, None)
    for src, only in _stock_additions(tree):
        yield from _s21_file(src, tests, only)


# ---- S22 - foreign declarations in a .cpp --------------------------------------------------------------------------

DECL_TYPE = re.compile(r"[\w:<>,\s\*&]+")
STATIC_WORD = re.compile(r"\bstatic\b")
NOT_DECL = re.compile(r"\s*(?:using|typedef|friend|return|static_assert|namespace|class|struct|enum|union|template)\b")
# LAYER-2: the mode slot is the one place of the core that names each layer's layer(); a header of srv/ or hostplay/
# would bring the layer into the core
SLOT = (MODE_CPP, "layer", frozenset({"srv", "hostplay"}))
DECLARE_THERE = "declare it in its owner's header and include that"


def _declared_function(text: str) -> Optional[tuple[str, str, int]]:
    """(name, qualifier, offset of the name) when text declares a function without a body (not a `static` one)."""
    body = check_layers.strip_template(text)
    shift = len(text) - len(body)
    if NOT_DECL.match(body):
        return None
    fn = check_layers.function_name(body)
    if fn is None:
        return None
    name, qualifier, open_, start = fn
    before = body[:start].strip()
    if (not before or "=" in body[:open_] or not DECL_TYPE.fullmatch(before) or STATIC_WORD.search(before)
            or name.startswith(("~", "operator")) or check_layers.object_args(body, open_)):
        return None
    return name, qualifier, shift + start


Globals = dict[tuple[tuple[str, ...], str], set[str]]  # (namespace path, name) -> the files of ours that define it


def _our_globals(sources: list[Source]) -> Globals:
    """The variables our files define for other files to name (not internal, not a static member)."""
    out: Globals = defaultdict(set)
    for src in sources:
        variables = [v for v in (src.cpp.variables if src.cpp else []) if not v.internal and not v.qualifier]
        if not variables:
            continue
        code = check_layers.blank_preprocessor(src.code)
        _, spans = _scopes(code)
        starts = check_layers.line_starts(code)
        for var in variables:
            at = starts[min(var.line, len(starts)) - 1]
            inner = [s for s in spans if s[0] <= at <= s[1]]
            out[(max(inner, key=lambda s: s[0])[2] if inner else (), var.name)].add(src.path)
    return out


def _s22_file(src: Source, defs: check_layers.Defs, globals_: Globals) -> Iterator[Hit]:
    code = check_layers.blank_preprocessor(src.code)
    starts = check_layers.line_starts(code)
    own = {(f.qualifier, f.name) for f in src.cpp.functions} if src.cpp else set()
    statements, _ = _scopes(code)
    for st in statements:
        if "" in st.path or st.scope == "class":
            continue
        if "extern" in st.text:
            m = check_layers.EXTERN.search(st.text + ";")
            owners = globals_.get((st.path, m.group(1))) if m else None
            if m and owners and src.path not in owners:
                n = line_of(starts, st.offset + m.start(1))
                owner = sorted(owners)[0].rsplit("/", 1)[-1]
                yield hit("S22", src.path, n, code_line(src, n), f"{m.group(1)} is {owner}'s: {DECLARE_THERE}")
                continue
        if st.scope != "ns" or not st.path or st.path[0] != "coop":
            continue
        fn = _declared_function(st.text)
        if fn is None:
            continue
        name, qualifier, at = fn
        key = (qualifier or st.path[-1], name)
        if src.path == SLOT[0] and name == SLOT[1] and key[0] in SLOT[2]:
            continue
        if (key in defs.other or key in defs.srv) and key not in own:
            n = line_of(starts, st.offset + at)
            yield hit("S22", src.path, n, code_line(src, n), f"{'::'.join(st.path)}::{name} is defined in another "
                      f"file: {DECLARE_THERE}")


@rule("S22", "ceiling", "a coop function or global is declared once, in its owner's header, and a .cpp includes that "
                        "header (CPP-10)")
def s22_foreign_declarations(tree: Tree) -> Iterator[Hit]:
    """CPP-10: in a .cpp (stock or ours), a declaration of a function of namespace coop that another file defines (the
    definition index, check_layers.build_defs; an attribute such as [[nodiscard]] aside) and an `extern` of a global
    that another file of ours defines, at namespace scope or inside a function. The owner's own forward declaration,
    any declaration in a header and the mode slot's layer() of srv and hostplay (xrGame/coop/coop_mode.cpp, LAYER-2)
    pass."""
    ours = _ours(tree)
    for src in ours:
        _functions(src)
    defs = check_layers.build_defs(ours)
    globals_ = _our_globals(ours)
    names = sorted({name for _, name in globals_})
    words = r"\b(?:" + check_layers.trie_regex(names) + r")\b" if names else ""
    name_bytes = re.compile(words.encode()) if words else None
    name_text = re.compile(words) if words else None
    for src in tree.sources:
        if src.lang != "cpp" or not src.path.endswith(".cpp"):
            continue
        if src.layer == "stock":
            if src.data:
                if b"namespace coop" not in src.data and not (
                        name_bytes and b"extern" in src.data and name_bytes.search(src.data)):
                    continue
                src.read()
            elif "namespace coop" not in src.code and not (
                    name_text and "extern" in src.code and name_text.search(src.code)):
                continue
        yield from _s22_file(src, defs, globals_)


# ---- S23, S35, S36 - per-file ceilings of xrGame/coop --------------------------------------------------------------

PEERS = re.compile(r"(?:\.|->)\s*peers\s*\(\s*\)")
# CObjectList::o_count is the only o_count of the engine: every call of it walks the level's objects, by any name
OBJECT_WALK = re.compile(r"(?:\.|->)\s*o_count\s*\(")
_MODE = r"(?:(?:[A-Za-z_]\w*\s*::\s*)*mode\s*\(\s*\)\s*(?:\.|->)\s*)"
_DW = r"decides_world\s*\(\s*\)"
_LL = r"leads_level\s*\(\s*\)"
# "do I decide here": either order, and its negation by De Morgan (`!a && !b`), on mode() or coop::mode()
DECIDES = re.compile(
    r"\b" + _DW + r"\s*\|\|\s*" + _MODE + r"leads_level\s*\("
    r"|\b" + _MODE + _LL + r"\s*\|\|\s*" + _MODE + r"?decides_world\s*\("
    r"|!\s*" + _MODE + r"?" + _DW + r"\s*&&\s*!\s*" + _MODE + r"leads_level\s*\("
    r"|!\s*" + _MODE + _LL + r"\s*&&\s*!\s*" + _MODE + r"?decides_world\s*\(")
DECIDES_HERE = re.compile(r"\bdecides_here\s*\(\s*\)\s*const\b")


def _per_file(tree: Tree, rule_id: str, pattern: re.Pattern[str], name: str, note: str,
              kind: str = "") -> Iterator[Hit]:
    """One row per file of xrGame/coop: the number of the pattern's matches in its code."""
    for src in tree.cpp(GAME):
        count = len(pattern.findall(src.code))
        if count:
            yield metric(rule_id, src.path, name, count, note, kind)


@rule("S23", "ceiling", "a copy of the peer list on a hot path: walk the session's view, never a copy of it (HOT-4)")
def s23_peer_copies(tree: Tree) -> Iterator[Hit]:
    """HOT-4: `.peers()` in xrGame/coop (it builds a new vector with strings), counted per file."""
    yield from _per_file(tree, "S23", PEERS, "peers", "Session::peers() builds a copy")


@rule("S35", "ceiling", "a full walk of the level's objects on a timer: the registry the spawn and destroy hooks keep "
                        "answers it (HOT-6)")
def s35_object_walks(tree: Tree) -> Iterator[Hit]:
    """HOT-6: a call of `o_count(` on the level's object list in xrGame/coop (Level().Objects, g_pGameLevel->Objects or
    an alias of either), counted per file."""
    yield from _per_file(tree, "S35", OBJECT_WALK, "o_count", "a walk of every object of the level")


@rule("S36", "ceiling", "\"do I decide here\" has one answer, Mode::decides_here(): no copy of the question (OWN-10, "
                        "CPP-1, LAYER-1)")
def s36_decides_here(tree: Tree) -> Iterator[Hit]:
    """OWN-10, CPP-1, LAYER-1: `decides_world() || mode().leads_level(` in xrGame/coop, in either order or negated by
    De Morgan, counted per file. Once xrCoop/coop_mode.h answers it (Mode::decides_here) a new copy is refused and
    today's rows only go down."""
    mode = tree.by_path.get(MODE_H)
    answered = mode is not None and mode.layer != "stock" and bool(DECIDES_HERE.search(mode.code))
    yield from _per_file(tree, "S36", DECIDES, "decides_here", "mode().decides_here()", "frozen" if answered else "")


# ---- S26 - size of stock hooks -------------------------------------------------------------------------------------

@rule("S26", "ceiling", "a stock hook is one line or one braced block that calls into coop/: the lines we add to a "
                        "stock file only go down (CPP-14)")
def s26_stock_additions(tree: Tree) -> Iterator[Hit]:
    """CPP-14: per stock file, the lines our commits added against the fork base (Tree.stock_added, git read-only);
    silent without git, an input error when the diff fails."""
    for path, rows in sorted((tree.stock_added() or {}).items()):
        yield metric("S26", path, "added", len(rows), "lines added to a stock file")


# ---- S31 - an include twice ----------------------------------------------------------------------------------------

INCLUDE_LINE = re.compile(r'^\s*#\s*include\s*[<"]([^">]+)[">]')
UNDEF_LINE = re.compile(r"^\s*#\s*undef\b")


def _target(name: str) -> str:
    return name.strip().replace("\\", "/").lower()


def _together(a: tuple[Arm, ...], b: tuple[Arm, ...]) -> bool:
    """Two lines can compile in one build: they never sit in two different arms of one #if group."""
    for x, y in zip(a, b):
        if x[0] != y[0]:
            return True
        if x[1] != y[1]:
            return False
    return True


@rule("S31", "frozen", "a header is included once per file (CPP-10)")
def s31_double_includes(tree: Tree) -> Iterator[Hit]:
    """CPP-10: the same #include target (case and slashes aside) a second time in a file, in an arm of the preprocessor
    that compiles together with the first. Two arms of one #if are apart; an #undef between the two includes makes the
    second a deliberate re-include (a table header read again with its row macro defined anew). Refused in our files;
    in a stock file today's rows only go down. The row keeps its include path (the code with its strings)."""
    for src in tree.sources:
        if src.lang != "cpp" or len(src.includes) < 2:
            continue
        targets = [_target(i) for i in src.includes]
        if len(set(targets)) == len(targets):
            continue
        src.read()
        rows = src.code_strings.split("\n")
        arms = _arms(rows)
        undefs: list[int] = []
        seen: dict[str, list[int]] = defaultdict(list)
        for number, row in enumerate(rows, 1):
            if UNDEF_LINE.match(row):
                undefs.append(number)
                continue
            m = INCLUDE_LINE.match(row)
            if not m:
                continue
            target = _target(m.group(1))
            first = next((e for e in seen[target] if _together(arms[e - 1], arms[number - 1])
                          and not any(e < d < number for d in undefs)), None)
            if first is not None:
                yield hit("S31", src.path, number, row, f"included at line {first}",
                          "" if src.layer == "stock" else "refuse")
            seen[target].append(number)


# ---- S34 - process state in pure headers ---------------------------------------------------------------------------

PURE_HEADER = re.compile(r"engine/src/xrCoop/[^/]+\.h")
STATIC_ATOMIC = re.compile(r"\bstatic\s+(?:(?:inline|thread_local)\s+)*std\s*::\s*atomic\b")
LOCAL_STATIC = re.compile(r"\bstatic\s+(?!(?:const|constexpr|constinit)\b)")
STATE_HEAD = re.compile(r"(?:\s*(?:public|private|protected)\s*:)*\s*"
                        r"(?P<spec>(?:(?:static|inline|thread_local|constinit|volatile)\s+)+)(?P<rest>.*)", re.S)
CONSTANT = re.compile(r"(?:const|constexpr|consteval)\b")


def _state_variable(text: str, member: bool) -> Optional[int]:
    """The offset of the specifiers when text defines a variable that is process state: at namespace scope an inline,
    static or thread_local one that is not const or constexpr, in a class body a static inline (or static
    thread_local) data member; None for a constant, a function and anything else."""
    m = STATE_HEAD.match(text)
    if not m:
        return None
    words = set(m.group("spec").split())
    if member and not ("static" in words and words & {"inline", "thread_local"}):
        return None
    if not member and not words & {"static", "inline", "thread_local"}:
        return None
    rest = m.group("rest")
    if NOT_DECL.match(rest):
        return None
    decl = re.split(r"[={]", _without_template_args(rest), maxsplit=1)[0]
    if "(" in decl:
        return None  # a function
    # In const T* only T is const. Only the qualifiers of the outer pointer fix its value.
    if "*" in decl:
        if re.match(r"constexpr\b", rest) or re.match(r"\s*(?:volatile\s+)?const\b", decl.rsplit("*", 1)[1]):
            return None
    elif CONSTANT.match(rest):
        return None
    return m.start("spec")


@rule("S34", "ceiling", "a pure rules header of xrCoop holds no process state: atomics, settings and counters live "
                        "in a .cpp of xrGame/coop behind an accessor (CPP-11)")
def s34_header_state(tree: Tree) -> Iterator[Hit]:
    """CPP-11: in xrCoop/*.h, `static std::atomic`, a function-local `static` that is not const or constexpr, an
    inline, static or thread_local variable of a namespace that is not a constant, and a static inline data member."""
    for src in tree.cpp(CORE):
        if not PURE_HEADER.fullmatch(src.path) or not re.search(r"\b(?:static|inline|thread_local)\b", src.code):
            continue
        starts = check_layers.line_starts(src.code)
        lines = {line_of(starts, m.start()) for m in STATIC_ATOMIC.finditer(src.code)}
        for fn in _functions(src):
            if "static" in fn.body:
                lines.update(fn.body_line + fn.body.count("\n", 0, m.start()) for m in LOCAL_STATIC.finditer(fn.body))
        blank = check_layers.blank_preprocessor(src.code)  # the same lines, not the same columns
        blank_starts = check_layers.line_starts(blank)
        statements, _ = _scopes(blank)
        for st in statements:
            if st.scope != "block":
                at = _state_variable(st.text, st.scope == "class")
                if at is not None:
                    lines.add(line_of(blank_starts, st.offset + at))
        for n in sorted(lines):
            yield hit("S34", src.path, n, code_line(src, n), "state of the process: a .cpp of xrGame/coop owns it")
