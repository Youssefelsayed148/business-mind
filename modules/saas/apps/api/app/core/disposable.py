"""Disposable mail domains (W1.3, decision D2): a small reviewed static list, no network call.

The list lives in ``disposable_domains.txt`` next to this file. A listed domain also blocks its
subdomains. Matching is on the part after the last ``@``, lowercased; an address with no usable
domain is treated as not disposable (the e-mail validator refuses it elsewhere).
"""

from functools import lru_cache
from pathlib import Path

LIST_PATH = Path(__file__).with_name("disposable_domains.txt")


@lru_cache(maxsize=1)
def disposable_domains() -> frozenset[str]:
    lines = LIST_PATH.read_text(encoding="utf-8").splitlines()
    return frozenset(line.strip().lower() for line in lines if line.strip() and line[0] != "#")


def is_disposable(email: str) -> bool:
    domain = email.rsplit("@", 1)[-1].strip().lower().rstrip(".") if "@" in email else ""
    if not domain:
        return False
    listed = disposable_domains()
    parts = domain.split(".")
    return any(".".join(parts[i:]) in listed for i in range(len(parts)))
