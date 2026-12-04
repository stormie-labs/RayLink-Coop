"""The checks of comments and of the text of tools and tests (tools/check_static.py, docs/CODE_RULES.md section 14).

  S1   history in comments: dates, task, owner and work codes, rounds and builds, paths of the temp folder and of the
       machine, transitional words; a Cyrillic code label is refused (DOC-1, OWN-15, TOOL-8, OWN-8)
  S10  a source file longer than 1500 lines: today's list is frozen, a listed file only shrinks (OWN-14, TEST-9)
  S15  machine paths and removed stand roots in the code and strings of tools and tests (TEST-3, TEST-4, OWN-8)
  S16  copies of the test helpers outside their support modules (TEST-7)
  S17  work codes in the names of tests, like `_e1` or `x_S6` (TEST-9)
  S18  a TAB byte in Python (TOOL-8)
  S19  copies of the stand helpers in the scenarios (TOOL-1)
  S32  port numbers written out in native tests instead of `t::port(n)` (TEST-5)
  S33  the temp folder as an input of tests, and fixed folder names in it (TEST-4, TEST-5, OWN-8)
  S38  a PowerShell script whose first statement is not the stop on error (TOOL-8)

A file is split by its language into comments and code once per run (Lexed): C++ and Lua with the tokenisers of
check_layers, the other languages of tools and tests (Python, PowerShell, cmd, JavaScript, ltx) with the readers here.
A Python string that stands alone as a statement (a docstring) is a comment: it carries history the same way, and the
tools' own docstrings are where most of it lives. A check that needs only comments reads only them, and every check
first looks for a cheap hint in the raw text, so a whole-tree run stays near a second per check.
"""
from __future__ import annotations

import bisect
import re
import weakref
from dataclasses import dataclass, field
from typing import Callable, Iterator, Optional

import check_layers

from .base import Hit, TextFile, Tree, hit, metric, numbered, rule

COMMENT, STRING, CODE = "comment", "string", "code"
Comments = list[tuple[int, str]]  # (line, the text of a comment on that line), in file order


@dataclass
class Lexed:
    """A file split into its comments and its code. Both code texts keep the file's line breaks, so their line numbers
    are the file's."""
    comments: Comments
    code_strings: str  # comments blanked, string literals kept
    code: str          # comments blanked, string contents emptied


def lex_tokens(text: str, tokens: re.Pattern[str], kind: Callable[[re.Match[str]], str]) -> Lexed:
    """Split text by a tokeniser whose matches are comments, strings or code (kind tells which, in file order)."""
    comments: Comments = []
    code: list[str] = []
    kept: list[str] = []
    pos = 0
    line = 1
    for m in tokens.finditer(text):
        between = text[pos:m.start()]
        line += between.count("\n")
        code.append(between)
        kept.append(between)
        body = m.group(0)
        breaks = "\n" * body.count("\n")
        what = kind(m)
        if what == COMMENT:
            comments.extend((line + offset, piece) for offset, piece in enumerate(body.split("\n")))
            code.append(" " + breaks)
            kept.append(" " + breaks)
        elif what == STRING:
            code.append('""' + breaks)
            kept.append(body)
        else:
            code.append(body)
            kept.append(body)
        line += len(breaks)
        pos = m.end()
    code.append(text[pos:])
    kept.append(text[pos:])
    return Lexed(comments, "".join(kept), "".join(code))


def scan_comments(text: str, tokens: re.Pattern[str], opener: tuple[str, ...]) -> Comments:
    """Only the comments of text: the tokens that start with an opener (the others are strings)."""
    comments: Comments = []
    starts: Optional[list[int]] = None
    for m in tokens.finditer(text):
        body = m.group(0)
        if body.startswith(opener):
            starts = starts or check_layers.line_starts(text)
            first = bisect.bisect_right(starts, m.start())
            comments.extend((first + offset, piece) for offset, piece in enumerate(body.split("\n")))
    return comments


def lex_lines(text: str, cut: Callable[[str], Optional[int]]) -> Lexed:
    """Split a language whose comments run to the end of a line: cut gives the column where a line's comment starts."""
    comments: Comments = []
    out: list[str] = []
    for number, line in numbered(text):
        at = cut(line)
        if at is None:
            out.append(line)
        else:
            comments.append((number, line[at:]))
            out.append(line[:at])
    joined = "\n".join(out)
    return Lexed(comments, joined, joined)


CPP_OPENER = ("/",)  # check_layers.CPP_TOKENS: a comment starts with '/', a string with a quote or R"
LUA_OPENER = ("--",)


def lex_cpp(text: str) -> Lexed:
    return lex_tokens(text, check_layers.CPP_TOKENS, lambda m: COMMENT if m.group(0).startswith(CPP_OPENER) else STRING)


def lex_lua(text: str) -> Lexed:
    return lex_tokens(text, check_layers.LUA_TOKENS, lambda m: COMMENT if m.group(0).startswith(LUA_OPENER) else STRING)


