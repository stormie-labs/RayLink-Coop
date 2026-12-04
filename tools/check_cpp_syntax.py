"""Check working engine sources with /Zs using recorded CI compiler commands."""
import argparse
from contextlib import nullcontext
from dataclasses import dataclass
import locale
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from check_gates import vcvars


ROOT = Path(__file__).resolve().parents[1]
TLOG = "CL.command.1.tlog"
TOKEN = re.compile(r'(?:[^\s"]+|"(?:\\.|[^"\\])*")+')
OUTPUT_VALUE = ("Fo", "Fe", "Fd", "Fa", "Fi", "Fm", "Fp", "FR", "Fr", "Yu", "Yc", "Yl",
                "sourceDependencies", "scanDependencies", "ifcOutput", "doc")
OUTPUT_FLAG = re.compile(r"^(?:c|Zs|Zi|ZI|Z7|Y[-d]|GL-?|MP\d*|LDd?|FA[csu]*|E|EP|P|"
                         r"ifcOnly|analyze(?::.*)?|module:output.*)$")


class SyntaxInputError(Exception):
    pass


@dataclass(frozen=True)
class RecordedCommand:
    project: str
    flags: str


def command_flags(command: str, sources: list[str]) -> str:
    # A tracking record can name several sources sharing the same options.
    for source in sources:
        pattern = rf'(?<!\S)(?:"{re.escape(source)}"|{re.escape(source)})(?=\s|$)'
        command = re.sub(pattern, "", command, flags=re.IGNORECASE)
    return command


def load_commands(ci: Path, configuration: str) -> dict[Path, RecordedCommand]:
    provider = ci / "_build" / "intermediate" / configuration
    tlogs = sorted(provider.glob(f"*/*.tlog/{TLOG}"))
    if not tlogs:
        raise SyntaxInputError(f"no {TLOG} under {provider}; build the CI provider first")
    commands = {}
    for tlog in tlogs:
        project = tlog.parents[1].name
        lines = tlog.read_text(encoding="utf-16").splitlines()
        for index, line in enumerate(lines[:-1]):
            if not line.startswith("^"):
                continue
            sources = [source.strip('"') for source in line[1:].split("|")]
            flags = command_flags(lines[index + 1], sources)
            if not flags.strip() or flags.startswith("^"):
                continue
            for source in sources:
                path = Path(source)
                if path.is_relative_to(ci):
                    commands[path.relative_to(ci)] = RecordedCommand(project, flags)
    if not commands:
        raise SyntaxInputError(f"no recorded commands for CI sources under {provider}")
    return commands


def pick(commands: dict[Path, RecordedCommand], source: Path) -> tuple[RecordedCommand, str]:
    if source in commands:
        return commands[source], "own"
    for folder in source.parents:
        if folder == Path("src"):
            break
        near = [name for name in commands if name.is_relative_to(folder) and name.suffix.lower() == source.suffix.lower()]
        if near:
            closest = min(near, key=lambda name: (len(name.relative_to(folder).parts), name))
            return commands[closest], f"borrowed from {closest.as_posix()}"
    raise SyntaxInputError(f"{source}: no recorded command for this folder")


def quoted(path: Path) -> str:
    text = str(path)
    if text.endswith("\\"):
        text += "\\"
    return f'"{text}"'


def include_args(value: str, engine: Path, ci: Path, project_dir: Path) -> list[str]:
    include = Path(value.strip('"'))
    if not include.is_absolute():
        include = project_dir / include
    include = Path(os.path.normpath(include))
    if include.is_relative_to(engine):
        return ["/I" + quoted(include), "/I" + quoted(ci / include.relative_to(engine))]
    if include.is_relative_to(ci):
        return ["/I" + quoted(engine / include.relative_to(ci)), "/I" + quoted(include)]
    return ["/I" + quoted(include)]


def syntax_flags(command: str, engine: Path, ci: Path, project_dir: Path) -> list[str]:
    tokens = TOKEN.findall(command)
    result = ["/Zs"]
    index = 0
    while index < len(tokens):
        token = tokens[index]
        index += 1
        flag = token[1:] if token.startswith(("/", "-")) else ""
        if flag.lower() == "link":
            break
        if OUTPUT_FLAG.fullmatch(flag):
            continue
        output = next((prefix for prefix in OUTPUT_VALUE if flag.startswith(prefix)), None)
        if output:
            if flag == output and index < len(tokens) and not tokens[index].startswith(("/", "-")):
                index += 1
            continue
        if flag.startswith("I"):
            value = flag[1:]
            if not value:
                if index >= len(tokens):
                    raise SyntaxInputError("an /I option has no include directory")
                value = tokens[index]
                index += 1
            result.extend(include_args(value, engine, ci, project_dir))
        elif token.startswith("@"):
            raise SyntaxInputError("an embedded compiler response file cannot be checked for output options")
        else:
            result.append(token)
    return result


