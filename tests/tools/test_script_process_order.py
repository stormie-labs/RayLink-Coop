"""The game's script processor and the parallel collector. The server's game updates its script processor from the network
processor, which stands in seqFrameMT while the collector's task may step the same Lua state; its scripts run as coroutines
of that state. Source checks are an early warning about changes to the stock writers. They cannot prove C++ data flow
or predict a custom script.ltx. The native test exercises the runtime contract: with coop_vm_entry on, work already
queued or active at update entry books the VM and the first overlap is logged. The diagnostic never serializes Lua."""
import re
import subprocess
from pathlib import Path

import pytest

from native_slice import ROOT, build, declaration, definition

SRC = ROOT / "engine/src"
ENTITIES = SRC / "xrServerEntities"
PROCESSOR = r"(?:ScriptEngine\s*::\s*)?(eScriptProcessor\w+)"
ADD_SCRIPT = re.compile(r"(?:(->|\.)\s*)?\badd_script\b(?P<call>\s*\()?")
LOOKUP = r"\bscript_process\s*\(\s*" + PROCESSOR + r"\s*\)"
# Tokenize preprocessing numbers before character literals (including 0xA'B and 1'000).
# Preserve exact strings used by the registration contract. All other literals are
# opaque tokens, never whitespace that could join the expressions around them.
CPP = re.compile(
    r"""(?P<comment>//[^\n]*|/\*.*?\*/)"""
    r"""|(?:\d|\.\d)(?:[eEpP][+-]|'[\w]|\w|\.)*"""
    r"""|(?P<literal>(?:u8|u|U|L)?(?:R"(?P<tag>[^\s()\\]{0,16})\(.*?\)(?P=tag)"|"""
    r""""(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'))"""
    r"""|\w+|->|::|\S""", re.S)
STRINGS = {'"game"', '"level"', '"script"', '"level_scripts"', '""', '"add"', '"script.ltx"', '"$game_config$"'}
USES = re.compile(r"\b(?:add_script|script_process|add_script_process)\b")
STORAGE = re.compile(r"\b(?:m_scripts_to_run|m_scripts|m_script_processes)\b")


def source_code(text: str) -> str:
    """Splice lines before identifying comments, literals and complete identifiers."""
    return " ".join('"<literal>"' if m["literal"] and m[0] not in STRINGS else m[0]
                    for m in CPP.finditer(text.replace("\\\n", "")) if not m["comment"])


def test_the_script_processor_books_its_update_when_it_has_scripts():
    body = definition(ENTITIES, "void CScriptProcess::update()")
    hook = re.search(r"coop::vm_entry::Scope \w+\(coop::vm_entry::Kind::ScriptProcess,\s*"
                     r"!m_scripts_to_run\.empty\(\) \|\| !m_scripts\.empty\(\)\);\s*// coop:", body)
    assert hook, "CScriptProcess::update must book its entry into the Lua state"
    assert hook.start() < body.index("run_scripts();") < body.index("m_scripts[_id]->update()")
    assert body.count("coop::vm_entry::Scope") == 1


@pytest.fixture(scope="module")
def processor_exe(module_work: Path) -> Path:
    source = (Path(__file__).parent / "fixtures/script_process.cpp").read_text(encoding="utf-8")
    vm = SRC / "xrGame/coop"
    source = source.replace("// VM_ENTRY", "\n".join(definition(vm, signature) for signature in (
        "const char* role_of(", "void conflict_line(", "void report_first(", "Token enter(Kind kind)\n{",
        "void leave(Token token)\n{")))
    process = [declaration(ENTITIES, "string4096 g_ca_stdout;")]
    process.extend(definition(ENTITIES, signature) for signature in (
        "CScriptProcess::CScriptProcess(", "CScriptProcess::~CScriptProcess()", "void CScriptProcess::add_script(",
        "void CScriptProcess::run_scripts()", "void CScriptProcess::update()"))
    path = module_work / "processor.cpp"
    path.write_text(source.replace("// PROCESS", "\n".join(process)), encoding="utf-8")
    return build(module_work, "cl /nologo /std:c++17 /O2 /utf-8 /EHsc", [path], module_work / "processor.exe", [SRC])


