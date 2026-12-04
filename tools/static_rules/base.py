"""The contract of a hygiene rule of tools/check_static.py: the hit, the rule registry and the tree it scans.

A rule module registers its scans with @rule(id, kind, why). One id may have several scans (S2 and S3 have a Lua and a
C++ part, in different modules); their kinds must agree. A scan takes the Tree and yields Hits. A hit's key in the allow
list is (rule, path, code): code is the normalised code of the line (check_layers.norm), or `@<metric>` for a counted
quantity (a file's line count, a total over the tree), whose weight is the quantity.

Kinds:
  refuse   no allow-list rows; a hit fails
  frozen   today's rows (taken when the rule lands, --introduce) only go down; even --reset-ceiling admits no new row
  ceiling  today's rows only go down; a new row needs --write-allow --reset-ceiling (the lead, who reads the new rows first)
  warn     as ceiling, and check_static prints the number of findings of the rule on every run
A hit may name its own kind (S2: `kNoId` copies are refused, `0xffff` literals are a ceiling).

Helpers every rule shares: line_of (the line of an offset), code_line (a line of a file's code), close_of (the bracket
that closes one) and Tree.lua_heads (the head of every Lua function: its name as written, its parameters, where its
`function` stands).
"""
from __future__ import annotations

import bisect
import os
import pathlib
import re
import subprocess
from dataclasses import dataclass, field
from typing import Callable, Iterable, Iterator, Optional, Sequence, Union

import check_layers

KINDS = ("refuse", "frozen", "ceiling", "warn")

# the file naming the engine commit our stock additions are measured from (the GSC engine as imported)
FORK_BASE_FILE = "tools/fork_base.txt"

# our scripts: the common set's and a build's set (gamedata_gamma/scripts holds the build's stock Lua too)
OUR_LUA = re.compile(r"(?:gamedata|gamedata_gamma)/scripts/(?:modxml_)?coop_\w*\.script", re.I)
COOP_CPP = ("engine/src/xrCoop/", "engine/src/xrGame/coop/")
# folders a walk of tools/ and tests/ never enters: caches (every folder whose name starts with a dot is one too), and
# the fixture trees whose files are bad on purpose
SKIP_DIRS = frozenset({"__pycache__", "node_modules", "fixtures", "temp", "_build"})


@dataclass(frozen=True)
class Hit:
    rule: str
    path: str        # posix, relative to the root
    line: int        # 1-based; 0 for a hit of the whole file or tree
    code: str        # check_layers.norm of the code line, or "@<metric>"
    note: str = ""
    weight: int = 1  # how much the hit adds to its row (a metric: the quantity)
    kind: str = ""   # the hit's own kind, when it differs from the rule's


@dataclass
class Rule:
    id: str
    kind: str
    why: str
    scans: list[Callable[["Tree"], Iterable[Hit]]] = field(default_factory=list)


RULES: dict[str, Rule] = {}


def rule(rule_id: str, kind: str, why: str) -> Callable[[Callable[["Tree"], Iterable[Hit]]],
                                                        Callable[["Tree"], Iterable[Hit]]]:
    if kind not in KINDS:
        raise ValueError(f"{rule_id}: kind {kind!r} is not one of {KINDS}")

    def register(scan: Callable[["Tree"], Iterable[Hit]]) -> Callable[["Tree"], Iterable[Hit]]:
        known = RULES.get(rule_id)
        if known is None:
            RULES[rule_id] = Rule(rule_id, kind, why, [scan])
        else:
            if known.kind != kind:
                raise ValueError(f"{rule_id}: kind {kind!r} differs from the registered {known.kind!r}")
            known.scans.append(scan)
        return scan
    return register


def rule_number(rule_id: str) -> tuple[int, str]:
    m = re.match(r"S(\d+)(.*)", rule_id)
    return (int(m.group(1)), m.group(2)) if m else (999, rule_id)


@dataclass
class TextFile:
    """A file outside the layer model (tools, tests, configs, docs): its text, decoded as check_layers.decode does."""
    path: str
    raw: str
    _lines: Optional[list[str]] = None

    def lines(self) -> list[str]:
        if self._lines is None:
            self._lines = self.raw.split("\n")
        return self._lines


def line_of(starts: Sequence[int], offset: int) -> int:
    """The 1-based line of an offset, given the line starts of its text (check_layers.line_starts)."""
    return bisect.bisect_right(starts, offset)


def code_line(src: Union[check_layers.Source, TextFile], line: int) -> str:
    """Line `line` (1-based) of a file: the code of a source (comments dropped, strings emptied), the text of another
    file; "" past either end."""
    lines = src.lines()
    return lines[line - 1] if 0 < line <= len(lines) else ""


def close_of(code: str, open_: int) -> int:
    """The offset of the bracket that closes the one at open_ in a code whose strings are empty (Source.code), or the
    end of the code."""
    depth = 0
    for i in range(open_, len(code)):
        c = code[i]
        if c in "({[":
            depth += 1
        elif c in ")}]":
            depth -= 1
            if depth == 0:
                return i
    return len(code)


