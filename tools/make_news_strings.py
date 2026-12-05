"""Refresh the shared journal strings in both existing news locale tables."""
import argparse
from pathlib import Path
import re
import sys
from xml.sax.saxutils import escape


ROOT = Path(__file__).resolve().parents[1]
TEXT = ROOT / "gamedata" / "configs" / "text"

STRINGS = (
    ("st_coop_news_task_new_by", "%s took a task", "%s взял задание"),
    ("st_coop_news_task_complete_by", "%s completed a task", "%s выполнил задание"),
    ("st_coop_news_task_fail_by", "%s failed a task", "%s провалил задание"),
    ("st_coop_news_task_cancel_by", "%s cancelled a task", "%s отменил задание"),
    ("st_coop_news_article_caption", "Encyclopedia", "Энциклопедия"),
    ("st_coop_news_article_by", "New article: %s (opened by %s)", "Новая статья: %s (открыл %s)"),
    ("st_coop_news_articles_many", "New articles: %s (opened by the group)", "Новых статей: %s (открыла группа)"),
)


def render(current: bytes, idx: int) -> bytes:
    """Replace the journal rows in place so entries maintained by other features stay intact."""
    text = current.decode("cp1251").replace("\r\n", "\n")
    for row in STRINGS:
        key = row[0]
        pattern = rf'(?m)^[ \t]*<string id="{re.escape(key)}">\s*<text>[^<]*</text>\s*</string>'
        replacement = f'\t<string id="{key}">\n\t\t<text>{escape(row[idx])}</text>\n\t</string>'
        text, count = re.subn(pattern, lambda _: replacement, text)
        if count != 1:
            raise ValueError(f"expected one string entry for {key}, found {count}")
    newline = "\r\n" if b"\r\n" in current else "\n"
    return text.replace("\n", newline).encode("cp1251")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="report stale locale files without writing them")
    args = parser.parse_args()
    pending = {}
    invalid = False
    for idx, lang in enumerate(("eng", "rus"), start=1):
        out = TEXT / lang / "st_coop_news.xml"
        try:
            current = out.read_bytes()
            expected = render(current, idx)
        except (OSError, ValueError) as exc:
            print(f"{out.relative_to(ROOT)}: {exc}", file=sys.stderr)
            invalid = True
            continue
        if current.replace(b"\r\n", b"\n") != expected.replace(b"\r\n", b"\n"):
            pending[out] = expected

    if args.check:
        for path in pending:
            print(f"{path.relative_to(ROOT)}: stale; run tools/make_news_strings.py", file=sys.stderr)
        return int(invalid or bool(pending))
    if invalid:
        return 1
    for path, data in pending.items():
        path.write_bytes(data)
        print("wrote", path.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
