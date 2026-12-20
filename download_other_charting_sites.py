#!/usr/bin/env python3
"""Download open-source Pine Script indicators & strategies from ZenAndTheArtOfTrading and QuantNomad."""

from __future__ import annotations

import asyncio
import csv
import html
import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

OUT_DIR = Path(r"c:\Users\Anon\Desktop\openshorts\tradingview_pinescripts")
TARGET_DIR = OUT_DIR / "other_charting_sites"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) openshorts-charting-downloader/1.0"
)

PRE_RE = re.compile(r"<pre[^>]*>(.*?)</pre>", re.I | re.S)
TAG_RE = re.compile(r"<[^>]+>")
TITLE_RE = re.compile(r"<title>(.*?)</title>", re.I | re.S)
VERSION_RE = re.compile(r"//\s*@version\s*=\s*(\d+)", re.I)
STRATEGY_RE = re.compile(r"\bstrategy\s*\(", re.I)
LIBRARY_RE = re.compile(r"\blibrary\s*\(", re.I)
PINE_MARKERS = ("@version", "indicator(", "strategy(", "study(", "library(")


def safe_slug(slug: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", slug).strip(" .")
    return cleaned or "unnamed"


def extract_pine_blocks(html_text: str) -> list[str]:
    blocks: list[str] = []
    for raw_pre in PRE_RE.findall(html_text):
        clean = html.unescape(TAG_RE.sub("", raw_pre)).replace("\r\n", "\n").strip()
        if len(clean) < 60:
            continue
        low = clean.lower()
        if any(m in low for m in PINE_MARKERS):
            blocks.append(clean)
    return blocks


def detect_type_ver(code: str) -> tuple[str, str]:
    vm = VERSION_RE.search(code)
    ver = f"v{vm.group(1)}" if vm else "unknown"
    if STRATEGY_RE.search(code):
        stype = "strategies"
    elif LIBRARY_RE.search(code):
        stype = "libraries"
    else:
        stype = "indicators"
    return stype, ver


async def crawl_site(
    client: httpx.AsyncClient,
    site_key: str,
    urls: list[str],
    records: list[dict[str, Any]],
) -> dict[str, int]:
    sem = asyncio.Semaphore(5)
    pace_lock = asyncio.Lock()
    res_lock = asyncio.Lock()
    stats = {"pages": len(urls), "pages_with_pine": 0, "files": 0, "err": 0}

    async def handle(url: str) -> None:
        slug = safe_slug(url.rstrip("/").rsplit("/", 1)[-1])
        async with sem:
            async with pace_lock:
                await asyncio.sleep(0.2)
            try:
                resp = await client.get(url)
            except (httpx.TransportError, httpx.TimeoutException):
                async with res_lock:
                    stats["err"] += 1
                return
        if resp.status_code != 200:
            async with res_lock:
                stats["err"] += 1
            return

        blocks = extract_pine_blocks(resp.text)
        if not blocks:
            return

        m_title = TITLE_RE.search(resp.text)
        title = html.unescape(m_title.group(1)).strip() if m_title else slug
        # Pick the longest block if multiple small snippets, or save each distinct full script block
        full_blocks = [b for b in blocks if any(k in b.lower() for k in ("indicator(", "strategy(", "study(", "library("))]
        chosen = full_blocks if full_blocks else [max(blocks, key=len)]

        local_records: list[dict[str, Any]] = []
        for idx, code in enumerate(chosen, 1):
            stype, ver = detect_type_ver(code)
            fname = f"{slug}.pine" if len(chosen) == 1 else f"{slug}_{idx}.pine"
            target = TARGET_DIR / site_key / stype / fname
            target.parent.mkdir(parents=True, exist_ok=True)
            data = code.encode("utf-8")
            target.write_bytes(data)
            rel = str(target.relative_to(OUT_DIR)).replace("\\", "/")
            local_records.append(
                {
                    "site": site_key,
                    "slug": slug,
                    "title": title.replace("\r", " ").replace("\n", " ").strip(),
                    "script_type": stype,
                    "pine_version": ver,
                    "url": url,
                    "local_path": rel,
                    "bytes": len(data),
                }
            )

        async with res_lock:
            stats["pages_with_pine"] += 1
            stats["files"] += len(local_records)
            records.extend(local_records)

    await asyncio.gather(*(handle(u) for u in urls))
    print(f"[{site_key}] {stats}", flush=True)
    return stats


async def main() -> int:
    TARGET_DIR.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, Any]] = []
    site_stats: dict[str, Any] = {}

    async with httpx.AsyncClient(
        timeout=httpx.Timeout(20.0),
        headers={"User-Agent": USER_AGENT},
        follow_redirects=True,
    ) as client:
        # 1. ZenAndTheArtOfTrading
        rz = await client.get("https://zenandtheartoftrading.com/sitemap-1.xml")
        zen_urls = sorted(
            {
                u
                for u in re.findall(r"<loc>(https?://[^<]+)</loc>", rz.text)
                if any(k in u.lower() for k in ("/indicators/", "/pinescript/", "strategy", "indicator"))
                and u.rstrip("/") not in (
                    "https://zenandtheartoftrading.com/indicators",
                    "https://zenandtheartoftrading.com/pinescript",
                )
            }
        )
        print(f"[zenandtheartoftrading] Queued {len(zen_urls)} pages", flush=True)
        site_stats["zenandtheartoftrading"] = await crawl_site(
            client, "zenandtheartoftrading", zen_urls, records
        )

        # 2. QuantNomad
        rq = await client.get("https://quantnomad.com/post-sitemap.xml")
        qn_urls = sorted(
            {
                u
                for u in re.findall(r"<loc>(https?://[^<]+)</loc>", rq.text)
                if any(k in u.lower() for k in ("pine", "tradingview", "strategy", "indicator", "bot"))
            }
        )
        print(f"[quantnomad] Queued {len(qn_urls)} pages", flush=True)
        site_stats["quantnomad"] = await crawl_site(client, "quantnomad", qn_urls, records)

    records.sort(key=lambda x: (x["site"], x["script_type"], x["slug"]))
    with (TARGET_DIR / "other_charting_catalog.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(
            f, fieldnames=["site", "slug", "title", "script_type", "pine_version", "url", "local_path", "bytes"]
        )
        w.writeheader()
        w.writerows(records)

    by_type = Counter(r["script_type"] for r in records)
    by_ver = Counter(r["pine_version"] for r in records)
    total_bytes = sum(r["bytes"] for r in records)
    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_files": len(records),
        "total_bytes": total_bytes,
        "total_mb": round(total_bytes / (1024 * 1024), 2),
        "by_script_type": dict(by_type.most_common()),
        "by_pine_version": dict(by_ver.most_common()),
        "by_site": site_stats,
    }
    (TARGET_DIR / "other_charting_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"[other_charting_sites] Complete: {json.dumps(summary)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
