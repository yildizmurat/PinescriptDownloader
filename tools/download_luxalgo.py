#!/usr/bin/env python3
"""Download the open-source Pine Scripts published in the LuxAlgo library."""

from __future__ import annotations

import argparse
import asyncio
import json
import re
from pathlib import Path

import httpx

from archive_common import BROWSER_USER_AGENT, ROOT, DownloadStore, Pacer, fetch, single_line
from build_index import build_index

SITE = "luxalgo"
SITEMAPS = ("https://www.luxalgo.com/sitemap-0.xml", "https://www.luxalgo.com/server-sitemap.xml")
SCRIPT_URL_RE = re.compile(r"<loc>(https://www\.luxalgo\.com/library/(?:indicator|strategy)/(?!page/)[^</]+/?)</loc>")
NEXT_DATA_RE = re.compile(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', re.S)


def parse_script_page(html: str, fallback_title: str) -> tuple[str, str]:
    """Return (title, source code). The code is empty when the page has none."""
    match = NEXT_DATA_RE.search(html)
    if match is None:
        return fallback_title, ""
    try:
        properties = json.loads(match.group(1))["props"]["pageProps"]
    except (ValueError, KeyError, TypeError):
        return fallback_title, ""
    details = properties.get("indicator") or {}
    title = single_line(str(details.get("title") or details.get("name") or fallback_title))
    return title, properties.get("pineScriptCode") or ""


async def run(args: argparse.Namespace) -> int:
    with DownloadStore(args.root) as store:
        async with httpx.AsyncClient(
            timeout=30.0, headers={"User-Agent": BROWSER_USER_AGENT}, follow_redirects=True
        ) as client:
            urls: set[str] = set()
            for sitemap in SITEMAPS:
                _, response, error = await fetch(client, sitemap)
                if response is None:
                    print(f"[{SITE}] {sitemap}: {error}", flush=True)
                else:
                    urls.update(SCRIPT_URL_RE.findall(response.text))
            if not urls:
                print(f"[{SITE}] No script pages found. The sitemap may have changed.", flush=True)
                return 1

            done = set() if args.refresh else store.finished(SITE)
            pending = [url for url in sorted(urls) if f"luxalgo:{url}" not in done]
            pending = pending[: args.limit] if args.limit else pending
            print(f"[{SITE}] pages={len(urls)} | queued={len(pending)}", flush=True)

            pacer, slots, stop = Pacer(0.2), asyncio.Semaphore(6), asyncio.Event()
            counts = {"saved": 0, "no_code": 0, "failed": 0}

            async def handle(url: str) -> None:
                async with slots:
                    if stop.is_set():
                        return
                    await pacer.wait()
                    status, response, error = await fetch(client, url)
                    if status in (403, 429):
                        print(f"[{SITE}] {error}. Stopping; run again later to resume.", flush=True)
                        stop.set()
                        return
                    key, slug = f"luxalgo:{url}", url.rstrip("/").rsplit("/", 1)[-1]
                    if response is None:
                        store.fail(key, SITE, url, status, error)
                        counts["failed"] += 1
                        return
                    title, code = parse_script_page(response.text, slug)
                    if code.strip():
                        kind = "strategy" if "/library/strategy/" in url else "indicator"
                        store.save(key, SITE, url, code.encode("utf-8"), title, known_type=kind)
                        counts["saved"] += 1
                    else:
                        store.fail(key, SITE, url, status, "the page has no Pine source", permanent=True)
                        counts["no_code"] += 1

            await asyncio.gather(*(handle(url) for url in pending))
            print(f"[{SITE}] {json.dumps(counts)}", flush=True)
    build_index(args.root)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT, help="Archive root (default: this repository).")
    parser.add_argument("--limit", type=int, default=0, help="Maximum pages, 0 for no limit.")
    parser.add_argument("--refresh", action="store_true", help="Download pages that are archived already.")
    return asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
