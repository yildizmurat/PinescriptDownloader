#!/usr/bin/env python3
"""Download open-source Pine Script indicators and strategies from LuxAlgo / Vela Library."""

from __future__ import annotations

import asyncio
import csv
import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

OUT_DIR = Path(r"c:\Users\Anon\Desktop\openshorts\tradingview_pinescripts")
LUX_DIR = OUT_DIR / "luxalgo_vela"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) openshorts-luxalgo-downloader/1.0"
)
SITEMAPS = [
    "https://www.luxalgo.com/sitemap-0.xml",
    "https://www.luxalgo.com/server-sitemap.xml",
]
NEXT_DATA_RE = re.compile(
    r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', re.S
)
VERSION_RE = re.compile(r"//@version\s*=\s*(\d+)", re.I)
STRATEGY_RE = re.compile(r"\bstrategy\s*\(", re.I)
LIBRARY_RE = re.compile(r"\blibrary\s*\(", re.I)


def safe_slug(slug: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", slug).strip(" .")
    return cleaned or "unnamed"


def detect_type_and_version(code: str) -> tuple[str, str]:
    vm = VERSION_RE.search(code)
    version = f"v{vm.group(1)}" if vm else "unknown"
    if STRATEGY_RE.search(code):
        stype = "strategies"
    elif LIBRARY_RE.search(code):
        stype = "libraries"
    else:
        stype = "indicators"
    return stype, version


async def main() -> int:
    LUX_DIR.mkdir(parents=True, exist_ok=True)
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(25.0),
        headers={"User-Agent": USER_AGENT},
        follow_redirects=True,
    ) as client:
        urls: set[str] = set()
        for sm in SITEMAPS:
            r = await client.get(sm)
            if r.status_code != 200:
                continue
            for u in re.findall(r"<loc>(https?://[^<]+)</loc>", r.text):
                if (
                    "/library/indicator/" in u
                    and "/page/" not in u
                    and u.rstrip("/") != "https://www.luxalgo.com/library/indicator"
                ):
                    urls.add(u)
                elif (
                    "/library/strategy/" in u
                    and "/page/" not in u
                    and u.rstrip("/") != "https://www.luxalgo.com/library/strategy"
                ):
                    urls.add(u)

        sorted_urls = sorted(urls)
        print(f"[LuxAlgo/Vela] Discovered {len(sorted_urls)} library pages.", flush=True)

        sem = asyncio.Semaphore(6)
        pace_lock = asyncio.Lock()
        res_lock = asyncio.Lock()
        stop_event = asyncio.Event()
        records: list[dict[str, Any]] = []
        stats = {"done": 0, "ok": 0, "no_code": 0, "err": 0}
        by_type: Counter[str] = Counter()
        by_ver: Counter[str] = Counter()

        async def fetch_one(url: str) -> None:
            if stop_event.is_set():
                return
            slug = url.rstrip("/").rsplit("/", 1)[-1]
            async with sem:
                if stop_event.is_set():
                    return
                async with pace_lock:
                    await asyncio.sleep(0.15)
                resp = None
                for attempt in range(3):
                    try:
                        resp = await client.get(url)
                        if resp.status_code == 200:
                            break
                        if resp.status_code in (403, 429):
                            print(f"[LuxAlgo/Vela] HTTP {resp.status_code}, stopping cleanly.", flush=True)
                            stop_event.set()
                            return
                        if resp.status_code >= 500:
                            await asyncio.sleep(1.5 * (attempt + 1))
                            continue
                        break
                    except (httpx.TransportError, httpx.TimeoutException):
                        await asyncio.sleep(1.5 * (attempt + 1))

            if resp is None or resp.status_code != 200:
                async with res_lock:
                    stats["err"] += 1
                    stats["done"] += 1
                return

            m = NEXT_DATA_RE.search(resp.text)
            if not m:
                async with res_lock:
                    stats["no_code"] += 1
                    stats["done"] += 1
                return

            try:
                data = json.loads(m.group(1))
                page_props = data.get("props", {}).get("pageProps", {})
                code = page_props.get("pineScriptCode") or ""
                ind_meta = page_props.get("indicator") or {}
                title = ind_meta.get("title") or ind_meta.get("name") or slug
            except Exception:
                code = ""
                title = slug

            if not code.strip():
                async with res_lock:
                    stats["no_code"] += 1
                    stats["done"] += 1
                return

            stype, version = detect_type_and_version(code)
            target = LUX_DIR / stype / f"{safe_slug(slug)}.pine"
            target.parent.mkdir(parents=True, exist_ok=True)
            content = code.encode("utf-8")
            target.write_bytes(content)
            rel_path = str(target.relative_to(OUT_DIR)).replace("\\", "/")

            async with res_lock:
                stats["ok"] += 1
                stats["done"] += 1
                by_type[stype] += 1
                by_ver[version] += 1
                records.append(
                    {
                        "slug": slug,
                        "title": str(title).replace("\r", " ").replace("\n", " ").strip(),
                        "script_type": stype,
                        "pine_version": version,
                        "url": url,
                        "local_path": rel_path,
                        "bytes": len(content),
                    }
                )
                if stats["done"] % 100 == 0:
                    print(
                        f"[LuxAlgo/Vela] {stats['done']}/{len(sorted_urls)} | ok={stats['ok']} | no_code={stats['no_code']} | err={stats['err']}",
                        flush=True,
                    )

        await asyncio.gather(*(fetch_one(u) for u in sorted_urls))

    records.sort(key=lambda x: (x["script_type"], x["slug"]))
    (LUX_DIR / "luxalgo_vela_links.txt").write_text(
        "\n".join(r["url"] for r in records) + "\n", encoding="utf-8"
    )
    with (LUX_DIR / "luxalgo_vela_catalog.csv").open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(
            f, fieldnames=["slug", "title", "script_type", "pine_version", "url", "local_path", "bytes"]
        )
        w.writeheader()
        w.writerows(records)

    total_bytes = sum(r["bytes"] for r in records)
    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_pages_discovered": len(sorted_urls),
        "downloaded_ok": stats["ok"],
        "pages_without_pine_code": stats["no_code"],
        "errors": stats["err"],
        "total_bytes": total_bytes,
        "total_mb": round(total_bytes / (1024 * 1024), 2),
        "by_script_type": dict(by_type.most_common()),
        "by_pine_version": dict(by_ver.most_common()),
    }
    (LUX_DIR / "luxalgo_vela_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"[LuxAlgo/Vela] Complete: {json.dumps(summary)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
