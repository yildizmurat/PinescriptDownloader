#!/usr/bin/env python3
"""Download every open-source Pine Script listed in the catalogs.

Reads the SQLite catalogs written by the collectors, downloads what is not in the
archive yet, and files each script under scripts/<site>/<type>/<domain>/. Runs are
resumable: stop with Ctrl+C and start again at any time.
"""

from __future__ import annotations

import argparse
import asyncio
import io
import re
import sqlite3
import sys
import zipfile
from collections import defaultdict
from collections.abc import Awaitable, Callable, Iterable
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import quote, unquote

import httpx

from archive_common import (
    BROWSER_USER_AGENT,
    GIT_CATALOG,
    OTHER_CATALOG,
    ROOT,
    TRADINGVIEW_CATALOG,
    DownloadStore,
    Pacer,
    fetch,
    fetch_capped,
    github_token,
)
from build_index import build_index

SITES = ("github", "gitlab", "github_gist", "huggingface", "tradingview")
MAX_ZIP_BYTES = 80 * 1024 * 1024
MIN_FILES_FOR_ZIP = 10
PUBLISHED_ID_RE = re.compile(r"PUB;[A-Za-z0-9]+")


class Item(NamedTuple):
    key: str
    url: str
    title: str
    folders: tuple[str, ...] = ()
    label: str = ""
    known_type: str = ""
    pine_only: bool = False


class Progress:
    """Counts results and prints them at a steady interval."""

    def __init__(self, name: str, total: int, every: int = 250) -> None:
        self.name, self.total, self.every = name, total, every
        self.done = self.saved = self.failed = 0

    def add(self, saved: bool) -> None:
        self.done += 1
        self.saved += saved
        self.failed += not saved
        if self.done % self.every == 0:
            self.report()

    def report(self) -> None:
        print(f"[{self.name}] {self.done}/{self.total} | saved={self.saved} | failed={self.failed}", flush=True)


def read_catalog(path: Path, query: str) -> list[tuple[Any, ...]]:
    if not path.exists():
        print(f"[catalog] {path} not found. Run the matching collector first.", flush=True)
        return []
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=30.0)
    try:
        return conn.execute(query).fetchall()
    finally:
        conn.close()


def select_pending(items: Iterable[Item], store: DownloadStore, site: str, args: argparse.Namespace) -> list[Item]:
    items = list(items)
    if args.retry_missing:
        wanted = store.keys(site, "missing", "error")
        pending = [item for item in items if item.key in wanted]
    else:
        finished = store.finished(site)
        pending = [item for item in items if item.key not in finished]
    queued = pending[: args.limit] if args.limit else pending
    print(f"[{site}] catalog={len(items)} | pending={len(pending)} | queued={len(queued)}", flush=True)
    return queued


async def run_workers(items: list[Item], count: int, handle: Callable[[Item], Awaitable[bool]]) -> None:
    """Process items with ``count`` workers. Stops early when ``handle`` returns False."""
    remaining = iter(items)
    stopped = False

    async def worker() -> None:
        nonlocal stopped
        for item in remaining:
            if stopped:
                return
            if not await handle(item):
                stopped = True

    await asyncio.gather(*(worker() for _ in range(max(1, count))))


async def download_files(
    client: httpx.AsyncClient,
    store: DownloadStore,
    site: str,
    items: list[Item],
    concurrency: int,
    interval: float = 0.0,
    headers: dict[str, str] | None = None,
) -> None:
    """Download items whose URL returns the source file itself."""
    pacer, progress = Pacer(interval), Progress(site, len(items))

    async def handle(item: Item) -> bool:
        await pacer.wait()
        status, response, error = await fetch(client, item.url, headers=headers)
        if status == 429:
            print(f"[{site}] Rate limited ({error}). Stopping; run again later to resume.", flush=True)
            return False
        if response is None:
            store.fail(item.key, site, item.url, status, error)
        else:
            store.save(
                item.key, site, item.url, response.content, item.title,
                known_type=item.known_type, folders=item.folders, label=item.label, pine_only=item.pine_only,
            )
        progress.add(response is not None)
        return True

    await run_workers(items, concurrency, handle)
    progress.report()


# --------------------------------------------------------------------------
# GitHub and GitLab
# --------------------------------------------------------------------------


