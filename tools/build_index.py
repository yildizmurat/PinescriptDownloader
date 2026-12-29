#!/usr/bin/env python3
"""Write the index files, ranked lists, Pine versions, and totals from the downloads database."""

from __future__ import annotations

import argparse
import csv
import json
import sqlite3
from collections import Counter
from pathlib import Path

from archive_common import ROOT, TRADINGVIEW_CATALOG, DownloadStore, add_pine_versions, write_json

COLUMNS = ("item_key", "script_type", "pine_version", "domain", "bytes", "url", "local_path")

POPULAR_COUNT = 2000


def write_tradingview_lists(root: Path, archived: dict[str, tuple[str, str]]) -> None:
    """Write the most-liked scripts and all strategies, ranked by likes.

    ``archived`` maps a script ID to its Pine version and path.
    """
    catalog = root / TRADINGVIEW_CATALOG / "catalog.sqlite"
    if not catalog.exists() or not archived:
        return
    conn = sqlite3.connect(f"{catalog.resolve().as_uri()}?mode=ro", uri=True, timeout=30.0)
    try:
        scripts = conn.execute(
            "SELECT id, likes, script_type, author, title, url FROM scripts WHERE access_code = 1 ORDER BY likes DESC, id"
        ).fetchall()
    finally:
        conn.close()
    scripts = [row for row in scripts if row[0] in archived]
    lists = {
        "popular_scripts.csv": scripts[:POPULAR_COUNT],
        "strategies.csv": [row for row in scripts if row[2] == "strategy"],
    }
    for name, selected in lists.items():
        with (root / TRADINGVIEW_CATALOG / name).open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(("rank", "id", "likes", "script_type", "author", "title", "url", "pine_version", "local_path"))
            writer.writerows((rank, *row, *archived[row[0]]) for rank, row in enumerate(selected, 1))


def build_index(root: Path, verify: bool = False) -> dict[str, object]:
    """Export one CSV per site plus totals. ``verify`` also checks that every file exists."""
    index_dir = root / "catalogs" / "index"
    index_dir.mkdir(parents=True, exist_ok=True)
    with DownloadStore(root) as store:
        rows = store.conn.execute(
            f"SELECT site, {', '.join(COLUMNS)} FROM downloads WHERE status = 'ok' ORDER BY site, local_path"
        ).fetchall()
        failures = dict(
            store.conn.execute("SELECT site, COUNT(*) FROM downloads WHERE status != 'ok' GROUP BY site").fetchall()
        )

    by_site: dict[str, list[tuple[object, ...]]] = {}
    for site, *row in rows:
        by_site.setdefault(site, []).append(tuple(row))
    for site, site_rows in by_site.items():
        with (index_dir / f"{site}.csv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(COLUMNS)
            writer.writerows(site_rows)

    write_tradingview_lists(root, {row[1].removeprefix("tv:"): (row[3], row[7]) for row in rows if row[0] == "tradingview"})
    add_pine_versions(root)

    summary: dict[str, object] = {
        "total_files": len(rows),
        "total_bytes": sum(row[5] for row in rows),
        "files_by_site": {site: len(site_rows) for site, site_rows in by_site.items()},
        "unavailable_by_site": failures,
        "by_script_type": dict(Counter(row[2] for row in rows).most_common()),
        "by_pine_version": dict(sorted(Counter(row[3] for row in rows).items())),
        "by_domain": dict(Counter(row[4] for row in rows if row[4]).most_common()),
    }
    if verify:
        missing = [row[7] for row in rows if not (root / row[7]).is_file()]
        summary["missing_files"] = len(missing)
        for path in missing[:20]:
            print(f"[index] missing: {path}")
    write_json(root / "catalogs" / "summary.json", summary)
    print(f"[index] {json.dumps(summary)}", flush=True)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT, help="Archive root (default: this repository).")
    parser.add_argument("--verify", action="store_true", help="Check that every indexed file exists.")
    args = parser.parse_args()
    return 1 if build_index(args.root, args.verify).get("missing_files") else 0


if __name__ == "__main__":
    raise SystemExit(main())
