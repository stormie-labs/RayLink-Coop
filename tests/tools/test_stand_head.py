"""Deploying and checking HEAD's files, profiles, manifests and links on synthetic stands."""
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import check_gates as gates
from conftest import ROOT
from gate_support import (
    MOD_ITEMS, MOD_USER, STAND,
    add_manifest, commit, mod_copy, mod_link, sh,
    stand_head, untouched, values, write,
)


def test_stand_head_deploys_heads_gamedata_and_prints_the_digests(work, scenario_repo):
    # B13: the stand runs HEAD's gamedata: Core and GAMMA always, the Engine layer where no mod overrides it
    root, stand = scenario_repo
    done = stand_head(root, "deploy", "--stand", str(stand), "--backup", str(work / "backup"))
    assert done.returncode == 0, done.stdout + done.stderr
    got = values(done.stdout)
    assert got["gamedata_sha256"] == gates.gamedata_digest(root, root / "engine", "HEAD", "HEAD")
    assert got["scenarios_sha256"] == gates.scenarios_digest(root, "HEAD")
    assert got["mod_head"] == sh(root, "rev-parse", "HEAD") and got["engine_head"] == sh(root / "engine", "rev-parse", "HEAD")
    read = lambda rel: (stand / rel).read_text(encoding="utf-8")  # noqa: E731
    assert read("gamedata/scripts/coop_items.script") == "function pick() return 1 end\n"
    assert read("gamedata/scripts/coop_menu_theme.script") == "function apply() end\n"         # GAMMA layer on top
    assert read("gamedata/configs/mod_by_engine.ltx") == "[engine]\n"                          # Engine layer, its file
    assert read("gamedata/configs/mod_by_a_mod.ltx") == "[a mod overrides it]\n"               # the mod still wins
    assert read("gamedata/scripts/axr_main.script") == "function on_game_start() end\n"        # new engine file
    assert read("gamedata/configs/axr_options.ltx") == "[the player's]\n"                      # never deployed
    assert not (stand / "gamedata/scripts/coop_local.script").exists()                         # not in HEAD
    assert (work / "backup" / "gamedata/scripts/coop_items.script").read_text(encoding="utf-8") == "function pick() return 0 end\n"
    check = stand_head(root, "check", "--stand", str(stand))
    assert check.returncode == 0 and values(check.stdout)["gamedata_sha256"] == got["gamedata_sha256"], check.stdout
    write(stand, "gamedata/scripts/coop_items.script", "function pick() return 2 end\n")  # changed during the run
    check = stand_head(root, "check", "--stand", str(stand))
    assert check.returncode == 1 and "coop_items.script" in check.stdout, check.stdout


@pytest.mark.parametrize(("rel", "text"), [
    ("gamedata/scripts/coop_items.script", "function pick() return 5 end\n"),   # a product change
    ("gamedata/scripts/coop_new.script", "x = 1\n"),                            # an untracked product file
    ("tools/stand/coop_zz_probe.script", "-- relaxed\n"),                       # a scenario file not at HEAD
    ("engine/gamedata/scripts/axr_main.script", "-- engine change\n"),
])
def test_stand_head_refuses_a_dirty_tree(work, scenario_repo, rel, text):
    # B13: the runner refuses to start while the working tree has product (or scenario) changes
    root, stand = scenario_repo
    write(root, rel, text)
    done = stand_head(root, "deploy", "--stand", str(stand), "--backup", str(work / "backup"))
    assert done.returncode == 1 and "refused" in done.stdout and rel.split("/")[-1] in done.stdout, done.stdout
    assert (stand / "gamedata/scripts/coop_items.script").read_text(encoding="utf-8") == "function pick() return 0 end\n"