def git_items(root: Path, platform: str) -> list[tuple[Item, str, str, str]]:
    """Return (item, repository, path, branch) for each catalogued repository file."""
    rows = read_catalog(
        root / GIT_CATALOG / "git_pine_catalog.sqlite",
        "SELECT file_key, url, raw_url, repo_full_name, file_path, branch FROM pine_files "
        f"WHERE platform = '{platform}' ORDER BY stars DESC, repo_full_name, file_path",
    )
    result = []
    for key, url, raw_url, repository, path, branch in rows:
        folders = tuple(part for part in repository.split("/") if part)
        item = Item(key, raw_url or raw_file_url(url), path.rsplit("/", 1)[-1], folders)
        result.append((item, repository, path, (branch or "").strip()))
    return result


def raw_file_url(url: str) -> str:
    """Convert a GitHub or GitLab file page URL to its raw file URL."""
    if url.startswith("https://github.com/") and "/blob/" in url:
        repository, rest = url.removeprefix("https://github.com/").split("/blob/", 1)
        return f"https://raw.githubusercontent.com/{repository}/{rest}"
    return url.replace("/-/blob/", "/-/raw/")


async def download_github(client: httpx.AsyncClient, store: DownloadStore, args: argparse.Namespace) -> None:
    catalog = git_items(args.root, "github")
    details = {item.key: (repository, path, branch) for item, repository, path, branch in catalog}
    pending = select_pending((entry[0] for entry in catalog), store, "github", args)

    token = github_token() if args.retry_missing else None
    headers = {"Authorization": f"Bearer {token}"} if token else None

    # One ZIP is far cheaper than many raw requests to the same repository.
    by_repository: dict[tuple[str, str], list[Item]] = defaultdict(list)
    for item in pending:
        repository, _, branch = details[item.key]
        if branch:
            by_repository[repository, branch].append(item)
    large = [(target, items) for target, items in by_repository.items() if len(items) >= MIN_FILES_FOR_ZIP]
    saved: set[str] = set()
    slots = asyncio.Semaphore(min(args.concurrency, 4))

    async def from_zip(repository: str, branch: str, items: list[Item]) -> None:
        url = f"https://codeload.github.com/{repository}/zip/refs/heads/{quote(branch, safe='/')}"
        async with slots:
            data = await fetch_capped(client, url, MAX_ZIP_BYTES, headers)
            if data is None:
                return
            try:
                with zipfile.ZipFile(io.BytesIO(data)) as archive:
                    members = {name.partition("/")[2]: name for name in archive.namelist()}
                    for item in items:
                        member = members.get(details[item.key][1])
                        if member:
                            store.save(
                                item.key, "github", item.url, archive.read(member), item.title, folders=item.folders
                            )
                            saved.add(item.key)
            except (zipfile.BadZipFile, NotImplementedError, RuntimeError) as exc:
                print(f"[github] {repository}: unreadable ZIP ({exc}), using single files.", flush=True)

    if large:
        print(f"[github] Fetching {len(large)} repositories as ZIP files.", flush=True)
        await asyncio.gather(*(from_zip(*target, items) for target, items in large))
        print(f"[github] Saved {len(saved)} files from ZIP files.", flush=True)

    rest = [item for item in pending if item.key not in saved]
    await download_files(client, store, "github", rest, args.concurrency, headers=headers)


async def download_gitlab(client: httpx.AsyncClient, store: DownloadStore, args: argparse.Namespace) -> None:
    items = [entry[0] for entry in git_items(args.root, "gitlab")]
    pending = select_pending(items, store, "gitlab", args)
    await download_files(client, store, "gitlab", pending, min(args.concurrency, 3), interval=0.3)


# --------------------------------------------------------------------------
# GitHub Gist and Hugging Face
# --------------------------------------------------------------------------


async def download_gists(client: httpx.AsyncClient, store: DownloadStore, args: argparse.Namespace) -> None:
    rows = read_catalog(
        args.root / OTHER_CATALOG / "other_pine_sources.sqlite",
        "SELECT url FROM resources WHERE source = 'github_gist' ORDER BY url",
    )
    items = []
    for (url,) in rows:
        owner, _, gist_id = url.removeprefix("https://gist.github.com/").strip("/").partition("/")
        if gist_id:
            raw_url = f"https://gist.githubusercontent.com/{owner}/{gist_id}/raw"
            # Gist search matches any language, so keep only files that are Pine Script.
            items.append(Item(f"gists:{url.lower()}", raw_url, "", (owner,), gist_id[:12], pine_only=True))
    pending = select_pending(items, store, "github_gist", args)
    await download_files(client, store, "github_gist", pending, args.concurrency)


