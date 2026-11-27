"""Advance the dedicated engine-ci worktree to engine HEAD and label the build."""
import argparse
from contextlib import contextmanager
from dataclasses import dataclass
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys
import tempfile
from typing import Iterator


ROOT = Path(__file__).resolve().parent.parent
MAIN, CI = ROOT / "engine", ROOT / "engine-ci"
BUILD_HEADER = "src/xrCore/raylink_build.h"
BUILD_DEFINE = re.compile(rb"(?m)^(#define[ \t]+RAYLINK_BUILD[ \t]+)([0-9]+)(?=[ \t]*\r?$)")
SOURCE_ROOTS = ("src", "sdk")
BUILD_SUFFIXES = frozenset({".asm", ".c", ".cc", ".cpp", ".cxx", ".h", ".hpp", ".inl", ".inc",
                            ".rc", ".sln", ".vcxproj", ".filters", ".props", ".targets", ".def",
                            ".lib", ".natvis", ".idl", ".bat", ".cmd", ".ps1", ".py"})


class SyncError(Exception):
    pass


def git(root: Path, *args: str, data: bytes | None = None) -> bytes:
    done = subprocess.run(["git", "--no-optional-locks", "-C", str(root), *args], input=data,
                          capture_output=True, check=False)
    if done.returncode:
        raise SyncError(done.stderr.decode("utf-8", "replace").strip())
    return done.stdout


def paths(raw: bytes) -> list[str]:
    return [part.decode("utf-8", "surrogateescape") for part in raw.split(b"\0") if part]


def commit_id(root: Path) -> str:
    return git(root, "rev-parse", "--verify", "HEAD^{commit}").strip().decode("ascii")


def tree_blobs(engine: Path, head: str) -> dict[str, str]:
    result = {}
    for entry in paths(git(engine, "ls-tree", "-rz", "--full-tree", head)):
        info, name = entry.split("\t", 1)
        _, kind, oid = info.split()
        if kind == "blob":
            result[name] = oid
    return result


def read_blobs(root: Path, oids: set[str]) -> dict[str, bytes]:
    if not oids:
        return {}
    output = git(root, "cat-file", "--batch", data="".join(f"{oid}\n" for oid in sorted(oids)).encode("ascii"))
    blobs = {}
    offset = 0
    while offset < len(output):
        end = output.index(b"\n", offset)
        header = output[offset:end].split()
        if len(header) != 3 or header[1] != b"blob":
            raise SyncError(f"Expected a Git blob, got {output[offset:end]!r}")
        oid, _, size = header
        start = end + 1
        offset = start + int(size) + 1
        blobs[oid.decode("ascii")] = output[start:offset - 1]
    return blobs


def in_sources(name: str) -> bool:
    return name.partition("/")[0].lower() in SOURCE_ROOTS


def build_input(name: str) -> bool:
    return in_sources(name) and (
        name.lower().startswith("sdk/") or PurePosixPath(name).suffix.lower() in BUILD_SUFFIXES
    )


def index_blobs(ci: Path) -> tuple[dict[str, str], set[str]]:
    result, hidden = {}, set()
    for entry in paths(git(ci, "ls-files", "-v", "--stage", "-z")):
        meta, name = entry.split("\t", 1)
        flag, mode, oid, stage = meta.split()
        if flag == "S" or flag.islower():
            hidden.add(name)
        if stage == "0" and mode != "160000":
            result[name] = oid
    return result, hidden


def untracked_paths(ci: Path) -> set[str]:
    return set(paths(git(ci, "ls-files", "--others", "--exclude-standard", "-z")))