@pytest.mark.parametrize("role", ["coop-host", "server-map"])
@pytest.mark.parametrize("holder", ["level", "collector"])
@pytest.mark.parametrize("workload", ["queued", "active"])
def test_game_update_reports_first_overlap(processor_exe: Path, role: str, holder: str, workload: str):
    run = subprocess.run([processor_exe, role, holder, workload], capture_output=True, text=True, timeout=15)
    assert run.returncode == 0, (run.returncode, run.stdout, run.stderr)
    process = "a script processor's update"
    held = process if holder == "level" else "a step of the parallel collector"
    line = (rf"! \[vm entry\] first conflict: thread (\d+) \(worker\) came by {process} "
            rf"while thread (\d+) \(main\) held the Lua state by {held}; the frame was rendering")
    match = re.fullmatch(line, run.stdout.strip())
    assert match and match[1] != match[2], run.stdout


def depth_at(code: str) -> list[int]:
    """The brace depth before each character of `code`."""
    depths, depth = [], 0
    for ch in code:
        depths.append(depth)
        depth += (ch == "{") - (ch == "}")
    return depths


def targets_of_added_scripts(code: str) -> list[str]:
    """The processor each add_script call of `code` writes to: named in the call's receiver, or bound to the local the call
    goes through. Accept only simple initializers and uses we recognize (null check or add_script).
    An alias, a second declaration or any other use leaves the owner unknown."""
    code = source_code(code)
    if "add_script" not in code:
        return []
    depths = depth_at(code)
    targets = []
    for call in ADD_SCRIPT.finditer(code):
        if not call.group(1) or not call["call"]:
            targets.append("?")
            continue
        before = code[:call.start()]
        direct = re.search(LOOKUP + r"\s*$", before)
        if direct:
            targets.append(direct.group(1))
            continue
        target = "?"
        name = re.search(r"\b(\w+)\s*$", before)
        if name and not before[:name.start()].rstrip().endswith((".", "->", "::")):
            local = re.escape(name.group(1))
            # Only a declaration at a statement boundary establishes a local. A field
            # assignment or the body of an unbraced conditional does not.
            assignment = re.search(
                r"(?:^|[;{}])\s*(?:auto|CScriptProcess)\b\s*[*&]?\s*\b" + local +
                r"\s*=\s*\*?\s*(?:(?:ai\s*\(\s*\)\s*\.\s*script_engine\s*\(\s*\)|\w+)"
                r"\s*(?:\.|->)\s*)?" + LOOKUP + r"\s*;", before)
            if assignment:
                at = assignment.start(1)
                uses = code[:assignment.start()] + " " + code[assignment.end():]
                uses = re.sub(r"\bif\s*\(\s*!?\s*" + local + r"\s*\)", "", uses)
                uses = re.sub(r"\b" + local + r"\s*(?:->|\.)\s*add_script\s*\(", "", uses)
                if not re.search(r"\b" + local + r"\b", uses) and min(depths[at:call.start() + 1]) >= depths[at]:
                    target = assignment.group(1)
        targets.append(target)
    return targets


def test_the_writer_finder_sees_a_call_through_a_local():
    text = """
        CScriptProcess* p = ai().script_engine().script_process(
            ScriptEngine::eScriptProcessorGame);
        if (p)
        {
            // p->add_script("commented", false, false);
            p->add_script(name, false, true);
        }
        auto& level = *ai().script_engine().script_process(ScriptEngine::eScriptProcessorLevel);
        level.add_script(name, true, true);
        ai().script_engine().script_process(ScriptEngine::eScriptProcessorLevel)->add_script(args, false, true);
        processors[i]->add_script(args, false, true);
    """
    assert targets_of_added_scripts(text) == ["eScriptProcessorGame", "eScriptProcessorLevel", "eScriptProcessorLevel",
                                              "?"]


