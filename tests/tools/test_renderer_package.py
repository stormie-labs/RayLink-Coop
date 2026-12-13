"""Exercise both renderer packages with small local fixtures."""
import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path
import zipfile

import pytest

import check_gates
import release
from gate_support import copy_tools
from conftest import ROOT
from package_support import project


DX11, DX12 = "AnomalyCoopDX11AVX.exe", "AnomalyCoopDX12AVX.exe"
DLL = "amd_fidelityfx_dx12.dll"
AMD, MS = "FidelityFX-AMD-LICENSE.txt", "FidelityFX-Microsoft-LICENSE.txt"
PREFIX = "Anomaly Coop - Engine/bin/"
NV_BINARY = b"RayLink NVIDIA Streamline\0"
HEAD = "a" * 40
NV_MANIFEST = "engine/src/Layers/RayLinkNv/sdk.json"
NV_FILES = ("sl.interposer.dll", "sl.common.dll", "sl.dlss.dll", "sl.dlss_g.dll", "sl.reflex.dll",
            "sl.pcl.dll", "nvngx_dlss.dll", "nvngx_dlssg.dll", "license.txt", "3rd-party-licenses.md",
            "nvngx_dlss.license.txt", "reflex.license.txt")
NV_ROOT = "packaging/nvidia/gamedata"


def test_stand_has_only_standard_text():
    for lang in ("eng", "rus"):
        name = f"configs/text/{lang}/st_coop_graphics_nv.xml"
        assert not (ROOT / "gamedata" / name).exists()
        assert (ROOT / NV_ROOT / name).is_file()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def binary(api):
    return b"MZ\0RayLink Engine b75\0-raylink_probe_dx12\0RayLink renderer " + api.encode() + b"\0"


@pytest.fixture
def source(work):
    root = project(work, ROOT / "tools/sets.txt")
    copy_tools(root, "check_gates.py")
    (root / "fomod/ModuleConfig.xml").write_bytes(b"<config><installSteps/></config>")
    (root / "fomod/info.xml").write_bytes(b"\xef\xbb\xbf<fomod>\r\n<Version>0</Version></fomod>")
    for lang in ("eng", "rus"):
        (root / f"packaging/readme_{lang}.txt").write_bytes(lang.encode())
    folder = root / "engine-ci/_build/_game/bin_dbg"
    folder.mkdir(parents=True)
    for api in ("DX11", "DX12"):
        (folder / f"Anomaly{api}AVX.exe").write_bytes(binary(api))
    (folder / "AnomalyDX12NVAVX.exe").write_bytes(binary("DX12") + NV_BINARY)
    for lang in ("eng", "rus"):
        target = root / NV_ROOT / f"configs/text/{lang}/st_coop_graphics_nv.xml"
        target.parent.mkdir(parents=True)
        target.write_bytes(lang.encode())
    pins = {}
    for name, key in [(DLL, "PrebuiltSignedDLL/" + DLL), (AMD, "LICENSE.txt"),
                      (MS, "sdk/include/FidelityFX/host/backends/dx12/license.txt")]:
        data = name.encode()
        (folder / name).write_bytes(data)
        pins[key] = digest(data)
    sdk = root / "engine/src/Layers/RayLinkFsr/sdk.json"
    sdk.parent.mkdir(parents=True)
    sdk.write_text(json.dumps({"files": pins}), encoding="utf-8")
    nv = root / NV_MANIFEST
    nv.parent.mkdir(parents=True)
    (folder / "RayLinkNv").mkdir()
    for name in NV_FILES:
        (folder / "RayLinkNv" / name).write_bytes(name.encode())
    nv.write_text(json.dumps({"runtime": {name: digest(name.encode()) for name in NV_FILES}}), encoding="utf-8")
    (root / "engine/License.txt").write_bytes(b"X-Ray terms")
    return root, folder


def pack(root, nvidia=False, extra=()):
    shell = shutil.which("powershell")
    if not shell:
        pytest.skip("needs Windows PowerShell")
    return subprocess.run([shell, "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", "tools/package.ps1",
                           "-Version", "0.75.0-dev", "-Force", *extra, *(["-Nvidia"] if nvidia else [])], cwd=root, capture_output=True, timeout=120)