PY_TOKENS = re.compile(
    r"#[^\n]*"
    r"|(?<![\w])[rRbBuUfFtT]{0,2}(?:\"\"\"(?:\\.|[^\\])*?(?:\"\"\"|\Z)|'''(?:\\.|[^\\])*?(?:'''|\Z)"
    r"|\"(?:[^\"\\\n]|\\.)*\"?|'(?:[^'\\\n]|\\.)*'?)",
    re.S,
)


def statement_string(text: str, m: re.Match[str], depth: int) -> bool:
    """A string token that stands alone as a statement (a docstring): outside brackets, first on its line, nothing but
    a comment after it, the line before not continued by a backslash. On the tools and tests this finds the same
    strings as the ast of each file, at a sixth of the time."""
    if depth > 0:
        return False
    begin = text.rfind("\n", 0, m.start()) + 1
    if text[begin:m.start()].strip():
        return False
    end = text.find("\n", m.end())
    rest = text[m.end():end if end >= 0 else len(text)].strip()
    if rest and not rest.startswith(("#", ";")):
        return False
    before = begin - 2
    while before >= 0 and text[before] in " \t":
        before -= 1
    return not (before >= 0 and text[before] == "\\")


def lex_python(text: str) -> Lexed:
    state = [0, 0]  # the end of the previous token, the bracket depth of the code before this one

    def kind(m: re.Match[str]) -> str:
        between = text[state[0]:m.start()]
        state[0] = m.end()
        state[1] += sum(map(between.count, "([{")) - sum(map(between.count, ")]}"))
        if m.group(0).startswith("#") or statement_string(text, m, state[1]):
            return COMMENT
        return STRING
    return lex_tokens(text, PY_TOKENS, kind)


PS_TOKENS = re.compile(
    r"@'[ \t]*\n.*?\n'@"
    r'|@"[ \t]*\n.*?\n"@'
    r"|<#.*?(?:#>|\Z)"
    r"|(?<![^\s;(){}|&,=])#[^\n]*"
    r"|'(?:[^']|'')*'?"
    r'|"(?:[^"`]|`.|"")*"?',
    re.S,
)
PS_OPENER = ("#", "<#")


def lex_powershell(text: str) -> Lexed:
    return lex_tokens(text, PS_TOKENS, lambda m: COMMENT if m.group(0).startswith(PS_OPENER) else STRING)


JS_TOKENS = re.compile(
    r"//[^\n]*"
    r"|/\*.*?(?:\*/|\Z)"
    r"|`(?:[^`\\]|\\.)*`?"
    r'|"(?:[^"\\\n]|\\.)*"?'
    r"|'(?:[^'\\\n]|\\.)*'?"
    r"|(?<=[=(,:!&|?{};\[])[ \t]*/(?![/*])(?:[^/\\\n\[]|\\.|\[(?:[^\]\\\n]|\\.)*\])+/[A-Za-z]*",  # a regex literal
    re.S,
)
JS_OPENER = ("//", "/*")


def lex_js(text: str) -> Lexed:
    def kind(m: re.Match[str]) -> str:
        body = m.group(0)
        if body.startswith(JS_OPENER):
            return COMMENT
        return STRING if body[0] in "\"'`" else CODE
    return lex_tokens(text, JS_TOKENS, kind)


CMD_COMMENT = re.compile(r"^[ \t]*@?[ \t]*(?:rem(?=[ \t.,;=:/\\]|$)|::)", re.I)
CMD_TAIL = re.compile(r"&&?[ \t]*rem(?=[ \t]|$)", re.I)


def cmd_cut(line: str) -> Optional[int]:
    """A `rem` or `::` line is a comment; `& rem` starts one after a command."""
    if CMD_COMMENT.match(line):
        return 0
    m = CMD_TAIL.search(line)
    return m.start() if m else None


def ltx_cut(line: str) -> Optional[int]:
    """Where the engine's ini reader (xrCore Xr_ini.cpp) cuts a line: at the first ';', or at '//' when the line's first
    '/' starts it and comes before any ';'; not at all when that place lies inside the line's first pair of quotes."""
    at = line.find(";")
    slash = line.find("/")
    if slash >= 0 and line.startswith("//", slash) and (at < 0 or slash < at):
        at = slash
    if at < 0:
        return None
    first = line.find('"')
    if 0 <= first < at and line.find('"', first + 1) > at:
        return None
    return at


def hash_cut(line: str) -> Optional[int]:
    return 0 if line.lstrip().startswith("#") else None


def lex_prose(text: str) -> Lexed:
    """A README: every line is text for a reader, like a comment."""
    blank = "\n" * text.count("\n")
    return Lexed(list(numbered(text)), blank, blank)


def lex_plain(text: str) -> Lexed:
    """Data without comments (json, a list of names): all of it is code."""
    return Lexed([], text, text)


