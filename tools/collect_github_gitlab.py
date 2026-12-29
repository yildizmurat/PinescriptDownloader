#!/usr/bin/env python3
"""Collect Pine Script (.pine / .pinescript) file URLs from GitHub and GitLab."""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from archive_common import GIT_CATALOG, ROOT, USER_AGENT, add_pine_versions, github_token, is_excluded

DEFAULT_OUT_DIR = ROOT / GIT_CATALOG
PINE_EXTENSIONS = (".pine", ".pinescript")

# Deleted, empty, or invalid repositories. Any other failure is temporary, so the
# repository stays queued for the next run.
PERMANENT_STATUSES = (404, 409, 422, 451)

GITHUB_REPO_QUERIES = [
    "pinescript",
    "pine-script",
    "topic:pinescript",
    "topic:pine-script",
    "topic:tradingview",
    '"pine script"',
    "tradingview indicator",
    "tradingview strategy",
    '"tradingview pine"',
    "pinescript-indicators",
    "pinescript-strategies",
    "tradingview-indicators",
    "tradingview-strategies",
    "pine-script-v5",
    "pinescript-v5",
    '"tradingview script"',
    "pine_script",
    "topic:pine-script-v5",
    "topic:tradingview-indicators",
    "topic:tradingview-strategies",
    '"smc indicator"',
    '"ict indicator"',
    '"supertrend pine"',
    '"ema crossover pine"',
    '"rsi divergence pine"',
    '"backtest pine"',
    '"pine library"',
    "pine-script-indicators",
    "pine-script-strategies",
    "tradingview-pine-scripts",
    "pinescript-v6",
    "tradingview-script",
    "pinescript-library",
    "pine-v5",
    "pine-v6",
    "tradingview-alerts",
    "pinescript-strategy",
    "pinescript-indicator",
    "pine-indicators",
]

GITHUB_DATE_SLICES = [
    "created:<=2019-12-31",
    "created:2020-01-01..2021-12-31",
    "created:2022-01-01..2022-12-31",
    "created:2023-01-01..2023-12-31",
    "created:2024-01-01..2024-12-31",
    "created:2025-01-01..2025-12-31",
    "created:2026-01-01..2026-03-31",
    "created:2026-04-01..2026-06-30",
    "created:2026-07-01..2026-09-30",
    "created:>=2026-10-01",
]

GITHUB_CODE_QUERIES = [
    "extension:pine",
    "extension:pinescript",
    'extension:pine "//@version=6"',
    'extension:pine "//@version=5"',
    'extension:pine "//@version=4"',
    "extension:pine strategy",
    "extension:pine indicator",
    "extension:pine study",
    'extension:pine "strategy.entry"',
    'extension:pine "ta."',
    'extension:pine "request.security"',
    'extension:pine "library("',
    'extension:pine "//@version=3"',
    'extension:pine "plotshape"',
    'extension:pine "input."',
    "extension:pine size:0..800",
    "extension:pine size:801..1500",
    "extension:pine size:1501..2500",
    "extension:pine size:2501..4000",
    "extension:pine size:4001..6000",
    "extension:pine size:6001..9000",
    "extension:pine size:9001..14000",
    "extension:pine size:14001..22000",
    "extension:pine size:22001..40000",
    "extension:pine size:>40000",
    'extension:pine "ta.rsi"',
    'extension:pine "ta.macd"',
    'extension:pine "ta.atr"',
    'extension:pine "ta.vwap"',
    'extension:pine "alertcondition"',
    'extension:pine "line.new"',
    'extension:pine "label.new"',
    'extension:pine "table.new"',
    'extension:pine "strategy.exit"',
    'extension:pine "barstate.isconfirmed"',
    'extension:pine "ta.ema"',
    'extension:pine "ta.sma"',
    'extension:pine "ta.bb"',
    'extension:pine "ta.stoch"',
    'extension:pine "ta.crossover"',
    'extension:pine "ta.highest"',
    'extension:pine "ta.lowest"',
    'extension:pine "ta.pivothigh"',
    'extension:pine "ta.cci"',
    'extension:pine "ta.mfi"',
    'extension:pine "ta.dmi"',
    'extension:pine "ta.obv"',
    'extension:pine "ta.sar"',
    'extension:pine "bgcolor("',
    'extension:pine "box.new("',
    'extension:pine "array.new"',
    'extension:pine "matrix.new"',
    'extension:pine "strategy.close"',
    'extension:pine "strategy.order"',
    'extension:pine "export "',
    'extension:pine "plot("',
    'extension:pine "plotcandle("',
    'extension:pine "plotbar("',
    'extension:pine "fill("',
    'extension:pine "hline("',
    'extension:pine "varip "',
    'extension:pine "type "',
    'extension:pine "method "',
    'extension:pine "switch "',
    'extension:pine "math.abs"',
    'extension:pine "str.tostring"',
    'extension:pine "color.new"',
    'extension:pine "session."',
    'extension:pine "syminfo.tickerid"',
    'extension:pine "input.int"',
    'extension:pine "input.float"',
    'extension:pine "input.bool"',
    'extension:pine "input.source"',
    'extension:pine "strategy.risk"',
    'extension:pine "ta.wma"',
]

