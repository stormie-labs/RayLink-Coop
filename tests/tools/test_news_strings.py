"""The journal string generator preserves both checked-in locale tables."""
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "tools" / "make_news_strings.py"
LOCALES = tuple(Path("gamedata/configs/text") / lang / "st_coop_news.xml" for lang in ("eng", "rus"))


def run_generator(tool, cwd, *args):
    return subprocess.run(
        [sys.executable, "-I", str(tool), *args],
        cwd=cwd, capture_output=True, check=False,
    )


def test_news_check_matches_both_tracked_locales(tmp_path):
    result = run_generator(TOOL, tmp_path, "--check")
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("stale", LOCALES, ids=["eng", "rus"])
def test_news_check_refuses_a_stale_locale_without_writing(tmp_path, stale):
    checkout = tmp_path / "checkout with spaces"
    tool = checkout / "tools" / TOOL.name
    tool.parent.mkdir(parents=True)
    shutil.copyfile(TOOL, tool)
    for locale in LOCALES:
        copy = checkout / locale
        copy.parent.mkdir(parents=True)
        data = (ROOT / locale).read_bytes()
        assert b"\r\n" in data
        if locale == stale:
            start = data.index(b"<text>")
            end = data.index(b"</text>", start)
            data = data[:start] + b"<text>Stale" + data[end:]
        copy.write_bytes(data)

    before = [(checkout / locale).read_bytes() for locale in LOCALES]
    result = run_generator(tool, tmp_path, "--check")
    assert result.returncode != 0
    assert stale.as_posix().encode("ascii") in result.stderr.replace(b"\\", b"/")
    assert [(checkout / locale).read_bytes() for locale in LOCALES] == before

    result = run_generator(tool, tmp_path)
    assert result.returncode == 0, result.stderr
    assert [(checkout / locale).read_bytes() for locale in LOCALES] == [
        (ROOT / locale).read_bytes() for locale in LOCALES
    ]