LEXERS: dict[str, Callable[[str], Lexed]] = {
    **dict.fromkeys(("cpp", "h", "hpp", "inl", "c", "inc"), lex_cpp),
    **dict.fromkeys(("lua", "script"), lex_lua),
    "py": lex_python,
    **dict.fromkeys(("ps1", "psm1"), lex_powershell),
    **dict.fromkeys(("cmd", "bat"), lambda text: lex_lines(text, cmd_cut)),
    **dict.fromkeys(("mjs", "js"), lex_js),
    "ltx": lambda text: lex_lines(text, ltx_cut),
    **dict.fromkeys(("sh", "txt", "gitignore"), lambda text: lex_lines(text, hash_cut)),
    "md": lex_prose,
}
# the languages whose comments are read without building the code texts
COMMENT_READERS: dict[str, tuple[re.Pattern[str], tuple[str, ...]]] = {
    **dict.fromkeys(("cpp", "h", "hpp", "inl", "c", "inc"), (check_layers.CPP_TOKENS, CPP_OPENER)),
    **dict.fromkeys(("lua", "script"), (check_layers.LUA_TOKENS, LUA_OPENER)),
    **dict.fromkeys(("ps1", "psm1"), (PS_TOKENS, PS_OPENER)),
    **dict.fromkeys(("mjs", "js"), (JS_TOKENS, JS_OPENER)),
}


@dataclass
class Split:
    """What a run has split so far, per path."""
    lexed: dict[str, Lexed] = field(default_factory=dict)
    comments: dict[str, Comments] = field(default_factory=dict)


_SPLITS: "weakref.WeakKeyDictionary[Tree, Split]" = weakref.WeakKeyDictionary()


def split_of(tree: Tree) -> Split:
    got = _SPLITS.get(tree)
    if got is None:
        got = _SPLITS[tree] = Split()
    return got


def suffix_of(path: str) -> str:
    name = path.rsplit("/", 1)[-1].lower()
    return name.rsplit(".", 1)[-1] if "." in name else ""


def lexed(tree: Tree, path: str, text: str) -> Lexed:
    """The file split by its language, once per tree."""
    split = split_of(tree)
    got = split.lexed.get(path)
    if got is None:
        got = split.lexed[path] = LEXERS.get(suffix_of(path), lex_plain)(text)
    return got


def comments_of(tree: Tree, path: str, text: str) -> Comments:
    """The comments of a file, once per tree (without its code texts where the language allows)."""
    split = split_of(tree)
    if path in split.lexed:
        return split.lexed[path].comments
    got = split.comments.get(path)
    if got is None:
        reader = COMMENT_READERS.get(suffix_of(path))
        got = scan_comments(text, *reader) if reader else lexed(tree, path, text).comments
        split.comments[path] = got
    return got


def per_file(rule_id: str, path: str, line: int, name: str, note: str = "", kind: str = "") -> Hit:
    """A hit on a line whose allow-list row counts the file's hits (`rule|path|@name|n`): edits that move the lines or
    reword them keep the row."""
    return Hit(rule_id, path, line, f"@{name}", note, 1, kind)


def led(literal: str, tail: str = r"\b", flags: int = 0) -> re.Pattern[str]:
    """literal, then tail, with a word boundary before the literal written as a lookbehind after it. A pattern that
    starts with a literal lets the regex engine jump from one occurrence to the next; a leading \\b tries every
    place."""
    word = re.escape(literal)
    return re.compile(rf"{word}(?<!\w{word}){tail}", flags)


def tool_and_test_files(tree: Tree, *suffixes: str) -> list[TextFile]:
    return tree.files("tools", *suffixes) + tree.files("tests", *suffixes)


def top_def_lines(code: str, name: str) -> range:
    """The lines of a top-level Python function (its def line through the last indented line)."""
    m = re.search(rf"^def {re.escape(name)}\s*\(", code, re.M)
    if not m:
        return range(0)
    first = code.count("\n", 0, m.start()) + 1
    lines = code.split("\n")
    last = first
    for index in range(first, len(lines)):
        if lines[index].strip() and not lines[index][0].isspace():
            break
        last = index + 1
    return range(first, last + 1)


# ---- history in comments (S1) ----------------------------------------------------------------------------------------

# The plain English "until" (a request waits until its answer comes, a reservation holds until the item is gone) is no
# history. The transitional one names what has to happen to the code first (OWN-15): a package or a work code, a step,
# a unit of code that moves over or gets its declaration (a module, a header), the split levels. One line: a wrapped
# comment keeps its words together.
UNTIL_TAIL = (r"[ \t]+(?:(?:package|pass|step|the[ \t]+cleanup)\b|[A-Z]{1,3}-?\d+\b|split[ \t]+levels\b"
              r"|(?:(?:the|a|an|its|this|that|their|every|our|last)[ \t]+)?(?:\w+[ \t]+)?"
              r"(?:module|header|file|layer|facade|helper|registry|reader)s?[ \t]+(?:\w+[ \t]+){0,3}?"
              r"(?:moves?|moved|(?:is|are)[ \t]+(?:moved|ported|split|removed|merged|rewritten)|gets?|has|have"
              r"|migrat\w*|lands?|goes|switch(?:es)?)\b)")