def test_xess_package_requires_pinned_runtime_and_license(source):
    root, folder = source
    (folder / "AnomalyDX12AVX.exe").write_bytes(binary("DX12") + b"RayLink Intel XeSS active\0")
    manifest = root / "engine/src/Layers/RayLinkFsr/intel-sdk.json"
    pins = {"bin/" + name: digest(name.encode()) for name in check_gates.STAND_XESS_DLLS}
    pins["LICENSE.txt"] = digest(b"notice")
    manifest.write_text(json.dumps({"files": pins}), encoding="utf-8")
    dll = folder / "libxess.dll"
    license_file = folder / "XeSS-INTEL-LICENSE.txt"
    for name in check_gates.STAND_XESS_DLLS:
        (folder / name).write_bytes(name.encode())
    with pytest.raises(release.Refused, match="XeSS-INTEL-LICENSE"):
        release.renderer_payload(root, 75)
    license_file.write_bytes(b"notice")
    run = pack(root)
    assert run.returncode == 0, run.stdout + run.stderr
    with zipfile.ZipFile(root / "releases/anomaly-coop-0.75.0-dev.zip") as archive:
        for name in check_gates.STAND_XESS_DLLS:
            assert archive.read(PREFIX + name) == name.encode()
        assert archive.read(PREFIX + license_file.name) == b"notice"
    dll.write_bytes(b"different")
    with pytest.raises(release.Refused, match="SHA-256 differs"):
        release.renderer_payload(root, 75)


def verify(root, archive, nvidia, run=None):
    return release.check_package(root, release.names_for("dev", "75"), archive, digest(binary("DX11")),
                                 HEAD, HEAD, 33, run=run, nvidia=nvidia)