def test_the_writer_finder_gives_an_unsure_owner_no_processor():
    # A local given another processor later, a local of another function, a local filled through its address.
    reassigned = """
        auto* p = engine.script_process(ScriptEngine::eScriptProcessorLevel);
        auto* g = engine.script_process(ScriptEngine::eScriptProcessorGame);
        p = g;
        p->add_script(args, false, true);
    """
    other_scope = """
        void a() { CScriptProcess* p = engine.script_process(ScriptEngine::eScriptProcessorLevel); use(p); }
        void b(CScriptProcess* p) { p->add_script(args, false, true); }
    """
    through_address = """
        CScriptProcess* p = engine.script_process(ScriptEngine::eScriptProcessorLevel);
        pick(&p);
        p->add_script(args, false, true);
    """
    assert targets_of_added_scripts(reassigned) == ["?"]
    assert targets_of_added_scripts(other_scope) == ["?"]
    assert targets_of_added_scripts(through_address) == ["?"]


@pytest.mark.parametrize("code", [
    "CScriptProcess* p; if (flag) p = level; p->add_script(args);",
    "other_script_process(ScriptEngine::eScriptProcessorLevel)->add_script(args);",
    'auto* p = level; log("http://server"); p = game; p->add_script(args);',
    'auto* p = level; Msg("http://server"); p = game;\np->add_script(args);',
    'auto* p = level; Msg(R"tag(" //)tag"); p = game;\np->add_script(args);',
    "auto* p = level; other -> p->add_script(args);",
    "if (flag) field = level; field->add_script(args);",
    "if (flag) auto* p = level; p->add_script(args);",
    "this -> field = level; field->add_script(args);",
    "auto* p = flag ? game : level; p->add_script(args);",
    "auto* p = level; { CScriptProcess* p(game); p->add_script(args); }",
    "auto* p = level; { auto* p{game}; p->add_script(args); }",
    "auto* p = level; auto& alias = p; alias = game; p->add_script(args);",
    "auto* p = level; CScriptProcess*& q(p); q = game; p->add_script(args);",
])
def test_an_ambiguous_receiver_cannot_hide_a_game_writer(code):
    text = code.replace("game", "engine.script_process(ScriptEngine::eScriptProcessorGame)")
    text = text.replace("level", "engine.script_process(ScriptEngine::eScriptProcessorLevel)")
    assert targets_of_added_scripts(text) == ["?"]


@pytest.mark.parametrize("call", [
    'add_script("host", false, false);', 'this->add_script("map", false, false);',
    '(this->add_script)("host", false, false);', '(add_script)("map", false, false);',
    'auto writer = &CScriptProcess::add_script; (this->*writer)("map", false, false);',
    """int a = 1'000; add_script("host", false, false); int b = 2'000;""",
    """int a = 0xA'B; add_script("map", false, false); int b = 0b1'0;""",
    'this->add_\\\nscript("map", false, false);',
])
def test_an_update_writer_fails_the_source_check(work, call):
    with pytest.raises(AssertionError, match="script_process.cpp"):
        check_script_writers(processor_tree(work, call=call))


def processor_tree(work: Path, call: str = "", replace: tuple[str, str] | None = None) -> Path:
    # Keep both writers and registrations, the processor, its IDs and the registry.
    for name in ("xrGame/console_commands.cpp", "xrGame/game_sv_base.cpp", "xrGame/Level_load.cpp",
                 "xrServerEntities/script_process.cpp", "xrServerEntities/script_engine_space.h",
                 "xrServerEntities/script_engine_inline.h"):
        text = (SRC / name).read_text(encoding="utf-8-sig")
        if name.endswith("/script_process.cpp") and call:
            assert text.count("run_scripts();") == 1
            text = text.replace("run_scripts();", call + "\n\trun_scripts();")
        if name.endswith("/game_sv_base.cpp") and replace:
            old, new = replace
            assert text.count(old) == 1
            text = text.replace(old, new)
        path = work / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return work