ER = "\N{CYRILLIC CAPITAL LETTER ER}"
TE_ZE = "\N{CYRILLIC CAPITAL LETTER TE}\N{CYRILLIC CAPITAL LETTER ZE}"
WORK_CODE_TAIL = r"\d+[a-z]?(?:-\d+)?\b[ \t]*:(?!:)"
CHECK_ID = led("S", WORK_CODE_TAIL)  # a step's or a work item's code; in a checker and its tests the id of a check
# (kind, pattern). A file's row counts its comment lines with a mark of one kind (`S1|path|@history:<kind>|n`): one
# history put in the place of another of a different kind is a new row. Lower case and capitalised words; every
# pattern starts with its literal (led).
HISTORY_MARKS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("date", led("20", r"\d\d-\d\d-\d\d\b")),
    ("task", led("TZ", r"\b(?!\.md)")), ("task", led(TE_ZE)),                  # Latin or Cyrillic; TZ.md is a file
    ("owner", led("R", r"\d{1,3}\b")), ("owner", led(ER, r"\d+\b")),           # an owner row
    ("review", led("review")), ("review", led("Review")),
    *(("round", led(word, r" \d+")) for word in ("round", "Round")),
    *(("build", led(word, r" \d+")) for word in ("build", "Build")),
    *(("build", led(word, r"[ \t]?\d+[a-z]?\b")) for word in ("dev", "Dev")),  # a dev build, its number glued too
    ("build", led("b", r"\d{2}\b")),                                           # a build tag
    *(("work", led(code, WORK_CODE_TAIL)) for code in "WFGPT"),                # a work code with its colon
    ("work", CHECK_ID),
    ("work", led("F", r"\d+[a-z]?[ \t]+T(?:ask[ \t]*)?\d+[a-z]?\b")),          # a task of a package, its T or Task
    ("temp", led("temp", r"[/\\]")),                                           # a path into the temp folder
    ("drive", re.compile(r":(?<=[A-Za-z]:)(?<![\w\\@][A-Za-z]:)[/\\]")),       # a machine path (as DRIVE_PATH)
    ("transitional", led("for now")), ("transitional", led("For now")),
    ("transitional", led("old name", r"s?\b")), ("transitional", led("Old name", r"s?\b")),
    ("transitional", led("until", UNTIL_TAIL)), ("transitional", led("Until", UNTIL_TAIL)),
)
# The checkers and their tests name their checks by id (`S4:` heads the section of check S4): there the S code is no
# work code.
CHECKERS = re.compile(r"tools/(?:check_\w+\.py|static_rules/.+|layers/.+)|tests/tools/test_(?:static|layers)\w*\.py")
# R1 to R4 are also the names of the engine's renderers: next to the word on the same line they are no owner rows.
RENDERER_NAME = re.compile(r"R[1-4]")
RENDERER_WORD = re.compile(r"render", re.I)
CYRILLIC_CODE = led(ER, r"\d+\b")  # Cyrillic Er and digits: a search for its Latin twin misses it
CONFIG_FOLDERS = ("gamedata/configs", "gamedata_gamma/configs")
TOOL_SUFFIXES = (".py", ".ps1", ".cmd", ".mjs", ".lua")
TEST_SUFFIXES = (".py", ".cpp", ".h", ".lua")
README_FOLDER = "engine/src/xrGame/coop"


def added_comments(rows: list[tuple[int, str]]) -> Comments:
    """The comments of our added lines of a stock file: each run of consecutive added lines is read on its own, so
    the stock text around it is never tokenised."""
    comments: Comments = []
    first = 0
    run: list[str] = []
    for index, (line, text) in enumerate(rows):
        if not run:
            first = line
        run.append(text)
        if index + 1 == len(rows) or rows[index + 1][0] != line + 1:
            chunk = scan_comments("\n".join(run), check_layers.CPP_TOKENS, CPP_OPENER)
            comments.extend((first + n - 1, piece) for n, piece in chunk)
            run = []
    return comments


def history_sources(tree: Tree) -> Iterator[tuple[str, Comments, int]]:
    """(path, its comments, the first line read) of every file S1 reads."""
    for src in [s for s in tree.cpp() if s.layer != "stock"]:  # ours, in the coop folders and outside them
        yield src.path, comments_of(tree, src.path, src.raw), 1
    for src in tree.lua():
        yield src.path, comments_of(tree, src.path, src.raw), 2  # line 1 is the layer label (LUA-7), L16 reads it
    for folder in CONFIG_FOLDERS:
        for f in tree.files(folder, ".ltx"):
            if "coop" in f.path.rsplit("/", 1)[-1].lower():
                yield f.path, comments_of(tree, f.path, f.raw), 1
    for f in tree.files("tools", *TOOL_SUFFIXES) + tree.files("tests", *TEST_SUFFIXES):
        yield f.path, comments_of(tree, f.path, f.raw), 1
    for rel in tree.walk(README_FOLDER):
        readme = tree.text(rel) if rel.rsplit("/", 1)[-1].lower().startswith("readme") else None
        if readme is not None:
            yield rel, lex_prose(readme.raw).comments, 1
    for path, rows in sorted((tree.stock_added() or {}).items()):
        yield path, added_comments(rows), 1


