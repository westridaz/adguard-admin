"""On-disk domain storage.

Each source keeps one file of sorted, unique domains. A refresh writes a new
file next to it and swaps it in with a rename, so a list being published while
a refresh runs always reads a complete file (a reader that already opened the
old file keeps it). Merging several sources into one list is a streaming merge
of sorted files, so a list of millions of domains never has to fit in memory.
"""
from __future__ import annotations

import heapq
import os
import re
import tempfile
from pathlib import Path
from typing import Iterable, Iterator

from ..config import settings

_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


def _dir() -> Path:
    path = Path(settings.resolved_lists_dir) / "sources"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _file(key: str) -> Path:
    if not _KEY_RE.fullmatch(key):
        raise ValueError(f"invalid source key {key!r}")
    return _dir() / f"{key}.txt"


def read(key: str) -> Iterator[str]:
    """Domains of a source in sorted order; empty if it was never refreshed."""
    path = _file(key)
    try:
        fh = path.open("r", encoding="ascii", errors="replace")
    except FileNotFoundError:
        return
    with fh:
        for line in fh:
            line = line.strip()
            if line:
                yield line


def count(key: str) -> int:
    return sum(1 for _ in read(key))


def write(key: str, domains: Iterable[str]) -> tuple[int, int, int]:
    """Replace a source's domains. Returns (total, added, removed)."""
    unique = sorted(set(domains))
    path = _file(key)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=f".{key}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="ascii") as out:
            for d in unique:
                out.write(d + "\n")
        added, removed = _diff(read(key), iter(unique))
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise
    return len(unique), added, removed


def _diff(old: Iterator[str], new: Iterator[str]) -> tuple[int, int]:
    """(added, removed) between two sorted unique streams."""
    added = removed = 0
    a = next(old, None)
    b = next(new, None)
    while a is not None or b is not None:
        if b is None or (a is not None and a < b):
            removed += 1
            a = next(old, None)
        elif a is None or b < a:
            added += 1
            b = next(new, None)
        else:
            a = next(old, None)
            b = next(new, None)
    return added, removed


def merged(keys: Iterable[str], extra: Iterable[str] = ()) -> Iterator[str]:
    """Sorted union of several sources plus extra domains, each domain once."""
    streams = [read(k) for k in keys]
    extra_sorted = sorted(set(extra))
    if extra_sorted:
        streams.append(iter(extra_sorted))
    last = None
    for d in heapq.merge(*streams):
        if d != last:
            yield d
            last = d


def delete(key: str) -> None:
    try:
        _file(key).unlink()
    except FileNotFoundError:
        pass


def contains(key: str, candidates: Iterable[str]) -> set[str]:
    """Which of `candidates` are in the source. A plain substring search over the
    file (one domain per line), which is far quicker than parsing it."""
    wanted = [c for c in candidates if c]
    if not wanted:
        return set()
    try:
        data = _file(key).read_bytes()
    except FileNotFoundError:
        return set()
    data = b"\n" + data
    return {c for c in wanted if b"\n" + c.encode("ascii", "replace") + b"\n" in data}