@pytest.mark.parametrize("file,old,new", [
    ("script_engine_space.h", "eScriptProcessorGame,", "eScriptProcessorGame = eScriptProcessorLevel,"),
    ("script_engine_inline.h", "CScriptProcessStorage::const_iterator I = m_script_processes.find(process_id);",
     "auto lookup = [this](EScriptProcessors process_id) { return m_script_processes.find(process_id); }; "
     "auto I = lookup(process_id); if (I == m_script_processes.end()) I = lookup(ScriptEngine::eScriptProcessorGame);"),
    ("script_engine_inline.h", "m_script_processes.insert",
     "auto I = m_script_processes.find(process_id); "
     "if (process_id == ScriptEngine::eScriptProcessorGame && I != m_script_processes.end()) "
     'I->second = xr_new<CScriptProcess>("game", "test"); '
     "m_script_processes.insert"),
    ("script_process.cpp", "run_scripts();", 'if (m_name == "game") *this = CScriptProcess("game", "test"); run_scripts();'),
    ("script_process.cpp", "shared_str name, shared_str scripts", "shared_str scripts, shared_str name"),
    ("script_process.cpp", "shared_str scripts) :\n\tm_name(name)\n{",
     'shared_str configured) :\n\tm_name(name)\n{\n\tshared_str scripts = "test";'),
], ids=["same-id", "game-fallback", "registry-write", "replace-process", "swapped", "local-list"])
def test_processor_writer_warnings(work, file, old, new):
    processor_tree(work)
    check_script_writers(work)
    path = work / "xrServerEntities" / file
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1
    path.write_text(text.replace(old, new), encoding="utf-8")
    with pytest.raises(AssertionError, match=file):
        check_script_writers(work)


@pytest.mark.parametrize("argument", ['""', 'l_tpIniFile->r_string(type_name(), "script")'])
def test_game_creation_checks_the_actual_script_list(work, argument):
    before = '"game", ' + argument
    processor_tree(work, replace=(before, '"game", "test"'))
    with pytest.raises(AssertionError, match="game_sv_base.cpp"):
        check_script_writers(work)


@pytest.mark.parametrize("old,new", [
    ('"$game_config$", "script.ltx"', '"$game_config$", "other.ltx"'),
    ("string256 I;", 'scripts = "test"; string256 I;'),
    ("run_scripts();", 'm_scripts_to_run.push_back(CScriptToRun("host", false)); run_scripts();'),
    ("run_scripts();", 'auto& pending = m_scripts_to_run; pending.emplace_back("map", true); run_scripts();'),
    ("run_scripts();", 'm_scripts.push_back(xr_new<CScriptThread>("map", false, false)); run_scripts();'),
])
def test_processor_inputs_cannot_bypass_the_writer_api(work, old, new):
    processor_tree(work)
    path = work / ("xrGame/game_sv_base.cpp" if "script.ltx" in old else "xrServerEntities/script_process.cpp")
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1
    path.write_text(text.replace(old, new), encoding="utf-8")
    with pytest.raises(AssertionError, match=path.name):
        check_script_writers(work)


@pytest.mark.parametrize("use", [
    "m_script_processes.emplace(ScriptEngine::eScriptProcessorGame, p);",
    "auto read = &CScriptEngine::script_process;",
    "auto publish = &CScriptEngine::add_script_process;",
    "auto writer = &CScriptProcess::add_script;",
    "auto* p = ai().script_engine().script_process(id);",
    "ai().script_engine().add_script_process(id, p);",
    "ai().script_engine().script_process(ScriptEngine::eScriptProcessorGame)->update();",
])
def test_unaccounted_processor_uses_in_new_files_fail_the_check(work, use):
    processor_tree(work)
    check_script_writers(work)
    (work / "xrGame/new.cpp").write_text("void f() { " + use + " }", encoding="utf-8")
    with pytest.raises(AssertionError, match="new.cpp"):
        check_script_writers(work)