def history_marks(comments: Comments, first: int,
                  skip: tuple[re.Pattern[str], ...] = ()) -> dict[int, list[tuple[str, str]]]:
    """line -> (kind, mark) of the history marks of its comment text, in order; the patterns of skip are not read."""
    pieces = [(line, text) for line, text in comments if line >= first]
    joined = "\n".join(text for _, text in pieces)
    starts: list[int] = []
    at = 0
    for _, text in pieces:
        starts.append(at)
        at += len(text) + 1
    found: dict[int, list[tuple[int, str, str]]] = {}  # line (its comments share it) -> (offset, kind, mark)
    for kind, pattern in HISTORY_MARKS:
        if pattern in skip:
            continue
        for m in pattern.finditer(joined):
            line, text = pieces[bisect.bisect_right(starts, m.start()) - 1]
            mark = (joined[m.start() - 1:m.end()] if m.group(0).startswith(":") else m.group(0)).strip()
            if kind == "owner" and RENDERER_NAME.fullmatch(mark) and RENDERER_WORD.search(text):
                continue
            found.setdefault(line, []).append((m.start(), kind, mark))
    return {line: [(kind, mark) for _, kind, mark in sorted(marks)] for line, marks in found.items()}


@rule("S1", "ceiling", "history in a comment: a date, a task, owner or work code, a round or a build, a temp or "
      "machine path, transitional words (DOC-1, OWN-15); the comment says today's rule, git keeps the history")
def history_in_comments(tree: Tree) -> Iterator[Hit]:
    """Comments of our C++ (every engine file that is not stock) and of our additions to stock files, our Lua and
    configs, the tools, the tests and the coop README. A file has a row per kind of mark, counting its comment lines
    with that kind; a Cyrillic code label is refused besides."""
    for path, comments, first in history_sources(tree):
        skip = (CHECK_ID,) if CHECKERS.fullmatch(path) else ()
        for line, marks in sorted(history_marks(comments, first, skip).items()):
            kinds: dict[str, list[str]] = {}
            for kind, mark in marks:
                kinds.setdefault(kind, []).append(mark)
            for kind, of_kind in kinds.items():
                yield per_file("S1", path, line, f"history:{kind}", ", ".join(dict.fromkeys(of_kind)))
            labels = [mark for _, mark in marks if CYRILLIC_CODE.fullmatch(mark)]
            if labels:
                yield per_file("S1", path, line, "cyrillic_code", f"{', '.join(labels)}: write it in Latin (DOC-1)",
                               kind="refuse")


# ---- file size (S10) -------------------------------------------------------------------------------------------------

SIZE_LIMIT = 1500


def physical_lines(text: str) -> int:
    """Lines as an editor counts them: a last line without its line break counts too."""
    return text.count("\n") + (1 if text and not text.endswith("\n") else 0)


@rule("S10", "frozen", "a file longer than 1500 lines (OWN-14, TEST-9): split it by its duties; a listed file only "
      "shrinks")
def long_files(tree: Tree) -> Iterator[Hit]:
    """Our Lua, the coop C++ and the py, lua and cpp files of the tests: one row per file over the limit, its count of
    lines."""
    texts = [(s.path, s.raw) for s in tree.lua()] + [(s.path, s.raw) for s in tree.coop_cpp()]
    texts += [(f.path, f.raw) for f in tree.files("tests", ".py", ".lua", ".cpp")]
    for path, text in sorted(texts):
        count = physical_lines(text)
        if count > SIZE_LIMIT:
            yield metric("S10", path, "lines", count)


# ---- machine paths and removed stands (S15) --------------------------------------------------------------------------