def test_stand_head_moves_leftovers_of_our_layers_and_check_names_them(work, scenario_repo):
    root, stand = scenario_repo
    backup = work / "backup"
    add_manifest(stand, {"rel": "gamedata/scripts/coop_compat_old.script",
                         "source": "dev-1\\Anomaly Coop - Core/gamedata\\scripts\\coop_compat_old.script"},
                 {"rel": "gamedata/scripts/some_mod.script", "source": "mo2\\mods\\7- A mod\\gamedata\\scripts\\some_mod.script"})
    write(stand, "gamedata/scripts/coop_compat_old.script", "-- our Core layer of dev-1, gone from HEAD\n")
    write(stand, "gamedata/scripts/coop_handmade.script", "-- copied by hand, no manifest names it\n")
    write(stand, "gamedata/scripts/coop_zz_stale.script", "-- a probe no scenario has\n")
    write(stand, "gamedata/scripts/some_mod.script", "-- a GAMMA mod's own script\n")
    shutil.copy2(STAND / "coop_zz_squads.script", stand / "gamedata/scripts/coop_zz_squads.script")  # HEAD's probe
    done = stand_head(root, "deploy", "--stand", str(stand), "--backup", str(backup))
    assert done.returncode == 0, done.stdout + done.stderr
    got = values(done.stdout)
    assert got["removed"] == "3" and got["stand_extra"] == "0", done.stdout
    for name in ("coop_compat_old.script", "coop_handmade.script", "coop_zz_stale.script"):
        assert not (stand / "gamedata/scripts" / name).exists() and (backup / "removed/gamedata/scripts" / name).is_file()
    assert (stand / "gamedata/scripts/some_mod.script").is_file()
    assert (stand / "gamedata/scripts/coop_zz_squads.script").is_file()
    check = stand_head(root, "check", "--stand", str(stand), "--backup", str(backup))
    assert check.returncode == 0, check.stdout
    # a leftover that comes back: check names it and removes nothing
    write(stand, "gamedata/scripts/coop_compat_old.script", "-- back again\n")
    check = stand_head(root, "check", "--stand", str(stand), "--backup", str(backup))
    assert check.returncode == 1 and "coop_compat_old.script" in check.stdout and "HEAD does not have" in check.stdout
    assert (stand / "gamedata/scripts/coop_compat_old.script").is_file()


def test_stand_head_keeps_a_coop_script_a_mod_ships_names_it_and_binds_its_bytes(work, scenario_repo):
    # A third-party file may use our prefix. The manifest determines its source layer.
    root, stand = scenario_repo
    add_manifest(stand, {"rel": "gamedata/scripts/coop_compat_alq.script",
                         "source": "mo2\\mods\\A mod\\gamedata\\scripts\\coop_compat_alq.script"})
    write(stand, "gamedata/scripts/coop_compat_alq.script", "-- a mod's co-op script\n")
    done = stand_head(root, "deploy", "--stand", str(stand), "--backup", str(work / "backup"))
    assert done.returncode == 0, done.stdout
    got = values(done.stdout)
    assert got["stand_foreign"] == "gamedata/scripts/coop_compat_alq.script" and got["stand_extra"] == "0", done.stdout
    assert "kept gamedata/scripts/coop_compat_alq.script: a GAMMA mod ships it" in done.stdout
    assert (stand / "gamedata/scripts/coop_compat_alq.script").is_file()
    assert got["stand_fingerprint"] == gates.stand_fingerprint(stand)
    write(stand, "gamedata/scripts/coop_compat_alq.script", "-- edited on the stand\n")
    assert gates.stand_fingerprint(stand) != got["stand_fingerprint"]


def test_stand_head_profile_writes_the_mode_cvars_from_head(work, scenario_repo):
    root, stand = scenario_repo
    write(stand, "appdata_t/user.ltx", "bind jump kSPACE\r\ncoop_world_server 1\r\ncoop_split_levels 1\r\n"
                                       "coop_nick tester\r\ncoop_mapserver_linger 5\r\n")
    write(stand, "appdata_other/user.ltx", "coop_world_server 1\n")  # a folder the template does not name
    done = stand_head(root, "profile", "--stand", str(stand), "--backup", str(work / "backup"))
    assert done.returncode == 0, done.stdout
    text = (stand / "appdata_t/user.ltx").read_bytes()
    # S2 removed coop_world_server, coop_split_levels, coop_story_together and coop_soft_host_move from the engine: a
    # profile line of theirs goes, and the template writes none
    assert b"coop_world_server" not in text and b"coop_split_levels" not in text, text
    assert b"coop_max_map_servers 6\r\n" in text and b"coop_mapserver_linger 600\r\n" in text and b"linger 5" not in text
    assert text.startswith(b"bind jump kSPACE\r\n") and b"coop_nick tester\r\n" in text
    assert (stand / "appdata_other/user.ltx").read_text(encoding="utf-8") == "coop_world_server 1\n"
    assert (work / "backup/profiles/appdata_t/user.ltx").read_bytes().count(b"coop_world_server 1") == 1
    assert values(done.stdout)["profile_sha256"] == gates.profile_digest(root, "HEAD")
    again = stand_head(root, "profile", "--stand", str(stand), "--backup", str(work / "backup"))
    assert again.returncode == 0 and (stand / "appdata_t/user.ltx").read_bytes() == text