GITLAB_SEARCH_TERMS = [
    "pinescript",
    "pine-script",
    "pine script",
    "tradingview",
    "pine-script-v5",
    "tradingview-indicators",
    "tradingview indicator",
    "tradingview strategy",
    "pinescript-indicators",
    "pine-indicator",
    "pine-strategy",
    "pine_script",
    "supertrend",
    "tradingview-strategy",
    "pinescript-v5",
    "pine-v5",
    "pine-v6",
    "tradingview-script",
]

CSV_HEADERS = [
    "platform",
    "url",
    "raw_url",
    "repo_full_name",
    "file_path",
    "file_name",
    "branch",
    "stars",
    "size_bytes",
]


def is_pine_file(path_str: str) -> bool:
    lower = path_str.strip().lower()
    return any(lower.endswith(ext) for ext in PINE_EXTENSIONS)


def sanitize_single_line(text: str) -> str:
    return text.replace("\r", "").replace("\n", "").strip()


def encode_path(path_str: str) -> str:
    clean = sanitize_single_line(path_str).lstrip("/")
    return quote(clean, safe="/-_.~")


def build_github_urls(full_name: str, branch: str, file_path: str) -> tuple[str, str]:
    enc_branch = quote(sanitize_single_line(branch), safe="/-_.~")
    enc_path = encode_path(file_path)
    web_url = f"https://github.com/{full_name}/blob/{enc_branch}/{enc_path}"
    raw_url = f"https://raw.githubusercontent.com/{full_name}/{enc_branch}/{enc_path}"
    return web_url, raw_url


def build_gitlab_urls(full_name: str, branch: str, file_path: str) -> tuple[str, str]:
    enc_branch = quote(sanitize_single_line(branch), safe="/-_.~")
    enc_path = encode_path(file_path)
    web_url = f"https://gitlab.com/{full_name}/-/blob/{enc_branch}/{enc_path}"
    raw_url = f"https://gitlab.com/{full_name}/-/raw/{enc_branch}/{enc_path}"
    return web_url, raw_url


def load_github_token() -> str:
    token = github_token()
    if token is None:
        raise SystemExit("GitHub token unavailable. Set GITHUB_TOKEN or sign in with 'gh auth login'.")
    return token


class RatePacer:
    """Async pacer ensuring minimum intervals between requests."""

    def __init__(self, min_interval: float) -> None:
        self.min_interval = min_interval
        self._lock = asyncio.Lock()
        self._next_ready = 0.0

    async def wait_turn(self) -> None:
        async with self._lock:
            now = time.monotonic()
            if now < self._next_ready:
                await asyncio.sleep(self._next_ready - now)
                now = time.monotonic()
            self._next_ready = now + self.min_interval


