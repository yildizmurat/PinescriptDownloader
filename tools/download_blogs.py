#!/usr/bin/env python3
"""Download Pine Scripts embedded in Quant Nomad and The Art of Trading articles."""

from __future__ import annotations

import argparse
import asyncio
import html
import json
import re
from pathlib import Path
from typing import NamedTuple

import httpx

from archive_common import BROWSER_USER_AGENT, ROOT, TITLED_DECLARATION_RE, DownloadStore, Pacer, fetch, is_pine_text
from build_index import build_index

PRE_RE = re.compile(r"<pre[^>]*>(.*?)</pre>", re.I | re.S)
BREAK_RE = re.compile(r"<br\s*/?>", re.I)
TAG_RE = re.compile(r"</?[a-z][^>]*>", re.I)


class Blog(NamedTuple):
    sitemap: str
    keywords: tuple[str, ...]


BLOGS = {
    "zenandtheartoftrading": Blog(
        "https://zenandtheartoftrading.com/sitemap-1.xml",
        ("/indicators/", "/pinescript/", "strategy", "indicator"),
    ),
    "quantnomad": Blog(
        "https://quantnomad.com/post-sitemap.xml",
        ("pine", "tradingview", "strategy", "indicator", "bot"),
    ),
}


def extract_scripts(page: str) -> list[str]:
    """Return the complete scripts on a page, or its longest fragment if there are none."""
    blocks = []
    for raw in PRE_RE.findall(page):
        code = html.unescape(TAG_RE.sub("", BREAK_RE.sub("\n", raw))).replace("\r\n", "\n").strip()
        if len(code) >= 60 and is_pine_text(code, fragment=True) and code not in blocks:
            blocks.append(code)
    complete = [code for code in blocks if TITLED_DECLARATION_RE.search(code)]
    return complete or ([max(blocks, key=len)] if blocks else [])


async def download_blog(client: httpx.AsyncClient, store: DownloadStore, site: str, limit: int) -> bool:
    blog = BLOGS[site]
    _, response, error = await fetch(client, blog.sitemap)
    if response is None:
        print(f"[{site}] Sitemap unavailable: {error}", flush=True)
        return False
    urls = sorted(
        url
        for url in set(re.findall(r"<loc>(https?://[^<]+)</loc>", response.text))
        if any(keyword in url.lower() for keyword in blog.keywords)
    )
    urls = urls[:limit] if limit else urls
    pacer, slots = Pacer(0.25), asyncio.Semaphore(4)
    counts = {"pages": len(urls), "files": 0, "failed_pages": 0}

    async def handle(url: str) -> None:
        async with slots:
            await pacer.wait()
            _, page, _ = await fetch(client, url)
        if page is None:
            counts["failed_pages"] += 1
            return
        title = url.rstrip("/").rsplit("/", 1)[-1]
        for number, code in enumerate(extract_scripts(page.text), 1):
            store.save(f"{site}:{url}#{number}", site, url, code.encode("utf-8"), title)
            counts["files"] += 1

    await asyncio.gather(*(handle(url) for url in urls))
    print(f"[{site}] {json.dumps(counts)}", flush=True)
    return True


async def run(args: argparse.Namespace) -> int:
    results = []
    with DownloadStore(args.root) as store:
        async with httpx.AsyncClient(
            timeout=30.0, headers={"User-Agent": BROWSER_USER_AGENT}, follow_redirects=True
        ) as client:
            for site in args.site or BLOGS:
                results.append(await download_blog(client, store, site, args.limit))
    build_index(args.root)
    return 0 if all(results) else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT, help="Archive root (default: this repository).")
    parser.add_argument("--site", action="append", choices=sorted(BLOGS), help="Only this blog. Repeatable.")
    parser.add_argument("--limit", type=int, default=0, help="Maximum pages per blog, 0 for no limit.")
    return asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
