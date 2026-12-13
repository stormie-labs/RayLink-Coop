"""tools/check_static.py, the engine C++ family (tools/static_rules/cpp.py): the catch / pass sets of the C++ parts of
S2 and S3 and of S12-S14, S20-S23, S26, S31, S34-S36 on the fixture trees of tests/tools/fixtures/static.

A catch case checks every finding with its line and its kind (refuse, frozen, ceiling); a pass case finds nothing; a
ceiling case freezes today's rows as the run that lands the rule does, then one more hit fails and one fewer passes.
The stock parts (S2 and S21 in our added lines, S26) run on a real git repository made in the work folder.
Run: python -m pytest tests\\tools\\test_static_cpp.py -q
"""
from __future__ import annotations

from pathlib import Path
from typing import Optional

import pytest

import check_static
from gate_support import commit, init, write
from static_rules import RULES, Hit
from static_support import freeze, make, run, scan_hits, violations

CPP_RULES = ("S2", "S3", "S12", "S13", "S14", "S20", "S21", "S22", "S23", "S26", "S31", "S34", "S35", "S36")
STORY = "engine/src/xrGame/coop/coop_story.cpp"
VARIANTS = "engine/src/xrGame/coop/coop_story_variants.cpp"
LEVEL = "engine/src/xrGame/Level.cpp"
S2_WHY = "a copy of a registered helper or constant: take it from its owner (CPP-1, LUA-1 registries; OWN-10)"
S3_WHY = ("an empty wrapper adds a call and hides the callee: call the target, or say why on the line above (late "
          "binding:, public API:, facade:; test seam: in C++ only) (OWN-11)")


def engine_hits(root: Path, rule_id: str, fork_base: Optional[str] = None) -> list[Hit]:
    """The hits of one rule in the engine files (S2 and S3 also have a Lua part)."""
    return [h for h in scan_hits(root, rule_id, fork_base) if h.path.startswith("engine/")]


def found(root: Path, rule_id: str, fork_base: Optional[str] = None) -> list[tuple[str, int, str]]:
    """(path, line, kind) of every engine hit, sorted."""
    return sorted((h.path, h.line, check_static.kind_of(h)) for h in engine_hits(root, rule_id, fork_base))


def failing(root: Path, capsys: pytest.CaptureFixture[str], rule_id: str, *extra: str) -> list[tuple[str, int, str]]:
    code, out = run(root, capsys, "--rules", rule_id, *extra)
    found_lines = violations(out)
    assert (code == 1) == bool(found_lines), out
    return found_lines


# ---- the registry -------------------------------------------------------------------------------------------------

def test_shared_ids_keep_the_text_of_both_families():
    assert RULES["S2"].why == S2_WHY
    assert RULES["S2"].kind == "ceiling"
    assert RULES["S3"].why == S3_WHY
    assert RULES["S3"].kind == "frozen"


def test_the_base_tree_is_clean_under_the_engine_rules(work):
    root = make(work)
    for rule_id in CPP_RULES:
        assert found(root, rule_id) == [], rule_id


# ---- copies of registered helpers ---------------------------------------------------------------------------------

def variants(owned: str) -> list[tuple[str, int, str]]:
    """The findings of coop_story_variants.cpp: kNoId spellings (refused: the base tree has coop_ids.h; one finding
    for the two lines from line 9), log budgets and object_here bodies in other shapes (`owned`: their kind), now_ms
    wrappers in other spellings."""
    return ([(VARIANTS, n, "refuse") for n in (7, 8, 9, 11)] + [(VARIANTS, n, owned) for n in range(13, 21)]
            + [(VARIANTS, n, owned) for n in (22, 30, 42, 54)] + [(VARIANTS, 62, "frozen"), (VARIANTS, 63, "frozen")])