def newline_normal(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n") if b"\0" not in data else data


def same_bytes(actual: bytes, expected: bytes) -> bool:
    return actual == expected or newline_normal(actual) == newline_normal(expected)


def label_match(data: bytes) -> re.Match[bytes]:
    matches = list(BUILD_DEFINE.finditer(data))
    if len(matches) != 1:
        raise SyncError(f"{BUILD_HEADER} must have exactly one numeric RAYLINK_BUILD definition")
    return matches[0]


def with_label(data: bytes, label: bytes) -> bytes:
    match = label_match(data)
    return data[:match.start(2)] + label + data[match.end(2):]


def same_build_header(actual: bytes, expected: bytes) -> bool:
    try:
        return same_bytes(with_label(actual, b"0"), with_label(expected, b"0"))
    except SyncError:
        return False


@dataclass(frozen=True)
class SourceDelta:
    missing: tuple[str, ...]
    differs: tuple[str, ...]
    extra: tuple[str, ...]
    mtimes: dict[str, int]

    def show(self) -> None:
        for label, entries in (("MISSING", self.missing), ("DIFFERS", self.differs), ("EXTRA", self.extra)):
            for name in entries:
                print(f"{label}: {name}")
        print(f"total {len(self.missing) + len(self.differs) + len(self.extra)}")


def path_key(name: str) -> str:
    return name.casefold() if os.name == "nt" else name


def _source_delta(engine: Path, ci: Path, heads: dict[str, str], index: dict[str, str],
                  hidden: set[str], untracked: set[str]) -> SourceDelta:
    heads = {name: oid for name, oid in heads.items() if in_sources(name)}
    indexed = {path_key(name): oid for name, oid in index.items()}
    changed = {path_key(name) for name in paths(git(ci, "diff-files", "--name-only", "-z", "--", *SOURCE_ROOTS))}
    changed.update(path_key(name) for name in hidden)
    compare = {}
    missing, differs = [], []
    mtimes = {}
    for name, oid in sorted(heads.items()):
        key = path_key(name)
        target = ci / name
        try:
            info = target.lstat()
        except (FileNotFoundError, NotADirectoryError):
            missing.append(name)
            continue
        if is_reparse(info):
            differs.append(name)
            continue
        if not stat.S_ISREG(info.st_mode):
            missing.append(name)
            continue
        mtimes[name] = info.st_mtime_ns
        if name == BUILD_HEADER or key in changed or key not in indexed:
            compare[name] = oid
        elif indexed[key] != oid:
            differs.append(name)
    expected = read_blobs(engine, set(compare.values()))
    for name, oid in compare.items():
        target = ci / name
        actual = target.read_bytes()
        matches = same_build_header if name == BUILD_HEADER else same_bytes
        if not matches(actual, expected[oid]):
            differs.append(name)
    known = {path_key(name) for name in heads}
    candidates = {name for name in index if in_sources(name)} | {name for name in untracked if build_input(name)}
    extra = sorted(name for name in candidates if path_key(name) not in known and (ci / name).exists())
    return SourceDelta(tuple(missing), tuple(sorted(differs)), tuple(extra), mtimes)


def source_delta(engine: Path, ci: Path, head: str) -> SourceDelta:
    """Compare the canonical HEAD build-input paths with the CI index and working bytes."""
    index, hidden = index_blobs(ci)
    return _source_delta(engine, ci, tree_blobs(engine, head), index, hidden, untracked_paths(ci))


def is_reparse(info: os.stat_result) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def checked_path(root: Path, name: str) -> Path:
    parts = PurePosixPath(name).parts
    if not parts or any(part in {"/", ".."} or "\\" in part or ":" in part for part in parts):
        raise SyncError(f"Unsafe CI path: {name}")
    path = root
    for part in parts:
        path = path / part
        try:
            info = path.lstat()
        except (FileNotFoundError, NotADirectoryError):
            continue
        if is_reparse(info):
            raise SyncError(f"CI path traverses a symlink or junction: {path}")
    return path


def verify_worktree(engine: Path, ci: Path) -> None:
    if not ci.is_dir() or is_reparse(ci.lstat()) or not (ci / ".git").is_file():
        raise SyncError(f"{ci} must be a dedicated linked engine worktree")
    checked_path(ci, ".git")
    root, common = git(ci, "rev-parse", "--path-format=absolute", "--show-toplevel",
                       "--git-common-dir").decode("utf-8").splitlines()
    main, main_common = git(engine, "rev-parse", "--path-format=absolute", "--show-toplevel",
                           "--git-common-dir").decode("utf-8").splitlines()
    worktrees = paths(git(engine, "worktree", "list", "--porcelain", "-z"))
    if (Path(root).resolve() != ci.resolve() or Path(main).resolve() != engine.resolve()
            or Path(common).resolve() != Path(main_common).resolve()
            or not any(entry.startswith("worktree ") and Path(entry[9:]).resolve() == ci.resolve()
                       for entry in worktrees)):
        raise SyncError(f"{ci} is not a linked worktree of {engine}")
    if git(ci, "rev-parse", "--abbrev-ref", "HEAD").strip() != b"HEAD":
        raise SyncError(f"{ci} must be a detached engine worktree")


@contextmanager
def worktree_lock(ci: Path, dry: bool) -> Iterator[None]:
    if dry:
        yield
        return
    admin = Path(os.fsdecode(git(ci, "rev-parse", "--absolute-git-dir").rstrip(b"\n")))
    lock = admin / "ci_sync.lock"
    try:
        stream = lock.open("x", encoding="ascii")
    except FileExistsError as exc:
        raise SyncError(f"Another CI sync owns {lock}") from exc
    try:
        with stream:
            stream.write(f"{os.getpid()}\n")
            stream.flush()
            yield
    finally:
        lock.unlink()


def obsolete_paths(ci: Path, names: set[str], old: str) -> dict[str, bytes]:
    """A past CI checkout and matching bytes establish ownership of a leftover."""
    if not names:
        return {}
    revisions = tuple(dict.fromkeys(git(ci, "reflog", "show", "--format=%H", "HEAD").decode("ascii").splitlines()))
    queries = [(name, f"{revision}:{name}") for name in sorted(names) for revision in revisions if revision != old]
    if not queries:
        return {}
    payload = b"".join(os.fsencode(query) + b"\0" for _, query in queries)
    rows = paths(git(ci, "cat-file", "--batch-check", "-Z", data=payload))
    prior = {name: set() for name in names}
    for (name, _), row in zip(queries, rows, strict=True):
        fields = row.split()
        if len(fields) == 3 and fields[1] == "blob" and fields[2].isdigit():
            prior[name].add(fields[0])
    blobs = read_blobs(ci, set().union(*prior.values()))
    managed = {}
    for name, oids in prior.items():
        target = checked_path(ci, name)
        if oids and stat.S_ISREG(target.lstat().st_mode):
            data = target.read_bytes()
            if any(same_bytes(data, blobs[oid]) for oid in oids):
                managed[name] = data
    return managed


def write_header(path: Path, data: bytes) -> None:
    # Replace the file atomically and leave other hard links untouched.
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temp = Path(stream.name)
        try:
            stream.write(data)
        except BaseException:
            stream.close()
            temp.unlink()
            raise
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def sync(engine: Path, ci: Path, *, build: int, dry: bool) -> None:
    head = commit_id(engine)
    verify_worktree(engine, ci)
    with worktree_lock(ci, dry):
        sync_head(engine, ci, head, build, dry)


def sync_head(engine: Path, ci: Path, head: str, build: int, dry: bool) -> None:
    old = commit_id(ci)
    heads = tree_blobs(engine, head)
    index, hidden = index_blobs(ci)
    if hidden:
        raise SyncError("CI index hides paths: " + ", ".join(sorted(hidden)))
    changed = paths(git(ci, "status", "--porcelain=v1", "-z", "--no-renames",
                        "--untracked-files=no", "--ignore-submodules=none"))
    dirty = [entry[3:] for entry in changed if entry != f" M {BUILD_HEADER}"]
    if dirty:
        raise SyncError("CI worktree has local tracked changes: " + ", ".join(dirty))

    header = checked_path(ci, BUILD_HEADER)
    if BUILD_HEADER not in heads or BUILD_HEADER not in index or not header.is_file():
        raise SyncError(f"CI worktree or engine HEAD is missing {BUILD_HEADER}")
    before = header.read_bytes()
    expected = read_blobs(engine, {heads[BUILD_HEADER], index[BUILD_HEADER]})
    old_header = expected[index[BUILD_HEADER]]
    new_header = expected[heads[BUILD_HEADER]]
    if not same_build_header(before, old_header):
        raise SyncError(f"CI worktree has a local change beyond the numeric label: {BUILD_HEADER}")
    label = str(build).encode("ascii")
    label_match(new_header)

    untracked = untracked_paths(ci)
    canonical = {path_key(name) for name in heads}
    candidates = {name for name in untracked if build_input(name) and path_key(name) not in canonical}
    managed = obsolete_paths(ci, candidates, old)
    unexpected = sorted(untracked - managed.keys())
    if unexpected:
        raise SyncError("CI worktree has unexplained untracked paths: " + ", ".join(unexpected))

    old_paths = {path_key(name) for name in index}
    changed_paths = {name for name in heads.keys() | index.keys() if heads.get(name) != index.get(name)}
    for name in sorted(changed_paths):
        target = checked_path(ci, name)
        key = path_key(name)
        if key not in old_paths and target.exists() and (
            not target.is_dir() or not any(path.startswith(key + "/") for path in old_paths)
        ):
            raise SyncError(f"CI worktree has an ignored checkout conflict: {name}")

    print(f"engine HEAD: {head}")
    _source_delta(engine, ci, heads, index, hidden, untracked).show()
    if dry:
        for name in sorted(managed):
            print(f"would remove managed leftover: {name}")
        for name in sorted(changed_paths):
            if in_sources(name):
                continue
            action = "ADD" if name not in index else "DELETE" if name not in heads else "CHANGE"
            print(f"{action}: {name}")
        state = "unchanged" if old == head and not managed and before == with_label(before, label) else "would be written"
    else:
        if old != head:
            if changed:
                write_header(header, with_label(before, label_match(old_header)[2]))
            try:
                git(ci, "-c", f"core.hooksPath={os.devnull}", "switch", "--detach", "--no-overwrite-ignore", head)
            except SyncError:
                if changed and commit_id(ci) == old:
                    write_header(header, before)
                raise
        current = header.read_bytes()
        if not same_build_header(current, new_header):
            raise SyncError(f"CI checkout did not supply the selected build header: {BUILD_HEADER}")
        numbered = with_label(current, label)
        state = "unchanged"
        # Removing an input invalidates an old link even if the surviving inputs have the same bytes.
        if numbered != current or old != head or managed:
            write_header(header, numbered)
            state = "written"
        for name, data in managed.items():
            target = checked_path(ci, name)
            if not stat.S_ISREG(target.lstat().st_mode) or target.read_bytes() != data:
                raise SyncError(f"Managed leftover changed during sync: {name}")
            target.unlink()
            print(f"removed managed leftover: {name}")
    print(f"engine build: RayLink Engine {'b%d' % build if build else 'dev'} ({BUILD_HEADER} {state})")


def build_number(value: str) -> int:
    if not re.fullmatch(r"[1-9][0-9]{0,5}", value):
        raise argparse.ArgumentTypeError("expected a build number from 1 through 999999")
    return int(value)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry", action="store_true", help="List changes without writing files")
    parser.add_argument("--committed", action="store_true", help="Sync engine HEAD (also the default)")
    parser.add_argument("--build", default=0, type=build_number, help="Positive release build number, omitted for dev")
    args = parser.parse_args()
    try:
        sync(MAIN, CI, build=args.build, dry=args.dry)
    except (SyncError, OSError) as exc:
        print(f"ci_sync: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
