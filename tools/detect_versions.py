#!/usr/bin/env python3
"""Detect the Pine version of archived scripts that do not declare one.

A script without a valid ``//@version`` line gets its version from, in order:
the same code archived elsewhere with a version line, its syntax, the other
scripts of its repository, and finally the lowest version that supports its
syntax. Files without Pine code stay "unknown".
"""

from __future__ import annotations

import argparse
import hashlib
import re
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import NamedTuple

from archive_common import (
    DECLARATION_RE,
    OTHER_LANGUAGE_RE,
    ROOT,
    DownloadStore,
    declared_version,
    opening,
    strip_comments,
    version_range,
)
from build_index import build_index

# Languages that also use the .pine extension.
FOREIGN_CODE_RE = re.compile(r"[;{][ \t]*$|^[ \t]*(?:def|elif|let|fn|#import)\b", re.M)

# Shorter code can be equal by chance.
MIN_COPY_LENGTH = 60


class Script(NamedTuple):
    key: str
    script_type: str
    recorded: str
    declared: int | None
    digest: str
    low: int
    high: int
    has_declaration: bool
    is_code: bool


def read_script(root: Path, key: str, local_path: str, script_type: str, recorded: str) -> Script:
    text = opening((root / local_path).read_bytes().decode("utf-8", errors="ignore"))
    code = strip_comments(text)
    compact = re.sub(r"\s+", "", code)
    low, high = version_range(code)
    # A file that was not recognized as Pine needs syntax that only Pine has.
    is_code = bool(compact) and (
        script_type != "non_pine"
        or (
            (low >= 4 or high <= 4 or ":=" in code)
            and not OTHER_LANGUAGE_RE.search(text)
            and not FOREIGN_CODE_RE.search(code)
        )
    )
    return Script(
        key, script_type, recorded, declared_version(text),
        hashlib.sha256(compact.encode()).hexdigest() if len(compact) >= MIN_COPY_LENGTH else "",
        low, high, bool(DECLARATION_RE.search(code)), is_code,
    )


def read_batch(root: Path, rows: list[tuple[str, str, str, str]]) -> list[Script]:
    return [read_script(root, *row) for row in rows]


def repository(key: str) -> str:
    """Return the repository part of an item key, or an empty string for other sites."""
    return key.rsplit(":", 1)[0] if key.startswith(("github:", "gitlab:")) else ""


def most_common(versions: Counter[int], low: int, high: int) -> int | None:
    fitting = [(count, version) for version, count in versions.items() if low <= version <= high]
    return max(fitting)[1] if fitting else None


def detect(scripts: list[Script]) -> dict[str, tuple[str, str]]:
    """Return {item key: (version, evidence)} for every script that needs detection or a correction."""
    copies: dict[str, Counter[int]] = defaultdict(Counter)
    siblings: dict[str, Counter[int]] = defaultdict(Counter)
    for script in scripts:
        if script.declared:
            copies[script.digest][script.declared] += 1
            siblings[repository(script.key)][script.declared] += 1
    copies.pop("", None)
    siblings.pop("", None)

    found = {}
    for script in scripts:
        low, high = script.low, script.high
        if script.declared:
            if script.is_code and script.recorded != f"v{script.declared}":
                found[script.key] = (f"v{script.declared}", "version line that is not at the start of a line")
        elif not script.is_code:
            found[script.key] = ("unknown", "no Pine code")
        elif script.key.startswith("tv:"):
            # TradingView compiled these without a version line, which means v1.
            found[script.key] = ("v1", "published without a version line")
        elif version := most_common(copies.get(script.digest, Counter()), 1, 6):
            found[script.key] = (f"v{version}", "same code with a version line")
        elif low == high or (low == 1 and high <= 4 and script.has_declaration):
            found[script.key] = (f"v{low}", "syntax")
        elif version := most_common(siblings.get(repository(script.key), Counter()), low, high):
            found[script.key] = (f"v{version}", "syntax and repository")
        else:
            found[script.key] = (f"v{low}", "lowest version that supports the syntax")
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=ROOT, help="Archive root (default: this repository).")
    parser.add_argument("--workers", type=int, default=4, help="Processes that read files (default: 4).")
    parser.add_argument("--dry-run", action="store_true", help="Show the result without saving it.")
    args = parser.parse_args()

    with DownloadStore(args.root) as store:
        rows = store.conn.execute(
            "SELECT item_key, local_path, script_type, pine_version FROM downloads WHERE status = 'ok'"
        ).fetchall()
        batches = [rows[start : start + 1000] for start in range(0, len(rows), 1000)]
        with ProcessPoolExecutor(max(1, args.workers)) as pool:
            results = pool.map(read_batch, [args.root] * len(batches), batches)
            scripts = [script for batch in results for script in batch]
        found = detect(scripts)
        changes = [(found[s.key][0], s.key) for s in scripts if s.key in found and found[s.key][0] != s.recorded]
        for (version, evidence), count in sorted(Counter(found.values()).items()):
            print(f"[versions] {version:<8} {count:>6}  {evidence}")
        print(f"[versions] checked={len(found)} | changed={len(changes)}", flush=True)
        if args.dry_run:
            return 0
        store.conn.executemany("UPDATE downloads SET pine_version = ? WHERE item_key = ?", changes)
    build_index(args.root)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