def test_helper_copies_are_found_and_kinded_while_their_owners_are_absent(work, capsys):
    root = make(work, "s2_cpp_catch")
    assert found(root, "S2") == [
        (STORY, 7, "refuse"),    # kNoId: xrCoop/coop_ids.h is in the tree
        (STORY, 9, "frozen"),    # return mgr().now_ms();
        (STORY, 11, "ceiling"),  # a bare 0xffff
        (STORY, 15, "ceiling"),  # FNV basis, no coop_hash.h in this tree
        (STORY, 17, "ceiling"),  # FNV prime
        (STORY, 21, "ceiling"),  # the body of object_here, no coop_world.cpp in this tree
        (STORY, 30, "ceiling"),  # the log budget, no LogBudget in this tree
    ] + variants("ceiling")
    story = [hit for hit in failing(root, capsys, "S2") if hit[0] == STORY]
    assert sorted(story) == [(STORY, n, "S2") for n in (7, 9, 11, 15, 17, 21, 30)]


def test_constant_copies_are_refused_and_function_copies_frozen_once_their_owners_exist(work):
    root = make(work, "s2_cpp_owners", "s2_cpp_catch")
    assert found(root, "S2") == [
        (STORY, 7, "refuse"), (STORY, 9, "frozen"), (STORY, 11, "ceiling"), (STORY, 15, "refuse"),
        (STORY, 17, "refuse"), (STORY, 21, "frozen"), (STORY, 30, "frozen"),
    ] + variants("frozen")


def test_function_copies_name_the_owners_call(work):
    notes = {h.line: h.note for h in engine_hits(make(work, "s2_cpp_owners", "s2_cpp_catch"), "S2")
             if h.path == STORY}
    assert "smart_cast<T*>(world::object_here(id))" in notes[21]
    assert "lua_errors::line_allowed(n, burst)" in notes[30]


def test_a_no_id_copy_is_a_ceiling_while_its_owner_is_absent(work):
    root = make(work, "s2_cpp_catch")
    (root / "engine/src/xrCoop/coop_ids.h").unlink()
    assert (STORY, 7, "ceiling") in found(root, "S2")


def test_our_files_outside_the_coop_folders_are_read(work):
    clock = "engine/src/xrEngine/coop_clock.cpp"
    root = make(work, files={clock: "#include \"stdafx.h\"\n\nconstexpr u16 kNoId = 0xffff;\n"})
    assert found(root, "S2") == [(clock, 3, "refuse")]


def test_a_now_ms_wrapper_with_qualifiers_before_its_brace_is_found_alone_in_its_file(work):
    clock = "engine/src/xrGame/coop/coop_clock.cpp"
    root = make(work, files={clock: "#include \"stdafx.h\"\n\ninline u64 clock_now() noexcept "
                                    "{ return mgr().now_ms(); }\n"})
    assert found(root, "S2") == [(clock, 3, "frozen")]


def test_owners_aliases_masks_and_shared_calls_pass(work, capsys):
    root = make(work, "s2_cpp_owners", "s2_cpp_pass")
    assert found(root, "S2") == []
    assert failing(root, capsys, "S2") == []


def test_one_more_bare_sentinel_fails_one_fewer_passes(work, capsys):
    root = make(work, "s2_cpp_catch")
    (root / VARIANTS).unlink()
    story = (root / STORY).read_text(encoding="utf-8")
    write(root, STORY, story.replace("constexpr u16 kNoId = 0xffff;", "using coop::kNoId;"))
    assert freeze(root, "S2") == 6
    assert failing(root, capsys, "S2") == []
    write(root, STORY, story.replace("constexpr u16 kNoId = 0xffff;", "using coop::kNoId;")
          .replace("return id == 0xffff;", "return id == 0xffff || id == 0xffff;"))
    assert failing(root, capsys, "S2") == [(STORY, 11, "S2"), (STORY, 11, "S2")]
    write(root, STORY, story.replace("constexpr u16 kNoId = 0xffff;", "using coop::kNoId;")
          .replace("return id == 0xffff;", "return id == kNoId;"))
    assert failing(root, capsys, "S2") == []