FUNCTION_WORD = re.compile(r"\bfunction\b")
NAMED_HEAD = re.compile(r"\s*([A-Za-z_][\w.:]*)\s*\(")             # function M.f( / function X:update(
ASSIGN_HEAD = re.compile(r"(\blocal\s+)?([A-Za-z_][\w.]*)\s*=\s*$")  # M.f = function( / local f = function(


@dataclass(frozen=True, eq=False)
class LuaHead:
    """One Lua function of Tree.lua_functions and what its head says."""
    span: check_layers.LuaFunction
    keyword: int              # offset of `function` in Source.code
    head: str                 # the name as written (`f`, `M.f`, `X:update`), "" for an anonymous function
    params: tuple[str, ...]   # the formal parameters, `self` first for a method
    line: int                 # the line of `function`

    @property
    def body(self) -> str:
        return self.span.body

    @property
    def method(self) -> bool:
        return ":" in self.head


class Tree:
    """What the rules read: the layer model's sources (engine C++, our Lua, stock Lua) and the other files of the
    repository, read once."""

    def __init__(self, root: pathlib.Path, layers: check_layers.LayerMap, sources: list[check_layers.Source],
                 fork_base: Optional[str] = None) -> None:
        self.root = root
        self.layers = layers
        self.sources = sources
        self.by_path = {s.path: s for s in sources}
        self._fork_base = fork_base  # None: read FORK_BASE_FILE when a stock part needs it
        self._texts: dict[str, Optional[TextFile]] = {}
        self._walks: dict[str, list[str]] = {}
        self._parsed: set[str] = set()
        self._heads: dict[str, list[LuaHead]] = {}
        self._stock_added: Optional[dict[str, list[tuple[int, str]]]] = None
        self._stock_added_read = False

    # ---- the layer model ------------------------------------------------------------------------------------------

    def layer_of(self, path: str) -> str:
        return self.layers.layer_of(path)

    def lua(self) -> list[check_layers.Source]:
        """Our scripts: coop_*.script and modxml_coop_*.script of gamedata/scripts and gamedata_gamma/scripts."""
        return [s for s in self.sources if s.lang == "lua" and OUR_LUA.fullmatch(s.path)]

    def cpp(self, *prefixes: str) -> list[check_layers.Source]:
        """Engine C++ under the given path prefixes (all of engine/src without "3rd party" when none); a stock file
        held as bytes is read first."""
        out = []
        for s in self.sources:
            if s.lang != "cpp" or (prefixes and not s.path.startswith(prefixes)):
                continue
            s.read()
            out.append(s)
        return out

    def coop_cpp(self) -> list[check_layers.Source]:
        """engine/src/xrCoop and engine/src/xrGame/coop."""
        return self.cpp(*COOP_CPP)

    def stock_cpp(self) -> list[check_layers.Source]:
        return [s for s in self.cpp() if s.layer == "stock"]

    def lua_functions(self, src: check_layers.Source) -> list[check_layers.LuaFunction]:
        """Every Lua function of the file, anonymous ones too (check_layers.parse_lua spans), parsed once."""
        if src.path not in self._parsed:
            if not src.lua_spans:
                spans: list[check_layers.LuaFunction] = []
                src.lua_functions, src.lua_aliases = check_layers.parse_lua(src.path, src.code, spans)
                src.lua_spans = spans
            self._parsed.add(src.path)
        return src.lua_spans

    def lua_heads(self, src: check_layers.Source) -> list[LuaHead]:
        """Every function of lua_functions with its head (name as written, parameters, the offset and line of its
        `function`), in source order; read once. The head is read from Source.code the way parse_lua finds the body:
        the body starts after the first `)` that follows `function`."""
        known = self._heads.get(src.path)
        if known is not None:
            return known
        code = src.code
        starts = check_layers.line_starts(code)
        keyword_at: dict[int, int] = {}  # body start -> offset of its `function`
        for m in FUNCTION_WORD.finditer(code):
            paren = code.find(")", m.end())
            keyword_at[paren + 1 if paren >= 0 else m.end()] = m.start()
        out: list[LuaHead] = []
        for span in self.lua_functions(src):
            kw = keyword_at.get(span.start)
            if kw is None:
                continue
            after = kw + len("function")
            named = NAMED_HEAD.match(code, after)
            if named:
                head = named.group(1)
            else:
                assign = ASSIGN_HEAD.search(code[max(0, kw - 200):kw])
                head = assign.group(2) if assign else ""
            open_ = code.find("(", after)
            params: tuple[str, ...] = ()
            if 0 <= open_ < span.start:
                params = tuple(p.strip() for p in code[open_ + 1:span.start - 1].split(",") if p.strip())
            if ":" in head:
                params = ("self",) + params
            out.append(LuaHead(span, kw, head, params, line_of(starts, kw)))
        out.sort(key=lambda f: f.keyword)
        self._heads[src.path] = out
        return out

    # ---- the other files ------------------------------------------------------------------------------------------

    def walk(self, folder: str) -> list[str]:
        """Every file under <root>/<folder> (posix paths relative to the root, sorted), outside SKIP_DIRS."""
        if folder not in self._walks:
            found: list[str] = []
            base = self.root / folder
            if base.is_dir():
                for current, dirs, files in os.walk(base):
                    dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
                    rel = pathlib.Path(current).relative_to(self.root).as_posix()
                    found.extend(f"{rel}/{name}" for name in files)
            self._walks[folder] = sorted(found)
        return self._walks[folder]

    def files(self, folder: str, *suffixes: str) -> list[TextFile]:
        """The readable text files under folder whose name ends with one of suffixes (any file when none)."""
        out = []
        for rel in self.walk(folder):
            if suffixes and not rel.lower().endswith(tuple(x.lower() for x in suffixes)):
                continue
            text = self.text(rel)
            if text is not None:
                out.append(text)
        return out

    def text(self, rel: str) -> Optional[TextFile]:
        """A file of the tree by its path (None when absent or binary)."""
        if rel not in self._texts:
            path = self.root / rel
            try:
                data = path.read_bytes()
            except OSError:
                self._texts[rel] = None
            else:
                self._texts[rel] = None if b"\0" in data else TextFile(rel, check_layers.decode(data))
        return self._texts[rel]

    def data(self, rel: str) -> Optional[bytes]:
        try:
            return (self.root / rel).read_bytes()
        except OSError:
            return None

    # ---- our additions to the stock engine -------------------------------------------------------------------------

    def fork_base(self) -> str:
        """The engine commit our stock additions are measured from: given to the Tree, or the first word of
        tools/fork_base.txt (comments start with #)."""
        if self._fork_base is None:
            path = self.root / FORK_BASE_FILE
            try:
                words = [line.split("#", 1)[0].strip() for line in path.read_text(encoding="utf-8").splitlines()]
            except OSError:
                raise check_layers.InputError(f"missing input file {FORK_BASE_FILE}: {path}") from None
            found = [w for w in words if w]
            if not found:
                raise check_layers.InputError(f"{FORK_BASE_FILE} names no commit: {path}")
            self._fork_base = found[0]
        return self._fork_base

    def stock_added(self) -> Optional[dict[str, list[tuple[int, str]]]]:
        """For every stock file: the (line, text) of the lines our commits added relative to the fork base, read from
        `git -C engine diff -U0 <fork base>` (read-only; modified and renamed files only: a stock file is never new).
        None when the engine is not a git checkout (a fixture tree): the rules that need it skip their stock part.
        A checkout whose diff fails (no such base, a shallow clone) is an input error: a silent skip would pass every
        stock row as stale."""
        if self._stock_added_read:
            return self._stock_added
        self._stock_added_read = True
        engine = self.root / "engine"
        if not (engine / ".git").exists():
            return None
        base = self.fork_base()
        # the prefixes and the filter are given: diff.noprefix / diff.mnemonicPrefix of the user would rename the paths
        command = ["git", "-C", str(engine), "diff", "--no-color", "--no-ext-diff", "--no-renames", "-U0",
                   "--src-prefix=a/", "--dst-prefix=b/", "--diff-filter=M", "--ignore-cr-at-eol", base, "--",
                   "src"]
        try:
            proc = subprocess.run(command, capture_output=True, timeout=600)
        except (OSError, subprocess.SubprocessError) as error:
            raise check_layers.InputError(f"git diff {base} in {engine} failed: {error}") from None
        if proc.returncode != 0:
            raise check_layers.InputError(f"git diff {base} in {engine} failed (exit {proc.returncode}): "
                                          f"{check_layers.decode(proc.stderr).strip()[:400]}")
        stock = {s.path for s in self.sources if s.lang == "cpp" and s.layer == "stock"}
        out: dict[str, list[tuple[int, str]]] = {}
        current: Optional[str] = None
        line = 0
        for raw in check_layers.decode(proc.stdout).split("\n"):
            if raw.startswith("+++ "):
                name = raw[4:].strip()
                current = "engine/" + name[2:] if name.startswith("b/") else None
                if current is not None and current not in stock:
                    current = None
                continue
            if current is None:
                continue
            m = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@", raw)
            if m:
                line = int(m.group(1))
                continue
            if raw.startswith("+"):
                out.setdefault(current, []).append((line, raw[1:]))
                line += 1
        self._stock_added = out
        return out


def numbered(text: str) -> Iterator[tuple[int, str]]:
    """(1-based line number, line) of a text."""
    for number, line in enumerate(text.split("\n"), 1):
        yield number, line


def hit(rule_id: str, path: str, line: int, code_line: str, note: str = "", kind: str = "") -> Hit:
    """A hit keyed by the normalised code of its line."""
    return Hit(rule_id, path, line, check_layers.norm(code_line), note, 1, kind)


def metric(rule_id: str, path: str, name: str, value: int, note: str = "", kind: str = "") -> Hit:
    """A counted quantity: one row `rule|path|@name|value` (path "*" for a total over the tree)."""
    return Hit(rule_id, path, 0, f"@{name}", note, value, kind)
