#!/usr/bin/env python3
"""Collect Pine Script links and resources from additional public sources."""

from __future__ import annotations

import argparse
import asyncio
import csv
import html
import json
import re
import sqlite3
import sys
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote, urljoin, urlparse

import httpx

from archive_common import OTHER_CATALOG, ROOT, USER_AGENT, add_pine_versions, is_excluded

DEFAULT_OUT_DIR = ROOT / OTHER_CATALOG
PINE_EXTENSIONS = (".pine", ".pinescript")
SKIP_ASSET_EXTENSIONS = (
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".ico",
    ".css",
    ".js",
    ".svg",
    ".pdf",
    ".zip",
    ".woff",
    ".woff2",
)

CSV_HEADERS = ["source", "category", "url", "title", "author", "tags", "score"]

SO_TAGS = ["pine-script", "pine-script-v5", "pine-script-v4", "pine-script-v6", "pine-script-v2", "tradingview-api"]
SO_PINE_SCRIPT_SLICES = [
    ("2014_2019", 1388534400, 1577836800),
    ("2020", 1577836800, 1609459200),
    ("2021", 1609459200, 1640995200),
    ("2022", 1640995200, 1672531200),
    ("2023", 1672531200, 1704067200),
    ("2024", 1704067200, 1735689600),
    ("2025", 1735689600, 1767225600),
    ("2026_2027", 1767225600, 1830297600),
]
SO_PINE_SCRIPT_V5_SLICES = [
    ("2021", 1609459200, 1640995200),
    ("2022", 1640995200, 1672531200),
    ("2023", 1672531200, 1704067200),
    ("2024", 1704067200, 1735689600),
    ("2025", 1735689600, 1767225600),
    ("2026_2027", 1767225600, 1830297600),
]
GIST_QUERIES = [
    "extension:pine",
    "extension:pinescript",
    "pinescript",
    '"pine script"',
    "tradingview indicator",
    "tradingview strategy",
    "pine-script",
    "extension:pine strategy",
    "extension:pine indicator",
    '"//@version=5"',
    '"//@version=6"',
    '"//@version=4"',
    '"strategy.entry"',
    '"ta.ema"',
    '"//@version=3"',
    '"alertcondition("',
    '"plotshape("',
    '"ta.rsi("',
    '"request.security("',
    '"strategy.exit("',
    '"ta.supertrend"',
    '"ta.macd("',
    '"ta.atr("',
    '"ta.vwap"',
    '"ta.bb("',
    '"line.new("',
    '"label.new("',
    '"table.new("',
    '"box.new("',
    '"strategy.close("',
    '"barstate.isconfirmed"',
    '"color.new("',
    '"input.int("',
    '"input.float("',
    '"ta.crossover("',
    '"ta.highest("',
    '"ta.lowest("',
    '"plotcandle("',
    '"syminfo.tickerid"',
]
HF_TERMS = [
    "pinescript",
    "pine-script",
    "pine script",
    "tradingview",
    "pinescript-v5",
    "tradingview-indicators",
    "pine_script",
    "pine v5",
    "pine v6",
]
KAGGLE_TERMS = ["pinescript", "pine-script", "pine script", "tradingview"]


def sanitize_single_line(text: str | None) -> str:
    if not text:
        return ""
    return text.replace("\r", " ").replace("\n", " ").strip()


def is_pine_file(path_str: str) -> bool:
    lower = path_str.strip().lower()
    return any(lower.endswith(ext) for ext in PINE_EXTENSIONS)