@pytest.mark.parametrize("nvidia", [False, True])
def test_package_and_verify_both_builds(source, monkeypatch, nvidia):
    root, folder = source
    if not nvidia:
        (root / NV_MANIFEST).unlink()
    (root / "gamedata/scripts/ignored.BAK").write_bytes(b"backup")
    run = pack(root, nvidia)
    assert run.returncode == 0, run.stdout + run.stderr
    archive = root / "releases/anomaly-coop-0.75.0-dev.zip"
    files = {DX11: binary("DX11"), DX12: binary("DX12"), DLL: DLL.encode(), AMD: AMD.encode(),
             MS: MS.encode(), "X-Ray-LICENSE.txt": b"X-Ray terms"}
    if nvidia:
        files[DX12] += NV_BINARY
        files.update({"RayLinkNv/" + name: name.encode() for name in NV_FILES})
        assert {"RayLinkNv/nvngx_dlss.dll", "RayLinkNv/sl.interposer.dll", "RayLinkNv/license.txt",
                "RayLinkNv/3rd-party-licenses.md", "RayLinkNv/nvngx_dlss.license.txt", "RayLinkNv/reflex.license.txt"} <= files.keys()
    with zipfile.ZipFile(archive) as z:
        members = {name: z.read(name) for name in z.namelist()}
        prefix = release.CORE_PART + "/gamedata/"
        expected = {p.relative_to(root / base).as_posix(): p.read_bytes()
                    for base in (["gamedata", NV_ROOT] if nvidia else ["gamedata"])
                    for p in (root / base).rglob("*") if p.is_file() and p.name != "ignored.BAK"}
        assert {name[len(prefix):]: data for name, data in members.items()
                if name.startswith(prefix) and not name.endswith("/")} == expected
        assert {name[len(PREFIX):]: data for name, data in members.items()
                if name.startswith(PREFIX) and not name.endswith("/")} == files
    # The tiny project has no git history. Supply the test HEAD in its generated release note.
    note = "anomaly-coop-release.txt"
    members[note] = re.sub(rb"(?m)(^engine +[^,]+, commit )[^\r\n]+?(?= \(xray-monolith)", rb"\g<1>aaaaaaa", members[note])
    members[note] = re.sub(rb"(?m)(^project +)[^\r\n]+", rb"\g<1>aaaaaaa", members[note])
    seen = []

    def provenance(engine, exe, ci, output):
        assert engine == root / "engine" and ci == root / "engine-ci"
        seen.append(ci.joinpath(*output).name)
        return HEAD, []

    monkeypatch.setattr(check_gates, "exe_source", provenance)

    def write(entries):
        with zipfile.ZipFile(archive, "w") as z:
            for name, data in entries.items():
                z.writestr(name, data)

    write(members)
    assert verify(root, archive, nvidia)["nvidia"] is nvidia
    assert sorted(seen) == ["AnomalyDX11AVX.exe", "AnomalyDX12NVAVX.exe" if nvidia else "AnomalyDX12AVX.exe"]
    script = prefix + "scripts/coop_main.script"
    broken = dict(members)
    data = broken.pop(script)
    for replacement in (None, script.upper(), script.replace("coop_main", "COOP_MAIN"),
                        prefix + "scripts/ignored.BAK", "unknown/gamedata/file.ltx"):
        invalid = dict(broken)
        if replacement:
            invalid[replacement] = data
        write(invalid)
        with pytest.raises(release.Refused, match="inventory"):
            verify(root, archive, nvidia)
    write(members)
    changed = None

    def tree(args, cwd):
        assert args[:-1] == ["git", "ls-tree", "-r", "-z", "HEAD", "--"]
        path = cwd / args[-1]
        entries = []
        for file in ([path] if path.is_file() else path.rglob("*")):
            if file.is_file():
                blob = "0" * 40 if file == changed else release.git_blob_id(file.read_bytes())
                entries.append(f"100644 blob {blob}\t{file.relative_to(cwd).as_posix()}\0")
        return subprocess.CompletedProcess(args, 0, "".join(entries), "")

    verify(root, archive, nvidia, tree)

    poisoned = {"fomod/ModuleConfig.xml": b"<config/>",
                "fomod/info.xml": b"<fomod><Name>other</Name><Version>0.75.0-dev</Version></fomod>",
                "readme_eng.txt": b"other", "readme_rus.txt": b"other",
                "Anomaly Coop - GAMMA/readme_gamma.txt": b"other",
                note: members[note] + b"\r\nextra instructions"}
    for name, data in poisoned.items():
        write({**members, name: data})
        with pytest.raises(release.Refused, match="metadata"):
            verify(root, archive, nvidia, tree)
    write(members)
    for source_name in ("fomod/ModuleConfig.xml", "fomod/info.xml", "packaging/readme_eng.txt",
                        "packaging/readme_rus.txt", "packaging/readme_gamma.txt", "tools/sets.txt", "tools/package.ps1"):
        changed = root / source_name
        with pytest.raises(release.Refused, match="HEAD"):
            verify(root, archive, nvidia, tree)
    changed = None

    def more_committed(args, cwd):
        result = tree(args, cwd)
        if args[-1] == "gamedata":
            result.stdout += f"100644 blob {HEAD}\tgamedata/scripts/missing.script\0"
        return result

    with pytest.raises(release.Refused, match="inventory"):
        verify(root, archive, nvidia, more_committed)
    changed = root / "gamedata/scripts/coop_main.script"
    with pytest.raises(release.Refused, match="HEAD's blob"):
        verify(root, archive, nvidia, tree)
    if nvidia:
        changed = root / NV_ROOT / "configs/text/eng/st_coop_graphics_nv.xml"
        with pytest.raises(release.Refused, match="HEAD's blob"):
            verify(root, archive, nvidia, tree)
        original = changed.read_bytes()
        changed.write_bytes(b"modified")
        with pytest.raises(release.Refused, match="differs from the source"):
            verify(root, archive, nvidia)
        changed.write_bytes(original)
    with pytest.raises(release.Refused):
        verify(root, archive, not nvidia)
    for name in files:
        damaged = dict(members)
        del damaged[PREFIX + name]
        write(damaged)
        with pytest.raises(release.Refused):
            verify(root, archive, nvidia)
        damaged[PREFIX + name] = b"other bytes"
        write(damaged)
        with pytest.raises(release.Refused):
            verify(root, archive, nvidia)
    for extra in (PREFIX + DX12.upper(), PREFIX + "old.dll", "Anomaly Coop - Core/bin/spare.EXE"):
        write({**members, extra: b"unlisted"})
        with pytest.raises(release.Refused):
            verify(root, archive, nvidia)
    write(members)
    monkeypatch.setattr(check_gates, "exe_source",
                        lambda engine, exe, ci, output: (HEAD if "DX11" in output[-1] else "b" * 40, []))
    with pytest.raises(release.Refused, match="HEAD"):
        verify(root, archive, nvidia)


