"""CLAUDE.md loads into every session, so it stays small; the docs it points to stay reachable.

CLAUDE.md holds session-critical rules only. Reference material lives in docs/
and is linked from it (gh-103). These tests keep that split from eroding:
a size budget, and a check that every relative link in the three docs resolves.
"""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
LINKED_DOCS = ["CLAUDE.md", "docs/ARCHITECTURE.md", "docs/MOBILE.md"]

# CLAUDE.md was 32.6 KB before gh-103 trimmed it to ~12 KB. Raise this only
# deliberately: move reference detail to docs/ instead.
CLAUDE_MD_MAX_BYTES = 14_000

_LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")


def _relative_links(text: str) -> list[str]:
    links = []
    for target in _LINK.findall(text):
        if target.startswith(("http://", "https://", "mailto:", "#")):
            continue
        links.append(target.split("#", 1)[0])
    return links


@pytest.mark.parametrize("doc", LINKED_DOCS)
def test_relative_links_resolve(doc):
    path = ROOT / doc
    if not path.exists():
        pytest.skip(f"{doc} not present")
    missing = [
        target
        for target in _relative_links(path.read_text())
        if not (path.parent / target).exists()
    ]
    assert not missing, f"{doc} links to missing files: {missing}"


def test_claude_md_within_size_budget():
    size = len((ROOT / "CLAUDE.md").read_bytes())
    assert size <= CLAUDE_MD_MAX_BYTES, (
        f"CLAUDE.md is {size} bytes (budget {CLAUDE_MD_MAX_BYTES}). It loads into "
        "every session: keep rules there and move reference detail to docs/."
    )