async def download_huggingface(client: httpx.AsyncClient, store: DownloadStore, args: argparse.Namespace) -> None:
    rows = read_catalog(
        args.root / OTHER_CATALOG / "other_pine_sources.sqlite",
        "SELECT url FROM resources WHERE source = 'huggingface' AND category = 'pine_file' ORDER BY url",
    )
    items = []
    for (url,) in rows:
        repository, _, path = unquote(url.removeprefix("https://huggingface.co/")).partition("/blob/main/")
        # Dataset and Space URLs start with their kind; the owner and name follow.
        folders = tuple(repository.split("/")[-2:])
        items.append(Item(f"hf:{url.lower()}", url.replace("/blob/", "/raw/", 1), path.rsplit("/", 1)[-1], folders))
    pending = select_pending(items, store, "huggingface", args)
    await download_files(client, store, "huggingface", pending, 2, interval=0.3)


# --------------------------------------------------------------------------
# TradingView
# --------------------------------------------------------------------------


async def download_tradingview(client: httpx.AsyncClient, store: DownloadStore, args: argparse.Namespace) -> None:
    rows = read_catalog(
        args.root / TRADINGVIEW_CATALOG / "catalog.sqlite",
        "SELECT id, url, title, script_type FROM scripts WHERE access_code = 1 ORDER BY likes DESC, id",
    )
    items = [Item(f"tv:{sid}", url, title or sid, label=sid, known_type=kind or "") for sid, url, title, kind in rows]
    pending = select_pending(items, store, "tradingview", args)
    pacer, progress = Pacer(max(0.1, args.tv_interval)), Progress("tradingview", len(pending), every=100)

    def blocked(status: int, error: str | None) -> bool:
        if status in (403, 429):
            print(f"[tradingview] Access limited ({error}). Stopping; run again later to resume.", flush=True)
            return True
        return False

    async def handle(item: Item) -> bool:
        await pacer.wait()
        status, page, error = await fetch(client, item.url)
        if blocked(status, error):
            return False
        published = PUBLISHED_ID_RE.search(page.text) if page is not None else None
        if published is None:
            store.fail(item.key, "tradingview", item.url, status, error or "no published script ID on the page")
            progress.add(False)
            return True

        source_url = f"https://pine-facade.tradingview.com/pine-facade/get/{published.group(0)}/last"
        status, response, error = await fetch(client, source_url)
        if blocked(status, error):
            return False
        source = ""
        if response is not None:
            try:
                source = response.json().get("source") or ""
            except (ValueError, AttributeError):
                error = "invalid JSON response"
        if source.strip():
            store.save(
                item.key, "tradingview", source_url, source.encode("utf-8"), item.title,
                known_type=item.known_type, label=item.label,
            )
        else:
            store.fail(item.key, "tradingview", source_url, status, error or "empty source")
        progress.add(bool(source.strip()))
        return True

    await run_workers(pending, min(args.concurrency, 5), handle)
    progress.report()


# --------------------------------------------------------------------------
# Command line
# --------------------------------------------------------------------------

DOWNLOADERS = dict(
    zip(SITES, (download_github, download_gitlab, download_gists, download_huggingface, download_tradingview))
)


async def run(args: argparse.Namespace) -> int:
    with DownloadStore(args.root) as store:
        limits = httpx.Limits(max_connections=max(20, args.concurrency * 2))
        async with httpx.AsyncClient(
            timeout=30.0, headers={"User-Agent": BROWSER_USER_AGENT}, follow_redirects=True, limits=limits
        ) as client:
            for site in args.sites:
                await DOWNLOADERS[site](client, store, args)
    build_index(args.root)
    return 0


def site_list(value: str) -> list[str]:
    sites = [site.strip().lower() for site in value.split(",") if site.strip()]
    unknown = sorted(set(sites) - set(SITES))
    if unknown or not sites:
        raise argparse.ArgumentTypeError(f"unknown site: {', '.join(unknown) or value!r}. Use {', '.join(SITES)}")
    return sites


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=ROOT, help="Archive root (default: this repository).")
    parser.add_argument("--sites", type=site_list, default=list(SITES), help=f"Comma-separated: {','.join(SITES)}.")
    parser.add_argument("--limit", type=int, default=0, help="Maximum files per site, 0 for no limit.")
    parser.add_argument("--concurrency", type=int, default=12, help="Parallel requests (default: 12).")
    parser.add_argument("--tv-interval", type=float, default=0.3, help="Seconds between TradingView scripts.")
    parser.add_argument("--retry-missing", action="store_true", help="Only retry files that failed or were missing.")
    return parser.parse_args(argv)


def main() -> int:
    try:
        return asyncio.run(run(parse_args()))
    except KeyboardInterrupt:
        print("Interrupted. Finished downloads are saved; run the same command to resume.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