def compiler_environment() -> tuple[Path, dict[str, str]]:
    setup = vcvars()
    if not setup or not setup.is_file():
        raise SyntaxInputError("vcvars64.bat not found. Set VCVARS to the MSVC environment script.")
    done = subprocess.run(f'cmd /d /u /c "call "{setup}" >nul && set"', capture_output=True, check=False)
    env = dict(line.split("=", 1) for line in done.stdout.decode("utf-16-le", "replace").splitlines()
               if "=" in line and not line.startswith("="))
    path = next((value for key, value in env.items() if key.upper() == "PATH"), "")
    cl = shutil.which("cl.exe", path=path) if path else None
    if done.returncode or not cl:
        detail = done.stderr.decode(locale.getpreferredencoding(False), "replace").strip()
        raise SyntaxInputError(f"could not load the MSVC compiler from {setup}: {detail or 'cl.exe missing'}")
    return Path(cl), {key.upper(): value for key, value in env.items() if key.upper() not in {"CL", "_CL_"}}


def shared_includes(engine: Path, ci: Path) -> list[str]:
    # Supply the inherited Common.props include directories omitted from CL tracking records.
    paths = ("src/3rd party", "src/3rd party/icu/include", "sdk/include", "sdk/include/OpenAutomate",
             "sdk/include/nvapi", "sdk/include/dxsdk")
    return [str(root / folder) for folder in paths for root in (engine, ci)]


def show(line: str) -> None:
    """Prints a line of cl.exe text in the console's own encoding: text decoded with replacement characters, which a
    cp1251 console cannot show, must not end the sweep as an input error."""
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    print(line.encode(encoding, "replace").decode(encoding))


def sweep(engine: Path, ci: Path, configuration: str, sources: list[Path], out: Path) -> int:
    commands = load_commands(ci, configuration)
    planned = []
    failed = 0
    projects: dict[str, Path] = {}
    for source in sources:
        try:
            if source.is_absolute() or not source.is_relative_to("src") or ".." in source.parts:
                raise SyntaxInputError(f"{source}: expected a source path relative to the engine root")
            if not (engine / source).is_file():
                raise SyntaxInputError(f"{source}: no such engine source")
            command, how = pick(commands, source)
            if command.project not in projects:
                matches = sorted((engine / "src").rglob(f"{command.project}.vcxproj"))
                # The solution builds a project from its own folder (src\xrGame\xrGame.vcxproj); a copy of the
                # project for another toolset (src\xrGame\vs2022\xrGame.vcxproj) is not what the build recorded.
                own = [match for match in matches if match.parent.name.lower() == command.project.lower()]
                if len(own) == 1:
                    matches = own
                if len(matches) != 1:
                    raise SyntaxInputError(f"{source}: expected one {command.project}.vcxproj under {engine / 'src'}")
                projects[command.project] = matches[0].parent
            cwd = projects[command.project]
            flags = syntax_flags(command.flags, engine, ci, cwd)
            planned.append((source, how, cwd, flags))
        except SyntaxInputError as exc:
            print(f"[zs] {exc}", file=sys.stderr)
            failed += 1
    if planned:
        compiler, env = compiler_environment()
        includes = shared_includes(engine, ci)
        if env.get("INCLUDE"):
            includes.append(env["INCLUDE"])
        env["INCLUDE"] = os.pathsep.join(includes)
        for number, (source, how, cwd, flags) in enumerate(planned):
            response = out / f"zs_{number}.rsp"
            response.write_text(" ".join([*flags, quoted(engine / source)]) + "\n",
                                encoding="mbcs" if os.name == "nt" else "utf-8")
            print(f"[zs] {source} ({cwd.name}, command {how})", flush=True)
            done = subprocess.run([str(compiler), f"@{response}"], cwd=cwd, env=env, capture_output=True, check=False)
            lines = (done.stdout + done.stderr).decode(locale.getpreferredencoding(False), "replace").splitlines()
            for line in lines[:60]:
                show(f"  {line}")
            if len(lines) > 60:
                print(f"  ... {len(lines) - 60} more lines")
            if done.returncode:
                failed += 1
            print(f"[zs] {'FAILED' if done.returncode else 'ok'}: {source}")
    print(f"[zs] {len(sources)} file(s), {failed} failed")
    return int(failed != 0)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine-root", type=Path, default=ROOT / "engine")
    parser.add_argument("--ci-root", type=Path, default=ROOT / "engine-ci")
    parser.add_argument("--configuration", default="Release-AVX", help="CI Release project configuration")
    parser.add_argument("--out", type=Path, default=os.environ.get("COOP_ZS_OUT"))
    parser.add_argument("sources", type=Path, nargs="+", help="Source paths relative to the engine root")
    args = parser.parse_args(argv)
    if not re.fullmatch(r"Release[0-9A-Za-z-]*", args.configuration):
        parser.error("--configuration must identify a Release CI configuration")
    try:
        out = args.out.resolve() if args.out else None
        if out:
            out.mkdir(parents=True, exist_ok=True)
        with (nullcontext(str(out)) if out else tempfile.TemporaryDirectory(prefix="coop-zs-")) as directory:
            return sweep(args.engine_root.resolve(), args.ci_root.resolve(), args.configuration,
                         args.sources, Path(directory))
    except (SyntaxInputError, OSError, UnicodeError) as exc:
        print(f"[zs] {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