# A drive path, either slash; not after a backslash (`\d:\d` in a regex) or an at sign (a Lua chunk name, the path the
# game reports a script by).
DRIVE_PATH = re.compile(r"(?<![\w\\@])[A-Za-z]:[\\/]")
# A Lua drive glued to a separator: "E:" .. BS .. "x" (a one-letter tag like "g:" .. key is no path).
LUA_DRIVE = re.compile(r"[\"'][A-Za-z]:[\"'][ \t]*\.\.[ \t]*(?:[\"'][\\/]|\w*(?:BS|SEP|[Ss]ep|[Ss]lash)\w*\b)")
STAND_NAME = re.compile(
    r"engine[\\/]+_build"                             # the main tree's old build output
    r"|RayLink[2]|Anomaly[C]oop(?:Gamma)?\b(?!\*)"    # removed stand roots ('AnomalyCoop*' is the exe's process name)
    r"|E:[\\/]+GAMMA|D:[\\/]+Projects"                # the owner's install and checkout
    r"|(?i:RayLink[G]ames)"                           # the stand's install root, in any case
)
PATH_HINT = re.compile(r":(?:[\\/]|[\"'][ \t]*\.\.)|_build|RayLink[2]|Anomaly[C]oop|(?i:RayLink[G]ames)")  # first look
# Native and Lua unit tests feed made-up paths to the code they test (world_dir, script_key, a key file shown in the
# UI): there only the named roots above count.
NATIVE_TEST = re.compile(r"tests/(?!tools/).+\.(?:cpp|h|inc|lua)")
# The stand root's one home (TEST-4): every other file takes the default from there. One line each.
STAND_HOMES = {
    "tools/check_gates.py": re.compile(r"^DEFAULT_STAND\s*="),                       # check_gates.DEFAULT_STAND
    "tools/stand_common.ps1": re.compile(r"\[string\]\s*\$Stand\s*=\s*['\"]", re.I),  # the helpers' parameter default
}
# The one lookup of vcvars64.bat: the Windows system paths of the toolchain are its input (TEST-3).
RESOLVER = ("tools/check_gates.py", "vcvars")
ALLOW_LIST = "_allow.txt"  # the allow lists quote the lines they allow


@rule("S15", "ceiling", "a machine path or a removed stand root in tools or tests (TEST-3, TEST-4): build paths from "
      "the repository root, take the stand from check_gates.DEFAULT_STAND")
def machine_paths(tree: Tree) -> Iterator[Hit]:
    """Code and strings of every file of tools and tests (comments are S1's)."""
    for f in tool_and_test_files(tree):
        if f.path.endswith(ALLOW_LIST) or not PATH_HINT.search(f.raw):
            continue
        lex = lexed(tree, f.path, f.raw)
        drive = None if NATIVE_TEST.fullmatch(f.path) else DRIVE_PATH
        home = STAND_HOMES.get(f.path)
        resolver = top_def_lines(lex.code, RESOLVER[1]) if f.path == RESOLVER[0] else range(0)
        for number, line in numbered(lex.code_strings):
            if not PATH_HINT.search(line):
                continue
            m = (drive and drive.search(line)) or LUA_DRIVE.search(line) or STAND_NAME.search(line)
            if not m or number in resolver:
                continue
            if home is not None and home.search(line):
                home = None
                continue
            yield hit("S15", f.path, number, line, m.group(0))


# ---- one helper per job in tests (S16) -------------------------------------------------------------------------------

VCVARS = "vcvars64"
VCVARS_HOMES = frozenset({"tests/tools/conftest.py", "tests/tools/native_slice.py"})  # native_slice.msvc_env
LUA_CHECK = led("local", r"\s+function\s+check\s*\(")
LUA_CHECK_HOME = "tests/lua/support/"
DEFINITION = led("def", r"\s+definition\s*\(")
DEFINITION_HOME = "tests/tools/native_slice.py"
TEST_IMPORT = re.compile(r"^\s*(?:from\s+test_\w*\s+import\b|import\s+test_\w*)")


@rule("S16", "ceiling", "a copy of a test helper (TEST-7): vcvars64, a local Lua check, definition() and imports of "
      "test modules have one home each")
def test_helper_copies(tree: Tree) -> Iterator[Hit]:
    """vcvars64 in the code or strings of tests outside conftest.py and native_slice.py (msvc_env); `local function
    check(` in tests/lua outside its support folder; `def definition(` outside native_slice.py; a test module
    imported."""
    for f in tree.files("tests"):
        py = f.path.endswith(".py")
        lua = (f.path.startswith("tests/lua/") and f.path.endswith(".lua") and not f.path.startswith(LUA_CHECK_HOME)
               and LUA_CHECK.search(f.raw) is not None)
        vcvars = f.path not in VCVARS_HOMES and VCVARS in f.raw
        if not (vcvars or py or lua):
            continue
        lex = lexed(tree, f.path, f.raw)
        for number, (kept, code) in enumerate(zip(lex.code_strings.split("\n"), lex.code.split("\n")), 1):
            forms = []
            if vcvars and VCVARS in kept:
                forms.append(VCVARS)
            if lua and LUA_CHECK.search(code):
                forms.append("local function check")
            if py and f.path != DEFINITION_HOME and DEFINITION.search(code):
                forms.append("def definition")
            if py and TEST_IMPORT.match(code):
                forms.append("a test module imported")
            if forms:
                yield hit("S16", f.path, number, kept, ", ".join(forms))


# ---- work codes in test names (S17) ----------------------------------------------------------------------------------