def test_stand_head_profile_removes_the_srv_names_the_engine_saves(work, scenario_repo):
    # review A-REV-E-1 finding 7 (FIX-AREV1): the engine saves the map-server settings under their srv_* names only
    # (coop_srv_console.cpp CCC_SrvOldName); a profile line of those names comes from an earlier run and goes too, so the
    # template's lines are the profile's only mode lines
    root, stand = scenario_repo
    write(stand, "appdata_t/user.ltx", "bind jump kSPACE\r\nsrv_max_map_servers 2\r\nsrv_map_servers_rev 0\r\n"
                                       "srv_mapserver_linger 5\r\ncoop_nick tester\r\n")
    done = stand_head(root, "profile", "--stand", str(stand), "--backup", str(work / "backup"))
    assert done.returncode == 0, done.stdout
    text = (stand / "appdata_t/user.ltx").read_bytes()
    assert b"srv_max_map_servers" not in text and b"srv_map_servers_rev" not in text and b"srv_mapserver_" not in text, text
    assert b"coop_max_map_servers 6\r\n" in text and b"coop_mapserver_linger 600\r\n" in text, text
    assert text.startswith(b"bind jump kSPACE\r\n") and b"coop_nick tester\r\n" in text, text


def test_the_checkers_the_runner_imports_are_part_of_the_stand_digest(work, scenario_repo):
    # S3: stand_head imports check_gates.py and check_layers.py (the dirty check, the digests)
    assert {"tools/check_gates.py", "tools/check_layers.py"} <= set(gates.SCENARIO_PATHS)
    root, stand = scenario_repo
    path = root / "tools" / "check_layers.py"
    path.write_text(path.read_text(encoding="utf-8") + "\n# relaxed\n", encoding="utf-8", newline="\n")
    done = stand_head(root, "deploy", "--stand", str(stand), "--backup", str(work / "backup"))
    assert done.returncode == 1 and "check_layers.py" in done.stdout, done.stdout


def test_stand_profile_template_names_only_mode_cvars():
    text = (STAND / "stand_profile.ltx").read_text(encoding="utf-8")
    rows = [l.split(";", 1)[0].strip() for l in text.splitlines()]
    rows = [r for r in rows if r]
    assert rows[0] == "[appdata_t]" and "[appdata_server]" in rows
    for row in rows:
        # the mode cvars the engine still has after S2 (docs/plans/2026-11-18-two-modes.md: coop_split_levels,
        # coop_world_server, coop_story_together and coop_soft_host_move are gone; an unknown cvar in user.ltx is noise)
        assert row.startswith("[") or re.match(r"coop_(max_map_servers|map_servers_rev|mapserver_\w+) ", row), row


def test_stand_head_profile_refuses_a_cvar_s2_removed(work, scenario_repo):
    root, stand = scenario_repo
    template = root / "tools" / "stand" / "stand_profile.ltx"
    template.write_text(template.read_text(encoding="utf-8") + "[appdata_ms2]\ncoop_story_together 1\n", encoding="utf-8",
                        newline="\n")
    write(stand, "appdata_t/user.ltx", "coop_nick tester\n")
    done = stand_head(root, "profile", "--stand", str(stand), "--backup", str(work / "backup"))
    assert done.returncode == 1 and "coop_story_together" in done.stdout and "S2" in done.stdout, done.stdout
    assert (stand / "appdata_t/user.ltx").read_text(encoding="utf-8") == "coop_nick tester\n"


def test_deploy_replaces_a_linked_stand_file_and_never_writes_through_it(work, scenario_repo):
    root, stand = scenario_repo
    items = mod_link(work, stand, "gamedata/scripts/coop_items.script", MOD_ITEMS)
    user = mod_link(work, stand, "appdata_t/user.ltx", MOD_USER)
    assert os.stat(items).st_nlink == 2 and os.stat(user).st_nlink == 2
    done = stand_head(root, "deploy", "--stand", str(stand), "--backup", str(work / "backup"))
    assert done.returncode == 0, done.stdout + done.stderr
    got = values(done.stdout)
    assert got["replaced_links"] == "1" and "replaced a hard link: gamedata/scripts/coop_items.script" in done.stdout
    # the stand holds HEAD's bytes in a file of its own; the mod's file keeps its bytes and its read-only attribute
    assert (stand / "gamedata/scripts/coop_items.script").read_text(encoding="utf-8") == "function pick() return 1 end\n"
    assert untouched(items, MOD_ITEMS) and os.stat(items).st_nlink == 1
    assert os.stat(stand / "gamedata/scripts/coop_items.script").st_nlink == 1
    # profile (S2): user.ltx gets the template's mode cvars as a new file, the mod's user.ltx is the same
    profile_text = (stand / "appdata_t/user.ltx").read_bytes()
    assert b"coop_world_server" not in profile_text and b"coop_max_map_servers 6" in profile_text, profile_text
    assert untouched(user, MOD_USER) and os.stat(user).st_nlink == 1
    assert (work / "backup/gamedata/scripts/coop_items.script").read_bytes() == MOD_ITEMS
    check = stand_head(root, "check", "--stand", str(stand), "--backup", str(work / "backup"))
    assert check.returncode == 0, check.stdout