def init_db(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), timeout=30.0)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=30000;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS resources (
            resource_key TEXT PRIMARY KEY,
            source TEXT NOT NULL,
            category TEXT NOT NULL,
            url TEXT NOT NULL,
            title TEXT,
            author TEXT,
            tags TEXT,
            score INTEGER DEFAULT 0,
            extra_json TEXT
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
        """
        CREATE TABLE IF NOT EXISTS source_status (
            source TEXT PRIMARY KEY,
            status TEXT NOT NULL,
            detail TEXT,
            item_count INTEGER DEFAULT 0
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_resources_sort ON resources(source ASC, score DESC, url ASC)"
    )
    conn.commit()
    return conn


def upsert_resource(
    conn: sqlite3.Connection,
    source: str,
    category: str,
    url: str,
    title: str = "",
    author: str = "",
    tags: str = "",
    score: int = 0,
    extra: dict[str, Any] | None = None,
) -> None:
    clean_url = sanitize_single_line(url)
    if not clean_url:
        return
    r_key = f"{source}:{clean_url.lower()}"
    extra_str = json.dumps(extra, ensure_ascii=False) if extra else None
    conn.execute(
        """
        INSERT INTO resources (resource_key, source, category, url, title, author, tags, score, extra_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(resource_key) DO UPDATE SET
            title = COALESCE(NULLIF(excluded.title, ''), resources.title),
            author = COALESCE(NULLIF(excluded.author, ''), resources.author),
            tags = COALESCE(NULLIF(excluded.tags, ''), resources.tags),
            score = MAX(resources.score, excluded.score),
            extra_json = COALESCE(excluded.extra_json, resources.extra_json)
        """,
        (
            r_key,
            source,
            category,
            clean_url,
            sanitize_single_line(title),
            sanitize_single_line(author),
            sanitize_single_line(tags),
            int(score or 0),
            extra_str,
        ),
    )


def query_done(conn: sqlite3.Connection, query_key: str) -> bool:
    return (
        conn.execute(
            "SELECT 1 FROM completed_queries WHERE query_key = ?", (query_key,)
        ).fetchone()
        is not None
    )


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


def set_source_status(
    conn: sqlite3.Connection, source: str, status: str, detail: str, item_count: int
) -> None:
    conn.execute(
        """
        INSERT INTO source_status (source, status, detail, item_count)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(source) DO UPDATE SET
            status = excluded.status,
            detail = excluded.detail,
            item_count = excluded.item_count
        """,
        (source, status, detail, int(item_count)),
    )
    conn.commit()


def count_source_items(conn: sqlite3.Connection, source: str) -> int:
    return int(
        conn.execute(
            "SELECT COUNT(*) FROM resources WHERE source = ?", (source,)
        ).fetchone()[0]
    )


async def collect_stackoverflow(
    client: httpx.AsyncClient, conn: sqlite3.Connection, smoke_test: bool
) -> None:
    print("[StackOverflow] Starting collection...", flush=True)
    tags = SO_TAGS[:1] if smoke_test else SO_TAGS
    max_pages = 1 if smoke_test else 100
    pagesize = 20 if smoke_test else 100
    quota_rem = None
    stopped_on_quota = False

    async def fetch_so_slice(
        tag: str,
        q_key: str,
        fromdate: int | None = None,
        todate: int | None = None,
    ) -> None:
        nonlocal quota_rem, stopped_on_quota
        if not smoke_test and query_done(conn, q_key):
            return
        fetched = 0
        complete = True
        for page in range(1, max_pages + 1):
            await asyncio.sleep(0.55)
            params: dict[str, Any] = {
                "tagged": tag,
                "site": "stackoverflow",
                "pagesize": pagesize,
                "page": page,
                "sort": "votes",
                "order": "desc",
            }
            if fromdate is not None:
                params["fromdate"] = fromdate
            if todate is not None:
                params["todate"] = todate
            try:
                resp = await client.get(
                    "https://api.stackexchange.com/2.3/questions",
                    params=params,
                )
            except (httpx.TransportError, httpx.TimeoutException) as exc:
                print(f"[StackOverflow] Transport error on {q_key} p{page}: {exc}", flush=True)
                complete = False
                break

            if resp.status_code != 200:
                print(f"[StackOverflow] HTTP {resp.status_code} on {q_key} p{page}", flush=True)
                complete = False
                break
            data = resp.json()
            quota_rem = data.get("quota_remaining")
            backoff = data.get("backoff")
            items = data.get("items") or []
            for item in items:
                link = item.get("link") or ""
                if not link:
                    continue
                owner = item.get("owner") or {}
                upsert_resource(
                    conn,
                    source="stackoverflow",
                    category="qa_thread",
                    url=link,
                    title=html.unescape(item.get("title") or ""),
                    author=owner.get("display_name") or "",
                    tags=",".join(item.get("tags") or []),
                    score=int(item.get("score") or 0),
                    extra={
                        "question_id": item.get("question_id"),
                        "is_answered": bool(item.get("is_answered")),
                        "answer_count": int(item.get("answer_count") or 0),
                    },
                )
                fetched += 1
            conn.commit()
            if backoff:
                await asyncio.sleep(int(backoff) + 1)
            if quota_rem is not None and int(quota_rem) <= 10:
                print(f"[StackOverflow] Quota low ({quota_rem}), stopping cleanly.", flush=True)
                stopped_on_quota = True
                break
            if not data.get("has_more"):
                break
        if complete and not smoke_test and not stopped_on_quota:
            mark_query_done(conn, q_key, fetched, fetched)
        print(f"[StackOverflow] {q_key}: +{fetched} (quota_rem={quota_rem})", flush=True)

    for tag in tags:
        if stopped_on_quota:
            break
        await fetch_so_slice(tag, f"so:{tag}")

    if not smoke_test and not stopped_on_quota:
        for slice_name, from_ts, to_ts in SO_PINE_SCRIPT_SLICES:
            if stopped_on_quota:
                break
            await fetch_so_slice("pine-script", f"so:pine-script:{slice_name}", from_ts, to_ts)
        for slice_name, from_ts, to_ts in SO_PINE_SCRIPT_V5_SLICES:
            if stopped_on_quota:
                break
            await fetch_so_slice("pine-script-v5", f"so:pine-script-v5:{slice_name}", from_ts, to_ts)

    total = count_source_items(conn, "stackoverflow")
    set_source_status(
        conn,
        "stackoverflow",
        "partial_quota" if stopped_on_quota else "ok",
        f"quota_remaining={quota_rem}",
        total,
    )


async def collect_github_gists(
    client: httpx.AsyncClient, conn: sqlite3.Connection, smoke_test: bool
) -> None:
    print("[GitHub Gist] Starting collection...", flush=True)
    queries = GIST_QUERIES[:1] if smoke_test else GIST_QUERIES
    max_pages = 1 if smoke_test else 100
    gist_href_re = re.compile(r'href="/([A-Za-z0-9_.-]+)/([0-9a-f]{20,})"')
    excluded_users = {"stargazers", "forks", "revisions", "comments", "discover", "search"}
    rate_limited = False

    for q in queries:
        if rate_limited:
            break
        q_key = f"gist:{q}"
        if not smoke_test and query_done(conn, q_key):
            continue
        fetched = 0
        complete = True
        for page in range(1, max_pages + 1):
            await asyncio.sleep(2.1)
            try:
                resp = await client.get(
                    "https://gist.github.com/search",
                    params={"q": q, "p": page},
                )
            except (httpx.TransportError, httpx.TimeoutException) as exc:
                print(f"[GitHub Gist] Transport error on '{q}' p{page}: {exc}", flush=True)
                complete = False
                break

            if resp.status_code in (403, 429):
                retry_after = resp.headers.get("Retry-After")
                if retry_after and retry_after.isdigit() and int(retry_after) <= 90:
                    sleep_s = int(retry_after) + 1
                    print(f"[GitHub Gist] {resp.status_code}, sleeping {sleep_s}s...", flush=True)
                    await asyncio.sleep(sleep_s)
                    resp = await client.get(
                        "https://gist.github.com/search",
                        params={"q": q, "p": page},
                    )
                if resp.status_code in (403, 429):
                    print(f"[GitHub Gist] Rate limited ({resp.status_code}), stopping Gist phase cleanly.", flush=True)
                    rate_limited = True
                    break

            if resp.status_code != 200:
                print(f"[GitHub Gist] HTTP {resp.status_code} on '{q}' p{page}", flush=True)
                complete = False
                break

            matches = gist_href_re.findall(resp.text)
            seen_on_page: list[tuple[str, str]] = []
            seen_set: set[str] = set()
            for user, gist_id in matches:
                if user.lower() in excluded_users or is_excluded(user):
                    continue
                canonical = f"https://gist.github.com/{user}/{gist_id}"
                if canonical not in seen_set:
                    seen_set.add(canonical)
                    seen_on_page.append((user, canonical))

            if not seen_on_page:
                break

            for user, canonical in seen_on_page:
                upsert_resource(
                    conn,
                    source="github_gist",
                    category="gist",
                    url=canonical,
                    title=f"Gist by {user}",
                    author=user,
                    tags=q,
                    score=0,
                )
                fetched += 1
            conn.commit()
        if complete and not smoke_test and not rate_limited:
            mark_query_done(conn, q_key, fetched, fetched)
        print(f"[GitHub Gist] Query '{q}': +{fetched} gist refs", flush=True)

    total = count_source_items(conn, "github_gist")
    set_source_status(
        conn,
        "github_gist",
        "partial_rate_limit" if rate_limited else "ok",
        "gist.github.com/search",
        total,
    )


async def collect_huggingface(
    client: httpx.AsyncClient, conn: sqlite3.Connection, smoke_test: bool
) -> None:
    print("[HuggingFace] Starting collection...", flush=True)
    terms = HF_TERMS[:1] if smoke_test else HF_TERMS
    kinds = [("datasets", "dataset", "datasets/"), ("models", "model", ""), ("spaces", "space", "spaces/")]
    tree_targets: list[tuple[str, str, int]] = []

    for kind_api, category, url_prefix in kinds:
        for term in terms:
            q_key = f"hf:{kind_api}:{term}"
            if not smoke_test and query_done(conn, q_key):
                continue
            await asyncio.sleep(0.3)
            try:
                resp = await client.get(
                    f"https://huggingface.co/api/{kind_api}",
                    params={"search": term, "limit": 20 if smoke_test else 100},
                )
            except (httpx.TransportError, httpx.TimeoutException) as exc:
                print(f"[HuggingFace] Transport error {kind_api}/{term}: {exc}", flush=True)
                continue
            if resp.status_code != 200:
                continue
            items = resp.json()
            fetched = 0
            for item in items:
                item_id = item.get("id")
                if not item_id:
                    continue
                likes = int(item.get("likes") or 0)
                tags = ",".join(item.get("tags") or [])
                canonical = f"https://huggingface.co/{url_prefix}{item_id}"
                upsert_resource(
                    conn,
                    source="huggingface",
                    category=category,
                    url=canonical,
                    title=item_id,
                    author=item_id.split("/", 1)[0] if "/" in item_id else "",
                    tags=tags,
                    score=likes,
                )
                fetched += 1
                if kind_api in ("datasets", "spaces", "models") and (
                    "pine" in item_id.lower() or "tradingview" in item_id.lower()
                ):
                    tree_targets.append((kind_api, item_id, likes))
            conn.commit()
            if not smoke_test:
                mark_query_done(conn, q_key, fetched, fetched)

    # Also ensure already-cached HF Pine/TradingView models are tree-scanned for .pine files
    for m_title, m_score in conn.execute(
        "SELECT title, score FROM resources WHERE source='huggingface' AND category='model'"
    ).fetchall():
        if m_title and ("pine" in m_title.lower() or "tradingview" in m_title.lower()):
            tree_targets.append(("models", m_title, int(m_score or 0)))

    # Inspect trees of Pine/TradingView datasets, spaces & models for direct .pine files
    seen_targets: set[tuple[str, str]] = set()
    for kind_api, item_id, likes in tree_targets[: (3 if smoke_test else 80)]:
        if (kind_api, item_id) in seen_targets:
            continue
        seen_targets.add((kind_api, item_id))
        await asyncio.sleep(0.3)
        try:
            resp = await client.get(
                f"https://huggingface.co/api/{kind_api}/{item_id}/tree/main",
                params={"recursive": "true"},
            )
        except (httpx.TransportError, httpx.TimeoutException):
            continue
        if resp.status_code != 200:
            continue
        url_prefix = "datasets/" if kind_api == "datasets" else ("spaces/" if kind_api == "spaces" else "")
        for entry in resp.json():
            if entry.get("type") != "file":
                continue
            path = entry.get("path") or ""
            if is_pine_file(path):
                blob_url = f"https://huggingface.co/{url_prefix}{item_id}/blob/main/{quote(path, safe='/')}"
                upsert_resource(
                    conn,
                    source="huggingface",
                    category="pine_file",
                    url=blob_url,
                    title=path.rsplit("/", 1)[-1],
                    author=item_id.split("/", 1)[0] if "/" in item_id else "",
                    tags=f"{kind_api},{item_id}",
                    score=likes,
                )
        conn.commit()

    total = count_source_items(conn, "huggingface")
    set_source_status(conn, "huggingface", "ok", "datasets, models, spaces + tree scan", total)
    print(f"[HuggingFace] Finished: {total} items", flush=True)


async def collect_devto(
    client: httpx.AsyncClient, conn: sqlite3.Connection, smoke_test: bool
) -> None:
    print("[Dev.to] Starting collection...", flush=True)
    tags = ["pinescript"] if smoke_test else ["pinescript", "tradingview", "pine", "pine-script"]
    max_pages = 1 if smoke_test else 20

    for tag in tags:
        q_key = f"devto:{tag}"
        if not smoke_test and query_done(conn, q_key):
            continue
        fetched = 0
        complete = True
        for page in range(1, max_pages + 1):
            await asyncio.sleep(0.5)
            try:
                resp = await client.get(
                    "https://dev.to/api/articles",
                    params={"tag": tag, "per_page": 25 if smoke_test else 100, "page": page},
                )
            except httpx.TransportError:
                complete = False
                break
            if resp.status_code != 200:
                complete = False
                break
            items = resp.json()
            if not items:
                break
            for item in items:
                title = item.get("title") or ""
                desc = item.get("description") or ""
                tag_list = item.get("tag_list") or []
                if tag == "pine":
                    blob = f"{title} {desc} {' '.join(tag_list)}".lower()
                    if not any(k in blob for k in ("pine script", "pinescript", "tradingview")):
                        continue
                url = item.get("url") or ""
                if not url:
                    continue
                user = item.get("user") or {}
                upsert_resource(
                    conn,
                    source="devto",
                    category="article",
                    url=url,
                    title=title,
                    author=user.get("username") or user.get("name") or "",
                    tags=",".join(tag_list),
                    score=int(item.get("positive_reactions_count") or 0),
                )
                fetched += 1
            conn.commit()
            if len(items) < (25 if smoke_test else 100):
                break
        if complete and not smoke_test:
            mark_query_done(conn, q_key, fetched, fetched)

    total = count_source_items(conn, "devto")
    set_source_status(conn, "devto", "ok", "dev.to/api/articles", total)
    print(f"[Dev.to] Finished: {total} articles", flush=True)


async def collect_kaggle(
    client: httpx.AsyncClient, conn: sqlite3.Connection, smoke_test: bool
) -> None:
    print("[Kaggle] Starting collection...", flush=True)
    terms = KAGGLE_TERMS[:1] if smoke_test else KAGGLE_TERMS
    max_pages = 1 if smoke_test else 5

    for term in terms:
        q_key = f"kaggle:{term}"
        if not smoke_test and query_done(conn, q_key):
            continue
        fetched = 0
        complete = True
        for page in range(1, max_pages + 1):
            await asyncio.sleep(0.5)
            try:
                resp = await client.get(
                    "https://www.kaggle.com/api/v1/datasets/list",
                    params={"search": term, "page": page},
                )
            except httpx.TransportError:
                complete = False
                break
            if resp.status_code != 200:
                complete = False
                break
            items = resp.json()
            if not items:
                break
            for item in items:
                ref = item.get("ref") or ""
                title = item.get("title") or ""
                subtitle = item.get("subtitle") or ""
                if term == "tradingview":
                    blob = f"{ref} {title} {subtitle}".lower()
                    if not any(k in blob for k in ("pine", "script", "indicator", "strategy")):
                        continue
                if not ref:
                    continue
                upsert_resource(
                    conn,
                    source="kaggle",
                    category="dataset",
                    url=f"https://www.kaggle.com/datasets/{ref}",
                    title=title,
                    author=item.get("creatorName") or "",
                    tags=term,
                    score=int(item.get("voteCount") or 0),
                )
                fetched += 1
            conn.commit()
        if complete and not smoke_test:
            mark_query_done(conn, q_key, fetched, fetched)

    total = count_source_items(conn, "kaggle")
    set_source_status(conn, "kaggle", "ok", "kaggle.com/api/v1/datasets/list", total)
    print(f"[Kaggle] Finished: {total} datasets", flush=True)


async def collect_pinecoders(
    client: httpx.AsyncClient, conn: sqlite3.Connection, smoke_test: bool
) -> None:
    print("[PineCoders] Starting collection...", flush=True)
    q_key = "pinecoders:crawl"
    if not smoke_test and query_done(conn, q_key):
        total = count_source_items(conn, "pinecoders")
        set_source_status(conn, "pinecoders", "ok", "cached", total)
        return

    max_pages = 3 if smoke_test else 60
    queue: deque[tuple[str, int]] = deque([("https://www.pinecoders.com/", 0)])
    visited: set[str] = set()
    href_re = re.compile(r'href=["\']([^"\'#]+)["\']', re.I)
    title_re = re.compile(r"<title>(.*?)</title>", re.I | re.S)

    while queue and len(visited) < max_pages:
        url, depth = queue.popleft()
        norm = url.split("#", 1)[0].split("?", 1)[0]
        if norm in visited:
            continue
        lower = norm.lower()
        if any(lower.endswith(ext) for ext in SKIP_ASSET_EXTENSIONS):
            continue
        visited.add(norm)
        await asyncio.sleep(0.5)
        try:
            resp = await client.get(norm)
        except (httpx.TransportError, httpx.TimeoutException):
            continue
        if resp.status_code != 200 or "text/html" not in resp.headers.get("content-type", ""):
            continue
        m_title = title_re.search(resp.text)
        page_title = html.unescape(m_title.group(1)).strip() if m_title else "PineCoders"
        upsert_resource(
            conn,
            source="pinecoders",
            category="guide",
            url=norm,
            title=page_title,
            author="PineCoders",
            tags="pinecoders,pinescript",
            score=0,
        )

        for raw_href in href_re.findall(resp.text):
            abs_url = urljoin(norm, raw_href).split("#", 1)[0]
            parsed = urlparse(abs_url)
            host = parsed.netloc.lower()
            if host in ("www.pinecoders.com", "pinecoders.com"):
                canonical = f"https://www.pinecoders.com{parsed.path or '/'}"
                if not any(canonical.lower().endswith(ext) for ext in SKIP_ASSET_EXTENSIONS):
                    if canonical not in visited and depth < 2:
                        queue.append((canonical, depth + 1))
            elif "tradingview.com" in host and "pine-script-docs" in parsed.path:
                upsert_resource(
                    conn,
                    source="pinecoders",
                    category="official_docs",
                    url=abs_url,
                    title="TradingView Pine Script Docs",
                    author="TradingView",
                    tags="pinescript,docs",
                    score=0,
                )
        conn.commit()

    if not smoke_test:
        total = count_source_items(conn, "pinecoders")
        mark_query_done(conn, q_key, total, total)
    total = count_source_items(conn, "pinecoders")
    set_source_status(conn, "pinecoders", "ok", "pinecoders.com crawl", total)
    print(f"[PineCoders] Finished: {total} pages/docs", flush=True)


async def collect_gitea_framagit_codeberg(
    client: httpx.AsyncClient, conn: sqlite3.Connection, smoke_test: bool
) -> None:
    print("[Gitea/Framagit/Codeberg] Starting collection...", flush=True)
    terms = ["pinescript"] if smoke_test else ["pinescript", "pine-script", "tradingview"]

    # Gitea.com
    for term in terms:
        await asyncio.sleep(0.5)
        try:
            r = await client.get(
                "https://gitea.com/api/v1/repos/search",
                params={"q": term, "limit": 20},
            )
            if r.status_code == 200:
                for repo in r.json().get("data") or []:
                    full_name = repo.get("full_name")
                    branch = repo.get("default_branch") or "main"
                    stars = int(repo.get("stars_count") or 0)
                    if not full_name:
                        continue
                    tr = await client.get(
                        f"https://gitea.com/api/v1/repos/{full_name}/git/trees/{quote(branch, safe='')}",
                        params={"recursive": "true"},
                    )
                    if tr.status_code == 200:
                        for entry in tr.json().get("tree") or []:
                            if entry.get("type") == "blob" and is_pine_file(entry.get("path") or ""):
                                path = entry["path"]
                                upsert_resource(
                                    conn,
                                    source="gitea",
                                    category="pine_file",
                                    url=f"https://gitea.com/{full_name}/src/branch/{quote(branch, safe='/')}/{quote(path, safe='/')}",
                                    title=path.rsplit("/", 1)[-1],
                                    author=full_name.split("/", 1)[0],
                                    tags=term,
                                    score=stars,
                                )
        except (httpx.TransportError, httpx.TimeoutException):
            pass
    conn.commit()
    set_source_status(conn, "gitea", "ok", "gitea.com/api/v1/repos/search", count_source_items(conn, "gitea"))

    # Framagit
    for term in terms:
        await asyncio.sleep(0.5)
        try:
            r = await client.get(
                "https://framagit.org/api/v4/projects",
                params={"search": term, "per_page": 20},
            )
            if r.status_code == 200 and isinstance(r.json(), list):
                for proj in r.json():
                    pid = proj.get("id")
                    full_name = proj.get("path_with_namespace")
                    branch = proj.get("default_branch") or "main"
                    if not pid or not full_name:
                        continue
                    tr = await client.get(
                        f"https://framagit.org/api/v4/projects/{pid}/repository/tree",
                        params={"recursive": "true", "per_page": 100, "ref": branch},
                    )
                    if tr.status_code == 200 and isinstance(tr.json(), list):
                        for entry in tr.json():
                            if entry.get("type") == "blob" and is_pine_file(entry.get("path") or ""):
                                path = entry["path"]
                                upsert_resource(
                                    conn,
                                    source="framagit",
                                    category="pine_file",
                                    url=f"https://framagit.org/{full_name}/-/blob/{quote(branch, safe='/')}/{quote(path, safe='/')}",
                                    title=path.rsplit("/", 1)[-1],
                                    author=full_name.split("/", 1)[0],
                                    tags=term,
                                    score=int(proj.get("star_count") or 0),
                                )
        except (httpx.TransportError, httpx.TimeoutException):
            pass
    conn.commit()
    set_source_status(conn, "framagit", "ok", "framagit.org/api/v4/projects", count_source_items(conn, "framagit"))

    # Codeberg single polite probe
    try:
        r = await client.get(
            "https://codeberg.org/api/v1/repos/search",
            params={"q": "pinescript", "limit": 10},
        )
        if r.status_code == 429:
            set_source_status(conn, "codeberg", "rate_limited_429", "HTTP 429 high influx of requests", 0)
        elif r.status_code == 200:
            repos = r.json().get("data") or []
            for repo in repos:
                full_name = repo.get("full_name")
                branch = repo.get("default_branch") or "main"
                if not full_name:
                    continue
                tr = await client.get(
                    f"https://codeberg.org/api/v1/repos/{full_name}/git/trees/{quote(branch, safe='')}",
                    params={"recursive": "true"},
                )
                if tr.status_code == 200:
                    for entry in tr.json().get("tree") or []:
                        if entry.get("type") == "blob" and is_pine_file(entry.get("path") or ""):
                            path = entry["path"]
                            upsert_resource(
                                conn,
                                source="codeberg",
                                category="pine_file",
                                url=f"https://codeberg.org/{full_name}/src/branch/{quote(branch, safe='/')}/{quote(path, safe='/')}",
                                title=path.rsplit("/", 1)[-1],
                                author=full_name.split("/", 1)[0],
                                tags="pinescript",
                                score=int(repo.get("stars_count") or 0),
                            )
            conn.commit()
            set_source_status(conn, "codeberg", "ok", "codeberg.org/api/v1", count_source_items(conn, "codeberg"))
        else:
            set_source_status(conn, "codeberg", f"http_{r.status_code}", "probe non-200", 0)
    except (httpx.TransportError, httpx.TimeoutException) as exc:
        set_source_status(conn, "codeberg", "network_error", str(exc), 0)

    # Record verified unavailable sources without bypassing
    set_source_status(conn, "reddit", "blocked_unauthenticated_403", "HTTP 403 unauthenticated block", 0)
    set_source_status(conn, "gitlab_snippets", "requires_auth_401", "HTTP 401 Unauthorized on /api/v4/snippets/public", 0)
    set_source_status(conn, "bitbucket", "api_deprecated_404", "HTTP 404 global public search endpoint deprecated", 0)


def export_outputs(conn: sqlite3.Connection, out_dir: Path) -> dict[str, Any]:
    out_dir.mkdir(parents=True, exist_ok=True)
    rows = conn.execute(
        """
        SELECT source, category, url, title, author, tags, score
        FROM resources
        ORDER BY source ASC, score DESC, url ASC
        """
    ).fetchall()

    seen_urls: set[str] = set()
    unique_rows: list[tuple[Any, ...]] = []
    for row in rows:
        url = sanitize_single_line(row[2])
        if not url or url in seen_urls:
            continue
        seen_urls.add(url)
        unique_rows.append(row)

    csv_path = out_dir / "other_sources_pine_catalog.csv"
    summary_path = out_dir / "other_sources_summary.json"

    by_source: dict[str, list[str]] = {}
    with (
        csv_path.open("w", encoding="utf-8", newline="") as f_csv,
    ):
        writer = csv.writer(f_csv, lineterminator="\n")
        writer.writerow(CSV_HEADERS)
        for source, category, url, title, author, tags, score in unique_rows:
            clean_url = sanitize_single_line(url)
            by_source.setdefault(source, []).append(clean_url)
            writer.writerow([source, category, clean_url, title or "", author or "", tags or "", score])

    for source, urls in by_source.items():
        per_source_path = out_dir / f"{source}_pine_links.txt"
        per_source_path.write_text("\n".join(urls) + "\n", encoding="utf-8", newline="\n")

    status_rows = conn.execute(
        "SELECT source, status, detail, item_count FROM source_status ORDER BY source ASC"
    ).fetchall()
    source_status = {
        s: {"status": st, "detail": dt, "item_count": cnt}
        for s, st, dt, cnt in status_rows
    }

    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_links": len(unique_rows),
        "counts_by_source": {s: len(urls) for s, urls in sorted(by_source.items())},
        "source_status": source_status,
    }
    summary_path.write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    print(f"[Export] Complete: {json.dumps(summary)}", flush=True)
    return summary


async def async_main(args: argparse.Namespace) -> int:
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    conn = init_db(out_dir / "other_pine_sources.sqlite")
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(20.0),
            headers={"User-Agent": USER_AGENT},
            follow_redirects=True,
        ) as client:
            await collect_stackoverflow(client, conn, smoke_test=args.smoke_test)
            await collect_github_gists(client, conn, smoke_test=args.smoke_test)
            await collect_huggingface(client, conn, smoke_test=args.smoke_test)
            await collect_devto(client, conn, smoke_test=args.smoke_test)
            await collect_kaggle(client, conn, smoke_test=args.smoke_test)
            await collect_pinecoders(client, conn, smoke_test=args.smoke_test)
            await collect_gitea_framagit_codeberg(client, conn, smoke_test=args.smoke_test)
        export_outputs(conn, out_dir)
        add_pine_versions(ROOT, f"{OTHER_CATALOG}/other_sources_pine_catalog.csv")
    finally:
        conn.commit()
        conn.close()
    return 0


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Collect Pine Script resources from additional public sources."
    )
    parser.add_argument(
        "--out-dir",
        default=str(DEFAULT_OUT_DIR),
        help="Output directory for SQLite catalog and TXT/CSV/JSON files.",
    )
    parser.add_argument(
        "--smoke-test",
        action="store_true",
        help="Run a quick 1-page smoke test across all sources.",
    )
    return parser.parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(asyncio.run(async_main(parse_args(sys.argv[1:]))))
