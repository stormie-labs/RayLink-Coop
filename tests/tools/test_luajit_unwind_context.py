"""LuaJIT's Win64 handler gives RtlUnwindEx the dispatcher's scratch CONTEXT, never the exception's own record
(engine/src/3rd party/luajit-2/src/lj_err.c, the handler lj_err_unwind_win64).

RtlUnwindEx writes into the CONTEXT it is given while it walks the stack. The handler's own CONTEXT argument is the
exception's record: after a hardware fault, or for every raised exception while a debugger is attached, it lives in
KiUserExceptionDispatcher's frame, and the unwind through that frame reads it back. Once it is clobbered, newer Windows
unwinders loop on that frame forever (a game stuck in RtlUnwindEx at the first Lua error). Proving the behaviour needs a
LuaJIT build and a debugger; this reads the handler's code (comments cut out) and proves the argument it passes.

  COOP_LJ_ERR_C=<file>   read this copy of lj_err.c instead (mutation checks)
"""
import os
import re
from pathlib import Path

from native_slice import ROOT, TOKENS, definition

HANDLER = re.compile(r"LJ_FUNCA\s+\w+\s+lj_err_unwind_win(?:64)?\s*\(")
UNWIND = re.compile(r"\bRtlUnwindEx\s*\(")


def code() -> str:
    path = Path(os.environ.get("COOP_LJ_ERR_C") or ROOT / "engine/src/3rd party/luajit-2/src/lj_err.c")
    source = path.read_text(encoding="utf-8-sig")
    # comments go (a line break stays); strings and braces stay as they are
    return TOKENS.sub(lambda m: re.sub(r"[^\n]", " ", m.group()) if m.group().startswith(("//", "/*")) else m.group(), source)


def arguments(text: str, open_paren: int) -> list[str]:
    """The top-level arguments of the call whose '(' is at text[open_paren]."""
    depth, args, current = 0, [], []
    for ch in text[open_paren:]:
        if ch == "(":
            depth += 1
            if depth == 1:
                continue
        elif ch == ")":
            depth -= 1
            if depth == 0:
                args.append("".join(current).strip())
                return args
        elif ch == "," and depth == 1:
            args.append("".join(current).strip())
            current = []
            continue
        current.append(ch)
    raise AssertionError("a call that never closes")


def test_luajit_unwinds_with_the_dispatchers_scratch_context_never_the_exceptions_own():
    text = code()
    heads = HANDLER.findall(text)
    assert len(heads) == 1, f"one Win64 handler expected in lj_err.c, found {heads}"
    handler = definition(text, heads[0])
    head = handler[:handler.index("{")]
    params = [re.findall(r"\w+", p)[-1] for p in head[head.index("(") + 1:head.rindex(")")].split(",")]
    assert len(params) == 4, f"the handler takes (record, frame, context, dispatcher), found {params}"
    ctx, dispatch = params[2], params[3]
    calls = [arguments(handler, m.end() - 1) for m in UNWIND.finditer(handler)]
    assert calls, "the handler no longer calls RtlUnwindEx: this test must follow it"
    for args in calls:
        assert len(args) == 6, f"RtlUnwindEx takes 6 arguments, found {args}"
        given = re.sub(r"\s+", "", args[4])
        assert given != ctx, f"RtlUnwindEx gets the exception's own CONTEXT ({ctx}) to unwind with"
        assert given == f"{dispatch}->ContextRecord", f"RtlUnwindEx gets {given} as its CONTEXT, not {dispatch}->ContextRecord"