ENGINE = "ai().script_engine()."
GAME = ENGINE + "script_process(ScriptEngine::eScriptProcessorGame)"
LEVEL = ENGINE + "script_process(ScriptEngine::eScriptProcessorLevel)"
SETTING = 'l_tpIniFile->r_string(type_name(), "script")'


def registration(processor: str, argument: str) -> str:
    return (f"{ENGINE}add_script_process(ScriptEngine::eScriptProcessor{processor}, "
            f'xr_new<CScriptProcess>("{processor.lower()}", {argument}));')


# Consume only complete, reviewed forms. The signatures end at the opening brace so
# their bodies are still scanned. In particular xrTime is unrelated to Lua.
REVIEWED = {
    "xrServerEntities/script_engine_space.h": (
        "enum EScriptProcessors { eScriptProcessorLevel = u32(0), eScriptProcessorGame,",),
    "xrGame/xr_time.h": ("void add_script(xrTime* other) {",),
    "xrGame/level_script.cpp": ('.def("add", &xrTime::add_script)',),
    "xrServerEntities/script_process.h": (
        "void add_script(LPCSTR script_name, bool string, bool reload);",
        "SCRIPT_REGISTRY m_scripts;", "SCRIPTS_TO_RUN m_scripts_to_run;"),
    "xrServerEntities/script_process_inline.h": (
        "const CScriptProcess::SCRIPT_REGISTRY& CScriptProcess::scripts() const { return (m_scripts); }",),
    "xrServerEntities/script_process.cpp": (
        "void CScriptProcess::add_script(LPCSTR script_name, bool do_string, bool reload) { "
        "m_scripts_to_run.push_back(CScriptToRun(script_name, do_string, reload)); }",
        "if (script->active()) m_scripts.push_back(script);",
        "delete_data(m_scripts);", "m_scripts.erase(m_scripts.begin() + _id);",
        "if (!m_scripts[_id]->update())", "xr_delete(m_scripts[_id]);"),
    "xrServerEntities/script_engine.h": (
        "CScriptProcessStorage m_script_processes;",
        "IC CScriptProcess* script_process(const EScriptProcessors& process_id) const;",
        "IC void add_script_process(const EScriptProcessors& process_id, CScriptProcess* script_process);"),
    "xrServerEntities/script_engine_inline.h": (
        "IC void CScriptEngine::add_script_process(const EScriptProcessors& process_id, CScriptProcess* script_process) {",
        "m_script_processes.insert(std::make_pair(process_id, script_process));",
        "CScriptProcess* CScriptEngine::script_process(const EScriptProcessors& process_id) const {",
        "CScriptProcessStorage::const_iterator I = m_script_processes.find(process_id);"),
    "xrServerEntities/script_engine.cpp": ("remove_script_process(m_script_processes.begin()->first);",),
    "xrServerEntities/script_debugger_threads.cpp": (f"CScriptProcess* sp = {GAME}; if (sp) res += FillFrom(sp);",),
    "xrGame/game_sv_base.cpp": (f"CScriptProcess* script_process = {GAME}; if (script_process) script_process->update();",),
}


# The remaining collection accesses can only inspect or remove entries. In particular
# an alias of the pending queue could add work without ever spelling add_script.
READ_OR_REMOVE = re.compile(
    r"\bm_scripts_to_run \. (?:empty \( \)|(?:clear|pop_back) \( \) ;|back \( \) \. m_(?:script_name|do_string|reload) ;)"
    r"|\bm_scripts \. (?:empty|size) \( \)"
    r"|\bm_script_processes \. (?:(?:empty|end) \( \)|find \( process_id \) ;|erase \( I \) ;)")