# ---- empty wrappers -----------------------------------------------------------------------------------------------

IDS = "engine/src/xrGame/coop/coop_join_ids.cpp"
S3_LINES = (8, 10, 12, 18, 20, 22, 24, 26)  # a call, a parameter, two lines, a free comment, two chains, two voids


def test_empty_cpp_wrappers_are_found(work, capsys):
    root = make(work, "s3_cpp_catch")
    assert found(root, "S3") == [(IDS, n, "frozen") for n in S3_LINES]
    assert sorted(failing(root, capsys, "S3")) == [(IDS, n, "S3") for n in S3_LINES]


def test_reasoned_and_working_cpp_wrappers_pass(work):
    assert found(make(work, "s3_cpp_pass"), "S3") == []


def test_a_frozen_wrapper_row_only_goes_down(work, capsys):
    root = make(work, "s3_cpp_catch")
    assert freeze(root, "S3") == len(S3_LINES)
    assert failing(root, capsys, "S3") == []
    text = (root / IDS).read_text(encoding="utf-8")
    write(root, IDS, text.replace("u16 same_id(u16 id) { return id; }", "u16 same_id(u16 id) { return id; }\n"
                                  "u16 local_id(u16 id) { return join::to_local(id); }"))
    assert failing(root, capsys, "S3") == [(IDS, 11, "S3")]


# ---- C++ form -----------------------------------------------------------------------------------------------------

FX = "engine/src/xrGame/coop/coop_fx.cpp"


def test_cpp_form_findings(work, capsys):
    root = make(work, "s12_catch")
    assert found(root, "S12") == [
        ("engine/src/xrCoop/coop_spelling.h", 0, "ceiling"),     # std::uint16_t, unsigned, std::uint32_t
        (LEVEL, 5, "refuse"),                                    # a stock file held as bytes
        (FX, 7, "refuse"), (FX, 12, "refuse"), (FX, 16, "refuse"),  # an unbraced if, else and for
        ("engine/src/xrGame/coop/coop_manager.cpp", 3, "refuse"),  # the byte 0xA7
    ]
    spelling = [h for h in engine_hits(root, "S12") if h.line == 0]
    assert [(h.code, h.weight) for h in spelling] == [("@int_names", 3)]
    assert (LEVEL, 5, "S12") in failing(root, capsys, "S12")


def test_braced_profile_preprocessor_arms_and_local_integer_names_pass(work):
    assert found(make(work, "s12_pass"), "S12") == []


def test_one_more_integer_spelling_fails(work, capsys):
    root = make(work, "s12_catch")
    for rel in (FX, "engine/src/xrGame/coop/coop_manager.cpp"):
        (root / rel).unlink()
    write(root, LEVEL, STOCK_BASE)
    assert freeze(root, "S12") == 1
    assert failing(root, capsys, "S12") == []
    header = root / "engine/src/xrCoop/coop_spelling.h"
    write(root, "engine/src/xrCoop/coop_spelling.h",
          header.read_text(encoding="utf-8").replace("unsigned count;", "unsigned count;\n\tstd::uint8_t kind;"))
    assert failing(root, capsys, "S12") == [("engine/src/xrCoop/coop_spelling.h", 0, "S12")]


# ---- the C++ -> Lua bridge ----------------------------------------------------------------------------------------

SCRIPT = "engine/src/xrGame/coop/coop_script.cpp"
S13_LINES = (7, 13, 19, 21, 26, 28)  # a traceback handler, lua_call, loadbuffer, pcall, loadstring, dostring


def test_raw_lua_calls_and_traceback_copies_are_found(work):
    assert found(make(work, "s13_catch"), "S13") == [(SCRIPT, n, "ceiling") for n in S13_LINES]


def test_the_shared_bridge_and_its_owner_pass(work):
    assert found(make(work, "s13_pass"), "S13") == []