def test_deploy_restores_the_mods_file_when_head_drops_our_override(work, scenario_repo):
    # review 4, B3 (q4_stand N2): our layer overrode a mod's file, then HEAD dropped the override
    root, stand = scenario_repo
    write(root, "gamedata_gamma/configs/mod_by_a_mod_too.ltx", "[our override]\n")
    commit(root, "override a mod's file")
    original = mod_link(work, stand, "gamedata/configs/mod_by_a_mod_too.ltx", b"[the mod's]\n")
    backup = work / "backup"
    assert stand_head(root, "deploy", "--stand", str(stand), "--backup", str(backup)).returncode == 0
    assert (stand / "gamedata/configs/mod_by_a_mod_too.ltx").read_bytes() == b"[our override]\n"
    assert untouched(original, b"[the mod's]\n")
    (root / "gamedata_gamma/configs/mod_by_a_mod_too.ltx").unlink()
    commit(root, "drop the override")
    done = stand_head(root, "deploy", "--stand", str(stand), "--backup", str(backup))
    assert done.returncode == 0, done.stdout
    assert values(done.stdout)["restored"] == "1", done.stdout
    assert (stand / "gamedata/configs/mod_by_a_mod_too.ltx").read_bytes() == b"[the mod's]\n"
    assert untouched(original, b"[the mod's]\n")
    assert stand_head(root, "check", "--stand", str(stand), "--backup", str(backup)).returncode == 0
    # the stand still runs our dropped override: check names it and fails
    mo2_stand_tool().replace_file(stand / "gamedata/configs/mod_by_a_mod_too.ltx", b"[our override]\n")
    check = stand_head(root, "check", "--stand", str(stand), "--backup", str(backup))
    assert check.returncode == 1 and "dropped override" in check.stdout and "mod_by_a_mod_too.ltx" in check.stdout


