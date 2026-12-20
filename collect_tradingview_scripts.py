#!/usr/bin/env python3
"""Resumable async TradingView Pine Script link collector and classifier.

Collects publicly discoverable TradingView Pine Script URLs from TradingView's
public JSON endpoints, deduplicates by 8-character script ID, classifies into
open-source (`access == 1`) vs non-open-source (`access in (2, 3)`: protected /
invite-only), and exports separate link lists, metadata CSVs, and summary JSON.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import os
import random
import re
import sqlite3
import sys
import time
import urllib.parse
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

BASE_URL = "https://www.tradingview.com"
DEFAULT_OUT_DIR = Path(__file__).resolve().parent

ALPHABET_DEPTH1 = "abcdefghijklmnopqrstuvwxyz0123456789_"
ALPHABET_DEPTH2 = "abcdefghijklmnopqrstuvwxyz0123456789"
ALPHABET_DEPTH3 = "abcdefghijklmnopqrstuvwxyz0123456789"
ALPHABET_DEPTH4 = "abcdefghijklmnopqrstuvwxyz0123456789"
ALPHABET_DEPTH5 = "abcdefghijklmnopqrstuvwxyz0123456789"

TYPE_MAP = {
    1: "indicator",
    2: "strategy",
    3: "library",
}

ACCESS_LABELS = {
    1: "open_source",
    2: "protected",
    3: "invite_only",
}

SITEMAP_URL = f"{BASE_URL}/sitemaps/www_tradingview_com/sitemap-scripts.xml"
SITEMAP_SCRIPT_RE = re.compile(
    r"https://www\.tradingview\.com/script/([A-Za-z0-9]+)-[^/<\s]+/"
)
SITEMAP_TAGS_URL = f"{BASE_URL}/sitemaps/www_tradingview_com/sitemap-tags.xml"
SITEMAP_TAG_RE = re.compile(
    r"https://www\.tradingview\.com/ideas/([a-z0-9_-]+)/"
)
EXTRA_CATEGORY_SLUGS = (
    "candlestickanalysis",
    "chartpatterns",
    "harmonicpatterns",
    "elliottwave",
    "fibonacci",
    "gann",
    "pivotpoints",
    "supportandresistance",
    "momentum",
    "divergence",
    "marketprofile",
    "orderflow",
    "machinelearning",
    "statistical",
    "breadth",
    "cycles",
    "ichimoku",
    "meanreversion",
    "seasonality",
    "smartmoney",
    "supplyanddemand",
    "vwap",
    "rsi",
    "macd",
    "bollingerbands",
    "supertrend",
    "stochastic",
    "atr",
    "adx",
    "ema",
    "sma",
    "oscillators",
    "trendanalysis",
    "movingaverage",
    "volume",
    "volatility",
    "smc",
    "ict",
    "smartmoneyconcepts",
    "priceaction",
    "liquidity",
    "fvg",
    "fairvaluegap",
    "orderblock",
    "orderblocks",
    "bos",
    "choch",
    "mss",
    "breaker",
    "mitigation",
    "imbalance",
    "supply",
    "demand",
    "support",
    "resistance",
    "breakout",
    "pullback",
    "reversal",
    "trend",
    "trendfollowing",
    "scalping",
    "swingtrading",
    "daytrading",
    "screener",
    "dashboard",
    "scanner",
    "heatmap",
    "table",
    "matrix",
    "panel",
    "mtf",
    "multitimeframe",
    "volumeprofile",
    "vpvr",
    "footprint",
    "delta",
    "cvd",
    "tpo",
    "renko",
    "heikinashi",
    "keltner",
    "donchian",
    "parabolicsar",
    "williamsr",
    "cci",
    "mfi",
    "obv",
    "cmf",
    "roc",
    "dmi",
    "aroon",
    "trix",
    "hull",
    "hma",
    "tema",
    "dema",
    "kama",
    "vwma",
    "alma",
    "wma",
    "rma",
    "zlema",
    "ehlers",
    "kalman",
    "hurst",
    "zscore",
    "correlation",
    "regression",
    "linearregression",
    "fourier",
    "wavelet",
    "ai",
    "ml",
    "neural",
    "backtesting",
    "alerts",
    "trailingstop",
    "stoploss",
    "takeprofit",
    "riskmanagement",
    "positionsize",
    "grid",
    "dca",
    "arbitrage",
    "pairs",
    "session",
    "killzone",
    "london",
    "newyork",
    "asian",
    "openingrange",
    "orb",
    "gap",
    "crypto",
    "cryptocurrencies",
    "forex",
    "stocks",
    "futures",
    "options",
    "btc",
    "bitcoin",
    "eth",
    "ethereum",
    "gold",
    "xauusd",
    "spx",
    "nasdaq",
    "funding",
    "openinterest",
    "liquidation",
    "sentiment",
    "trendline",
    "channel",
    "wedge",
    "triangle",
    "flag",
    "pennant",
    "headandshoulders",
    "doubletop",
    "doublebottom",
    "zigzag",
    "fractals",
    "pivots",
    "camarilla",
    "demark",
    "murrey",
    "darvas",
    "turtle",
    "vcp",
    "rrg",
    "sector",
    "vix",
    "gamma",
    "gex",
    "darkpool",
    "cot",
    "wyckoff",
    "vsa",
    "patterns",
    "candles",
    "candlesticks",
    "bars",
    "signals",
    "buysell",
    "entry",
    "exit",
    "indicator",
    "strategy",
    "library",
    "utility",
    "tools",
    "helper",
    "math",
    "arrays",
    "drawing",
    "labels",
    "lines",
    "boxes",
    "tables",
    "color",
    "calendar",
    "time",
    "timezone",
    "news",
    "earnings",
    "fundamentals",
    "financials",
    "valuation",
    "dividends",
    "macro",
    "bonds",
    "yield",
    "commodities",
    "indices",
    "etfs",
    "tradingview",
    "pinescript",
    "pine",
    "luxalgo",
    "bist",
    "nifty",
    "banknifty",
    "binance",
    "bybit",
)

ANTIBOT_MARKERS = (
    "attention required! | cloudflare",
    "cf-browser-verification",
    "challenge-platform",
    "g-recaptcha",
    "hcaptcha",
    "verify you are human",
)


@dataclass(slots=True)
class FeedSpec:
    name: str
    first_url: str
    page_url_template: str
    max_pages: int


FEEDS: list[FeedSpec] = [
    FeedSpec(
        name="recent",
        first_url=f"{BASE_URL}/scripts/?sort=recent&component-data-only=1",
        page_url_template=f"{BASE_URL}/scripts/page-{{page}}/?sort=recent&component-data-only=1",
        max_pages=500,
    ),
    FeedSpec(
        name="popular",
        first_url=f"{BASE_URL}/scripts/?component-data-only=1",
        page_url_template=f"{BASE_URL}/scripts/page-{{page}}/?component-data-only=1",
        max_pages=42,
    ),
    FeedSpec(
        name="editors_picks",
        first_url=f"{BASE_URL}/scripts/editors-picks/?component-data-only=1",
        page_url_template=f"{BASE_URL}/scripts/editors-picks/page-{{page}}/?component-data-only=1",
        max_pages=32,
    ),
    FeedSpec(
        name="cat_oscillators",
        first_url=f"{BASE_URL}/scripts/oscillators/?component-data-only=1",
        page_url_template=f"{BASE_URL}/scripts/oscillators/page-{{page}}/?component-data-only=1",
        max_pages=42,
    ),
    FeedSpec(
        name="cat_trendanalysis",
        first_url=f"{BASE_URL}/scripts/trendanalysis/?component-data-only=1",
        page_url_template=f"{BASE_URL}/scripts/trendanalysis/page-{{page}}/?component-data-only=1",
        max_pages=42,
    ),
    FeedSpec(
        name="cat_movingaverage",
        first_url=f"{BASE_URL}/scripts/movingaverage/?component-data-only=1",
        page_url_template=f"{BASE_URL}/scripts/movingaverage/page-{{page}}/?component-data-only=1",
        max_pages=42,
    ),
    FeedSpec(
        name="cat_volume",
        first_url=f"{BASE_URL}/scripts/volume/?component-data-only=1",
        page_url_template=f"{BASE_URL}/scripts/volume/page-{{page}}/?component-data-only=1",
        max_pages=42,
    ),
    FeedSpec(
        name="cat_volatility",
        first_url=f"{BASE_URL}/scripts/volatility/?component-data-only=1",
        page_url_template=f"{BASE_URL}/scripts/volatility/page-{{page}}/?component-data-only=1",
        max_pages=42,
    ),
]

TYPED_ALL_FEEDS: list[FeedSpec] = [
    FeedSpec(
        name="recent_all_libraries",
        first_url=f"{BASE_URL}/scripts/?sort=recent&script_access=all&script_type=libraries&component-data-only=1",
        page_url_template=f"{BASE_URL}/scripts/page-{{page}}/?sort=recent&script_access=all&script_type=libraries&component-data-only=1",
        max_pages=200,
    ),
    FeedSpec(
        name="recent_all_strategies",
        first_url=f"{BASE_URL}/scripts/?sort=recent&script_access=all&script_type=strategies&component-data-only=1",
        page_url_template=f"{BASE_URL}/scripts/page-{{page}}/?sort=recent&script_access=all&script_type=strategies&component-data-only=1",
        max_pages=500,
    ),
    FeedSpec(
        name="recent_all_indicators",
        first_url=f"{BASE_URL}/scripts/?sort=recent&script_access=all&script_type=indicators&component-data-only=1",
        page_url_template=f"{BASE_URL}/scripts/page-{{page}}/?sort=recent&script_access=all&script_type=indicators&component-data-only=1",
        max_pages=500,
    ),
    FeedSpec(
        name="popular_all",
        first_url=f"{BASE_URL}/scripts/?sort=latest_popular&script_access=all&component-data-only=1",
        page_url_template=f"{BASE_URL}/scripts/page-{{page}}/?sort=latest_popular&script_access=all&component-data-only=1",
        max_pages=42,
    ),
    FeedSpec(
        name="popular_all_strategies",
        first_url=f"{BASE_URL}/scripts/?sort=latest_popular&script_access=all&script_type=strategies&component-data-only=1",
        page_url_template=f"{BASE_URL}/scripts/page-{{page}}/?sort=latest_popular&script_access=all&script_type=strategies&component-data-only=1",
        max_pages=42,
    ),
    FeedSpec(
        name="popular_all_libraries",
        first_url=f"{BASE_URL}/scripts/?sort=latest_popular&script_access=all&script_type=libraries&component-data-only=1",
        page_url_template=f"{BASE_URL}/scripts/page-{{page}}/?sort=latest_popular&script_access=all&script_type=libraries&component-data-only=1",
        max_pages=42,
    ),
]

SEED_AUTHORS = ("LuxAlgo",)
SEED_AUTHOR_IDS = ((7293294, "LuxAlgo"),)

TITLE_TAG_STOPWORDS = frozenset(
    {
        "with", "from", "that", "this", "your", "into", "over", "under", "based",
        "only", "using", "have", "will", "when", "then", "than", "more", "most",
        "some", "each", "very", "just", "also", "like", "make", "made", "both",
        "such", "does", "been", "were", "they", "them", "their", "what", "which",
        "where", "while", "after", "before", "about", "between", "through",
        "during", "without", "within", "along", "across", "behind", "beyond",
        "plus", "auto", "free", "best", "full", "simple", "easy", "fast",
        "super", "ultra", "mega", "real", "true", "pure", "open", "source",
        "version", "update", "updated", "fixed", "test", "demo", "beta", "alpha",
    }
)

BIGRAM_EDGE_STOPWORDS = frozenset(
    {
        "a", "an", "and", "as", "at", "be", "by", "for", "from", "i", "in", "is",
        "it", "my", "no", "of", "on", "or", "s", "the", "to", "v", "with", "pro",
        "v1", "v2", "v3", "v4", "v5", "v6",
    }
)


UPSERT_SCRIPT_SQL = """
INSERT INTO scripts (
    id, url, title, author, script_type, access_code, has_source, likes, discovered_via
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(id) DO UPDATE SET
    url = CASE
        WHEN length(excluded.url) > length(scripts.url) THEN excluded.url
        ELSE scripts.url
    END,
    title = COALESCE(NULLIF(excluded.title, ''), scripts.title),
    author = COALESCE(NULLIF(excluded.author, ''), scripts.author),
    script_type = COALESCE(NULLIF(excluded.script_type, ''), scripts.script_type),
    access_code = CASE
        WHEN excluded.has_source IS NOT NULL THEN excluded.access_code
        ELSE scripts.access_code
    END,
    has_source = COALESCE(excluded.has_source, scripts.has_source),
    likes = MAX(scripts.likes, excluded.likes),
    discovered_via = CASE
        WHEN excluded.has_source IS NOT NULL AND scripts.has_source IS NULL
            THEN excluded.discovered_via
        ELSE scripts.discovered_via
    END
"""


class ScriptCatalogDB:
    """SQLite persistence for collected scripts and completed crawl checkpoints."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.conn = sqlite3.connect(db_path)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self._init_schema()

    def _init_schema(self) -> None:
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS scripts (
                id TEXT PRIMARY KEY,
                url TEXT NOT NULL,
                title TEXT,
                author TEXT,
                script_type TEXT,
                access_code INTEGER NOT NULL,
                has_source INTEGER,
                likes INTEGER DEFAULT 0,
                discovered_via TEXT
            );

            CREATE TABLE IF NOT EXISTS completed_tasks (
                task_key TEXT PRIMARY KEY,
                count INTEGER,
                hit_cap INTEGER DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS authors (
                user_id INTEGER PRIMARY KEY,
                username TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_scripts_access ON scripts(access_code);
            CREATE INDEX IF NOT EXISTS idx_scripts_likes ON scripts(likes DESC, id ASC);
            CREATE INDEX IF NOT EXISTS idx_authors_username ON authors(username);
            """
        )
        self.conn.commit()

    def get_completed_task(self, task_key: str) -> tuple[int, int] | None:
        row = self.conn.execute(
            "SELECT count, hit_cap FROM completed_tasks WHERE task_key = ?",
            (task_key,),
        ).fetchone()
        return (int(row[0]), int(row[1])) if row is not None else None

    def mark_task_completed(self, task_key: str, count: int, hit_cap: int = 0) -> None:
        self.conn.execute(
            """
            INSERT INTO completed_tasks (task_key, count, hit_cap)
            VALUES (?, ?, ?)
            ON CONFLICT(task_key) DO UPDATE SET
                count = excluded.count,
                hit_cap = excluded.hit_cap
            """,
            (task_key, count, hit_cap),
        )

    def upsert_scripts(self, rows: list[tuple[Any, ...]]) -> None:
        if rows:
            self.conn.executemany(UPSERT_SCRIPT_SQL, rows)

    def upsert_authors(self, pairs: list[tuple[int, str]]) -> None:
        if pairs:
            self.conn.executemany(
                """
                INSERT INTO authors (user_id, username) VALUES (?, ?)
                ON CONFLICT(user_id) DO UPDATE SET
                    username = COALESCE(NULLIF(excluded.username, ''), authors.username)
                """,
                pairs,
            )

    def upgrade_url_from_sitemap(self, pairs: list[tuple[str, str]]) -> int:
        if not pairs:
            return 0
        before = self.conn.total_changes
        self.conn.executemany(
            "UPDATE scripts SET url = ? WHERE id = ? AND length(url) < length(?)",
            [(full_url, sid, full_url) for sid, full_url in pairs],
        )
        self.conn.commit()
        return self.conn.total_changes - before

    def counts_by_access(self) -> dict[int, int]:
        rows = self.conn.execute(
            "SELECT access_code, COUNT(*) FROM scripts GROUP BY access_code"
        ).fetchall()
        return {int(code): int(cnt) for code, cnt in rows}

    def commit(self) -> None:
        self.conn.commit()

    def close(self) -> None:
        self.conn.commit()
        self.conn.close()


class AbortCrawlError(RuntimeError):
    """Raised when TradingView blocks access or persistent 429s exceed threshold."""


class PoliteFetcher:
    """Shared async HTTP fetcher with concurrency semaphore and adaptive backoff."""

    def __init__(self, concurrency: int) -> None:
        self.concurrency = concurrency
        self.sem = asyncio.Semaphore(concurrency)
        self._cooldown_lock = asyncio.Lock()
        self._cooldown_until = 0.0
        self._consecutive_429 = 0
        self.abort_event = asyncio.Event()
        self.abort_reason: str | None = None
        self.stats = {
            "requests": 0,
            "retries": 0,
            "rate_limits_429": 0,
            "http_404": 0,
        }
        self.client = httpx.AsyncClient(
            timeout=20.0,
            follow_redirects=True,
            limits=httpx.Limits(
                max_connections=max(concurrency * 2, 16),
                max_keepalive_connections=max(concurrency, 8),
            ),
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0.0.0 Safari/537.36"
                ),
                "Accept": "application/json, text/plain, */*",
                "Accept-Language": "en-US,en;q=0.9",
            },
        )

    async def close(self) -> None:
        await self.client.aclose()

    def _trigger_abort(self, reason: str) -> None:
        if not self.abort_event.is_set():
            self.abort_reason = reason
            self.abort_event.set()

    async def _wait_cooldown(self) -> None:
        while True:
            if self.abort_event.is_set():
                raise AbortCrawlError(self.abort_reason or "Crawl aborted")
            now = time.monotonic()
            remaining = self._cooldown_until - now
            if remaining <= 0:
                return
            await asyncio.sleep(min(remaining, 2.0))

    async def _set_cooldown(self, delay: float) -> None:
        async with self._cooldown_lock:
            target = time.monotonic() + delay
            if target > self._cooldown_until:
                self._cooldown_until = target

    @staticmethod
    def _looks_like_antibot(resp: httpx.Response) -> bool:
        if resp.headers.get("cf-mitigated"):
            return True
        ctype = resp.headers.get("content-type", "").lower()
        if "html" in ctype:
            snippet = resp.text[:4000].lower()
            return any(marker in snippet for marker in ANTIBOT_MARKERS)
        return False

    async def fetch_json(
        self, url: str, allow_404: bool = False
    ) -> tuple[int, dict[str, Any] | None]:
        """Fetch JSON with retries, exponential backoff, and anti-bot aborting."""
        max_retries = 5
        for attempt in range(max_retries + 1):
            await self._wait_cooldown()
            async with self.sem:
                if self.abort_event.is_set():
                    raise AbortCrawlError(self.abort_reason or "Crawl aborted")
                self.stats["requests"] += 1
                try:
                    resp = await self.client.get(url)
                except (httpx.TimeoutException, httpx.TransportError) as exc:
                    if attempt >= max_retries:
                        raise
                    self.stats["retries"] += 1
                    delay = (2 ** (attempt + 1)) + random.uniform(0.2, 1.0)
                    await asyncio.sleep(delay)
                    continue

            if resp.status_code == 404 and allow_404:
                self.stats["http_404"] += 1
                return 404, None

            if resp.status_code == 403 or self._looks_like_antibot(resp):
                reason = (
                    f"Anti-bot/HTTP {resp.status_code} challenge encountered at {url}"
                )
                self._trigger_abort(reason)
                raise AbortCrawlError(reason)

            if resp.status_code == 429:
                self.stats["rate_limits_429"] += 1
                self._consecutive_429 += 1
                if self._consecutive_429 >= 10:
                    reason = f"Reached 10 consecutive HTTP 429 responses (last: {url})"
                    self._trigger_abort(reason)
                    raise AbortCrawlError(reason)
                if attempt >= max_retries:
                    reason = f"Exhausted retries on HTTP 429 at {url}"
                    self._trigger_abort(reason)
                    raise AbortCrawlError(reason)
                retry_after = resp.headers.get("retry-after")
                base_delay = float(retry_after) if (retry_after and retry_after.isdigit()) else float(2 ** (attempt + 1))
                delay = base_delay + random.uniform(0.3, 1.5)
                self.stats["retries"] += 1
                await self._set_cooldown(delay)
                continue

            if 500 <= resp.status_code < 600:
                if attempt >= max_retries:
                    resp.raise_for_status()
                self.stats["retries"] += 1
                delay = (2 ** (attempt + 1)) + random.uniform(0.2, 1.0)
                await asyncio.sleep(delay)
                continue

            if resp.status_code == 400:
                return 400, None

            resp.raise_for_status()
            self._consecutive_429 = 0
            try:
                return resp.status_code, resp.json()
            except ValueError as exc:
                if self._looks_like_antibot(resp):
                    reason = f"Non-JSON anti-bot page returned at {url}"
                    self._trigger_abort(reason)
                    raise AbortCrawlError(reason) from exc
                if allow_404:
                    self.stats["http_404"] += 1
                    return 404, None
                raise

        raise RuntimeError(f"Unreachable retry loop end for {url}")

    async def fetch_text(self, url: str) -> str:
        async with self.sem:
            self.stats["requests"] += 1
            resp = await self.client.get(url)
            resp.raise_for_status()
            return resp.text


def normalize_feed_item(item: dict[str, Any], feed_name: str, page: int) -> tuple[Any, ...] | None:
    sid = str(item.get("image_url") or "").strip()
    access = item.get("script_access")
    if not sid or access not in (1, 2, 3):
        return None
    chart_url = str(item.get("chart_url") or "").strip()
    if not chart_url.startswith(f"{BASE_URL}/script/"):
        chart_url = f"{BASE_URL}/script/{sid}/"
    user = item.get("user") or {}
    return (
        sid,
        chart_url,
        str(item.get("name") or "").strip(),
        str(user.get("username") or "").strip(),
        str(item.get("script_type") or "").strip().lower(),
        int(access),
        None,
        int(item.get("likes_count") or 0),
        f"feed:{feed_name}:p{page}",
    )


def normalize_api_v1_item(
    item: dict[str, Any], fallback_author: str, page: int
) -> tuple[Any, ...] | None:
    sid = str(item.get("image_url") or "").strip()
    access = item.get("script_access")
    if not sid or access not in (1, 2, 3):
        return None
    chart_url = str(item.get("chart_url") or "").strip()
    if not chart_url.startswith(f"{BASE_URL}/script/"):
        chart_url = f"{BASE_URL}/script/{sid}/"
    user = item.get("user") or {}
    username = str(user.get("username") or fallback_author).strip()
    return (
        sid,
        chart_url,
        str(item.get("name") or "").strip(),
        username,
        str(item.get("script_type") or "").strip().lower(),
        int(access),
        None,
        int(item.get("likes_count") or 0),
        f"author:{fallback_author}:p{page}",
    )


def normalize_suggest_item(item: dict[str, Any], type_id: int, query: str) -> tuple[Any, ...] | None:
    sid = str(item.get("imageUrl") or "").strip()
    access = item.get("access")
    if not sid or access not in (1, 2, 3):
        return None
    title = str(item.get("title") or item.get("scriptName") or "").strip()
    author_obj = item.get("author") or {}
    author = str(author_obj.get("username") or "").strip()
    raw_type = item.get("type")
    script_type = TYPE_MAP.get(raw_type, TYPE_MAP.get(type_id, ""))
    script_source = item.get("scriptSource")
    has_source = 1 if (isinstance(script_source, str) and len(script_source.strip()) > 0) else 0
    likes = int(item.get("agreeCount") or 0)
    return (
        sid,
        f"{BASE_URL}/script/{sid}/",
        title,
        author,
        script_type,
        int(access),
        has_source,
        likes,
        f"suggest:{type_id}:{query}",
    )


def export_outputs(
    db: ScriptCatalogDB,
    out_dir: Path,
    fetcher_stats: dict[str, int] | None = None,
    abort_reason: str | None = None,
) -> dict[str, Any]:
    """Export sorted TXT link lists, metadata CSVs, and summary JSON."""
    out_dir.mkdir(parents=True, exist_ok=True)

    open_txt = out_dir / "open_source_links.txt"
    closed_txt = out_dir / "closed_source_links.txt"
    open_csv = out_dir / "open_source_scripts.csv"
    closed_csv = out_dir / "closed_source_scripts.csv"
    summary_path = out_dir / "summary.json"

    csv_headers = [
        "id",
        "url",
        "title",
        "author",
        "script_type",
        "access_code",
        "access_label",
        "likes",
        "has_source",
        "discovered_via",
    ]

    open_rows = db.conn.execute(
        """
        SELECT id, url, title, author, script_type, access_code, likes, has_source, discovered_via
        FROM scripts
        WHERE access_code = 1
        ORDER BY likes DESC, id ASC
        """
    ).fetchall()

    closed_rows = db.conn.execute(
        """
        SELECT id, url, title, author, script_type, access_code, likes, has_source, discovered_via
        FROM scripts
        WHERE access_code IN (2, 3)
        ORDER BY likes DESC, id ASC
        """
    ).fetchall()

    with open_txt.open("w", encoding="utf-8", newline="\n") as f_txt, open_csv.open(
        "w", encoding="utf-8", newline=""
    ) as f_csv:
        writer = csv.writer(f_csv)
        writer.writerow(csv_headers)
        for row in open_rows:
            sid, url, title, author, stype, access_code, likes, has_source, via = row
            f_txt.write(f"{url}\n")
            writer.writerow(
                [
                    sid,
                    url,
                    title or "",
                    author or "",
                    stype or "",
                    access_code,
                    ACCESS_LABELS.get(access_code, str(access_code)),
                    likes,
                    "" if has_source is None else has_source,
                    via or "",
                ]
            )

    with closed_txt.open("w", encoding="utf-8", newline="\n") as f_txt, closed_csv.open(
        "w", encoding="utf-8", newline=""
    ) as f_csv:
        writer = csv.writer(f_csv)
        writer.writerow(csv_headers)
        for row in closed_rows:
            sid, url, title, author, stype, access_code, likes, has_source, via = row
            f_txt.write(f"{url}\n")
            writer.writerow(
                [
                    sid,
                    url,
                    title or "",
                    author or "",
                    stype or "",
                    access_code,
                    ACCESS_LABELS.get(access_code, str(access_code)),
                    likes,
                    "" if has_source is None else has_source,
                    via or "",
                ]
            )

    access_counts = db.counts_by_access()
    by_type_rows = db.conn.execute(
        "SELECT COALESCE(NULLIF(script_type, ''), 'unknown'), COUNT(*) FROM scripts GROUP BY 1"
    ).fetchall()
    consistency_rows = db.conn.execute(
        """
        SELECT
            SUM(CASE WHEN access_code = 1 AND has_source = 1 THEN 1 ELSE 0 END),
            SUM(CASE WHEN access_code = 1 AND has_source = 0 THEN 1 ELSE 0 END),
            SUM(CASE WHEN access_code IN (2, 3) AND has_source = 0 THEN 1 ELSE 0 END),
            SUM(CASE WHEN access_code IN (2, 3) AND has_source = 1 THEN 1 ELSE 0 END),
            SUM(CASE WHEN has_source IS NULL THEN 1 ELSE 0 END)
        FROM scripts
        """
    ).fetchone()

    suggest_completed = db.conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(hit_cap), 0) FROM completed_tasks WHERE task_key LIKE 'suggest:%'"
    ).fetchone()
    feed_completed = db.conn.execute(
        "SELECT COUNT(*) FROM completed_tasks WHERE task_key LIKE 'feed:%'"
    ).fetchone()

    open_count = access_counts.get(1, 0)
    protected_count = access_counts.get(2, 0)
    invite_only_count = access_counts.get(3, 0)
    closed_count = protected_count + invite_only_count

    sublist_specs: list[tuple[str, list[str]]] = [
        ("protected_links.txt", [r[1] for r in closed_rows if r[5] == 2]),
        ("invite_only_links.txt", [r[1] for r in closed_rows if r[5] == 3]),
        ("open_source_indicators.txt", [r[1] for r in open_rows if (r[4] or "") == "indicator"]),
        ("open_source_strategies.txt", [r[1] for r in open_rows if (r[4] or "") == "strategy"]),
        ("open_source_libraries.txt", [r[1] for r in open_rows if (r[4] or "") == "library"]),
        ("closed_source_indicators.txt", [r[1] for r in closed_rows if (r[4] or "") == "indicator"]),
        ("closed_source_strategies.txt", [r[1] for r in closed_rows if (r[4] or "") == "strategy"]),
        ("closed_source_libraries.txt", [r[1] for r in closed_rows if (r[4] or "") == "library"]),
    ]
    sublist_counts: dict[str, int] = {}
    for fname, urls in sublist_specs:
        (out_dir / fname).write_text(
            "\n".join(urls) + ("\n" if urls else ""),
            encoding="utf-8",
        )
        sublist_counts[fname] = len(urls)

    authors_count_row = db.conn.execute("SELECT COUNT(*) FROM authors").fetchone()
    authors_table_count = int(authors_count_row[0]) if authors_count_row else 0
    top_authors = db.conn.execute(
        """
        SELECT author, COUNT(*) as cnt
        FROM scripts
        WHERE author != ''
        GROUP BY author
        ORDER BY cnt DESC, author ASC
        LIMIT 20
        """
    ).fetchall()

    summary = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "total_unique_scripts": open_count + closed_count,
        "open_source_count": open_count,
        "closed_source_total": closed_count,
        "closed_source_breakdown": {
            "protected": protected_count,
            "invite_only": invite_only_count,
        },
        "by_script_type": {str(k): int(v) for k, v in by_type_rows},
        "sublist_counts": sublist_counts,
        "authors_table_count": authors_table_count,
        "source_consistency": {
            "open_source_with_source": int(consistency_rows[0] or 0),
            "open_source_missing_source": int(consistency_rows[1] or 0),
            "closed_source_without_source": int(consistency_rows[2] or 0),
            "closed_source_unexpected_source": int(consistency_rows[3] or 0),
            "feed_only_has_source_null": int(consistency_rows[4] or 0),
        },
        "crawl_progress": {
            "completed_feed_pages": int(feed_completed[0] or 0),
            "completed_suggest_queries": int(suggest_completed[0] or 0),
            "capped_suggest_queries": int(suggest_completed[1] or 0),
        },
        "http_stats": fetcher_stats or {},
        "abort_reason": abort_reason,
    }
    summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

    by_type_map = summary["by_script_type"]
    readme_lines = [
        "# TradingView Pine Script Katalogu",
        "",
        f"Son Güncelleme (UTC): `{summary['generated_at_utc']}`",
        "",
        "## Özet İstatistikler",
        f"- **Toplam Tekil Script:** `{summary['total_unique_scripts']:,}`",
        f"- **Açık Kaynak (Open-Source):** `{open_count:,}`",
        f"- **Açık Kaynak Olmayan (Closed-Source):** `{closed_count:,}` (`{protected_count:,}` protected, `{invite_only_count:,}` invite-only)",
        f"- **Tür Dağılımı:** `{by_type_map.get('indicator', 0):,}` indicator · `{by_type_map.get('strategy', 0):,}` strategy · `{by_type_map.get('library', 0):,}` library",
        f"- **Kayıtlı Yazar Kimliği (`authors` tablosu):** `{authors_table_count:,}`",
        "",
        "## Oluşturulan Dosyalar",
        "| Dosya | Açıklama | Satır / Kayıt Sayısı |",
        "| --- | --- | ---: |",
        f"| `open_source_links.txt` | Tüm açık kaynak Pine Script bağlantıları | {len(open_rows):,} |",
        f"| `open_source_scripts.csv` | Açık kaynak script meta verileri | {len(open_rows):,} |",
        f"| `closed_source_links.txt` | Tüm açık kaynak olmayan (protected + invite-only) bağlantılar | {len(closed_rows):,} |",
        f"| `closed_source_scripts.csv` | Açık kaynak olmayan script meta verileri | {len(closed_rows):,} |",
        f"| `protected_links.txt` | Yalnızca korumalı (*protected*) bağlantılar | {sublist_counts['protected_links.txt']:,} |",
        f"| `invite_only_links.txt` | Yalnızca davetiye ile (*invite-only*) bağlantılar | {sublist_counts['invite_only_links.txt']:,} |",
        f"| `open_source_indicators.txt` | Açık kaynak indikatörler | {sublist_counts['open_source_indicators.txt']:,} |",
        f"| `open_source_strategies.txt` | Açık kaynak stratejiler | {sublist_counts['open_source_strategies.txt']:,} |",
        f"| `open_source_libraries.txt` | Açık kaynak kütüphaneler | {sublist_counts['open_source_libraries.txt']:,} |",
        f"| `closed_source_indicators.txt` | Kapalı kaynak indikatörler | {sublist_counts['closed_source_indicators.txt']:,} |",
        f"| `closed_source_strategies.txt` | Kapalı kaynak stratejiler | {sublist_counts['closed_source_strategies.txt']:,} |",
        f"| `closed_source_libraries.txt` | Kapalı kaynak kütüphaneler | {sublist_counts['closed_source_libraries.txt']:,} |",
        "",
        "## En Çok Beğenilen 20 Açık Kaynak Script",
        "| # | Başlık | Yazar | Tür | Beğeni | Link |",
        "| ---: | --- | --- | --- | ---: | --- |",
    ]
    for rank, row in enumerate(open_rows[:20], start=1):
        _, url, title, author, stype, _, likes, _, _ = row
        safe_title = (title or "").replace("|", "\\|").replace("\n", " ").strip()
        safe_author = (author or "").replace("|", "\\|").strip()
        readme_lines.append(
            f"| {rank} | {safe_title} | {safe_author} | {stype or ''} | {likes:,} | {url} |"
        )

    readme_lines.extend(
        [
            "",
            "## En Çok Script Yayınlayan 20 Yazar",
            "| # | Yazar | Script Sayısı |",
            "| ---: | --- | ---: |",
        ]
    )
    for rank, (author_name, cnt) in enumerate(top_authors, start=1):
        safe_author = str(author_name).replace("|", "\\|").strip()
        readme_lines.append(f"| {rank} | {safe_author} | {cnt:,} |")

    readme_lines.extend(
        [
            "",
            "## Yeni Yayınlanan Script'leri Güncelleme Komutu",
            "```powershell",
            "python tradingview_pinescripts\\collect_tradingview_scripts.py --skip-feeds --skip-suggest --refresh-recent-pages 10 --crawl-author-uids-min 1 --concurrency 3",
            "```",
            "",
            "Yalnızca mevcut veritabanından tüm dosyaları çevrimdışı yeniden dışa aktarmak için:",
            "```powershell",
            "python tradingview_pinescripts\\collect_tradingview_scripts.py --export-only",
            "```",
        ]
    )
    (out_dir / "README.md").write_text("\n".join(readme_lines) + "\n", encoding="utf-8")
    return summary


async def collect_feed(
    feed: FeedSpec,
    fetcher: PoliteFetcher,
    db: ScriptCatalogDB,
    force_refresh: bool = False,
) -> None:
    """Collect a paginated /scripts/ component JSON feed."""
    print(f"[feed:{feed.name}] Starting (max_pages={feed.max_pages}, force_refresh={force_refresh})...")
    batch_size = fetcher.concurrency
    page = 1
    while page <= feed.max_pages:
        if fetcher.abort_event.is_set():
            return

        pages_to_fetch: list[int] = []
        end_page = min(feed.max_pages, page + batch_size - 1)
        for p in range(page, end_page + 1):
            task_key = f"feed:{feed.name}:{p}"
            if not force_refresh:
                done = db.get_completed_task(task_key)
                if done is not None:
                    count, hit_cap = done
                    # If a completed page had hit_cap==1 (meaning end-of-feed), stop.
                    if hit_cap == 1 or count == 0:
                        print(f"[feed:{feed.name}] Already finished at page {p}.")
                        return
                    continue
            pages_to_fetch.append(p)

        if not pages_to_fetch:
            page = end_page + 1
            continue

        async def _fetch_one(p_num: int) -> tuple[int, int, dict[str, Any] | None]:
            url = feed.first_url if p_num == 1 else feed.page_url_template.format(page=p_num)
            status, payload = await fetcher.fetch_json(url, allow_404=True)
            return p_num, status, payload

        results = await asyncio.gather(*[_fetch_one(p) for p in pages_to_fetch])
        results.sort(key=lambda x: x[0])

        stop_feed = False
        for p_num, status, payload in results:
            task_key = f"feed:{feed.name}:{p_num}"
            if status == 404 or payload is None:
                db.mark_task_completed(task_key, 0, hit_cap=1)
                stop_feed = True
                break
            ideas_block = (payload.get("data") or {}).get("ideas") or {}
            ideas_data = ideas_block.get("data") or {}
            items = ideas_data.get("items") or []
            if not items:
                db.mark_task_completed(task_key, 0, hit_cap=1)
                stop_feed = True
                break

            rows = []
            author_pairs: list[tuple[int, str]] = []
            for it in items:
                norm = normalize_feed_item(it, feed.name, p_num)
                if norm is not None:
                    rows.append(norm)
                user = it.get("user") or {}
                uid = user.get("id")
                uname = str(user.get("username") or "").strip()
                if uid and uname:
                    author_pairs.append((int(uid), uname))
            db.upsert_scripts(rows)
            db.upsert_authors(author_pairs)
            next_url = ideas_data.get("next")
            reached_end = 1 if not next_url else 0
            db.mark_task_completed(task_key, len(items), hit_cap=reached_end)
            if reached_end:
                stop_feed = True
                break

        db.commit()
        if stop_feed:
            break
        page = end_page + 1

    counts = db.counts_by_access()
    print(
        f"[feed:{feed.name}] Done. Total so far -> open={counts.get(1, 0)}, "
        f"closed={counts.get(2, 0) + counts.get(3, 0)}"
    )


async def run_suggest_query(
    query: str,
    type_id: int,
    fetcher: PoliteFetcher,
    db: ScriptCatalogDB,
) -> tuple[str, int, int]:
    """Paginate a single (query, type) up to offset=950 on pubscripts-suggest-json."""
    task_key = f"suggest:{type_id}:{query}"
    cached = db.get_completed_task(task_key)
    if cached is not None:
        return query, cached[0], cached[1]

    encoded_q = urllib.parse.quote(query, safe="")
    rows: list[tuple[Any, ...]] = []
    author_pairs: list[tuple[int, str]] = []
    hit_cap = 0

    for offset in range(0, 1000, 50):
        if fetcher.abort_event.is_set():
            raise AbortCrawlError(fetcher.abort_reason or "Crawl aborted")
        url = (
            f"{BASE_URL}/pubscripts-suggest-json/"
            f"?search={encoded_q}&type={type_id}&offset={offset}"
        )
        status, data = await fetcher.fetch_json(url)
        if status == 400 or data is None:
            break
        batch = data.get("results") or []
        if not batch:
            break
        for item in batch:
            norm = normalize_suggest_item(item, type_id, query)
            if norm is not None:
                rows.append(norm)
            author_obj = item.get("author") or {}
            uid = author_obj.get("id")
            uname = str(author_obj.get("username") or "").strip()
            if uid and uname:
                author_pairs.append((int(uid), uname))

        has_next = bool(data.get("next"))
        if offset == 950 and len(batch) == 50 and has_next:
            hit_cap = 1
        if not has_next or len(batch) < 50:
            break

    db.upsert_scripts(rows)
    db.upsert_authors(author_pairs)
    db.mark_task_completed(task_key, len(rows), hit_cap=hit_cap)
    return query, len(rows), hit_cap


async def run_suggest_level(
    tasks: list[tuple[str, int]],
    depth: int | str,
    fetcher: PoliteFetcher,
    db: ScriptCatalogDB,
    out_dir: Path,
    limit_queries: int | None,
    executed_counter: list[int],
    start_time: float,
) -> list[tuple[str, int]]:
    """Run all (query, type_id) tasks for a given prefix depth and return capped ones."""
    if not tasks:
        return []

    if limit_queries is not None:
        remaining = limit_queries - executed_counter[0]
        if remaining <= 0:
            return []
        tasks = tasks[:remaining]

    print(f"[suggest depth={depth}] Processing {len(tasks)} queries...")
    capped: list[tuple[str, int]] = []
    pending_tasks: list[tuple[str, int]] = []

    for q, t in tasks:
        task_key = f"suggest:{t}:{q}"
        cached = db.get_completed_task(task_key)
        if cached is not None:
            if cached[1] == 1:
                capped.append((q, t))
            executed_counter[0] += 1
        else:
            pending_tasks.append((q, t))

    if pending_tasks:
        print(
            f"[suggest depth={depth}] Skipped {len(tasks) - len(pending_tasks)} cached; "
            f"fetching {len(pending_tasks)} queries..."
        )

    batch_size = max(fetcher.concurrency * 2, 16)
    completed_in_depth = len(tasks) - len(pending_tasks)

    for idx in range(0, len(pending_tasks), batch_size):
        if fetcher.abort_event.is_set():
            break
        batch = pending_tasks[idx : idx + batch_size]
        coros = [run_suggest_query(q, t, fetcher, db) for q, t in batch]
        results = await asyncio.gather(*coros, return_exceptions=True)

        for (q, t), res in zip(batch, results):
            if isinstance(res, AbortCrawlError):
                raise res
            if isinstance(res, Exception):
                print(f"[suggest depth={depth}] Query ({q!r}, type={t}) error: {res}", file=sys.stderr)
                continue
            _, _, hit_cap = res
            if hit_cap == 1:
                capped.append((q, t))
            completed_in_depth += 1
            executed_counter[0] += 1

        db.commit()

        if completed_in_depth % 50 < batch_size or idx + batch_size >= len(pending_tasks):
            counts = db.counts_by_access()
            elapsed = time.monotonic() - start_time
            print(
                f"[suggest depth={depth}] {completed_in_depth}/{len(tasks)} queries | "
                f"open={counts.get(1, 0)} closed={counts.get(2, 0) + counts.get(3, 0)} "
                f"(protected={counts.get(2, 0)}, invite_only={counts.get(3, 0)}) | "
                f"capped={len(capped)} | elapsed={elapsed:.1f}s"
            )

        if completed_in_depth % 100 < batch_size:
            export_outputs(db, out_dir, fetcher.stats, fetcher.abort_reason)

    db.commit()
    return capped


async def discover_tag_feeds(
    fetcher: PoliteFetcher, access_all: bool = False
) -> list[FeedSpec]:
    """Build FeedSpec list from sitemap-tags.xml plus verified TA category slugs."""
    slugs = set(EXTRA_CATEGORY_SLUGS)
    try:
        xml_text = await fetcher.fetch_text(SITEMAP_TAGS_URL)
        for match in SITEMAP_TAG_RE.finditer(xml_text):
            slugs.add(match.group(1).lower())
    except Exception as exc:
        print(
            f"[tags] Failed to fetch sitemap-tags.xml (falling back to {len(slugs)} categories): {exc}",
            file=sys.stderr,
        )

    sorted_slugs = sorted(slugs)
    prefix = "tagall" if access_all else "tag"
    access_q = "&script_access=all" if access_all else ""
    print(f"[tags] Prepared {len(sorted_slugs)} tag/category feeds (access_all={access_all}).")
    return [
        FeedSpec(
            name=f"{prefix}_{slug}",
            first_url=f"{BASE_URL}/scripts/{slug}/?sort=recent{access_q}&component-data-only=1",
            page_url_template=f"{BASE_URL}/scripts/{slug}/page-{{page}}/?sort=recent{access_q}&component-data-only=1",
            max_pages=500,
        )
        for slug in sorted_slugs
    ]


def mine_title_tag_feeds(db: ScriptCatalogDB, limit: int) -> list[FeedSpec]:
    """Mine top N uncrawled title words and build script_access=all tag FeedSpecs."""
    existing_tags = {
        str(r[0]).split(":", 2)[1].removeprefix("tagall_")
        for r in db.conn.execute(
            "SELECT DISTINCT task_key FROM completed_tasks WHERE task_key LIKE 'feed:tagall_%'"
        ).fetchall()
    }
    excluded = existing_tags | set(EXTRA_CATEGORY_SLUGS) | TITLE_TAG_STOPWORDS

    word_counts: Counter[str] = Counter()
    for (title,) in db.conn.execute("SELECT title FROM scripts WHERE title != ''"):
        for w in re.findall(r"[a-z]{4,18}", str(title).lower()):
            if w not in excluded:
                word_counts[w] += 1

    top_words = [w for w, _ in word_counts.most_common(limit)]
    print(f"[mined-tags] Selected {len(top_words)} uncrawled title words; sample={top_words[:15]}")
    return [
        FeedSpec(
            name=f"tagall_{w}",
            first_url=f"{BASE_URL}/scripts/{w}/?sort=recent&script_access=all&component-data-only=1",
            page_url_template=f"{BASE_URL}/scripts/{w}/page-{{page}}/?sort=recent&script_access=all&component-data-only=1",
            max_pages=42,
        )
        for w in top_words
    ]


def mine_title_bigram_feeds(db: ScriptCatalogDB, limit: int) -> list[FeedSpec]:
    """Mine top N uncrawled concatenated title bigrams and build script_access=all FeedSpecs."""
    existing_tags = {
        str(r[0]).split(":", 2)[1].removeprefix("tagall_")
        for r in db.conn.execute(
            "SELECT DISTINCT task_key FROM completed_tasks WHERE task_key LIKE 'feed:tagall_%'"
        ).fetchall()
    }

    bigram_counts: Counter[str] = Counter()
    for (title,) in db.conn.execute("SELECT title FROM scripts WHERE title != ''"):
        words = re.findall(r"[a-z]{2,16}", str(title).lower())
        for a, b in zip(words, words[1:]):
            if a in BIGRAM_EDGE_STOPWORDS or b in BIGRAM_EDGE_STOPWORDS or a == b:
                continue
            slug = a + b
            if 6 <= len(slug) <= 28 and slug not in existing_tags:
                bigram_counts[slug] += 1

    top_slugs = [s for s, _ in bigram_counts.most_common(limit)]
    print(f"[mined-bigrams] Selected {len(top_slugs)} uncrawled title bigrams; sample={top_slugs[:15]}")
    return [
        FeedSpec(
            name=f"tagall_{slug}",
            first_url=f"{BASE_URL}/scripts/{slug}/?sort=recent&script_access=all&component-data-only=1",
            page_url_template=f"{BASE_URL}/scripts/{slug}/page-{{page}}/?sort=recent&script_access=all&component-data-only=1",
            max_pages=42,
        )
        for slug in top_slugs
    ]


async def crawl_authors(
    min_scripts: int,
    fetcher: PoliteFetcher,
    db: ScriptCatalogDB,
    out_dir: Path,
    start_time: float,
) -> None:
    """Harvest full script lists for prolific authors via /api/v1/scripts/?user_id=."""
    rows = db.conn.execute(
        "SELECT author, COUNT(*) FROM scripts WHERE author != '' GROUP BY author HAVING COUNT(*) >= ? ORDER BY COUNT(*) DESC",
        (min_scripts,),
    ).fetchall()
    author_counts: dict[str, int] = {str(a): int(c) for a, c in rows}
    for seed in SEED_AUTHORS:
        if seed not in author_counts:
            cnt = db.conn.execute(
                "SELECT COUNT(*) FROM scripts WHERE author = ?", (seed,)
            ).fetchone()[0]
            author_counts[seed] = int(cnt)

    pending: list[tuple[str, int]] = []
    for author, in_db_count in author_counts.items():
        if db.get_completed_task(f"author:{author}") is None:
            pending.append((author, in_db_count))

    total_authors = len(author_counts)
    skipped = total_authors - len(pending)
    print(
        f"[authors] {total_authors} authors (min_scripts={min_scripts}); "
        f"skipped {skipped} cached, checking {len(pending)} authors..."
    )

    async def _process_author(
        author: str, in_db_count: int
    ) -> tuple[str, list[tuple[Any, ...]], int, int]:
        u_url = f"{BASE_URL}/u/{urllib.parse.quote(author, safe='')}/?component-data-only=1"
        status, payload = await fetcher.fetch_json(u_url, allow_404=True)
        if status in (400, 404) or not payload:
            return author, [], 0, 0
        uid = payload.get("userId")
        if not uid:
            return author, [], 0, 0
        scripts_total = int(
            ((payload.get("ssrData") or {}).get("statistics") or {}).get("scripts_total") or 0
        )
        if scripts_total <= in_db_count:
            return author, [], 0, 0

        collected: list[tuple[Any, ...]] = []
        for p in range(1, 51):
            if fetcher.abort_event.is_set():
                raise AbortCrawlError(fetcher.abort_reason or "Crawl aborted")
            api_url = f"{BASE_URL}/api/v1/scripts/?user_id={uid}&page={p}"
            st, data = await fetcher.fetch_json(api_url, allow_404=True)
            if st in (400, 404) or not data:
                break
            results = data.get("results") or []
            if not results:
                break
            for item in results:
                norm = normalize_api_v1_item(item, author, p)
                if norm is not None:
                    collected.append(norm)
            if not data.get("next"):
                break
        hit_cap = 1 if scripts_total > 1000 else 0
        return author, collected, len(collected), hit_cap

    batch_size = max(fetcher.concurrency * 2, 16)
    completed = skipped
    for idx in range(0, len(pending), batch_size):
        if fetcher.abort_event.is_set():
            break
        batch = pending[idx : idx + batch_size]
        results = await asyncio.gather(
            *[_process_author(a, c) for a, c in batch],
            return_exceptions=True,
        )
        for (author, _), res in zip(batch, results):
            if isinstance(res, AbortCrawlError):
                raise res
            if isinstance(res, Exception):
                print(f"[authors] {author} error: {res}", file=sys.stderr)
                continue
            a_name, norm_rows, fetched_count, hit_cap = res
            if norm_rows:
                db.upsert_scripts(norm_rows)
            db.mark_task_completed(f"author:{a_name}", fetched_count, hit_cap=hit_cap)
            completed += 1

        db.commit()

        if completed % 50 < batch_size or idx + batch_size >= len(pending):
            counts = db.counts_by_access()
            elapsed = time.monotonic() - start_time
            print(
                f"[authors] {completed}/{total_authors} authors | "
                f"open={counts.get(1, 0)} closed={counts.get(2, 0) + counts.get(3, 0)} "
                f"(protected={counts.get(2, 0)}, invite_only={counts.get(3, 0)}) | "
                f"elapsed={elapsed:.1f}s"
            )

        if completed % 100 < batch_size:
            export_outputs(db, out_dir, fetcher.stats, fetcher.abort_reason)

    db.commit()


async def backfill_author_ids(fetcher: PoliteFetcher, db: ScriptCatalogDB) -> None:
    """Populate authors(user_id, username) from suggest + feeds without touching /u/."""
    db.upsert_authors(list(SEED_AUTHOR_IDS))
    db.commit()

    if db.get_completed_task("meta:backfill_author_ids_v1") is not None:
        total_known = db.conn.execute("SELECT COUNT(*) FROM authors").fetchone()[0]
        print(f"[author-backfill] Already completed ({total_known} known author user_ids).")
        return

    print("[author-backfill] Backfilling author user_ids from suggest + feeds...")
    suggest_tasks = [
        (ch, t)
        for t in (1, 2)
        for ch in ALPHABET_DEPTH2
    ]

    async def _fetch_suggest_authors(
        ch: str, type_id: int
    ) -> tuple[list[tuple[Any, ...]], list[tuple[int, str]]]:
        rows: list[tuple[Any, ...]] = []
        pairs: list[tuple[int, str]] = []
        encoded_q = urllib.parse.quote(ch, safe="")
        for offset in range(0, 1000, 50):
            if fetcher.abort_event.is_set():
                raise AbortCrawlError(fetcher.abort_reason or "Crawl aborted")
            url = (
                f"{BASE_URL}/pubscripts-suggest-json/"
                f"?search={encoded_q}&type={type_id}&offset={offset}"
            )
            status, data = await fetcher.fetch_json(url)
            if status == 400 or data is None:
                break
            batch = data.get("results") or []
            if not batch:
                break
            for item in batch:
                norm = normalize_suggest_item(item, type_id, ch)
                if norm is not None:
                    rows.append(norm)
                author_obj = item.get("author") or {}
                uid = author_obj.get("id")
                uname = str(author_obj.get("username") or "").strip()
                if uid and uname:
                    pairs.append((int(uid), uname))
            if not data.get("next") or len(batch) < 50:
                break
        return rows, pairs

    batch_size = max(fetcher.concurrency * 2, 12)
    for idx in range(0, len(suggest_tasks), batch_size):
        if fetcher.abort_event.is_set():
            return
        batch = suggest_tasks[idx : idx + batch_size]
        results = await asyncio.gather(
            *[_fetch_suggest_authors(ch, t) for ch, t in batch],
            return_exceptions=True,
        )
        for res in results:
            if isinstance(res, AbortCrawlError):
                raise res
            if isinstance(res, Exception):
                print(f"[author-backfill] Suggest error: {res}", file=sys.stderr)
                continue
            rows, pairs = res
            db.upsert_scripts(rows)
            db.upsert_authors(pairs)
        db.commit()
        if (idx + len(batch)) % 16 < batch_size or idx + batch_size >= len(suggest_tasks):
            total_known = db.conn.execute("SELECT COUNT(*) FROM authors").fetchone()[0]
            print(
                f"[author-backfill] Suggest {min(idx + len(batch), len(suggest_tasks))}/{len(suggest_tasks)} | "
                f"authors={total_known}"
            )

    backfill_feeds = [
        FeedSpec(
            name="backfill_recent_all",
            first_url=f"{BASE_URL}/scripts/?sort=recent&script_access=all&component-data-only=1",
            page_url_template=f"{BASE_URL}/scripts/page-{{page}}/?sort=recent&script_access=all&component-data-only=1",
            max_pages=50,
        ),
        FeedSpec(
            name="backfill_popular_all",
            first_url=f"{BASE_URL}/scripts/?sort=latest_popular&script_access=all&component-data-only=1",
            page_url_template=f"{BASE_URL}/scripts/page-{{page}}/?sort=latest_popular&script_access=all&component-data-only=1",
            max_pages=42,
        ),
    ]
    for feed in backfill_feeds:
        if fetcher.abort_event.is_set():
            return
        await collect_feed(feed, fetcher, db)

    total_known = db.conn.execute("SELECT COUNT(*) FROM authors").fetchone()[0]
    db.mark_task_completed("meta:backfill_author_ids_v1", total_known, hit_cap=0)
    db.commit()
    print(f"[author-backfill] Done. Total unique author user_ids: {total_known}")


async def backfill_author_ids_v2(
    fetcher: PoliteFetcher,
    db: ScriptCatalogDB,
    out_dir: Path,
    start_time: float,
) -> None:
    """Backfill more author user_ids from typed recent feeds + depth-2 suggest queries (zero /u/ requests)."""
    db.upsert_authors(list(SEED_AUTHOR_IDS))
    db.commit()

    if db.get_completed_task("meta:bf2_typed_feeds") is None and not fetcher.abort_event.is_set():
        print("[author-backfill-v2] Step A: Refreshing typed script_access=all recent feeds...")
        for feed in TYPED_ALL_FEEDS[:3]:
            if fetcher.abort_event.is_set():
                return
            await collect_feed(feed, fetcher, db, force_refresh=True)
        total_known = db.conn.execute("SELECT COUNT(*) FROM authors").fetchone()[0]
        db.mark_task_completed("meta:bf2_typed_feeds", total_known, hit_cap=0)
        db.commit()
        export_outputs(db, out_dir, fetcher.stats, fetcher.abort_reason)
    else:
        print("[author-backfill-v2] Step A already completed.")

    raw_tasks = db.conn.execute(
        """
        SELECT task_key FROM completed_tasks
        WHERE task_key LIKE 'suggest:%'
          AND count > 0
          AND length(substr(task_key, 11)) = 2
        ORDER BY task_key
        """
    ).fetchall()

    pending: list[tuple[str, int, str]] = []
    for (task_key,) in raw_tasks:
        if db.get_completed_task(f"bf2:{task_key}") is not None:
            continue
        _, t_str, q = str(task_key).split(":", 2)
        pending.append((str(task_key), int(t_str), q))

    total_tasks = len(raw_tasks)
    completed = total_tasks - len(pending)
    print(
        f"[author-backfill-v2] Step B: {total_tasks} depth-2 queries; "
        f"skipped {completed} cached, fetching {len(pending)}..."
    )

    async def _fetch_suggest_d2(
        task_key: str, type_id: int, query: str
    ) -> tuple[str, list[tuple[Any, ...]], list[tuple[int, str]]]:
        rows: list[tuple[Any, ...]] = []
        pairs: list[tuple[int, str]] = []
        encoded_q = urllib.parse.quote(query, safe="")
        for offset in range(0, 1000, 50):
            if fetcher.abort_event.is_set():
                raise AbortCrawlError(fetcher.abort_reason or "Crawl aborted")
            url = (
                f"{BASE_URL}/pubscripts-suggest-json/"
                f"?search={encoded_q}&type={type_id}&offset={offset}"
            )
            status, data = await fetcher.fetch_json(url)
            if status == 400 or data is None:
                break
            batch = data.get("results") or []
            if not batch:
                break
            for item in batch:
                norm = normalize_suggest_item(item, type_id, query)
                if norm is not None:
                    rows.append(norm)
                author_obj = item.get("author") or {}
                uid = author_obj.get("id")
                uname = str(author_obj.get("username") or "").strip()
                if uid and uname:
                    pairs.append((int(uid), uname))
            if not data.get("next") or len(batch) < 50:
                break
        return task_key, rows, pairs

    batch_size = max(fetcher.concurrency * 2, 12)
    for idx in range(0, len(pending), batch_size):
        if fetcher.abort_event.is_set():
            break
        batch = pending[idx : idx + batch_size]
        results = await asyncio.gather(
            *[_fetch_suggest_d2(tk, tid, q) for tk, tid, q in batch],
            return_exceptions=True,
        )
        for (tk, _, _), res in zip(batch, results):
            if isinstance(res, AbortCrawlError):
                raise res
            if isinstance(res, Exception):
                print(f"[author-backfill-v2] {tk} error: {res}", file=sys.stderr)
                continue
            r_tk, rows, pairs = res
            db.upsert_scripts(rows)
            db.upsert_authors(pairs)
            db.mark_task_completed(f"bf2:{r_tk}", len(rows), hit_cap=0)
            completed += 1

        db.commit()

        if completed % 50 < batch_size or idx + batch_size >= len(pending):
            total_known = db.conn.execute("SELECT COUNT(*) FROM authors").fetchone()[0]
            counts = db.counts_by_access()
            elapsed = time.monotonic() - start_time
            print(
                f"[author-backfill-v2] {completed}/{total_tasks} queries | "
                f"authors={total_known} | open={counts.get(1, 0)} "
                f"closed={counts.get(2, 0) + counts.get(3, 0)} | elapsed={elapsed:.1f}s"
            )

        if completed % 200 < batch_size:
            export_outputs(db, out_dir, fetcher.stats, fetcher.abort_reason)

    db.commit()
    total_known = db.conn.execute("SELECT COUNT(*) FROM authors").fetchone()[0]
    print(f"[author-backfill-v2] Done. Total unique author user_ids: {total_known}")


async def backfill_missing_authors(
    fetcher: PoliteFetcher,
    db: ScriptCatalogDB,
    out_dir: Path,
    start_time: float,
) -> None:
    """Surgically backfill author user_ids from exact suggest queries containing missing authors (zero /u/ requests)."""
    raw_tasks = db.conn.execute(
        """
        SELECT DISTINCT s.discovered_via
        FROM scripts s
        WHERE s.author != ''
          AND s.discovered_via LIKE 'suggest:%'
          AND NOT EXISTS (SELECT 1 FROM authors a WHERE a.username = s.author)
        ORDER BY s.discovered_via
        """
    ).fetchall()

    pending: list[tuple[str, int, str]] = []
    for (task_key,) in raw_tasks:
        if db.get_completed_task(f"bf3:{task_key}") is not None:
            continue
        _, t_str, q = str(task_key).split(":", 2)
        pending.append((str(task_key), int(t_str), q))

    total_tasks = len(raw_tasks)
    completed = total_tasks - len(pending)
    print(
        f"[author-backfill-missing] {total_tasks} targeted suggest queries; "
        f"skipped {completed} cached, fetching {len(pending)}..."
    )

    async def _fetch_targeted(
        task_key: str, type_id: int, query: str
    ) -> tuple[str, list[tuple[Any, ...]], list[tuple[int, str]]]:
        rows: list[tuple[Any, ...]] = []
        pairs: list[tuple[int, str]] = []
        encoded_q = urllib.parse.quote(query, safe="")
        for offset in range(0, 1000, 50):
            if fetcher.abort_event.is_set():
                raise AbortCrawlError(fetcher.abort_reason or "Crawl aborted")
            url = (
                f"{BASE_URL}/pubscripts-suggest-json/"
                f"?search={encoded_q}&type={type_id}&offset={offset}"
            )
            status, data = await fetcher.fetch_json(url)
            if status == 400 or data is None:
                break
            batch = data.get("results") or []
            if not batch:
                break
            for item in batch:
                norm = normalize_suggest_item(item, type_id, query)
                if norm is not None:
                    rows.append(norm)
                author_obj = item.get("author") or {}
                uid = author_obj.get("id")
                uname = str(author_obj.get("username") or "").strip()
                if uid and uname:
                    pairs.append((int(uid), uname))
            if not data.get("next") or len(batch) < 50:
                break
        return task_key, rows, pairs

    batch_size = max(fetcher.concurrency * 2, 12)
    for idx in range(0, len(pending), batch_size):
        if fetcher.abort_event.is_set():
            break
        batch = pending[idx : idx + batch_size]
        results = await asyncio.gather(
            *[_fetch_targeted(tk, tid, q) for tk, tid, q in batch],
            return_exceptions=True,
        )
        for (tk, _, _), res in zip(batch, results):
            if isinstance(res, AbortCrawlError):
                raise res
            if isinstance(res, Exception):
                print(f"[author-backfill-missing] {tk} error: {res}", file=sys.stderr)
                continue
            r_tk, rows, pairs = res
            db.upsert_scripts(rows)
            db.upsert_authors(pairs)
            db.mark_task_completed(f"bf3:{r_tk}", len(rows), hit_cap=0)
            completed += 1

        db.commit()

        if completed % 50 < batch_size or idx + batch_size >= len(pending):
            total_known = db.conn.execute("SELECT COUNT(*) FROM authors").fetchone()[0]
            counts = db.counts_by_access()
            elapsed = time.monotonic() - start_time
            print(
                f"[author-backfill-missing] {completed}/{total_tasks} queries | "
                f"authors={total_known} | open={counts.get(1, 0)} "
                f"closed={counts.get(2, 0) + counts.get(3, 0)} | elapsed={elapsed:.1f}s"
            )

        if completed % 200 < batch_size:
            export_outputs(db, out_dir, fetcher.stats, fetcher.abort_reason)

    db.commit()
    total_known = db.conn.execute("SELECT COUNT(*) FROM authors").fetchone()[0]
    print(f"[author-backfill-missing] Done. Total unique author user_ids: {total_known}")


async def crawl_authors_by_uid(
    min_scripts: int,
    fetcher: PoliteFetcher,
    db: ScriptCatalogDB,
    out_dir: Path,
    start_time: float,
) -> None:
    """Crawl /api/v1/scripts/?user_id= directly using stored author user_ids (zero /u/ requests)."""
    db.upsert_authors(list(SEED_AUTHOR_IDS))
    db.commit()

    rows = db.conn.execute(
        """
        SELECT a.user_id, a.username, COUNT(s.id) AS in_db
        FROM authors a
        LEFT JOIN scripts s ON s.author = a.username
        GROUP BY a.user_id, a.username
        HAVING COUNT(s.id) >= ? OR a.user_id IN (7293294)
        ORDER BY COUNT(s.id) DESC, a.user_id ASC
        """,
        (min_scripts,),
    ).fetchall()

    pending: list[tuple[int, str, int]] = []
    for uid, username, in_db in rows:
        if db.get_completed_task(f"author_uid:{uid}") is not None:
            continue
        if db.get_completed_task(f"author:{username}") is not None:
            continue
        pending.append((int(uid), str(username), int(in_db)))

    total_authors = len(rows)
    skipped = total_authors - len(pending)
    print(
        f"[authors-uid] {total_authors} authors (min_scripts={min_scripts}); "
        f"skipped {skipped} cached, checking {len(pending)} user_ids..."
    )

    async def _process_uid(
        uid: int, username: str, in_db: int
    ) -> tuple[int, list[tuple[Any, ...]], list[tuple[int, str]], int, int]:
        p1_url = f"{BASE_URL}/api/v1/scripts/?user_id={uid}&page=1"
        st, data = await fetcher.fetch_json(p1_url, allow_404=True)
        if st in (400, 404) or not data:
            return uid, [], [], 0, 0

        collected: list[tuple[Any, ...]] = []
        author_pairs: list[tuple[int, str]] = []

        def _extract_page(page_data: dict[str, Any], p_num: int) -> None:
            for item in page_data.get("results") or []:
                norm = normalize_api_v1_item(item, username, p_num)
                if norm is not None:
                    collected.append(norm)
                u = item.get("user") or {}
                u_id = u.get("id")
                u_name = str(u.get("username") or "").strip()
                if u_id and u_name:
                    author_pairs.append((int(u_id), u_name))

        _extract_page(data, 1)
        total_count = int(data.get("count") or 0)

        if data.get("next") and (total_count > in_db or in_db == 0):
            for p in range(2, 51):
                if fetcher.abort_event.is_set():
                    raise AbortCrawlError(fetcher.abort_reason or "Crawl aborted")
                api_url = f"{BASE_URL}/api/v1/scripts/?user_id={uid}&page={p}"
                st_p, data_p = await fetcher.fetch_json(api_url, allow_404=True)
                if st_p in (400, 404) or not data_p:
                    break
                results_p = data_p.get("results") or []
                if not results_p:
                    break
                _extract_page(data_p, p)
                if not data_p.get("next"):
                    break

        hit_cap = 1 if total_count > 1000 else 0
        return uid, collected, author_pairs, len(collected), hit_cap

    batch_size = max(fetcher.concurrency * 2, 12)
    completed = skipped
    for idx in range(0, len(pending), batch_size):
        if fetcher.abort_event.is_set():
            break
        batch = pending[idx : idx + batch_size]
        results = await asyncio.gather(
            *[_process_uid(uid, uname, in_db) for uid, uname, in_db in batch],
            return_exceptions=True,
        )
        for (uid, uname, _), res in zip(batch, results):
            if isinstance(res, AbortCrawlError):
                raise res
            if isinstance(res, Exception):
                print(f"[authors-uid] {uname} ({uid}) error: {res}", file=sys.stderr)
                continue
            r_uid, norm_rows, a_pairs, fetched_count, hit_cap = res
            if norm_rows:
                db.upsert_scripts(norm_rows)
            if a_pairs:
                db.upsert_authors(a_pairs)
            db.mark_task_completed(f"author_uid:{r_uid}", fetched_count, hit_cap=hit_cap)
            completed += 1

        db.commit()

        if completed % 50 < batch_size or idx + batch_size >= len(pending):
            counts = db.counts_by_access()
            elapsed = time.monotonic() - start_time
            print(
                f"[authors-uid] {completed}/{total_authors} authors | "
                f"open={counts.get(1, 0)} closed={counts.get(2, 0) + counts.get(3, 0)} "
                f"(protected={counts.get(2, 0)}, invite_only={counts.get(3, 0)}) | "
                f"elapsed={elapsed:.1f}s"
            )

        if completed % 100 < batch_size:
            export_outputs(db, out_dir, fetcher.stats, fetcher.abort_reason)

    db.commit()


async def enrich_urls_from_sitemap(fetcher: PoliteFetcher, db: ScriptCatalogDB) -> int:
    """Upgrade short /script/{id}/ URLs to canonical slugged URLs for known IDs only."""
    try:
        xml_text = await fetcher.fetch_text(SITEMAP_URL)
    except Exception as exc:
        print(f"[sitemap] Failed to fetch sitemap (non-fatal): {exc}", file=sys.stderr)
        return 0

    pairs: list[tuple[str, str]] = []
    for match in SITEMAP_SCRIPT_RE.finditer(xml_text):
        full_url = match.group(0)
        sid = match.group(1)
        pairs.append((sid, full_url))

    upgraded = db.upgrade_url_from_sitemap(pairs)
    print(f"[sitemap] Checked {len(pairs)} sitemap URLs; upgraded {upgraded} existing script URLs.")
    return upgraded


async def async_main(args: argparse.Namespace) -> int:
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    db_path = out_dir / "catalog.sqlite"
    db = ScriptCatalogDB(db_path)
    fetcher = PoliteFetcher(concurrency=args.concurrency)
    start_time = time.monotonic()

    try:
        if not args.export_only:
            # Phase 1: Public /scripts/ JSON feeds
            if not args.skip_feeds and not fetcher.abort_event.is_set():
                for feed in FEEDS:
                    if fetcher.abort_event.is_set():
                        break
                    await collect_feed(feed, fetcher, db)
                export_outputs(db, out_dir, fetcher.stats, fetcher.abort_reason)

            if args.refresh_recent_pages > 0 and not fetcher.abort_event.is_set():
                recent_refresh_feed = FeedSpec(
                    name="recent_all_refresh",
                    first_url=f"{BASE_URL}/scripts/?sort=recent&script_access=all&component-data-only=1",
                    page_url_template=f"{BASE_URL}/scripts/page-{{page}}/?sort=recent&script_access=all&component-data-only=1",
                    max_pages=args.refresh_recent_pages,
                )
                await collect_feed(recent_refresh_feed, fetcher, db, force_refresh=True)
                export_outputs(db, out_dir, fetcher.stats, fetcher.abort_reason)

            if args.crawl_mined_tags > 0 and not fetcher.abort_event.is_set():
                mined_feeds = mine_title_tag_feeds(db, args.crawl_mined_tags)
                for idx, feed in enumerate(mined_feeds, start=1):
                    if fetcher.abort_event.is_set():
                        break
                    await collect_feed(feed, fetcher, db)
                    if idx % 25 == 0:
                        export_outputs(db, out_dir, fetcher.stats, fetcher.abort_reason)
                export_outputs(db, out_dir, fetcher.stats, fetcher.abort_reason)

            if args.crawl_mined_bigrams > 0 and not fetcher.abort_event.is_set():
                bigram_feeds = mine_title_bigram_feeds(db, args.crawl_mined_bigrams)
                for idx, feed in enumerate(bigram_feeds, start=1):
                    if fetcher.abort_event.is_set():
                        break
                    await collect_feed(feed, fetcher, db)
                    if idx % 25 == 0:
                        export_outputs(db, out_dir, fetcher.stats, fetcher.abort_reason)
                export_outputs(db, out_dir, fetcher.stats, fetcher.abort_reason)

            if args.crawl_tags and not fetcher.abort_event.is_set():
                tag_feeds = await discover_tag_feeds(fetcher, access_all=False)
                for idx, feed in enumerate(tag_feeds, start=1):
                    if fetcher.abort_event.is_set():
                        break
                    await collect_feed(feed, fetcher, db)
                    if idx % 25 == 0:
                        export_outputs(db, out_dir, fetcher.stats, fetcher.abort_reason)
                export_outputs(db, out_dir, fetcher.stats, fetcher.abort_reason)

            if args.crawl_tags_all and not fetcher.abort_event.is_set():
                tag_feeds_all = await discover_tag_feeds(fetcher, access_all=True)
                for idx, feed in enumerate(tag_feeds_all, start=1):
                    if fetcher.abort_event.is_set():
                        break
                    await collect_feed(feed, fetcher, db)
                    if idx % 25 == 0:
                        export_outputs(db, out_dir, fetcher.stats, fetcher.abort_reason)
                export_outputs(db, out_dir, fetcher.stats, fetcher.abort_reason)

            if args.crawl_typed_feeds and not fetcher.abort_event.is_set():
                for feed in TYPED_ALL_FEEDS:
                    if fetcher.abort_event.is_set():
                        break
                    await collect_feed(feed, fetcher, db)
                export_outputs(db, out_dir, fetcher.stats, fetcher.abort_reason)

            if args.crawl_authors_min > 0 and not fetcher.abort_event.is_set():
                await crawl_authors(args.crawl_authors_min, fetcher, db, out_dir, start_time)
                export_outputs(db, out_dir, fetcher.stats, fetcher.abort_reason)

            if args.backfill_author_ids and not fetcher.abort_event.is_set():
                await backfill_author_ids(fetcher, db)
                export_outputs(db, out_dir, fetcher.stats, fetcher.abort_reason)

            if args.backfill_author_ids_v2 and not fetcher.abort_event.is_set():
                await backfill_author_ids_v2(fetcher, db, out_dir, start_time)
                export_outputs(db, out_dir, fetcher.stats, fetcher.abort_reason)

            if args.backfill_missing_authors and not fetcher.abort_event.is_set():
                await backfill_missing_authors(fetcher, db, out_dir, start_time)
                export_outputs(db, out_dir, fetcher.stats, fetcher.abort_reason)

            if args.crawl_author_uids_min > 0 and not fetcher.abort_event.is_set():
                await crawl_authors_by_uid(args.crawl_author_uids_min, fetcher, db, out_dir, start_time)
                export_outputs(db, out_dir, fetcher.stats, fetcher.abort_reason)

            # Phase 2: Adaptive prefix search on pubscripts-suggest-json
            if not args.skip_suggest:
                executed_counter = [0]
                depth1_tasks = [
                    (ch, t)
                    for t in (1, 2, 3)
                    for ch in ALPHABET_DEPTH1
                ]
                capped_d1 = await run_suggest_level(
                    depth1_tasks,
                    depth=1,
                    fetcher=fetcher,
                    db=db,
                    out_dir=out_dir,
                    limit_queries=args.limit_queries,
                    executed_counter=executed_counter,
                    start_time=start_time,
                )

                if args.max_depth >= 2 and capped_d1 and not fetcher.abort_event.is_set():
                    depth2_tasks = [
                        (q + ch, t)
                        for q, t in capped_d1
                        for ch in ALPHABET_DEPTH2
                    ]
                    capped_d2 = await run_suggest_level(
                        depth2_tasks,
                        depth=2,
                        fetcher=fetcher,
                        db=db,
                        out_dir=out_dir,
                        limit_queries=args.limit_queries,
                        executed_counter=executed_counter,
                        start_time=start_time,
                    )
                else:
                    capped_d2 = []

                if args.max_depth >= 3 and capped_d2 and not fetcher.abort_event.is_set():
                    depth3_tasks = [
                        (q + ch, t)
                        for q, t in capped_d2
                        for ch in ALPHABET_DEPTH3
                    ]
                    capped_d3 = await run_suggest_level(
                        depth3_tasks,
                        depth=3,
                        fetcher=fetcher,
                        db=db,
                        out_dir=out_dir,
                        limit_queries=args.limit_queries,
                        executed_counter=executed_counter,
                        start_time=start_time,
                    )
                else:
                    capped_d3 = []

                if args.max_depth >= 4 and capped_d3 and not fetcher.abort_event.is_set():
                    depth4_tasks = [
                        (q + ch, t)
                        for q, t in capped_d3
                        for ch in ALPHABET_DEPTH4
                    ]
                    capped_d4 = await run_suggest_level(
                        depth4_tasks,
                        depth=4,
                        fetcher=fetcher,
                        db=db,
                        out_dir=out_dir,
                        limit_queries=args.limit_queries,
                        executed_counter=executed_counter,
                        start_time=start_time,
                    )
                else:
                    capped_d4 = []

                if args.expand_space and capped_d3 and not fetcher.abort_event.is_set():
                    space_tasks = [
                        (f"{q} {ch}", t)
                        for q, t in capped_d3
                        for ch in ALPHABET_DEPTH4
                    ]
                    capped_space_d3 = await run_suggest_level(
                        space_tasks,
                        depth="3+space",
                        fetcher=fetcher,
                        db=db,
                        out_dir=out_dir,
                        limit_queries=args.limit_queries,
                        executed_counter=executed_counter,
                        start_time=start_time,
                    )
                else:
                    capped_space_d3 = []

                if args.max_depth >= 5 and capped_d4 and not fetcher.abort_event.is_set():
                    depth5_tasks = [
                        (q + ch, t)
                        for q, t in capped_d4
                        for ch in ALPHABET_DEPTH5
                    ]
                    await run_suggest_level(
                        depth5_tasks,
                        depth=5,
                        fetcher=fetcher,
                        db=db,
                        out_dir=out_dir,
                        limit_queries=args.limit_queries,
                        executed_counter=executed_counter,
                        start_time=start_time,
                    )

                if args.expand_space and capped_d4 and not fetcher.abort_event.is_set():
                    space_d4_tasks = [
                        (f"{q} {ch}", t)
                        for q, t in capped_d4
                        for ch in ALPHABET_DEPTH4
                        if ch != q[0]
                    ]
                    await run_suggest_level(
                        space_d4_tasks,
                        depth="4+space",
                        fetcher=fetcher,
                        db=db,
                        out_dir=out_dir,
                        limit_queries=args.limit_queries,
                        executed_counter=executed_counter,
                        start_time=start_time,
                    )

                if (
                    args.expand_space
                    and args.max_depth >= 5
                    and capped_space_d3
                    and not fetcher.abort_event.is_set()
                ):
                    non_redundant_space_d3 = [
                        (q, t)
                        for q, t in capped_space_d3
                        if (parts := q.split(" ", 1)) and len(parts) == 2 and parts[1] != parts[0][0]
                    ]
                    space2_tasks = [
                        (f"{q}{ch}", t)
                        for q, t in non_redundant_space_d3
                        for ch in "abcdefghijklmnopqrstuvwxyz"
                    ]
                    await run_suggest_level(
                        space2_tasks,
                        depth="3+space2",
                        fetcher=fetcher,
                        db=db,
                        out_dir=out_dir,
                        limit_queries=args.limit_queries,
                        executed_counter=executed_counter,
                        start_time=start_time,
                    )

        # Phase 3: Sitemap URL slug enrichment (existing known IDs only)
        if not args.export_only and not fetcher.abort_event.is_set():
            await enrich_urls_from_sitemap(fetcher, db)

    except AbortCrawlError as exc:
        print(f"[ABORT] {exc}", file=sys.stderr)
    finally:
        db.commit()
        summary = export_outputs(db, out_dir, fetcher.stats, fetcher.abort_reason)
        await fetcher.close()
        db.close()

    print("\n=== Export Summary ===")
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 1 if fetcher.abort_reason else 0


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Collect TradingView Pine Script links classified by open-source vs closed-source."
    )
    parser.add_argument(
        "--out-dir",
        default=str(DEFAULT_OUT_DIR),
        help="Directory for output files and catalog.sqlite",
    )
    parser.add_argument(
        "--concurrency",
        type=int,
        default=8,
        help="Max concurrent HTTP requests (default: 8)",
    )
    parser.add_argument(
        "--max-depth",
        type=int,
        choices=(1, 2, 3, 4, 5),
        default=2,
        help="Max prefix expansion depth for pubscripts-suggest-json (default: 2)",
    )
    parser.add_argument(
        "--expand-space",
        action="store_true",
        help="Expand capped prefix queries with space + second-word characters",
    )
    parser.add_argument(
        "--crawl-tags",
        action="store_true",
        help="Crawl /scripts/{tag}/?sort=recent feeds from sitemap-tags.xml + TA categories",
    )
    parser.add_argument(
        "--crawl-tags-all",
        action="store_true",
        help="Crawl /scripts/{tag}/?sort=recent&script_access=all feeds across all tags & topics",
    )
    parser.add_argument(
        "--crawl-mined-tags",
        type=int,
        default=0,
        help="Mine top N uncrawled title words and crawl /scripts/{word}/?sort=recent&script_access=all",
    )
    parser.add_argument(
        "--crawl-mined-bigrams",
        type=int,
        default=0,
        help="Mine top N uncrawled concatenated title bigrams and crawl /scripts/{slug}/?sort=recent&script_access=all",
    )
    parser.add_argument(
        "--refresh-recent-pages",
        type=int,
        default=0,
        help="Force-refresh first N pages of /scripts/?sort=recent",
    )
    parser.add_argument(
        "--skip-feeds",
        action="store_true",
        help="Skip Phase 1 /scripts/ feeds",
    )
    parser.add_argument(
        "--crawl-typed-feeds",
        action="store_true",
        help="Crawl script_access=all feeds for libraries, strategies, and indicators",
    )
    parser.add_argument(
        "--crawl-authors-min",
        type=int,
        default=0,
        help="Crawl /api/v1/scripts/ for authors with >= N scripts in catalog.sqlite (0 = disabled)",
    )
    parser.add_argument(
        "--backfill-author-ids",
        action="store_true",
        help="Populate authors(user_id, username) from suggest + feeds without touching /u/",
    )
    parser.add_argument(
        "--backfill-author-ids-v2",
        action="store_true",
        help="Backfill more author user_ids from typed recent feeds + depth-2 suggest queries (zero /u/ requests)",
    )
    parser.add_argument(
        "--backfill-missing-authors",
        action="store_true",
        help="Surgically backfill author user_ids from exact suggest queries containing missing authors (zero /u/ requests)",
    )
    parser.add_argument(
        "--crawl-author-uids-min",
        type=int,
        default=0,
        help="Crawl /api/v1/scripts/?user_id= for known author user_ids with >= N scripts in DB (0 = disabled)",
    )
    parser.add_argument(
        "--skip-suggest",
        action="store_true",
        help="Skip Phase 2 pubscripts-suggest-json prefix crawl",
    )
    parser.add_argument(
        "--export-only",
        action="store_true",
        help="Export all link files, CSVs, summary.json, and README.md from catalog.sqlite without making HTTP requests",
    )
    parser.add_argument(
        "--limit-queries",
        type=int,
        default=None,
        help="Optional limit on total suggest queries (for smoke testing)",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    return asyncio.run(async_main(args))


if __name__ == "__main__":
    raise SystemExit(main())