def test_one_more_raw_lua_call_fails(work, capsys):
    root = make(work, "s13_catch")
    assert freeze(root, "S13") == len(S13_LINES)
    assert failing(root, capsys, "S13") == []
    text = (root / SCRIPT).read_text(encoding="utf-8")
    write(root, SCRIPT, text.replace("\treturn lua_pcall(L, 0, 0, 0) == 0;",
                                     "\tif (lua_pcall(L, 0, 0, 0) != 0)\n\t\treturn false;\n"
                                     "\treturn lua_pcall(L, 0, 0, 0) == 0;"))
    assert (SCRIPT, 21, "S13") in failing(root, capsys, "S13")


# ---- profiler zones -----------------------------------------------------------------------------------------------

def test_a_dynamic_profiler_zone_is_refused(work, capsys):
    root = make(work, "s14_catch")
    assert found(root, "S14") == [("engine/src/xrGame/coop/coop_frame.cpp", 7, "refuse")]
    assert failing(root, capsys, "S14") == [("engine/src/xrGame/coop/coop_frame.cpp", 7, "S14")]


def test_a_static_zone_the_macro_owner_and_comments_pass(work):
    assert found(make(work, "s14_pass"), "S14") == []


# ---- player text in HUD calls -------------------------------------------------------------------------------------

def test_raw_player_text_in_hud_calls_is_found(work):
    hud = "engine/src/xrGame/coop/coop_survival_hud.cpp"
    assert found(make(work, "s20_catch"), "S20") == [(hud, 9, "ceiling"), (hud, 11, "ceiling")]


def test_translated_fallbacks_single_words_and_log_lines_pass(work):
    assert found(make(work, "s20_pass"), "S20") == []


# ---- test console commands ----------------------------------------------------------------------------------------

SURVIVAL = "engine/src/xrGame/coop/coop_survival.cpp"


def test_test_console_commands_outside_debug_are_found(work):
    assert found(make(work, "s21_catch"), "S21") == [(SURVIVAL, 25, "frozen"), (SURVIVAL, 26, "frozen")]


def test_test_console_commands_under_debug_pass(work):
    assert found(make(work, "s21_pass"), "S21") == []


# ---- foreign declarations in a .cpp -------------------------------------------------------------------------------

def test_foreign_coop_declarations_in_a_cpp_are_found(work):
    script = "engine/src/xrGame/alife_simulator_script.cpp"
    assert found(make(work, "s22_catch"), "S22") == [
        (script, 8, "ceiling"),   # a coop function another file defines
        (script, 9, "ceiling"),   # the same with an attribute
        (script, 13, "ceiling"),  # an extern of our global
        (script, 17, "ceiling"),  # an extern inside a function
        ("engine/src/xrGame/coop/coop_console.cpp", 8, "ceiling"),  # a layer's layer() outside the mode slot
    ]


def test_a_foreign_declaration_is_told_to_move_to_its_owners_header(work):
    notes = {h.line: h.note for h in engine_hits(make(work, "s22_catch"), "S22")
             if h.path == "engine/src/xrGame/alife_simulator_script.cpp"}
    assert all("declare it in its owner's header" in note for note in notes.values()), notes


def test_the_owner_header_the_owners_own_declaration_and_the_mode_slot_pass(work):
    assert found(make(work, "s22_pass"), "S22") == []


# ---- per-file ceilings: peer lists, object walks, "do I decide here" ----------------------------------------------

PER_FILE = {
    "S23": ("for (const PeerInfo& p : mgr().session().peers())", "peers"),
    "S35": ("for (u32 i = 0, n = Level().Objects.o_count(); i < n; ++i)", "o_count"),
    "S36": ("if (mode().decides_world() || mode().leads_level())", "decides_here"),
}
WALKS = "engine/src/xrGame/coop/coop_walks.cpp"