@pytest.mark.parametrize(("name", "bad"), [
    ("AnomalyDX12AVX.exe", binary("DX11")),
    ("AnomalyDX12AVX.exe", binary("DX12") + NV_BINARY),
    ("AnomalyDX12NVAVX.exe", binary("DX12")),
    ("AnomalyDX11AVX.exe", binary("DX11") + NV_BINARY),
    ("AnomalyDX11AVX.exe", binary("DX11") + b"RayLink renderer DX12"),
    ("AnomalyDX12AVX.exe", binary("DX12").replace(b"b75", b"b74")),
    ("AnomalyDX12AVX.exe", binary("DX12").replace(b"-raylink_probe_dx12", b"")),
    ("RayLinkNv/sl.dlss.dll", b"wrong runtime"), ("RayLinkNv/license.txt", b"wrong license"),
    (DLL, b"stale DLL"), (AMD, b"wrong AMD license"), (MS, b"wrong Microsoft license"),
])
def test_pack_rejects_wrong_input_even_with_force(source, name, bad):
    root, folder = source
    (folder / name).write_bytes(bad)
    run = pack(root, name.startswith("RayLinkNv/") or "NVAVX" in name)
    assert run.returncode != 0 and not (root / "releases/anomaly-coop-0.75.0-dev.zip").exists()


def test_dual_package_rejects_engine_override(source):
    result = pack(source[0], extra=["-EngineBuild", "any"])
    assert result.returncode and b"-EngineBuild" in result.stdout + result.stderr


def test_bad_sdk_pin(source):
    root, _ = source
    sdk = root / "engine/src/Layers/RayLinkFsr/sdk.json"
    data = json.loads(sdk.read_text(encoding="utf-8"))
    data["files"]["PrebuiltSignedDLL/" + DLL] = "0" * 64
    sdk.write_text(json.dumps(data), encoding="utf-8")
    assert pack(root).returncode != 0


def test_provenance_uses_selected_output_and_its_timestamp(source, monkeypatch):
    import ci_sync
    from types import SimpleNamespace

    root, folder = source
    engine, ci = root / "engine", root / "engine-ci"
    (engine / ".git").mkdir()
    monkeypatch.setattr(check_gates, "head", lambda repo: HEAD)
    monkeypatch.setattr(check_gates, "dirty_lines", lambda repo, paths: [])
    monkeypatch.setattr(ci_sync, "verify_worktree", lambda engine, ci: None)
    delta = SimpleNamespace(mtimes={}, differs=[], missing=[], extra=[])
    monkeypatch.setattr(ci_sync, "source_delta", lambda *args: delta)
    dx12 = folder / "AnomalyDX12AVX.exe"
    copy = root / DX12
    shutil.copyfile(dx12, copy)
    assert check_gates.exe_source(engine, copy, ci, check_gates.CI_DX12_EXE) == (HEAD, [])
    assert not check_gates.exe_source(engine, copy, ci)[0]
    delta.mtimes["src/changed.cpp"] = dx12.stat().st_mtime_ns + 1
    sha, problems = check_gates.exe_source(engine, copy, ci, check_gates.CI_DX12_EXE)
    assert not sha and "changed after" in " ".join(problems)


