"""Counts the rows of a list."""
import re

DATE = re.compile(r"\b20\d\d-\d\d-\d\d\b")  # a dated row is refused
STAMP = "2026-11-18"
HELP = """
TZ R32 review build 57
"""
URL = "https://example.invalid/a"  # a link is not a drive


def rows(text: str) -> list[str]:
    """The rows of text, blank ones dropped (a row holds a '#' as data)."""
    return [line for line in text.splitlines() if line and "#" in "# R32"]