WORK_CODE_NAME = re.compile(r"_[SFE]\d|review|round[_\s]?\d|_[a-z]\d$", re.I)
# (pattern of a test declaration, read on the code (True) or on the code with strings (False)) per language
TEST_DECLARATIONS: dict[str, tuple[re.Pattern[str], bool]] = {
    "py": (re.compile(r"^[ \t]*(?:async[ \t]+)?def[ \t]+(test\w*)", re.M), True),
    **dict.fromkeys(("cpp", "h", "inc", "c"), (led("TEST", r"\s*\(\s*([A-Za-z_]\w*)\s*\)"), True)),
    "lua": (re.compile(r"""section(?<![\w.:]section)\s*\(\s*(?:"((?:[^"\\\n]|\\.)*)"|'((?:[^'\\\n]|\\.)*)')"""), False),
}


def test_names(tree: Tree, f: TextFile) -> Iterator[tuple[int, str]]:
    """(line, name) of every test a file declares whose name holds a work code: a pytest function, a native TEST, a
    Lua section title."""
    declaration = TEST_DECLARATIONS.get(suffix_of(f.path))
    if declaration is None:
        return
    pattern, on_code = declaration
    if not any(WORK_CODE_NAME.search(next(g for g in m.groups() if g is not None)) for m in pattern.finditer(f.raw)):
        return
    lex = lexed(tree, f.path, f.raw)
    text = lex.code if on_code else lex.code_strings
    starts = check_layers.line_starts(text)
    for m in pattern.finditer(text):
        name = next(g for g in m.groups() if g is not None)
        if WORK_CODE_NAME.search(name):
            yield bisect.bisect_right(starts, m.start()), name


@rule("S17", "ceiling", "a work code in a test name (TEST-9): name the test after its subject and rule")
def work_codes_in_test_names(tree: Tree) -> Iterator[Hit]:
    """File stems under tests, `def test_...`, `TEST(...)` and Lua `section("...")` titles."""
    for rel in tree.walk("tests"):
        name = rel.rsplit("/", 1)[-1]
        stem = name.rsplit(".", 1)[0] if "." in name else name
        if WORK_CODE_NAME.search(stem):
            yield per_file("S17", rel, 0, "file_name", stem)
    for f in tree.files("tests"):
        for number, name in test_names(tree, f):
            yield hit("S17", f.path, number, f.lines()[number - 1], name)


# ---- TAB in Python (S18) ---------------------------------------------------------------------------------------------

@rule("S18", "refuse", "a TAB byte in Python (TOOL-8): indent with spaces, write a TAB in a string as its escape")
def tabs_in_python(tree: Tree) -> Iterator[Hit]:
    """Every .py of tools and tests, strings too: a TAB in a string is an escape lost when the file was written."""
    for f in tool_and_test_files(tree, ".py"):
        if "\t" in f.raw:
            for number, line in numbered(f.raw):
                if "\t" in line:
                    yield hit("S18", f.path, number, line)


# ---- stand helper copies (S19) ---------------------------------------------------------------------------------------

STAND_HELPER_COPY = re.compile(
    r"\bfunction\s+(Wait-Log|Get-StartKit|New-Profile|Show-Lines|Wait-Line|Get-StalkerKit)\b", re.I)
STAND_FOLDER = "tools/stand"


@rule("S19", "ceiling", "a scenario's own copy of a stand helper (TOOL-1): call the one in tools/stand_common.ps1")
def stand_helper_copies(tree: Tree) -> Iterator[Hit]:
    """Definitions of the copied helpers in the scenarios tools/stand/*.ps1."""
    for rel in tree.walk(STAND_FOLDER):
        if "/" in rel[len(STAND_FOLDER) + 1:] or suffix_of(rel) != "ps1":
            continue
        f = tree.text(rel)
        if f is None or not STAND_HELPER_COPY.search(f.raw):
            continue
        for number, code in numbered(lexed(tree, rel, f.raw).code):
            m = STAND_HELPER_COPY.search(code)
            if m:
                yield hit("S19", rel, number, code, m.group(1))


# ---- port literals in native tests (S32) -----------------------------------------------------------------------------

PORT_ARGUMENT = re.compile(r"\b(?:Node|Endpoint|Host)\s*\w*\s*\([^)]*\b(?:3\d{4}|[4-6]\d{4})\b")
PORT_NUMBER = re.compile(r"\b37\d{3}\b")
PORT_HINT = re.compile(r"[3-6]\d{4}")
ALLOCATED_PORT = re.compile(r"\bt\s*::\s*port\s*\([^()]*\)")
PORT_HOME = "tests/test_util.h"  # t::port and its window


@rule("S32", "refuse", "a port written out in a native test (TEST-5): take t::port(n), parallel runs get their own "
      "window")