def per_file_source(rule_id: str, n: int) -> str:
    statement, _ = PER_FILE[rule_id]
    body = "".join(f"\t{statement}\n\t\tstep({i});\n" for i in range(n))
    return ("#include \"stdafx.h\"\n\nnamespace coop\n{\n"
            f"// {statement} in a comment\nconst char* kText = \"{statement}\";\n"
            f"void walk()\n{{\n{body}}}\n}}\n")


@pytest.mark.parametrize("rule_id", sorted(PER_FILE))
def test_a_per_file_ceiling_counts_code_only_and_only_goes_down(work, capsys, rule_id):
    root = make(work, files={WALKS: per_file_source(rule_id, 2)})
    hits = engine_hits(root, rule_id)
    assert [(h.path, h.code, h.weight) for h in hits] == [(WALKS, "@" + PER_FILE[rule_id][1], 2)]
    assert freeze(root, rule_id) == 1
    assert failing(root, capsys, rule_id) == []
    write(root, WALKS, per_file_source(rule_id, 3))
    assert failing(root, capsys, rule_id) == [(WALKS, 0, rule_id)]
    write(root, WALKS, per_file_source(rule_id, 1))
    code, out = run(root, capsys, "--rules", rule_id)
    assert code == 0, out
    assert "stale allow entry (allowed 2, found 1)" in out


@pytest.mark.parametrize("rule_id, rel, name, weight", [
    ("S35", "engine/src/xrGame/coop/coop_objects.cpp", "o_count", 4),     # g_pGameLevel and two aliases
    ("S36", "engine/src/xrGame/coop/coop_ai.cpp", "decides_here", 6),     # De Morgan both ways, reversed, coop::
])
def test_other_spellings_of_a_counted_question_are_counted(work, rule_id, rel, name, weight):
    overlay = rule_id.lower()
    assert [(h.path, h.code, h.weight) for h in engine_hits(make(work, overlay + "_catch"), rule_id)] == [
        (rel, "@" + name, weight)]
    assert found(make(work / "pass", overlay + "_pass"), rule_id) == []


def test_decides_here_copies_are_refused_for_new_once_the_mode_answers_it(work):
    root = make(work, files={WALKS: per_file_source("S36", 1)})
    assert found(root, "S36") == [(WALKS, 0, "ceiling")]
    write(root, "engine/src/xrCoop/coop_mode.h",
          "#pragma once\n\nnamespace coop\n{\nstruct Mode\n{\n"
          "\tbool decides_here() const { return decides_world() || leads_level(); }\n};\n}\n")
    assert found(root, "S36") == [(WALKS, 0, "frozen")]


# ---- an include twice ---------------------------------------------------------------------------------------------

def test_an_include_twice_is_refused_in_ours_and_frozen_in_stock(work, capsys):
    root = make(work, "s31_catch")
    assert found(root, "S31") == [(LEVEL, 3, "frozen"), ("engine/src/xrGame/coop/coop_objects.cpp", 4, "refuse")]
    assert ("engine/src/xrGame/coop/coop_objects.cpp", 4, "S31") in failing(root, capsys, "S31")


def test_exclusive_branches_and_macro_driven_re_includes_pass(work):
    assert found(make(work, "s31_pass"), "S31") == []


# ---- process state in pure headers --------------------------------------------------------------------------------

def test_process_state_in_a_pure_header_is_found(work):
    stamp, gate = "engine/src/xrCoop/coop_mode_stamp.h", "engine/src/xrCoop/coop_writer_gate.h"
    assert found(make(work, "s34_catch"), "S34") == [
        (stamp, 10, "ceiling"),  # a static inline member
        (stamp, 11, "ceiling"),  # a static std::atomic member
        (stamp, 14, "ceiling"),  # an inline variable of the namespace
        (stamp, 15, "ceiling"),  # an inline std::atomic of the namespace
        (stamp, 16, "ceiling"),  # a static variable of the namespace
        (stamp, 17, "ceiling"),  # a thread_local variable
        (stamp, 19, "ceiling"),  # const pointee, writable pointer
        (stamp, 22, "ceiling"),  # the head of a thread-local stack
        (gate, 11, "ceiling"), (gate, 15, "ceiling"), (gate, 19, "ceiling"),
    ]