class held:
    """A handle on the file that shares reading only (no FILE_SHARE_DELETE), as a running game holds its files: no name
    of the file can be deleted while it is open."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def __enter__(self):
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateFileW.restype = wintypes.HANDLE
        k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                                    wintypes.DWORD, wintypes.HANDLE]
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        self.k32 = k32
        self.handle = k32.CreateFileW(str(self.path), 0x80000000, 0x1, None, 3, 0, None)  # GENERIC_READ, SHARE_READ
        assert self.handle not in (None, ctypes.c_void_p(-1).value), ctypes.WinError(ctypes.get_last_error())
        return self

    def __exit__(self, *exc) -> None:
        self.k32.CloseHandle(self.handle)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows sharing modes")
def test_deploy_refuses_before_any_write_when_a_linked_file_cannot_be_unlinked(work, scenario_repo):
    root, stand = scenario_repo
    items = mod_link(work, stand, "gamedata/scripts/coop_items.script", MOD_ITEMS)
    # a game running from the stand holds the file through the stand's name (no FILE_SHARE_DELETE): that name cannot
    # be deleted. (NTFS checks sharing per name: a handle through the mod's own name does not block the stand's.)
    with held(stand / "gamedata/scripts/coop_items.script"):
        done = stand_head(root, "deploy", "--stand", str(stand), "--backup", str(work / "backup"))
        assert done.returncode == 1 and "cannot be replaced without writing through them" in done.stdout, done.stdout
        assert "coop_items.script" in done.stdout
        probe = stand_head(root, "links", "--stand", str(stand), "--backup", str(work / "backup"))
        assert probe.returncode == 1 and "blocked=1" in probe.stdout, probe.stdout
    assert untouched(items, MOD_ITEMS) and os.stat(items).st_nlink == 2  # the stand's name is still the link
    assert not (stand / "gamedata/scripts/coop_menu_theme.script").exists()  # nothing was deployed
    probe = stand_head(root, "links", "--stand", str(stand), "--backup", str(work / "backup"))
    assert probe.returncode == 0, probe.stdout
    got = values(probe.stdout)
    assert got["would_replace_links"] == "1" and got["blocked"] == "0" and got["head_files_linked"] == "1", probe.stdout
    assert untouched(items, MOD_ITEMS) and os.stat(items).st_nlink == 2  # the probe wrote nothing


@pytest.mark.skipif(sys.platform != "win32", reason="Windows sharing modes")
def test_deploy_refuses_before_any_write_when_a_profile_is_held(work, scenario_repo):
    root, stand = scenario_repo
    user = mod_link(work, stand, "appdata_t/user.ltx", MOD_USER)
    with held(stand / "appdata_t/user.ltx"):
        done = stand_head(root, "deploy", "--stand", str(stand), "--backup", str(work / "backup"))
    assert done.returncode == 1 and "appdata_t/user.ltx" in done.stdout, done.stdout
    assert (stand / "gamedata/scripts/coop_items.script").read_text(encoding="utf-8") == "function pick() return 0 end\n"
    assert untouched(user, MOD_USER) and os.stat(user).st_nlink == 2


def test_a_read_only_linked_leftover_leaves_without_touching_its_original(work, scenario_repo):
    root, stand = scenario_repo
    rel = "gamedata/scripts/coop_compat_old.script"
    original = mod_link(work, stand, rel, b"-- our Core layer of dev-1, gone from HEAD\n", mod="Anomaly Coop - Core")
    done = stand_head(root, "deploy", "--stand", str(stand), "--backup", str(work / "backup"))
    assert done.returncode == 0, done.stdout
    assert not (stand / rel).exists() and (work / "backup/removed" / rel).is_file()
    assert untouched(original, b"-- our Core layer of dev-1, gone from HEAD\n")


def test_a_head_file_the_manifest_does_not_list_leaves_when_head_drops_it(work, scenario_repo):
    # review 4, B2 (q4_stand N1): stand_overlay.py put HEAD's DXML hook and DLTX patch there; the manifest knows neither
    root, stand = scenario_repo
    hook, patch = "gamedata/scripts/modxml_coop_x.script", "gamedata/configs/scripts/bunker/mod_bun_psi_coop_x.ltx"
    write(root, hook, "-- a DXML hook\n")
    write(root, patch, "![bunker]\n")
    commit(root, "a hook and a patch")
    write(stand, hook, "-- a DXML hook\n")             # HEAD's bytes already there
    write(stand, patch, "![bunker] an older overlay\n")  # an older version of ours: no mod has the path either
    backup = work / "backup"
    done = stand_head(root, "deploy", "--stand", str(stand), "--backup", str(backup))
    assert done.returncode == 0 and values(done.stdout)["listed"] == "2", done.stdout
    (root / hook).unlink()
    (root / patch).unlink()
    commit(root, "drop both")
    done = stand_head(root, "deploy", "--stand", str(stand), "--backup", str(backup))
    assert done.returncode == 0, done.stdout
    assert not (stand / hook).exists() and not (stand / patch).exists(), done.stdout
    got = values(done.stdout)
    assert got["stand_extra"] == "0" and got["removed"] == "2", done.stdout
    write(stand, hook, "-- back again\n")
    check = stand_head(root, "check", "--stand", str(stand), "--backup", str(backup))
    assert check.returncode == 1 and "modxml_coop_x.script" in check.stdout


# Unlisted files absent from HEAD are leftovers, including ones copied from a working tree.
# Deploy records replacements on the stand so a later checkout can restore a mod's original file
# when HEAD drops the override and the earlier backup is unavailable.

def test_review5_b3_unlisted_files_head_lacks_leave_the_stand(work, scenario_repo):
    root, stand = scenario_repo
    extra = {"gamedata/configs/mod_system_zz_coop_extra.ltx": "![extra]\n",
             "gamedata/scripts/modxml_zz_extra.script": "-- a DXML hook HEAD never had\n",
             "gamedata/configs/text/eng/st_zz_extra.xml": "<string_table/>\n",
             "gamedata/scripts/temp/zz_hidden.script": "-- under a temp folder\n"}
    for rel, text in extra.items():
        write(stand, rel, text)
    write(stand, "gamedata/configs/localization.ltx", "[string_table]\nlanguage = rus\n")  # the game writes it
    write(stand, "gamedata/configs/zz_old.ltx.bak", "a backup a tool left: the game never reads it\n")
    backup = work / "backup"  # empty: no memory of an earlier run
    done = stand_head(root, "deploy", "--stand", str(stand), "--backup", str(backup))
    assert done.returncode == 0, done.stdout + done.stderr
    got = values(done.stdout)
    assert got["removed"] == str(len(extra)) and got["stand_extra"] == "0", done.stdout
    for rel in extra:
        assert not (stand / rel).exists() and (backup / "removed" / rel).is_file(), rel
    assert (stand / "gamedata/configs/localization.ltx").is_file()
    assert (stand / "gamedata/configs/zz_old.ltx.bak").is_file()
    check = stand_head(root, "check", "--stand", str(stand), "--backup", str(work / "other"))
    assert check.returncode == 0, check.stdout
    write(stand, "gamedata/configs/mod_system_zz_coop_extra.ltx", "![back]\n")
    check = stand_head(root, "check", "--stand", str(stand), "--backup", str(work / "other"))
    assert check.returncode == 1 and "mod_system_zz_coop_extra.ltx" in check.stdout, check.stdout


def test_review5_b3_the_overlays_untracked_files_leave_once_the_tree_is_clean(work, scenario_repo):
    root, stand = scenario_repo
    shutil.copy2(ROOT / "tools" / "stand_overlay.py", root / "tools" / "stand_overlay.py")
    cfg = "gamedata/configs/zz_root_cfg.ltx"
    mod_cfg = mod_copy(work, stand, cfg, b"[the mod's root config]\n")
    write(root, "gamedata/configs/mod_system_zz_coop_untracked.ltx", "![untracked]\n")
    write(root, "gamedata_gamma/configs/zz_root_cfg.ltx", "[an untracked override of a mod's file]\n")
    done = subprocess.run([sys.executable, "-I", str(root / "tools" / "stand_overlay.py"), str(stand),
                           str(work / "overlay_bk"), "--no-exe"], capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
    assert (stand / "gamedata/configs/mod_system_zz_coop_untracked.ltx").is_file()
    assert (stand / cfg).read_bytes() == b"[an untracked override of a mod's file]\n"
    # the tree is clean again; the stand runs from a backup folder that knows nothing of the overlay
    (root / "gamedata/configs/mod_system_zz_coop_untracked.ltx").unlink()
    (root / "gamedata_gamma/configs/zz_root_cfg.ltx").unlink()
    done = stand_head(root, "deploy", "--stand", str(stand), "--backup", str(work / "fresh"))
    assert done.returncode == 0, done.stdout
    assert not (stand / "gamedata/configs/mod_system_zz_coop_untracked.ltx").exists(), done.stdout
    assert (stand / cfg).read_bytes() == b"[the mod's root config]\n", done.stdout
    assert mod_cfg.read_bytes() == b"[the mod's root config]\n"
    assert values(done.stdout)["stand_extra"] == "0"
    check = stand_head(root, "check", "--stand", str(stand), "--backup", str(work / "fresh2"))
    assert check.returncode == 0, check.stdout


HOOK = "gamedata/scripts/modxml_coop_hook.script"
LINKED_CFG = "gamedata/configs/mod_by_a_mod_too.ltx"
COPIED_CFG = "gamedata/configs/zz_root_cfg.ltx"


def b4_stand(work: Path, scenario_repo: tuple[Path, Path]) -> tuple[Path, Path, Path, Path]:
    """HEAD has a DXML hook no mod has, and overrides a linked mod file and a copied one; deployed once (backup a)."""
    root, stand = scenario_repo
    write(root, HOOK, "-- a DXML hook\n")
    write(root, "gamedata_gamma/configs/mod_by_a_mod_too.ltx", "[our override]\n")
    write(root, "gamedata_gamma/configs/zz_root_cfg.ltx", "[our root override]\n")
    commit(root, "a hook and two overrides")
    linked = mod_link(work, stand, LINKED_CFG, b"[the mod's]\n")
    copied = mod_copy(work, stand, COPIED_CFG, b"[the mod's root config]\n")
    done = stand_head(root, "deploy", "--stand", str(stand), "--backup", str(work / "a"))
    assert done.returncode == 0, done.stdout
    assert (stand / LINKED_CFG).read_bytes() == b"[our override]\n" and (stand / COPIED_CFG).read_bytes() == \
        b"[our root override]\n"
    for rel in (HOOK, "gamedata_gamma/configs/mod_by_a_mod_too.ltx", "gamedata_gamma/configs/zz_root_cfg.ltx"):
        (root / rel).unlink()
    commit(root, "drop all three")
    return root, stand, linked, copied


def test_review5_b4_the_deploys_memory_travels_with_the_stand(work, scenario_repo):
    root, stand, linked, copied = b4_stand(work, scenario_repo)
    assert (stand / ".raylink-head-deploy.json").is_file()
    # A new backup folder has no record of the earlier deploy.
    done = stand_head(root, "deploy", "--stand", str(stand), "--backup", str(work / "b"))
    assert done.returncode == 0, done.stdout
    assert not (stand / HOOK).exists(), done.stdout
    assert (stand / LINKED_CFG).read_bytes() == b"[the mod's]\n" and (stand / COPIED_CFG).read_bytes() == \
        b"[the mod's root config]\n", done.stdout
    assert untouched(linked, b"[the mod's]\n") and copied.read_bytes() == b"[the mod's root config]\n"
    check = stand_head(root, "check", "--stand", str(stand), "--backup", str(work / "c"))
    assert check.returncode == 0, check.stdout
    write(stand, HOOK, "-- back again\n")
    check = stand_head(root, "check", "--stand", str(stand), "--backup", str(work / "c"))
    assert check.returncode == 1 and "modxml_coop_hook.script" in check.stdout, check.stdout


def test_review5_b4_without_any_memory_the_manifest_and_our_history_decide(work, scenario_repo):
    root, stand, linked, copied = b4_stand(work, scenario_repo)
    (stand / ".raylink-head-deploy.json").unlink()  # even the stand's own memory is gone
    links = stand_head(root, "links", "--stand", str(stand), "--backup", str(work / "b"))
    assert links.returncode == 0 and values(links.stdout)["would_remove"] == "1", links.stdout
    assert values(links.stdout)["would_restore"] == "2", links.stdout
    check = stand_head(root, "check", "--stand", str(stand), "--backup", str(work / "b"))
    assert check.returncode == 1 and "modxml_coop_hook.script" in check.stdout, check.stdout
    done = stand_head(root, "deploy", "--stand", str(stand), "--backup", str(work / "b"))
    assert done.returncode == 0, done.stdout
    assert not (stand / HOOK).exists(), done.stdout                                   # unlisted, not HEAD's
    assert (stand / LINKED_CFG).read_bytes() == b"[the mod's]\n", done.stdout          # its link was replaced
    assert (stand / COPIED_CFG).read_bytes() == b"[the mod's root config]\n", done.stdout  # a blob of our history
    assert untouched(linked, b"[the mod's]\n")
    assert stand_head(root, "check", "--stand", str(stand), "--backup", str(work / "c")).returncode == 0


def test_review5_b4_a_file_the_game_writes_into_a_copied_mod_file_stays(work, scenario_repo):
    # the game rewrites some copied files (caches in gamedata\configs): bytes no repository of ours has are not ours
    root, stand = scenario_repo
    cache = "gamedata/configs/zz_laser_cache.ltx"
    original = mod_copy(work, stand, cache, b"[cache as the mod ships it]\n")
    write(stand, cache, "[cache the game wrote while running]\n")
    done = stand_head(root, "deploy", "--stand", str(stand), "--backup", str(work / "b"))
    assert done.returncode == 0 and values(done.stdout)["restored"] == "0", done.stdout
    assert (stand / cache).read_text(encoding="utf-8") == "[cache the game wrote while running]\n"
    assert original.read_bytes() == b"[cache as the mod ships it]\n"
    assert stand_head(root, "check", "--stand", str(stand), "--backup", str(work / "b")).returncode == 0


@pytest.mark.skipif(sys.platform != "win32", reason="junctions are a Windows thing")
def test_review5_a_junction_in_the_stand_is_refused_before_any_write(work, scenario_repo):
    # hardening of review 5 (S14): a folder of the stand that is a junction into a mod's folder: deploy would delete
    # the mod's own file and write ours into the mod's folder
    import _winapi

    root, stand = scenario_repo
    write(root, "gamedata_gamma/configs/sub/zz_sub.ltx", "[ours]\n")
    commit(root, "a file under a sub folder")
    mod_dir = work / "mo2" / "mods" / "40- A mod" / "gamedata" / "configs" / "sub"
    write(mod_dir, "zz_sub.ltx", "[the mod's]\n")
    _winapi.CreateJunction(str(mod_dir), str(stand / "gamedata" / "configs" / "sub"))
    done = stand_head(root, "deploy", "--stand", str(stand), "--backup", str(work / "b"))
    assert done.returncode == 1 and "junction" in done.stdout and "configs/sub" in done.stdout, done.stdout
    assert (mod_dir / "zz_sub.ltx").read_text(encoding="utf-8") == "[the mod's]\n"
    assert (stand / "gamedata/scripts/coop_items.script").read_text(encoding="utf-8") == "function pick() return 0 end\n"
    check = stand_head(root, "check", "--stand", str(stand), "--backup", str(work / "b"))
    assert check.returncode == 1 and "junction" in check.stdout, check.stdout
    shutil.copy2(ROOT / "tools" / "stand_overlay.py", root / "tools" / "stand_overlay.py")
    over = subprocess.run([sys.executable, "-I", str(root / "tools" / "stand_overlay.py"), str(stand), str(work / "obk"),
                           "--no-exe"], capture_output=True, text=True)
    assert over.returncode != 0 and "junction" in over.stdout + over.stderr, over.stdout + over.stderr
    assert (mod_dir / "zz_sub.ltx").read_text(encoding="utf-8") == "[the mod's]\n"
    os.rmdir(stand / "gamedata" / "configs" / "sub")  # the junction itself (rmtree would follow it)


def mo2_stand_tool():
    import mo2_stand
    return mo2_stand


def test_stand_overlay_replaces_a_linked_stand_file_without_writing_through_it(work):
    root = work / "mod"
    (root / "tools").mkdir(parents=True)
    for name in ("stand_overlay.py", "mo2_stand.py"):
        shutil.copy2(ROOT / "tools" / name, root / "tools" / name)
    write(root, "gamedata/scripts/coop_items.script", "function pick() return 1 end\n")
    stand = work / "stand"
    (stand / "bin").mkdir(parents=True)
    (stand / ".raylink-stand.json").write_text(json.dumps({"format": 1, "entries": []}), encoding="utf-8")
    items = mod_link(work, stand, "gamedata/scripts/coop_items.script", MOD_ITEMS)
    done = subprocess.run([sys.executable, "-I", str(root / "tools" / "stand_overlay.py"), str(stand), str(work / "bk"),
                           "--no-exe"], capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr
    assert (stand / "gamedata/scripts/coop_items.script").read_text(encoding="utf-8") == "function pick() return 1 end\n"
    assert untouched(items, MOD_ITEMS) and os.stat(items).st_nlink == 1


def load_tool(path: Path, name: str):
    """A tool module loaded from its file under a name of its own (not the repository's copy)."""
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # its dataclasses look their module up there
    spec.loader.exec_module(module)
    return module


@pytest.mark.skipif(sys.platform != "win32", reason="junctions are a Windows thing")
def test_round8_stand_head_put_makes_no_folder_through_a_junction(work):
    # guard round 8 (review of round 7, R3): put() made the target's folder before replace_file refused, so a direct
    # call left an empty folder in the mod behind a junction
    import _winapi

    head = load_tool(ROOT / "tools" / "stand" / "stand_head.py", "stand_head_r8")
    mod_dir = work / "mo2" / "mods" / "40- A mod" / "gamedata" / "configs"
    mod_dir.mkdir(parents=True)
    stand = work / "stand"
    (stand / "gamedata").mkdir(parents=True)
    _winapi.CreateJunction(str(mod_dir), str(stand / "gamedata" / "configs"))
    try:
        with pytest.raises(head.Refused, match="junction"):
            head.put(stand, "gamedata/configs/zz_new/zz_sub.ltx", b"[ours]\n")
        assert list(mod_dir.iterdir()) == [], "a folder was made in the mod"
    finally:
        os.rmdir(stand / "gamedata" / "configs")  # the junction itself (rmtree would follow it)


@pytest.mark.skipif(sys.platform != "win32", reason="junctions are a Windows thing")
def test_round8_stand_overlay_makes_no_folder_through_a_junction(work, monkeypatch):
    # R3 for tools/stand_overlay.py: the same mkdir before replace_file. Today the stand's record or the per-file check
    # comes first; with both out of the way the write itself must refuse before it makes a folder
    import _winapi

    root = work / "mod"
    (root / "tools").mkdir(parents=True)
    for name in ("stand_overlay.py", "mo2_stand.py"):
        shutil.copy2(ROOT / "tools" / name, root / "tools" / name)
    write(root, "gamedata/configs/zz_new/zz_sub.ltx", "[ours]\n")
    real = work / "mo2_mods_folder"
    (real / "stand" / "gamedata").mkdir(parents=True)
    (real / "stand" / "bin").mkdir()
    _winapi.CreateJunction(str(real), str(work / "through"))
    overlay = load_tool(root / "tools" / "stand_overlay.py", "stand_overlay_r8")
    monkeypatch.setattr(overlay.mo2_stand, "remember_on_stand", lambda *a, **k: None)
    monkeypatch.setattr(overlay.mo2_stand, "link_folder", lambda *a, **k: None)
    monkeypatch.setattr(sys, "argv", ["stand_overlay.py", str(work / "through" / "stand"), str(work / "bk"), "--no-exe"])
    try:
        with pytest.raises(OSError, match="junction"):
            overlay.main()
        assert not (real / "stand" / "gamedata" / "configs").exists(), "a folder was made behind the junction"
    finally:
        os.rmdir(work / "through")