def consume(code: str, form: str, name: str, scope: str | None = None) -> str:
    """Account for exactly one token sequence in its scope. Keep a barrier between unmatched uses."""
    tokens = " " + source_code(form) + " "
    assert (scope or code).count(tokens) == 1 and code.count(tokens) == 1, (name, form)
    return code.replace(tokens, " ; ", 1)


def check_script_writers(src: Path) -> None:
    # A new Game writer would make update run Lua beside the collector. Start with
    # every identifier, even in a file without a call. Unknown uses fail closed.
    ids = "xrServerEntities/script_engine_space.h"
    assert (src / ids).is_file(), ids
    makers, writers = [], []
    for path in sorted(src.rglob("*")):
        if path.suffix.lower() not in (".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".hxx", ".inl", ".inc"):
            continue
        if "3rd party" in path.parts:
            continue
        name = path.relative_to(src).as_posix()
        text = path.read_text(encoding="utf-8-sig", errors="replace").replace("\\\n", "")
        if name != ids and not USES.search(text) and not STORAGE.search(text):
            continue
        code = " " + source_code(text) + " "
        if name == "xrGame/game_sv_base.cpp":
            create = definition(code, source_code("void game_sv_GameState::Create(shared_str& options)"))
            branch = ('FS.update_path(S, "$game_config$", "script.ltx"); '
                      'CInifile* l_tpIniFile = xr_new<CInifile>(S); R_ASSERT(l_tpIniFile); '
                      f"if (l_tpIniFile->section_exist(type_name())) if ({SETTING}) "
                      + registration("Game", SETTING) + " else " + registration("Game", '""'))
            code = consume(code, branch, name, create)
            makers.append(name)
        if name == "xrGame/Level_load.cpp":
            for argument in ('pLevel->r_string("level_scripts", "script")', '""'):
                code = consume(code, registration("Level", argument), name)
        if name == "xrServerEntities/script_process.cpp":
            constructor = definition(code, source_code("CScriptProcess::CScriptProcess("))
            signature = "CScriptProcess::CScriptProcess(shared_str name, shared_str scripts)"
            assert constructor.startswith(source_code(signature)), name
            assert "* this =" not in code, name
            loop = ("for (u32 i = 0, n = _GetItemCount(*scripts); i < n; ++i) "
                    "add_script(_GetItem(*scripts, i, I), false, false);")
            code = consume(code, loop, name, constructor)
            assert re.findall(r"\bscripts\b", constructor.replace(source_code(loop), "")) == ["scripts"], name
        for form in REVIEWED.get(name, ()):
            code = consume(code, form, name)
        if name == "xrServerEntities/script_engine_inline.h":
            # The one reviewed lookup above uses a const iterator.
            assert "m_script_processes . find" not in code, name
        unexplained = STORAGE.findall(READ_OR_REMOVE.sub(" ; ", code))
        if name == "xrCoop/coop_routes.h":  # unrelated domain map keyed by script name
            unexplained = [field for field in unexplained if field != "m_scripts"]
        assert not unexplained, (name, unexplained)
        # Only a direct Level lookup may remain. Do not mask add_script occurrences:
        # every one must also have a provable Level receiver, including inside arguments.
        remaining = code.replace(" " + source_code(LEVEL) + " ", " ; ")
        unknown = [m[0] for m in USES.finditer(remaining) if m[0] != "add_script"]
        assert not unknown, (name, unknown)
        targets = targets_of_added_scripts(code)
        assert len(targets) == len(USES.findall(remaining)), name
        writers += [(name, target) for target in targets]
    assert makers == ["xrGame/game_sv_base.cpp"], makers
    assert writers and all(target == "eScriptProcessorLevel" for _, target in writers), writers


def test_only_the_game_settings_give_the_game_processor_its_scripts():
    check_script_writers(SRC)