def test_constants_functions_and_state_in_game_sources_pass(work):
    assert found(make(work, "s34_pass"), "S34") == []


# ---- the stock parts: our added lines against the fork base -------------------------------------------------------

STOCK_BASE = ("#include \"stdafx.h\"\n\nvoid CLevel::OnFrame()\n{\n\tif (m_id == 0xffff)\n\t\treturn;\n"
              "\tframe_world();\n}\n")


def fork(root: Path, level: str = STOCK_BASE) -> str:
    """engine/ of the tree as a git repository whose one commit is the fork base (Level.cpp as given); the commit."""
    engine = root / "engine"
    write(root, LEVEL, level)
    init(engine)
    return commit(engine, "fork base")


def test_stock_additions_are_counted_per_file_and_only_go_down(work, capsys):
    root = make(work)
    base = fork(root)
    write(root, LEVEL, STOCK_BASE.replace("\tframe_world();\n",
                                          "\tframe_world();\n\tcoop::frame();\n\tcoop::after();\n"))
    hits = engine_hits(root, "S26", base)
    assert [(h.path, h.code, h.weight) for h in hits] == [(LEVEL, "@added", 2)]
    assert freeze(root, "S26", base) == 1
    assert failing(root, capsys, "S26", "--fork-base", base) == []
    write(root, LEVEL, STOCK_BASE.replace("\tframe_world();\n",
                                          "\tframe_world();\n\tcoop::frame();\n\tcoop::after();\n\tcoop::more();\n"))
    assert failing(root, capsys, "S26", "--fork-base", base) == [(LEVEL, 0, "S26")]


def test_a_stock_row_under_a_wrong_fork_base_is_an_input_error(work, capsys):
    root = make(work)
    base = fork(root)
    write(root, LEVEL, STOCK_BASE.replace("\tframe_world();\n", "\tframe_world();\n\tcoop::frame();\n"))
    assert freeze(root, "S26", base) == 1
    assert failing(root, capsys, "S26", "--fork-base", base) == []
    code, out = run(root, capsys, "--rules", "S26", "--fork-base", "0123abcd")
    assert code == 2, out  # not 0: a silent skip would pass the frozen row as stale


def test_without_git_the_stock_count_is_silent(work):
    root = make(work)
    assert engine_hits(root, "S26") == []


def test_helper_copies_in_stock_are_read_from_our_added_lines_only(work):
    root = make(work)
    base = fork(root)
    write(root, LEVEL, STOCK_BASE.replace("void CLevel", "constexpr u16 kNoId = 0xffff;\nvoid CLevel")
          + "u64 CLevel::coop_now() noexcept { return coop::mgr().now_ms(); }\n")
    assert found(root, "S2", base) == [(LEVEL, 3, "refuse"), (LEVEL, 10, "frozen")]


STOCK_CONSOLE = STOCK_BASE + "\nvoid register_level_console()\n{\n\tCMD1(CCC_CoopHurtMe, \"coop_hurt_me\");\n}\n"


def test_test_commands_registered_in_stock_are_read_from_our_added_lines_only(work):
    root = make(work, "s21_catch")
    base = fork(root, STOCK_CONSOLE)
    write(root, LEVEL, STOCK_CONSOLE.replace(
        "\tCMD1(CCC_CoopHurtMe, \"coop_hurt_me\");\n",
        "\tCMD1(CCC_CoopHurtMe, \"coop_hurt_me\");\n\tCMD1(CCC_CoopWoundMe, \"coop_wound_me\");\n"
        "#ifdef DEBUG\n\tCMD1(CCC_CoopHurtMe, \"coop_hurt_debug\");\n#endif\n"))
    assert found(root, "S21", base) == [(LEVEL, 13, "frozen"), (SURVIVAL, 25, "frozen"), (SURVIVAL, 26, "frozen")]