def port_literals(tree: Tree) -> Iterator[Hit]:
    """tests/*.cpp: a 30000-69999 argument of a Node, Endpoint or Host, and any 37xxx number, outside t::port(...)."""
    for f in tree.files("tests", ".cpp"):
        if f.path.count("/") != 1 or f.path == PORT_HOME or not PORT_HINT.search(f.raw):
            continue
        code = ALLOCATED_PORT.sub(lambda m: " " * len(m.group(0)), lexed(tree, f.path, f.raw).code)
        for number, line in numbered(code):
            m = PORT_ARGUMENT.search(line) or PORT_NUMBER.search(line) if PORT_HINT.search(line) else None
            if m:
                yield hit("S32", f.path, number, f.lines()[number - 1], m.group(0))


# ---- temp as an input of tests (S33) ---------------------------------------------------------------------------------

TEMP_STRING = re.compile(r"""(["'])temp(?=[/\\]|\1)""")
TEMP_LITERAL = re.compile(r"""(["'])[^"'\n]*\1?""")
# the folders a run writes for its harness (OWN-8): the gate marks and the Lua runner's build and output
HARNESS = re.compile(r"""temp(?:[/\\]+|["'][ \t]*(?:/|\.\.|,|\+)[ \t]*(?:\w+[ \t]*(?:\.\.|,|\+)[ \t]*)?["'])"""
                     r"""(?:gates|lua)\b""")
FIXTURE_ROOT = re.compile(r"\b(?:tmp_path|work)\s*/\s*$")  # a temp folder of a fixture tree, not of the repository
WORK_FIXTURE = "tests/tools/conftest.py"
WORK_SCRATCH = ("tests/tools/native_slice.py", "scratch")  # the work fixture's folder


@rule("S33", "ceiling", "the temp folder as an input of a test, or a fixed folder name in it (TEST-4, TEST-5): use the "
      "work fixture and tracked fixtures")
def temp_in_tests(tree: Tree) -> Iterator[Hit]:
    """A string that is a path into temp (`ROOT / "temp"`, a string that starts with temp and a slash) in the code of
    tests, except the harness folders of gates and lua, the temp of a fixture tree (joined onto tmp_path or work) and
    the work fixture's own home."""
    for f in tree.files("tests"):
        if f.path == WORK_FIXTURE or not TEMP_STRING.search(f.raw):
            continue
        lex = lexed(tree, f.path, f.raw)
        scratch = top_def_lines(lex.code, WORK_SCRATCH[1]) if f.path == WORK_SCRATCH[0] else range(0)
        for number, line in numbered(lex.code_strings):
            if number in scratch:
                continue
            for m in TEMP_STRING.finditer(line):
                if not HARNESS.match(line, m.start() + 1) and not FIXTURE_ROOT.search(line, 0, m.start()):
                    literal = TEMP_LITERAL.match(line, m.start())
                    yield hit("S33", f.path, number, line, literal.group(0) if literal else m.group(0))
                    break


# ---- PowerShell stop on error (S38) ----------------------------------------------------------------------------------

STOP = re.compile(r"""^\s*\$ErrorActionPreference\s*=\s*(["'])Stop\1""", re.I)
PS_USING = re.compile(r"^using\s+(?:namespace|module|assembly)\b", re.I)
PS_ATTRIBUTE = re.compile(r"^\[[\w.]+(?:\([^()]*\))?\]\s*")
PS_PARAM = re.compile(r"^param\s*\(", re.I)
# Libraries the scenarios dot-source: the caller sets the error mode (TOOL-8), so they set none of their own. Not read.
DOT_SOURCED = frozenset({"tools/stand_common.ps1", "tools/stand/player_paths.ps1", "tools/stand/stand_dump.ps1"})


def first_statement(code: str) -> int:
    """The line of a script's first statement after its using lines, attributes and param block (0: it has none).
    code: comments blanked, string contents emptied."""
    depth = 0
    for number, line in numbered(code):
        text = line.strip()
        if depth > 0:
            depth += text.count("(") - text.count(")")
            continue
        while PS_ATTRIBUTE.match(text):
            text = PS_ATTRIBUTE.sub("", text, count=1)
        if not text or PS_USING.match(text):
            continue
        if PS_PARAM.match(text):
            depth = text.count("(") - text.count(")")
            continue
        return number
    return 0


@rule("S38", "ceiling", "a PowerShell script whose first statement is not $ErrorActionPreference = 'Stop' (TOOL-8)")
def powershell_stop(tree: Tree) -> Iterator[Hit]:
    """Every .ps1 under tools but the dot-sourced libraries: after comments, using lines, attributes and the param
    block comes the stop."""
    for f in tree.files("tools", ".ps1"):
        if f.path in DOT_SOURCED:
            continue
        lex = lexed(tree, f.path, f.raw)
        number = first_statement(lex.code)
        kept = lex.code_strings.split("\n")[number - 1] if number else ""
        if number and STOP.match(kept):
            continue
        note = f"first statement: {kept.strip()}" if number else "no statement"
        yield per_file("S38", f.path, number or 1, "no_stop", note)
