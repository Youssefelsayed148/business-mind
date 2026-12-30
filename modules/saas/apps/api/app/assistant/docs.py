"""The platform's product documentation, searched by the assistant.

Plain Markdown in ``app/assistant/docs``, split at ``## `` headings and ranked by the words a
query shares with each section. It is about the product only: no customer data, no secrets.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

DOCS_DIR = Path(__file__).with_name("docs")
RESULTS = 3
# Words too common to say anything about which section is meant.
_STOP = frozenset(
    "a an and are can do does for how i in is it my of on or the to what with".split()
)


def _words(text: str) -> set[str]:
    # A trailing "s" is dropped so "bot" matches "bots".
    found = re.findall(r"[a-z0-9]+", text.lower())
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in found if w not in _STOP}


@lru_cache(maxsize=1)
def sections() -> tuple[tuple[str, str], ...]:
    """(title, body) of every section, the file's own heading leading each title."""
    out: list[tuple[str, str]] = []
    for path in sorted(DOCS_DIR.glob("*.md")):
        head, *parts = path.read_text(encoding="utf-8").split("\n## ")
        topic = head.strip().splitlines()[0].lstrip("# ").strip()
        for part in parts:
            title, _, body = part.partition("\n")
            out.append((f"{topic}: {title.strip()}", body.strip()))
    return tuple(out)


def search(query: str) -> str:
    """The best matching sections, a title match counting three times a body match."""
    wanted = _words(query[:200])
    scored = [
        (3 * len(wanted & _words(title)) + len(wanted & _words(body)), title, body)
        for title, body in sections()
    ]
    best = sorted((s for s in scored if s[0]), key=lambda s: -s[0])[:RESULTS]
    if not best:
        titles = "; ".join(title for title, _ in sections())
        return "No section matched. The documentation covers: " + titles
    return "\n\n".join(f"## {title}\n{body}" for _, title, body in best)