@pytest.mark.parametrize("nvidia", [False, True])
def test_dev_verification_and_revalidation(work, monkeypatch, nvidia):
    selected = []
    monkeypatch.setattr(release, "verify", lambda *args, **kwargs: selected.append(kwargs["nvidia"]))
    args = ["--channel", "dev", "--build", "75", "verify"] + (["--nvidia"] if nvidia else [])
    assert release.main(args, root=work) == 0 and selected == [nvidia]

    n = release.names_for("dev", "75")
    stage = work / n.work
    stage.mkdir(parents=True)
    exe, archive = stage / release.EXE_NAME, work / n.asset
    exe.write_bytes(binary("DX11"))
    archive.write_bytes(b"verified archive")
    files = {DX11: digest(exe.read_bytes()), DX12: digest(binary("DX12"))}
    if nvidia:
        files["RayLinkNv/sl.interposer.dll"] = digest(b"runtime")
    data = dict(tag=n.tag, channel=n.channel, project=HEAD, engine=HEAD, nvidia=nvidia, engine_files_sha256=files,
                archive=str(archive), exe_sha256=files[DX11], zip_sha256=digest(archive.read_bytes()))
    receipt = stage / "verified.json"
    receipt.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setattr(release, "must", lambda *args: HEAD)
    monkeypatch.setattr(release, "check_notes", lambda *args: None)
    assert release.load_verified(n, work, None)["nvidia"] is nvidia
    receipt.write_text(json.dumps(dict(data, nvidia=not nvidia)), encoding="utf-8")
    with pytest.raises(release.Refused, match="variant"):
        release.load_verified(n, work, None)
    receipt.write_text(json.dumps(data), encoding="utf-8")
    archive.write_bytes(b"other variant")
    with pytest.raises(release.Refused, match="changed since verify"):
        release.load_verified(n, work, None)


def test_stand_must_match_verified_package(work):
    (work / "bin").mkdir()
    files = {}
    for name in (DX11, DX12, DLL):
        path = work / "bin" / name
        path.write_bytes(name.encode())
        files[name] = path
    hashes = {name: digest(path.read_bytes()) for name, path in files.items()}
    hashes[AMD] = digest(b"notice")
    release.check_stand_renderers(work, hashes)
    files[DX12].write_bytes(b"other build")
    with pytest.raises(release.Refused, match="stand"):
        release.check_stand_renderers(work, hashes)
    files[DX12].write_bytes(DX12.encode())
    nv = work / "bin/RayLinkNv/sl.interposer.dll"
    nv.parent.mkdir()
    nv.write_bytes(b"private runtime")
    with pytest.raises(release.Refused, match="stand"):
        release.check_stand_renderers(work, hashes)
    hashes["RayLinkNv/sl.interposer.dll"] = digest(nv.read_bytes())
    release.check_stand_renderers(work, hashes)
    files[DLL].unlink()
    with pytest.raises(release.Refused, match="stand"):
        release.check_stand_renderers(work, hashes)


