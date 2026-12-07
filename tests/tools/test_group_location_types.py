"""Squad terrain masks accept packet members whose native objects are not bound yet."""

import subprocess

import pytest

from native_slice import ROOT, build, definition

GAME = ROOT / "engine/src/xrGame"

STUBS = r"""
#include <windows.h>
#include <map>
#include <string>
#include <vector>
using LPCSTR = const char*;
using Terrain = std::vector<std::string>;
struct Member {
    unsigned char padding[64]{};
    Terrain m_tpaTerrain;
};
struct CSE_ALifeOnlineOfflineGroup {
    using MEMBERS = std::map<int, Member*>;
    Terrain m_tpaTerrain;
    MEMBERS m_members;
    void clear_location_types();
    void add_location_type(LPCSTR mask);
};
void setup_location_types_line(Terrain& terrain, LPCSTR mask) {
    terrain.push_back(mask);
}
"""

CASES = r"""
int main(int argc, char** argv) {
    SetErrorMode(SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX);
    if (argc != 2) return 90;
    const std::string mode = argv[1];
    CSE_ALifeOnlineOfflineGroup group;
    Member first, last, late;
    if (mode == "coop_mirror") {
        // Mirrored packet members stay as ids without native objects.
        group.m_members = {{1, nullptr}, {2, nullptr}};
        for (int i = 0; i < 32768; ++i) {
            group.clear_location_types();
            group.add_location_type("255,255,255,000");
            group.add_location_type("255,255,255,001");
        }
        if (group.m_members.size() != 2 || group.m_members[1] || group.m_members[2]) return 1;
        return group.m_tpaTerrain == Terrain{"255,255,255,000", "255,255,255,001"} ? 0 : 2;
    }
    if (mode == "server_world_pending") {
        // A world squad may receive the squad packet before a member packet.
        group.m_members = {{1, &first}, {2, nullptr}, {3, &last}};
        group.add_location_type("255,255,255,000");
        if (group.m_tpaTerrain != Terrain{"255,255,255,000"}) return 3;
        if (first.m_tpaTerrain != Terrain{"255,255,255,000"}) return 4;
        if (last.m_tpaTerrain != Terrain{"255,255,255,000"}) return 5;
        if (group.m_members.size() != 3 || group.m_members[2]) return 6;
        // After binding, the ordinary mask reset must reach the late member too.
        late.m_tpaTerrain = {"old"};
        group.m_members[2] = &late;
        group.clear_location_types();
        if (!group.m_tpaTerrain.empty() || !first.m_tpaTerrain.empty() ||
            !last.m_tpaTerrain.empty() || !late.m_tpaTerrain.empty()) return 7;
        group.add_location_type("255,255,255,001");
        group.add_location_type("255,255,255,002");
        if (late.m_tpaTerrain != Terrain{"255,255,255,001", "255,255,255,002"}) return 8;
        if (first.m_tpaTerrain != late.m_tpaTerrain || last.m_tpaTerrain != late.m_tpaTerrain) return 9;
        return group.m_tpaTerrain == late.m_tpaTerrain ? 0 : 10;
    }
    if (mode == "coop_host" || mode == "server_map" || mode == "single_player") {
        group.m_members = {{1, &first}, {2, &last}};
        group.m_tpaTerrain = {"old"};
        first.m_tpaTerrain = {"old"};
        last.m_tpaTerrain = {"old"};
        group.clear_location_types();
        group.add_location_type("255,255,255,000");
        group.add_location_type("255,255,255,001");
        const Terrain expected{"255,255,255,000", "255,255,255,001"};
        if (group.m_tpaTerrain != expected) return 11;
        if (first.m_tpaTerrain != expected || last.m_tpaTerrain != expected) return 12;
        return 0;
    }
    if (mode == "empty") {
        group.add_location_type("255,255,255,000");
        if (group.m_tpaTerrain != Terrain{"255,255,255,000"}) return 13;
        group.clear_location_types();
        return group.m_tpaTerrain.empty() && group.m_members.empty() ? 0 : 14;
    }
    return 91;
}
"""


@pytest.fixture(scope="module")
def terrain_runner(module_work):
    pieces = [STUBS]
    for signature in ("void CSE_ALifeOnlineOfflineGroup::clear_location_types()",
                      "void CSE_ALifeOnlineOfflineGroup::add_location_type("):
        pieces.append(definition(GAME, signature))
    pieces.append(CASES)
    source = module_work / "squad_terrain.cpp"
    source.write_text("\n".join(pieces), encoding="utf-8")
    return build(module_work, "cl /nologo /EHsc /std:c++17 /utf-8 /W4 /Od", [source],
                 module_work / "squad_terrain.exe")


@pytest.mark.parametrize("scenario", ["coop_mirror", "server_world_pending", "coop_host", "server_map",
                                      "single_player", "empty"])
def test_squad_location_masks(terrain_runner, scenario):
    done = subprocess.run([terrain_runner, scenario], capture_output=True, text=True, timeout=15)
    assert done.returncode == 0, f"{scenario}: native exit {done.returncode}\n{done.stdout}{done.stderr}"