def init_db(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), timeout=30.0)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=30000;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS repos (
            repo_key TEXT PRIMARY KEY,
            platform TEXT NOT NULL,
            full_name TEXT NOT NULL,
            project_id TEXT,
            default_branch TEXT,
            stars INTEGER DEFAULT 0,
            web_url TEXT,
            scanned INTEGER DEFAULT 0,
            pine_count INTEGER DEFAULT 0
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS pine_files (
            file_key TEXT PRIMARY KEY,
            url TEXT NOT NULL,
            platform TEXT NOT NULL,
            repo_full_name TEXT NOT NULL,
            file_path TEXT NOT NULL,
            file_name TEXT NOT NULL,
            branch TEXT,
            raw_url TEXT,
            stars INTEGER DEFAULT 0,
            size_bytes INTEGER DEFAULT 0
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS completed_queries (
            query_key TEXT PRIMARY KEY,
            total_count INTEGER DEFAULT 0,
            fetched INTEGER DEFAULT 0
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_repos_platform_scanned ON repos(platform, scanned, stars DESC)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_pine_files_sort ON pine_files(stars DESC, platform ASC, url ASC)"
    )
    conn.commit()
    return conn


def upsert_repo(
    conn: sqlite3.Connection,
    platform: str,
    full_name: str,
    project_id: str | None,
    default_branch: str | None,
    stars: int,
    web_url: str,
) -> None:
    if is_excluded(full_name):
        return
    repo_key = f"{platform}:{full_name.lower()}"
    conn.execute(
        """
        INSERT INTO repos (repo_key, platform, full_name, project_id, default_branch, stars, web_url, scanned, pine_count)
        VALUES (?, ?, ?, ?, ?, ?, ?, 0, 0)
        ON CONFLICT(repo_key) DO UPDATE SET
            project_id = COALESCE(excluded.project_id, repos.project_id),
            default_branch = COALESCE(NULLIF(excluded.default_branch, ''), repos.default_branch),
            stars = MAX(repos.stars, excluded.stars),
            web_url = COALESCE(NULLIF(excluded.web_url, ''), repos.web_url)
        """,
        (repo_key, platform, full_name, project_id, default_branch, int(stars or 0), web_url),
    )


def upsert_pine_file(
    conn: sqlite3.Connection,
    platform: str,
    repo_full_name: str,
    file_path: str,
    url: str,
    branch: str | None,
    raw_url: str | None,
    stars: int,
    size_bytes: int,
) -> None:
    if is_excluded(repo_full_name):
        return
    clean_path = sanitize_single_line(file_path).lstrip("/")
    file_name = clean_path.rsplit("/", 1)[-1]
    file_key = f"{platform}:{repo_full_name.lower()}:{clean_path}"
    conn.execute(
        """
        INSERT INTO pine_files (file_key, url, platform, repo_full_name, file_path, file_name, branch, raw_url, stars, size_bytes)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(file_key) DO UPDATE SET
            url = excluded.url,
            branch = COALESCE(NULLIF(excluded.branch, ''), pine_files.branch),
            raw_url = COALESCE(NULLIF(excluded.raw_url, ''), pine_files.raw_url),
            stars = MAX(pine_files.stars, excluded.stars),
            size_bytes = CASE WHEN excluded.size_bytes > 0 THEN excluded.size_bytes ELSE pine_files.size_bytes END
        """,
        (
            file_key,
            sanitize_single_line(url),
            platform,
            repo_full_name,
            clean_path,
            file_name,
            branch,
            sanitize_single_line(raw_url or "") or None,
            int(stars or 0),
            int(size_bytes or 0),
        ),
    )


def query_done(conn: sqlite3.Connection, query_key: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM completed_queries WHERE query_key = ?", (query_key,)
    ).fetchone()
    return row is not None


def mark_query_done(
    conn: sqlite3.Connection, query_key: str, total_count: int, fetched: int
) -> None:
    conn.execute(
        """
        INSERT INTO completed_queries (query_key, total_count, fetched)
        VALUES (?, ?, ?)
        ON CONFLICT(query_key) DO UPDATE SET
            total_count = excluded.total_count,
            fetched = excluded.fetched
        """,
        (query_key, int(total_count), int(fetched)),
    )
    conn.commit()


def compute_reset_sleep(headers: httpx.Headers, cap_seconds: int = 90) -> int:
    retry_after = headers.get("Retry-After")
    if retry_after and retry_after.isdigit():
        return min(max(int(retry_after) + 1, 2), cap_seconds)
    reset_hdr = headers.get("X-RateLimit-Reset")
    if reset_hdr and reset_hdr.isdigit():
        delta = int(reset_hdr) - int(time.time()) + 2
        return min(max(delta, 2), cap_seconds)
    return 60


async def github_request_json(
    client: httpx.AsyncClient,
    url: str,
    params: dict[str, Any] | None,
    pacer: RatePacer | None,
    max_retries: int = 3,
    allow_404: bool = False,
) -> tuple[int, dict[str, Any] | list[Any] | None, httpx.Headers]:
    for attempt in range(max_retries):
        if pacer is not None:
            await pacer.wait_turn()
        try:
            resp = await client.get(url, params=params)
        except httpx.TransportError:
            if attempt == max_retries - 1:
                return 503, None, httpx.Headers()
            await asyncio.sleep(2 * (attempt + 1))
            continue

        status = resp.status_code
        if status == 200:
            return status, resp.json(), resp.headers
        if status in (404, 409, 422) and allow_404:
            return status, None, resp.headers
        if status in (403, 429):
            remaining = resp.headers.get("X-RateLimit-Remaining")
            if remaining == "0" or status == 429 or "rate limit" in resp.text.lower():
                sleep_s = compute_reset_sleep(resp.headers, cap_seconds=90)
                print(
                    f"[GitHub] Rate limit hit ({status}), sleeping {sleep_s}s...",
                    flush=True,
                )
                await asyncio.sleep(sleep_s)
                continue
            return status, None, resp.headers
        if status >= 500:
            await asyncio.sleep(2 * (attempt + 1))
            continue
        return status, None, resp.headers

    return 429, None, httpx.Headers()


async def run_github_repo_search(
    client: httpx.AsyncClient,
    conn: sqlite3.Connection,
    smoke_test: bool,
) -> None:
    print("[Phase 1] GitHub repository search starting...", flush=True)
    pacer = RatePacer(2.3)
    queries = GITHUB_REPO_QUERIES[:2] if smoke_test else GITHUB_REPO_QUERIES
    max_pages = 1 if smoke_test else 10

    async def fetch_query_pages(q_str: str, q_key: str) -> int:
        if query_done(conn, q_key):
            return 0
        total_count = 0
        fetched = 0
        complete = True
        for page in range(1, max_pages + 1):
            status, data, headers = await github_request_json(
                client,
                "https://api.github.com/search/repositories",
                {
                    "q": q_str,
                    "sort": "stars",
                    "order": "desc",
                    "per_page": 100 if not smoke_test else 30,
                    "page": page,
                },
                pacer,
            )
            if status != 200 or not isinstance(data, dict):
                print(f"[Phase 1] Query '{q_str}' page {page} ended with status {status}", flush=True)
                complete = False
                break
            total_count = int(data.get("total_count") or 0)
            items = data.get("items") or []
            for item in items:
                full_name = item.get("full_name")
                if not full_name:
                    continue
                upsert_repo(
                    conn,
                    platform="github",
                    full_name=full_name,
                    project_id=str(item.get("id") or ""),
                    default_branch=item.get("default_branch") or "main",
                    stars=int(item.get("stargazers_count") or 0),
                    web_url=item.get("html_url") or f"https://github.com/{full_name}",
                )
                fetched += 1
            conn.commit()
            if headers.get("X-RateLimit-Remaining") == "0":
                sleep_s = compute_reset_sleep(headers, cap_seconds=90)
                print(f"[Phase 1] Search quota 0, sleeping {sleep_s}s...", flush=True)
                await asyncio.sleep(sleep_s)
            if len(items) < (30 if smoke_test else 100):
                break
            if page == 1 and total_count > 1000 and not smoke_test and "created:" not in q_str:
                # Partitioned slices will be scanned separately below.
                break
        if complete and not smoke_test:
            mark_query_done(conn, q_key, total_count, fetched)
        return total_count

    for base_q in queries:
        q_key = f"gh_repo:{base_q}"
        if query_done(conn, q_key):
            row = conn.execute(
                "SELECT total_count FROM completed_queries WHERE query_key = ?",
                (q_key,),
            ).fetchone()
            total_count = int(row[0]) if row else 0
        else:
            total_count = await fetch_query_pages(base_q, q_key)
            print(f"[Phase 1] '{base_q}' total_count={total_count}", flush=True)

        if total_count > 1000 and not smoke_test:
            for date_slice in GITHUB_DATE_SLICES:
                sliced_q = f"{base_q} {date_slice}"
                slice_key = f"gh_repo:{sliced_q}"
                if query_done(conn, slice_key):
                    continue
                slice_total = await fetch_query_pages(sliced_q, slice_key)
                print(f"[Phase 1]   slice '{date_slice}' total={slice_total}", flush=True)


async def run_github_code_search(
    client: httpx.AsyncClient,
    conn: sqlite3.Connection,
    max_code_pages: int,
    smoke_test: bool,
) -> None:
    print("[Phase 2] GitHub code search starting...", flush=True)
    pacer = RatePacer(6.5)
    queries = GITHUB_CODE_QUERIES[:1] if smoke_test else GITHUB_CODE_QUERIES
    pages_to_run = 1 if smoke_test else max_code_pages
    per_page = 25 if smoke_test else 100

    for cq in queries:
        q_key = f"gh_code:{cq}:pages={pages_to_run}"
        if query_done(conn, q_key):
            continue
        total_count = 0
        fetched = 0
        complete = True
        for page in range(1, pages_to_run + 1):
            status, data, headers = await github_request_json(
                client,
                "https://api.github.com/search/code",
                {"q": cq, "per_page": per_page, "page": page},
                pacer,
            )
            if status != 200 or not isinstance(data, dict):
                print(
                    f"[Phase 2] Code query '{cq}' page {page} stopped with status {status}",
                    flush=True,
                )
                complete = False
                break
            total_count = int(data.get("total_count") or 0)
            items = data.get("items") or []
            for item in items:
                file_path = item.get("path") or ""
                if not is_pine_file(file_path):
                    continue
                repo_info = item.get("repository") or {}
                full_name = repo_info.get("full_name")
                if not full_name:
                    continue
                html_url = item.get("html_url") or ""
                upsert_repo(
                    conn,
                    platform="github",
                    full_name=full_name,
                    project_id=str(repo_info.get("id") or ""),
                    default_branch=repo_info.get("default_branch") or None,
                    stars=int(repo_info.get("stargazers_count") or 0),
                    web_url=repo_info.get("html_url") or f"https://github.com/{full_name}",
                )
                if html_url:
                    upsert_pine_file(
                        conn,
                        platform="github",
                        repo_full_name=full_name,
                        file_path=file_path,
                        url=html_url,
                        branch=None,
                        raw_url=None,
                        stars=int(repo_info.get("stargazers_count") or 0),
                        size_bytes=0,
                    )
                    fetched += 1
            conn.commit()
            print(
                f"[Phase 2] '{cq}' page {page}/{pages_to_run}: +{len(items)} items (total_count={total_count})",
                flush=True,
            )
            if headers.get("X-RateLimit-Remaining") == "0":
                sleep_s = compute_reset_sleep(headers, cap_seconds=90)
                print(f"[Phase 2] Code search quota 0, sleeping {sleep_s}s...", flush=True)
                await asyncio.sleep(sleep_s)
            if len(items) < per_page:
                break
        if complete and not smoke_test:
            mark_query_done(conn, q_key, total_count, fetched)


async def run_github_tree_scan(
    client: httpx.AsyncClient,
    conn: sqlite3.Connection,
    max_gh_repos: int,
    concurrency: int,
    smoke_test: bool,
) -> None:
    limit = 12 if smoke_test else max_gh_repos
    rows = conn.execute(
        """
        SELECT repo_key, full_name, default_branch, stars
        FROM repos
        WHERE platform = 'github' AND scanned = 0
        ORDER BY stars DESC, full_name ASC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    print(f"[Phase 3] GitHub recursive tree scan: {len(rows)} repos queued...", flush=True)
    if not rows:
        return

    sem = asyncio.Semaphore(max(1, concurrency))
    stop_event = asyncio.Event()
    db_lock = asyncio.Lock()
    stats = {"scanned": 0, "files": 0, "postponed": 0, "remaining": 5000}

    async def scan_one(repo_key: str, full_name: str, default_branch: str | None, stars: int) -> None:
        if stop_event.is_set():
            return
        async with sem:
            if stop_event.is_set():
                return
            branch = (default_branch or "").strip()
            if not branch:
                status_r, repo_data, headers_r = await github_request_json(
                    client,
                    f"https://api.github.com/repos/{full_name}",
                    None,
                    None,
                    allow_404=True,
                )
                if headers_r.get("X-RateLimit-Remaining", "").isdigit():
                    rem = int(headers_r["X-RateLimit-Remaining"])
                    stats["remaining"] = rem
                    if rem < 50:
                        stop_event.set()
                if status_r == 200 and isinstance(repo_data, dict):
                    branch = repo_data.get("default_branch") or "main"
                    stars = max(stars, int(repo_data.get("stargazers_count") or 0))
                elif status_r not in PERMANENT_STATUSES:
                    stats["postponed"] += 1
                    return
                else:
                    async with db_lock:
                        conn.execute(
                            "UPDATE repos SET scanned = 1, pine_count = 0 WHERE repo_key = ?",
                            (repo_key,),
                        )
                    return

            status, data, headers = await github_request_json(
                client,
                f"https://api.github.com/repos/{full_name}/git/trees/{quote(branch, safe='')}",
                {"recursive": "1"},
                None,
                allow_404=True,
            )
            rem_hdr = headers.get("X-RateLimit-Remaining", "")
            if rem_hdr.isdigit():
                rem = int(rem_hdr)
                stats["remaining"] = rem
                if rem < 50:
                    print(
                        f"[Phase 3] GitHub core quota low ({rem} < 50), stopping Phase 3 gracefully.",
                        flush=True,
                    )
                    stop_event.set()

            if status != 200 and status not in PERMANENT_STATUSES:
                stats["postponed"] += 1
                return

            pine_entries: list[tuple[str, int]] = []
            if status == 200 and isinstance(data, dict) and data.get("truncated"):
                print(f"[Phase 3] {full_name}: file list truncated by GitHub, some files may be missing.", flush=True)
            if status == 200 and isinstance(data, dict):
                for entry in data.get("tree") or []:
                    if entry.get("type") != "blob":
                        continue
                    path = entry.get("path") or ""
                    if is_pine_file(path):
                        pine_entries.append((path, int(entry.get("size") or 0)))

            async with db_lock:
                for path, size_b in pine_entries:
                    web_url, raw_url = build_github_urls(full_name, branch, path)
                    upsert_pine_file(
                        conn,
                        platform="github",
                        repo_full_name=full_name,
                        file_path=path,
                        url=web_url,
                        branch=branch,
                        raw_url=raw_url,
                        stars=stars,
                        size_bytes=size_b,
                    )
                conn.execute(
                    "UPDATE repos SET scanned = 1, pine_count = ?, default_branch = ?, stars = ? WHERE repo_key = ?",
                    (len(pine_entries), branch, stars, repo_key),
                )
                stats["scanned"] += 1
                stats["files"] += len(pine_entries)
                if stats["scanned"] % 100 == 0:
                    conn.commit()
                    print(
                        f"[Phase 3] Scanned {stats['scanned']}/{len(rows)} repos | files={stats['files']} | core_rem={stats['remaining']}",
                        flush=True,
                    )

    await asyncio.gather(*(scan_one(rk, fn, br, st) for rk, fn, br, st in rows))
    conn.commit()
    print(
        f"[Phase 3] Finished: scanned={stats['scanned']}, pine_files_found={stats['files']}, postponed={stats['postponed']}, core_rem={stats['remaining']}",
        flush=True,
    )


async def gitlab_request_json(
    client: httpx.AsyncClient,
    url: str,
    params: dict[str, Any] | None,
    pacer: RatePacer,
    max_retries: int = 3,
) -> tuple[int, Any, httpx.Headers]:
    for attempt in range(max_retries):
        await pacer.wait_turn()
        try:
            resp = await client.get(url, params=params)
        except (httpx.TransportError, httpx.TimeoutException):
            if attempt == max_retries - 1:
                return 503, None, httpx.Headers()
            await asyncio.sleep(2 * (attempt + 1))
            continue

        status = resp.status_code
        if status == 200:
            return status, resp.json(), resp.headers
        if status in (403, 404):
            return status, None, resp.headers
        if status == 429:
            retry_after = resp.headers.get("Retry-After")
            reset_time = resp.headers.get("RateLimit-ResetTime") or ""
            if retry_after and retry_after.isdigit() and int(retry_after) > 120:
                print(
                    f"[GitLab] 429 rate limit exceeded (Retry-After={retry_after}s, reset={reset_time}). Stopping GitLab scan cleanly.",
                    flush=True,
                )
                return 429, None, resp.headers
            sleep_s = int(retry_after) + 1 if retry_after and retry_after.isdigit() else 30
            sleep_s = min(max(sleep_s, 5), 120)
            print(f"[GitLab] 429 rate limit, sleeping {sleep_s}s...", flush=True)
            await asyncio.sleep(sleep_s)
            continue
        if status >= 500:
            await asyncio.sleep(2 * (attempt + 1))
            continue
        return status, None, resp.headers
    return 429, None, httpx.Headers()


async def run_gitlab_collection(
    conn: sqlite3.Connection,
    concurrency: int,
    smoke_test: bool,
) -> None:
    print("[Phase 4] GitLab project search starting...", flush=True)
    pacer = RatePacer(1.0)
    terms = GITLAB_SEARCH_TERMS[:1] if smoke_test else GITLAB_SEARCH_TERMS
    max_search_pages = 1 if smoke_test else 20
    per_page = 25 if smoke_test else 100
    stop_event = asyncio.Event()

    async with httpx.AsyncClient(
        timeout=httpx.Timeout(30.0),
        headers={"User-Agent": USER_AGENT},
    ) as client:
        for term in terms:
            if stop_event.is_set():
                break
            q_key = f"gl_proj:{term}:pages={max_search_pages}"
            if query_done(conn, q_key):
                continue
            fetched = 0
            complete = True
            for page in range(1, max_search_pages + 1):
                status, data, _ = await gitlab_request_json(
                    client,
                    "https://gitlab.com/api/v4/projects",
                    {"search": term, "per_page": per_page, "page": page},
                    pacer,
                )
                if status == 429:
                    stop_event.set()
                    complete = False
                    break
                if status != 200:
                    complete = False
                    break
                if not isinstance(data, list) or not data:
                    break
                for proj in data:
                    if proj.get("empty_repo"):
                        continue
                    branch = proj.get("default_branch")
                    full_name = proj.get("path_with_namespace")
                    proj_id = proj.get("id")
                    if not branch or not full_name or proj_id is None:
                        continue
                    upsert_repo(
                        conn,
                        platform="gitlab",
                        full_name=full_name,
                        project_id=str(proj_id),
                        default_branch=branch,
                        stars=int(proj.get("star_count") or 0),
                        web_url=proj.get("web_url") or f"https://gitlab.com/{full_name}",
                    )
                    fetched += 1
                conn.commit()
                if len(data) < per_page:
                    break
            if complete and not smoke_test:
                mark_query_done(conn, q_key, fetched, fetched)
            print(f"[Phase 4] GitLab search '{term}': +{fetched} projects", flush=True)

        if stop_event.is_set():
            print("[Phase 4] GitLab aborted early due to rate limit.", flush=True)
            return

        limit = 10 if smoke_test else 5000
        rows = conn.execute(
            """
            SELECT repo_key, full_name, project_id, default_branch, stars
            FROM repos
            WHERE platform = 'gitlab' AND scanned = 0
            ORDER BY stars DESC, full_name ASC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        print(f"[Phase 4] GitLab recursive tree scan: {len(rows)} projects queued...", flush=True)
        if not rows:
            return

        sem = asyncio.Semaphore(max(1, min(concurrency, 2)))
        db_lock = asyncio.Lock()
        stats = {"scanned": 0, "files": 0}
        tree_max_pages = 2 if smoke_test else 20

        async def scan_gitlab_project(
            repo_key: str,
            full_name: str,
            project_id: str,
            branch: str,
            stars: int,
        ) -> None:
            if stop_event.is_set():
                return
            async with sem:
                if stop_event.is_set():
                    return
                pine_paths: list[str] = []
                postponed = False
                for page in range(1, tree_max_pages + 1):
                    status, tree_data, _ = await gitlab_request_json(
                        client,
                        f"https://gitlab.com/api/v4/projects/{project_id}/repository/tree",
                        {
                            "recursive": "true",
                            "per_page": 100,
                            "page": page,
                            "ref": branch,
                        },
                        pacer,
                    )
                    if status == 429:
                        stop_event.set()
                        postponed = True
                        break
                    if status not in (200, 403, 404):
                        postponed = True
                        break
                    if not isinstance(tree_data, list):
                        break
                    for item in tree_data:
                        if item.get("type") != "blob":
                            continue
                        path = item.get("path") or ""
                        if is_pine_file(path):
                            pine_paths.append(path)
                    if len(tree_data) < 100:
                        break

                if postponed:
                    return

                async with db_lock:
                    for path in pine_paths:
                        web_url, raw_url = build_gitlab_urls(full_name, branch, path)
                        upsert_pine_file(
                            conn,
                            platform="gitlab",
                            repo_full_name=full_name,
                            file_path=path,
                            url=web_url,
                            branch=branch,
                            raw_url=raw_url,
                            stars=stars,
                            size_bytes=0,
                        )
                    conn.execute(
                        "UPDATE repos SET scanned = 1, pine_count = ? WHERE repo_key = ?",
                        (len(pine_paths), repo_key),
                    )
                    stats["scanned"] += 1
                    stats["files"] += len(pine_paths)
                    if stats["scanned"] % 100 == 0:
                        conn.commit()
                        print(
                            f"[Phase 4] GitLab scanned {stats['scanned']}/{len(rows)} | files={stats['files']}",
                            flush=True,
                        )

        await asyncio.gather(
            *(scan_gitlab_project(rk, fn, pid, br, st) for rk, fn, pid, br, st in rows)
        )
        conn.commit()
        print(
            f"[Phase 4] GitLab finished: scanned={stats['scanned']}, pine_files_found={stats['files']}",
            flush=True,
        )


def export_outputs(conn: sqlite3.Connection, out_dir: Path) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = conn.execute(
        """
        SELECT platform, url, raw_url, repo_full_name, file_path, file_name, branch, stars, size_bytes
        FROM pine_files
        ORDER BY stars DESC, platform ASC, url ASC
        """
    ).fetchall()

    # Deduplicate on exact URL in case two different file_keys ever resolved identically
    seen_urls: set[str] = set()
    unique_rows: list[tuple[Any, ...]] = []
    for row in rows:
        url = sanitize_single_line(row[1])
        if not url or url in seen_urls:
            continue
        seen_urls.add(url)
        unique_rows.append(row)

    gh_txt = out_dir / "github_pine_links.txt"
    gl_txt = out_dir / "gitlab_pine_links.txt"
    csv_path = out_dir / "github_gitlab_pine_files.csv"
    summary_path = out_dir / "git_pine_summary.json"

    gh_count = 0
    gl_count = 0

    with (
        gh_txt.open("w", encoding="utf-8", newline="\n") as f_gh,
        gl_txt.open("w", encoding="utf-8", newline="\n") as f_gl,
        csv_path.open("w", encoding="utf-8", newline="") as f_csv,
    ):
        writer = csv.writer(f_csv, lineterminator="\n")
        writer.writerow(CSV_HEADERS)
        for row in unique_rows:
            platform, url, raw_url, repo_full_name, file_path, file_name, branch, stars, size_bytes = row
            if platform == "github":
                f_gh.write(url + "\n")
                gh_count += 1
            elif platform == "gitlab":
                f_gl.write(url + "\n")
                gl_count += 1
            writer.writerow(
                [
                    platform,
                    url,
                    raw_url or "",
                    repo_full_name,
                    file_path,
                    file_name,
                    branch or "",
                    stars,
                    size_bytes,
                ]
            )

    repo_counts = dict(
        conn.execute(
            "SELECT platform, COUNT(*) FROM repos GROUP BY platform"
        ).fetchall()
    )
    scanned_repos = conn.execute(
        "SELECT COUNT(*) FROM repos WHERE scanned = 1"
    ).fetchone()[0]

    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_files": len(unique_rows),
        "github_files": gh_count,
        "gitlab_files": gl_count,
        "total_repos": sum(repo_counts.values()),
        "github_repos": repo_counts.get("github", 0),
        "gitlab_repos": repo_counts.get("gitlab", 0),
        "scanned_repos": int(scanned_repos),
    }
    summary_path.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(f"[Phase 5] Export complete: {json.dumps(summary)}", flush=True)
    return summary


async def async_main(args: argparse.Namespace) -> int:
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    db_path = out_dir / "git_pine_catalog.sqlite"
    conn = init_db(db_path)

    token = load_github_token()
    gh_headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": USER_AGENT,
    }

    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(30.0),
            headers=gh_headers,
        ) as gh_client:
            await run_github_repo_search(gh_client, conn, smoke_test=args.smoke_test)
            await run_github_code_search(
                gh_client,
                conn,
                max_code_pages=args.max_code_pages,
                smoke_test=args.smoke_test,
            )
            await run_github_tree_scan(
                gh_client,
                conn,
                max_gh_repos=args.max_gh_repos,
                concurrency=args.concurrency,
                smoke_test=args.smoke_test,
            )

        await run_gitlab_collection(
            conn,
            concurrency=args.concurrency,
            smoke_test=args.smoke_test,
        )
        export_outputs(conn, out_dir)
        add_pine_versions(ROOT, f"{GIT_CATALOG}/github_gitlab_pine_files.csv")
    finally:
        conn.commit()
        conn.close()

    return 0


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Collect Pine Script file URLs from GitHub and GitLab."
    )
    parser.add_argument(
        "--out-dir",
        default=str(DEFAULT_OUT_DIR),
        help="Directory for SQLite catalog and exported TXT/CSV/JSON files.",
    )
    parser.add_argument(
        "--concurrency",
        type=int,
        default=6,
        help="Concurrent tree scan requests (default: 6).",
    )
    parser.add_argument(
        "--max-gh-repos",
        type=int,
        default=4200,
        help="Maximum unscanned GitHub repos to tree-scan (default: 4200).",
    )
    parser.add_argument(
        "--max-code-pages",
        type=int,
        default=3,
        help="Pages per GitHub code search query (default: 3).",
    )
    parser.add_argument(
        "--smoke-test",
        action="store_true",
        help="Run a quick end-to-end smoke test across GitHub and GitLab.",
    )
    return parser.parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(asyncio.run(async_main(parse_args(sys.argv[1:]))))