@pytest.mark.parametrize("change", ["none", "nvidia", "variant", "dll", "game", "source", "draft", "asset", "engine"])
def test_stable_compares_published_dev_payload(work, monkeypatch, change):
    n = release.names_for("stable", "75")
    (work / n.work).mkdir(parents=True)
    stable = work / "stable.zip"
    entries = {PREFIX + DX11: b"dx11", PREFIX + DX12: b"dx12", PREFIX + DLL: b"runtime",
               "part/gamedata/test": b"game", "fomod/info.xml": b"stable", "anomaly-coop-release.txt": b"stable"}

    def write(path, data):
        with zipfile.ZipFile(path, "w") as z:
            for name, value in data.items():
                z.writestr(name, value)

    if change == "nvidia":
        entries[PREFIX + DX12] += NV_BINARY
        entries[PREFIX + "RayLinkNv/sl.interposer.dll"] = b"nv"
    write(stable, entries)
    hashes = {key[len(PREFIX):]: digest(data) for key, data in entries.items() if key.startswith(PREFIX)}
    verified = dict(project=HEAD, engine=HEAD, archive=str(stable), since=None, nvidia=change == "nvidia",
                    exe_sha256=hashes[DX11], engine_files_sha256=hashes)
    entries.update({"fomod/info.xml": b"dev", "anomaly-coop-release.txt": b"dev"})
    if change == "variant":
        entries[PREFIX + DX12] += NV_BINARY
        entries[PREFIX + "RayLinkNv/sl.interposer.dll"] = b"nv"
    elif change == "dll":
        entries[PREFIX + DLL] = b"different"
    elif change == "game":
        del entries["part/gamedata/test"]
    dev = work / "anomaly-coop-0.75.1-dev.zip"
    write(dev, entries)
    monkeypatch.setattr(release, "remote_tags", lambda *args: {"dev-75.1": HEAD})

    def api(run, root, path):
        if "/git/commits/" in path:
            return {"tree": {"sha": "wrong" if change == "source" else HEAD}}
        engine = release.ENGINE_REPO in path
        sha = hashes[DX11] if engine else digest(dev.read_bytes())
        if change == ("engine" if engine else "asset"):
            sha = "0" * 64
        return dict(tag_name="dev-75.1", draft=change == "draft", prerelease=True,
                    assets=[dict(name=DX11 if engine else dev.name, digest="sha256:" + sha)])

    monkeypatch.setattr(release, "gh_json", api)

    def run(args, cwd):
        if args[:3] == ["gh", "release", "download"]:
            assert args[3] == "dev-75.1"
            shutil.copyfile(dev, Path(args[args.index("--dir") + 1]) / dev.name)
        else:
            assert args[:2] == ["git", "rev-parse"]
        return subprocess.CompletedProcess(args, 0, HEAD, "")

    if change in ("none", "nvidia"):
        release.check_published_since(n, verified, run, work)
    else:
        with pytest.raises(release.Refused, match="Dev"):
            release.check_published_since(n, verified, run, work)


def test_rl_check_ships_from_its_build(source):
    """From RL_CHECK_BUILD the engine part carries rl-check.exe; engine_record is what the launcher's release block needs."""
    root, folder = source
    stamp = b"<raylink-build-id>RayLink Engine b81 p41 Dec  3 2026 10:00:00</raylink-build-id>"
    for name, api in (("AnomalyDX11AVX.exe", "DX11"), ("AnomalyDX12AVX.exe", "DX12")):
        (folder / name).write_bytes(binary(api).replace(b"b75", b"b81") + stamp)
    with pytest.raises(release.Refused, match="rl-check.exe"):
        release.renderer_payload(root, release.RL_CHECK_BUILD)
    (folder / "rl-check.exe").write_bytes(b"MZ not the tool")
    with pytest.raises(release.Refused, match="join check"):
        release.renderer_payload(root, release.RL_CHECK_BUILD)
    tool = b"MZ\0--json-version\0--attempt-id\0"
    (folder / "rl-check.exe").write_bytes(tool)
    files = release.renderer_payload(root, release.RL_CHECK_BUILD)
    assert files["rl-check.exe"] == (folder / "rl-check.exe", digest(tool))
    record = release.engine_record(files, 41)
    assert record == {"build_id": "RayLink Engine b81 p41 Dec  3 2026 10:00:00", "protocol": 41,
                      "check": {"file": "rl-check.exe", "size": len(tool), "sha256": digest(tool), "json_version": 1}}
    (folder / "AnomalyDX12AVX.exe").write_bytes(binary("DX12").replace(b"b75", b"b81") + stamp.replace(b"10:00", b"10:07"))
    assert release.engine_record(release.renderer_payload(root, 81), 41)["dx12_build_id"].endswith("10:07:00")
    (folder / "AnomalyDX11AVX.exe").write_bytes(binary("DX11").replace(b"b75", b"b81"))
    with pytest.raises(release.Refused, match="build id"):
        release.engine_record(release.renderer_payload(root, 81), 41)
    # an older build ships no checker
    for name, api in (("AnomalyDX11AVX.exe", "DX11"), ("AnomalyDX12AVX.exe", "DX12")):
        (folder / name).write_bytes(binary(api).replace(b"b75", b"b80"))
    assert "rl-check.exe" not in release.renderer_payload(root, 80)
