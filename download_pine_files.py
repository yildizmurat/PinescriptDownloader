#!/usr/bin/env python3
"""Resumable downloader for all open-source Pine Script files across collected catalogs."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import io
import json
import os
import re
import sqlite3
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote

import httpx

DEFAULT_OUT_DIR = Path(r"c:\Users\Anon\Desktop\openshorts\tradingview_pinescripts")
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) openshorts-pine-downloader/1.0"
)
MAX_ZIP_BYTES = 80 * 1024 * 1024
WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
    "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
}
PINE_KEYWORDS = (
    "//@version",
    "indicator(",
    "strategy(",
    "study(",
    "library(",
    "plot(",
    "ta.",
    "plotshape(",
    "alertcondition(",
)
PUB_RE = re.compile(r"PUB;[A-Za-z0-9]+")


def safe_segment(seg: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", seg).strip(" .")
    if not cleaned:
        cleaned = "unnamed"
    stem = cleaned.split(".", 1)[0].upper()
    if stem in WINDOWS_RESERVED:
        cleaned = f"_{cleaned}"
    return cleaned


def build_target_path(base_dir: Path, parts: list[str], unique_seed: str) -> Path:
    safe_parts = [safe_segment(p) for p in parts if p]
    if not safe_parts:
        safe_parts = ["unnamed.pine"]
    target = base_dir.joinpath(*safe_parts)
    if len(str(target)) <= 220:
        return target

    # Shorten deep/long paths deterministically under Windows MAX_PATH
    fname = safe_parts[-1]
    ext = ".pinescript" if fname.lower().endswith(".pinescript") else ".pine"
    stem = fname[: -len(ext)] if fname.lower().endswith(ext) else fname
    short_hash = hashlib.sha1(unique_seed.encode("utf-8")).hexdigest()[:12]
    short_name = f"{stem[:40]}_{short_hash}{ext}"
    prefix = safe_parts[:2] if len(safe_parts) >= 2 else []
    target = base_dir.joinpath(*prefix, short_name)
    if len(str(target)) <= 220:
        return target
    return base_dir / f"{short_hash}{ext}"


def looks_like_pine(data: bytes) -> int:
    try:
        text = data[:8192].decode("utf-8", errors="ignore").lower()
    except Exception:
        return 0
    return 1 if any(k in text for k in PINE_KEYWORDS) else 0


def init_downloads_db(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path), timeout=30.0)
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA busy_timeout=30000;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS downloads (
            item_key TEXT PRIMARY KEY,
            source TEXT NOT NULL,
            url TEXT NOT NULL,
            local_path TEXT,
            status TEXT NOT NULL,
            http_status INTEGER DEFAULT 0,
            bytes_written INTEGER DEFAULT 0,
            sha256 TEXT,
            is_pine_like INTEGER DEFAULT 1,
            error TEXT
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_downloads_source_status ON downloads(source, status)"
    )
    conn.commit()
    return conn


def record_download(
    conn: sqlite3.Connection,
    item_key: str,
    source: str,
    url: str,
    local_path: str | None,
    status: str,
    http_status: int,
    bytes_written: int,
    sha256: str | None,
    is_pine_like: int,
    error: str | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO downloads (
            item_key, source, url, local_path, status, http_status,
            bytes_written, sha256, is_pine_like, error
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(item_key) DO UPDATE SET
            url = excluded.url,
            local_path = COALESCE(excluded.local_path, downloads.local_path),
            status = excluded.status,
            http_status = excluded.http_status,
            bytes_written = excluded.bytes_written,
            sha256 = COALESCE(excluded.sha256, downloads.sha256),
            is_pine_like = excluded.is_pine_like,
            error = excluded.error
        """,
        (
            item_key,
            source,
            url,
            local_path,
            status,
            int(http_status),
            int(bytes_written),
            sha256,
            int(is_pine_like),
            error,
        ),
    )


def load_done_keys(conn: sqlite3.Connection, source: str) -> set[str]:
    rows = conn.execute(
        "SELECT item_key FROM downloads WHERE source = ? AND status IN ('ok', 'not_found_404')",
        (source,),
    ).fetchall()
    return {r[0] for r in rows}


def write_bytes_file(target: Path, data: bytes) -> tuple[int, str]:
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    return len(data), digest


def blob_to_github_raw(blob_url: str) -> str:
    if blob_url.startswith("https://github.com/") and "/blob/" in blob_url:
        rest = blob_url[len("https://github.com/") :]
        repo_part, path_part = rest.split("/blob/", 1)
        return f"https://raw.githubusercontent.com/{repo_part}/{path_part}"
    return blob_url


async def fetch_with_retry(
    client: httpx.AsyncClient,
    url: str,
    max_retries: int = 3,
    allow_statuses: tuple[int, ...] = (404, 410),
) -> tuple[int, bytes | None, httpx.Headers, str | None]:
    for attempt in range(max_retries):
        try:
            resp = await client.get(url)
        except (httpx.TransportError, httpx.TimeoutException) as exc:
            if attempt == max_retries - 1:
                return 0, None, httpx.Headers(), f"{type(exc).__name__}: {exc}"
            await asyncio.sleep(1.5 * (attempt + 1))
            continue

        st = resp.status_code
        if st == 200:
            return 200, resp.content, resp.headers, None
        if st in allow_statuses:
            return st, None, resp.headers, None
        if st in (429, 500, 502, 503, 504):
            retry_after = resp.headers.get("Retry-After")
            if st == 429 and retry_after and retry_after.isdigit():
                ra = int(retry_after)
                if ra > 120:
                    return 429, None, resp.headers, f"Retry-After={ra}s"
                await asyncio.sleep(min(ra + 1, 90))
            else:
                await asyncio.sleep(2 * (attempt + 1))
            continue
        return st, None, resp.headers, f"HTTP {st}"
    return 0, None, httpx.Headers(), "max_retries_exceeded"


async def download_github(
    client: httpx.AsyncClient,
    out_dir: Path,
    git_db: Path,
    dl_conn: sqlite3.Connection,
    concurrency: int,
    smoke_test: bool,
) -> None:
    if not git_db.exists():
        print("[GitHub] git_pine_catalog.sqlite not found, skipping.", flush=True)
        return

    gh_root = out_dir / "downloaded" / "github"
    done_keys = load_done_keys(dl_conn, "github")

    gconn = sqlite3.connect(str(git_db), timeout=30.0)
    rows = gconn.execute(
        """
        SELECT file_key, url, raw_url, repo_full_name, file_path, branch
        FROM pine_files
        WHERE platform = 'github'
        ORDER BY stars DESC, repo_full_name ASC, file_path ASC
        """
    ).fetchall()
    gconn.close()

    pending = [r for r in rows if r[0] not in done_keys]
    print(f"[GitHub] Total catalog={len(rows)}, already_done={len(done_keys)}, pending={len(pending)}", flush=True)
    if not pending:
        return

    # Group pending files by repo
    by_repo: dict[str, list[tuple[str, str, str, str, str, str]]] = {}
    for row in pending:
        by_repo.setdefault(row[3], []).append(row)

    zip_repos = [
        (repo, items)
        for repo, items in by_repo.items()
        if len(items) >= 10 and (items[0][5] or "").strip()
    ]
    zip_repos.sort(key=lambda x: len(x[1]), reverse=True)
    if smoke_test:
        zip_repos = zip_repos[:1]

    db_lock = asyncio.Lock()
    sem_zip = asyncio.Semaphore(max(1, min(concurrency, 6)))
    zip_stats = {"repos_ok": 0, "files_ok": 0, "repos_fallback": 0}
    zipped_keys: set[str] = set()

    async def process_zip_repo(repo_full_name: str, items: list[tuple[str, str, str, str, str, str]]) -> None:
        branch = (items[0][5] or "main").strip()
        zip_url = f"https://codeload.github.com/{repo_full_name}/zip/refs/heads/{quote(branch, safe='/')}"
        async with sem_zip:
            try:
                async with client.stream("GET", zip_url, timeout=httpx.Timeout(60.0)) as resp:
                    if resp.status_code != 200:
                        zip_stats["repos_fallback"] += 1
                        return
                    cl = resp.headers.get("Content-Length")
                    if cl and cl.isdigit() and int(cl) > MAX_ZIP_BYTES:
                        zip_stats["repos_fallback"] += 1
                        return
                    buf = bytearray()
                    async for chunk in resp.aiter_bytes(65536):
                        buf.extend(chunk)
                        if len(buf) > MAX_ZIP_BYTES:
                            zip_stats["repos_fallback"] += 1
                            return
            except (httpx.TransportError, httpx.TimeoutException):
                zip_stats["repos_fallback"] += 1
                return

        try:
            zf = zipfile.ZipFile(io.BytesIO(buf))
        except zipfile.BadZipFile:
            zip_stats["repos_fallback"] += 1
            return

        # Map archive inner relative paths (strip top-level folder)
        inner_map: dict[str, str] = {}
        for name in zf.namelist():
            if name.endswith("/"):
                continue
            rel = name.split("/", 1)[1] if "/" in name else name
            inner_map[rel] = name

        owner, repo_name = repo_full_name.split("/", 1) if "/" in repo_full_name else ("unknown", repo_full_name)
        target_items = items[:5] if smoke_test else items
        written_rows: list[tuple[str, str, str, int, str, int]] = []
        for file_key, url, raw_url, _, file_path, _ in target_items:
            zname = inner_map.get(file_path)
            if not zname:
                continue
            try:
                data = zf.read(zname)
            except Exception:
                continue
            rel_parts = [p for p in file_path.split("/") if p]
            target = build_target_path(gh_root, [owner, repo_name, *rel_parts], file_key)
            nbytes, sha = write_bytes_file(target, data)
            rel_saved = str(target.relative_to(out_dir)).replace("\\", "/")
            written_rows.append((file_key, raw_url or url, rel_saved, nbytes, sha, looks_like_pine(data)))
            zipped_keys.add(file_key)

        async with db_lock:
            for fk, u, rel_saved, nbytes, sha, pine_like in written_rows:
                record_download(
                    dl_conn, fk, "github", u, rel_saved, "ok", 200, nbytes, sha, pine_like
                )
            zip_stats["repos_ok"] += 1
            zip_stats["files_ok"] += len(written_rows)
            if zip_stats["repos_ok"] % 25 == 0:
                dl_conn.commit()
                print(
                    f"[GitHub ZIP] {zip_stats['repos_ok']}/{len(zip_repos)} repos | files={zip_stats['files_ok']} | fallback={zip_stats['repos_fallback']}",
                    flush=True,
                )

    if zip_repos:
        print(f"[GitHub ZIP] Streaming {len(zip_repos)} multi-file repos...", flush=True)
        await asyncio.gather(*(process_zip_repo(r, items) for r, items in zip_repos))
        dl_conn.commit()
        print(
            f"[GitHub ZIP] Done: repos_ok={zip_stats['repos_ok']}, files_ok={zip_stats['files_ok']}, fallback={zip_stats['repos_fallback']}",
            flush=True,
        )

    # Raw fallback for remaining files (1..9 file repos + any ZIP misses)
    remaining_raw = [r for r in pending if r[0] not in zipped_keys]
    if smoke_test:
        remaining_raw = [r for r in remaining_raw if r[3] != (zip_repos[0][0] if zip_repos else "")][:5]

    print(f"[GitHub Raw] Queueing {len(remaining_raw)} individual files...", flush=True)
    if not remaining_raw:
        return

    sem_raw = asyncio.Semaphore(max(1, concurrency))
    raw_stats = {"done": 0, "ok": 0, "404": 0, "err": 0}

    async def download_raw_one(row: tuple[str, str, str, str, str, str]) -> None:
        file_key, url, raw_url, repo_full_name, file_path, _ = row
        dl_url = (raw_url or "").strip() or blob_to_github_raw(url)
        async with sem_raw:
            st, content, _, err = await fetch_with_retry(client, dl_url)

        owner, repo_name = repo_full_name.split("/", 1) if "/" in repo_full_name else ("unknown", repo_full_name)
        rel_parts = [p for p in file_path.split("/") if p]
        async with db_lock:
            if st == 200 and content is not None:
                target = build_target_path(gh_root, [owner, repo_name, *rel_parts], file_key)
                nbytes, sha = write_bytes_file(target, content)
                rel_saved = str(target.relative_to(out_dir)).replace("\\", "/")
                record_download(
                    dl_conn, file_key, "github", dl_url, rel_saved, "ok", 200, nbytes, sha, looks_like_pine(content)
                )
                raw_stats["ok"] += 1
            elif st in (404, 410):
                record_download(dl_conn, file_key, "github", dl_url, None, "not_found_404", st, 0, None, 0, err)
                raw_stats["404"] += 1
            else:
                record_download(dl_conn, file_key, "github", dl_url, None, "error", st, 0, None, 0, err)
                raw_stats["err"] += 1
            raw_stats["done"] += 1
            if raw_stats["done"] % 250 == 0:
                dl_conn.commit()
                print(
                    f"[GitHub Raw] {raw_stats['done']}/{len(remaining_raw)} | ok={raw_stats['ok']} | 404={raw_stats['404']} | err={raw_stats['err']}",
                    flush=True,
                )

    await asyncio.gather(*(download_raw_one(r) for r in remaining_raw))
    dl_conn.commit()
    print(
        f"[GitHub Raw] Done: ok={raw_stats['ok']}, 404={raw_stats['404']}, err={raw_stats['err']}",
        flush=True,
    )


async def download_gitlab(
    client: httpx.AsyncClient,
    out_dir: Path,
    git_db: Path,
    dl_conn: sqlite3.Connection,
    smoke_test: bool,
) -> None:
    if not git_db.exists():
        return
    gl_root = out_dir / "downloaded" / "gitlab"
    done_keys = load_done_keys(dl_conn, "gitlab")

    gconn = sqlite3.connect(str(git_db), timeout=30.0)
    rows = gconn.execute(
        """
        SELECT file_key, url, raw_url, repo_full_name, file_path
        FROM pine_files
        WHERE platform = 'gitlab'
        ORDER BY stars DESC, repo_full_name ASC, file_path ASC
        """
    ).fetchall()
    gconn.close()

    pending = [r for r in rows if r[0] not in done_keys]
    if smoke_test:
        pending = pending[:3]
    print(f"[GitLab] Total={len(rows)}, done={len(done_keys)}, pending={len(pending)}", flush=True)
    if not pending:
        return

    stop_event = asyncio.Event()
    sem = asyncio.Semaphore(3)
    db_lock = asyncio.Lock()
    stats = {"ok": 0, "404": 0, "err": 0}

    async def dl_one(row: tuple[str, str, str, str, str]) -> None:
        if stop_event.is_set():
            return
        file_key, url, raw_url, repo_full_name, file_path = row
        dl_url = (raw_url or "").strip() or url.replace("/-/blob/", "/-/raw/")
        async with sem:
            if stop_event.is_set():
                return
            await asyncio.sleep(0.3)
            st, content, _, err = await fetch_with_retry(client, dl_url)
        if st == 429:
            print(f"[GitLab] 429 rate limit ({err}), stopping GitLab cleanly.", flush=True)
            stop_event.set()
            return
        parts = [p for p in repo_full_name.split("/") if p] + [p for p in file_path.split("/") if p]
        async with db_lock:
            if st == 200 and content is not None:
                target = build_target_path(gl_root, parts, file_key)
                nbytes, sha = write_bytes_file(target, content)
                rel_saved = str(target.relative_to(out_dir)).replace("\\", "/")
                record_download(
                    dl_conn, file_key, "gitlab", dl_url, rel_saved, "ok", 200, nbytes, sha, looks_like_pine(content)
                )
                stats["ok"] += 1
            elif st in (404, 410):
                record_download(dl_conn, file_key, "gitlab", dl_url, None, "not_found_404", st, 0, None, 0, err)
                stats["404"] += 1
            else:
                record_download(dl_conn, file_key, "gitlab", dl_url, None, "error", st, 0, None, 0, err)
                stats["err"] += 1

    await asyncio.gather(*(dl_one(r) for r in pending))
    dl_conn.commit()
    print(f"[GitLab] Done: ok={stats['ok']}, 404={stats['404']}, err={stats['err']}", flush=True)


async def download_gists(
    client: httpx.AsyncClient,
    out_dir: Path,
    other_db: Path,
    dl_conn: sqlite3.Connection,
    concurrency: int,
    smoke_test: bool,
) -> None:
    if not other_db.exists():
        return
    gist_root = out_dir / "downloaded" / "gists"
    done_keys = load_done_keys(dl_conn, "gists")

    oconn = sqlite3.connect(str(other_db), timeout=30.0)
    rows = oconn.execute(
        "SELECT url, author FROM resources WHERE source = 'github_gist' ORDER BY url ASC"
    ).fetchall()
    oconn.close()

    pending = []
    for url, author in rows:
        item_key = f"gists:{url.lower()}"
        if item_key not in done_keys:
            pending.append((item_key, url, author or ""))
    if smoke_test:
        pending = pending[:5]
    print(f"[Gists] Total={len(rows)}, done={len(done_keys)}, pending={len(pending)}", flush=True)
    if not pending:
        return

    sem = asyncio.Semaphore(max(1, concurrency))
    db_lock = asyncio.Lock()
    stop_event = asyncio.Event()
    stats = {"done": 0, "ok": 0, "404": 0, "err": 0}

    async def dl_one(item_key: str, url: str, author: str) -> None:
        if stop_event.is_set():
            return
        # https://gist.github.com/{user}/{gist_id} -> https://gist.githubusercontent.com/{user}/{gist_id}/raw
        path_part = url.replace("https://gist.github.com/", "").strip("/")
        parts = path_part.split("/")
        if len(parts) < 2:
            return
        user, gist_id = parts[0], parts[1]
        raw_url = f"https://gist.githubusercontent.com/{user}/{gist_id}/raw"
        async with sem:
            if stop_event.is_set():
                return
            st, content, _, err = await fetch_with_retry(client, raw_url)
        if st == 429:
            print(f"[Gists] 429 rate limit ({err}), stopping Gists cleanly.", flush=True)
            stop_event.set()
            return
        async with db_lock:
            if st == 200 and content is not None:
                target = build_target_path(gist_root, [user, f"{gist_id}.pine"], item_key)
                nbytes, sha = write_bytes_file(target, content)
                rel_saved = str(target.relative_to(out_dir)).replace("\\", "/")
                record_download(
                    dl_conn, item_key, "gists", raw_url, rel_saved, "ok", 200, nbytes, sha, looks_like_pine(content)
                )
                stats["ok"] += 1
            elif st in (404, 410):
                record_download(dl_conn, item_key, "gists", raw_url, None, "not_found_404", st, 0, None, 0, err)
                stats["404"] += 1
            else:
                record_download(dl_conn, item_key, "gists", raw_url, None, "error", st, 0, None, 0, err)
                stats["err"] += 1
            stats["done"] += 1
            if stats["done"] % 500 == 0:
                dl_conn.commit()
                print(
                    f"[Gists] {stats['done']}/{len(pending)} | ok={stats['ok']} | 404={stats['404']} | err={stats['err']}",
                    flush=True,
                )

    await asyncio.gather(*(dl_one(ik, u, a) for ik, u, a in pending))
    dl_conn.commit()
    print(f"[Gists] Done: ok={stats['ok']}, 404={stats['404']}, err={stats['err']}", flush=True)


async def download_huggingface(
    client: httpx.AsyncClient,
    out_dir: Path,
    other_db: Path,
    dl_conn: sqlite3.Connection,
    smoke_test: bool,
) -> None:
    if not other_db.exists():
        return
    hf_root = out_dir / "downloaded" / "huggingface"
    done_keys = load_done_keys(dl_conn, "huggingface")

    oconn = sqlite3.connect(str(other_db), timeout=30.0)
    rows = oconn.execute(
        "SELECT url, title FROM resources WHERE source = 'huggingface' AND category = 'pine_file' ORDER BY url ASC"
    ).fetchall()
    oconn.close()

    pending = [(f"hf:{u.lower()}", u, t or "") for u, t in rows if f"hf:{u.lower()}" not in done_keys]
    if smoke_test:
        pending = pending[:1]
    print(f"[HuggingFace] Total={len(rows)}, done={len(done_keys)}, pending={len(pending)}", flush=True)
    if not pending:
        return

    for item_key, url, title in pending:
        raw_url = url.replace("/blob/main/", "/raw/main/")
        st, content, _, err = await fetch_with_retry(client, raw_url)
        rel_str = unquote(url.replace("https://huggingface.co/", "")).replace("/blob/main/", "/")
        parts = [p for p in rel_str.split("/") if p]
        if st == 200 and content is not None:
            target = build_target_path(hf_root, parts, item_key)
            nbytes, sha = write_bytes_file(target, content)
            rel_saved = str(target.relative_to(out_dir)).replace("\\", "/")
            record_download(
                dl_conn, item_key, "huggingface", raw_url, rel_saved, "ok", 200, nbytes, sha, looks_like_pine(content)
            )
        elif st in (404, 410):
            record_download(dl_conn, item_key, "huggingface", raw_url, None, "not_found_404", st, 0, None, 0, err)
        else:
            record_download(dl_conn, item_key, "huggingface", raw_url, None, "error", st, 0, None, 0, err)
    dl_conn.commit()
    print("[HuggingFace] Done.", flush=True)


async def download_tradingview(
    client: httpx.AsyncClient,
    out_dir: Path,
    tv_db: Path,
    dl_conn: sqlite3.Connection,
    concurrency: int,
    tv_limit: int,
    tv_pace: float,
    smoke_test: bool,
) -> None:
    if not tv_db.exists():
        print("[TradingView] catalog.sqlite not found, skipping.", flush=True)
        return
    tv_root = out_dir / "downloaded" / "tradingview"
    done_keys = load_done_keys(dl_conn, "tradingview")

    tconn = sqlite3.connect(str(tv_db), timeout=30.0)
    rows = tconn.execute(
        "SELECT id, url, title FROM scripts WHERE access_code = 1 ORDER BY likes DESC, id ASC"
    ).fetchall()
    tconn.close()

    pending = [(f"tv:{sid}", sid, url, title or sid) for sid, url, title in rows if f"tv:{sid}" not in done_keys]
    if smoke_test:
        pending = pending[:3]
    elif tv_limit > 0:
        pending = pending[:tv_limit]

    print(
        f"[TradingView] Open-source total={len(rows)}, done={len(done_keys)}, queued={len(pending)}",
        flush=True,
    )
    if not pending:
        return

    worker_count = max(1, min(concurrency, 5))
    pace_lock = asyncio.Lock()
    db_lock = asyncio.Lock()
    stop_event = asyncio.Event()
    stats = {"done": 0, "ok": 0, "404": 0, "err": 0}
    queue: asyncio.Queue[tuple[str, str, str, str] | None] = asyncio.Queue()
    for item in pending:
        queue.put_nowait(item)
    for _ in range(worker_count):
        queue.put_nowait(None)

    async def handle_one(item_key: str, sid: str, url: str, title: str) -> None:
        if stop_event.is_set():
            return
        async with pace_lock:
            if stop_event.is_set():
                return
            await asyncio.sleep(max(0.05, tv_pace))
        try:
            page_resp = await client.get(url)
        except (httpx.TransportError, httpx.TimeoutException) as exc:
            async with db_lock:
                record_download(dl_conn, item_key, "tradingview", url, None, "error", 0, 0, None, 0, str(exc))
                stats["err"] += 1
                stats["done"] += 1
            return

        if page_resp.status_code in (403, 429):
            print(
                f"[TradingView] HTTP {page_resp.status_code} on script page; stopping TradingView phase cleanly.",
                flush=True,
            )
            stop_event.set()
            return
        if page_resp.status_code in (404, 410):
            async with db_lock:
                record_download(
                    dl_conn, item_key, "tradingview", url, None, "not_found_404", page_resp.status_code, 0, None, 0
                )
                stats["404"] += 1
                stats["done"] += 1
            return
        if page_resp.status_code != 200:
            async with db_lock:
                record_download(
                    dl_conn, item_key, "tradingview", url, None, "error", page_resp.status_code, 0, None, 0
                )
                stats["err"] += 1
                stats["done"] += 1
            return

        m = PUB_RE.search(page_resp.text)
        if not m:
            async with db_lock:
                record_download(
                    dl_conn, item_key, "tradingview", url, None, "error", 200, 0, None, 0, "no_pub_id"
                )
                stats["err"] += 1
                stats["done"] += 1
            return

        pub_id = m.group(0)
        facade_url = f"https://pine-facade.tradingview.com/pine-facade/get/{pub_id}/last"
        try:
            fac_resp = await client.get(facade_url)
        except (httpx.TransportError, httpx.TimeoutException) as exc:
            async with db_lock:
                record_download(dl_conn, item_key, "tradingview", facade_url, None, "error", 0, 0, None, 0, str(exc))
                stats["err"] += 1
                stats["done"] += 1
            return

        if fac_resp.status_code in (403, 429):
            print(
                f"[TradingView] HTTP {fac_resp.status_code} on pine-facade; stopping TradingView phase cleanly.",
                flush=True,
            )
            stop_event.set()
            return
        if fac_resp.status_code != 200:
            async with db_lock:
                status_str = "not_found_404" if fac_resp.status_code in (404, 410) else "error"
                record_download(
                    dl_conn, item_key, "tradingview", facade_url, None, status_str, fac_resp.status_code, 0, None, 0
                )
                if status_str == "not_found_404":
                    stats["404"] += 1
                else:
                    stats["err"] += 1
                stats["done"] += 1
            return

        try:
            payload = fac_resp.json()
            src_code = payload.get("source") or ""
        except Exception:
            src_code = ""

        if not src_code.strip():
            async with db_lock:
                record_download(
                    dl_conn, item_key, "tradingview", facade_url, None, "error", 200, 0, None, 0, "empty_source"
                )
                stats["err"] += 1
                stats["done"] += 1
            return

        content = src_code.encode("utf-8")
        safe_title = safe_segment(title)[:80]
        target = build_target_path(tv_root, [f"{sid}_{safe_title}.pine"], item_key)
        nbytes, sha = write_bytes_file(target, content)
        rel_saved = str(target.relative_to(out_dir)).replace("\\", "/")

        async with db_lock:
            record_download(
                dl_conn, item_key, "tradingview", facade_url, rel_saved, "ok", 200, nbytes, sha, looks_like_pine(content)
            )
            stats["ok"] += 1
            stats["done"] += 1
            if stats["done"] % 100 == 0:
                dl_conn.commit()
                print(
                    f"[TradingView] {stats['done']}/{len(pending)} | ok={stats['ok']} | 404={stats['404']} | err={stats['err']}",
                    flush=True,
                )
            if stats["done"] % 500 == 0:
                write_summary(dl_conn, out_dir)

    async def worker() -> None:
        while True:
            item = await queue.get()
            try:
                if item is None or stop_event.is_set():
                    if item is None:
                        return
                    continue
                await handle_one(*item)
            finally:
                queue.task_done()

    await asyncio.gather(*(worker() for _ in range(worker_count)))
    dl_conn.commit()
    print(f"[TradingView] Done: ok={stats['ok']}, 404={stats['404']}, err={stats['err']}", flush=True)


def write_summary(dl_conn: sqlite3.Connection, out_dir: Path) -> dict[str, Any]:
    rows = dl_conn.execute(
        """
        SELECT source, status, COUNT(*), COALESCE(SUM(bytes_written), 0), COALESCE(SUM(is_pine_like), 0)
        FROM downloads
        GROUP BY source, status
        ORDER BY source ASC, status ASC
        """
    ).fetchall()

    by_source: dict[str, dict[str, Any]] = {}
    total_ok = 0
    total_bytes = 0
    for source, status, cnt, nbytes, pine_like in rows:
        entry = by_source.setdefault(source, {"ok": 0, "not_found_404": 0, "error": 0, "bytes": 0, "pine_like": 0})
        entry[status] = int(cnt)
        if status == "ok":
            entry["bytes"] += int(nbytes)
            entry["pine_like"] += int(pine_like)
            total_ok += int(cnt)
            total_bytes += int(nbytes)

    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_downloaded_ok": total_ok,
        "total_bytes_ok": total_bytes,
        "total_mb_ok": round(total_bytes / (1024 * 1024), 2),
        "by_source": by_source,
    }
    (out_dir / "download_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"[Summary] {json.dumps(summary)}", flush=True)
    return summary


def load_github_token_optional() -> str | None:
    env_token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if env_token and env_token.strip():
        return env_token.strip()
    try:
        proc = subprocess.run(
            ["gh", "auth", "token"],
            capture_output=True,
            text=True,
            check=True,
            timeout=15,
        )
        tok = proc.stdout.strip()
        return tok or None
    except Exception:
        return None


async def retry_404_downloads(
    client: httpx.AsyncClient,
    out_dir: Path,
    dl_conn: sqlite3.Connection,
    concurrency: int,
    tv_pace: float,
) -> None:
    token = load_github_token_optional()
    auth_headers = {"Authorization": f"Bearer {token}"} if token else {}

    # 1. Retry GitHub 404s (authenticated zipball + commit-SHA/raw fallback)
    gh_404_keys = [
        r[0]
        for r in dl_conn.execute(
            "SELECT item_key FROM downloads WHERE source = 'github' AND status = 'not_found_404'"
        ).fetchall()
    ]
    print(f"[Retry-404 GitHub] Found {len(gh_404_keys)} 404 items...", flush=True)
    if gh_404_keys and (out_dir / "git_pine_catalog.sqlite").exists():
        gconn = sqlite3.connect(str(out_dir / "git_pine_catalog.sqlite"), timeout=30.0)
        gh_404_set = set(gh_404_keys)
        all_gh = gconn.execute(
            "SELECT file_key, url, raw_url, repo_full_name, file_path, branch FROM pine_files WHERE platform = 'github'"
        ).fetchall()
        gconn.close()
        pending = [r for r in all_gh if r[0] in gh_404_set]
        by_repo: dict[str, list[tuple[str, str, str, str, str, str]]] = {}
        for row in pending:
            by_repo.setdefault(row[3], []).append(row)

        gh_root = out_dir / "downloaded" / "github"
        recovered_keys: set[str] = set()
        gh_rec = 0

        # Try authenticated zipball for multi-file 404 repos first
        for repo_full_name, items in sorted(by_repo.items(), key=lambda x: len(x[1]), reverse=True):
            if len(items) < 5:
                continue
            branch = (items[0][5] or "main").strip()
            zip_url = f"https://api.github.com/repos/{repo_full_name}/zipball/{quote(branch, safe='/')}"
            try:
                async with client.stream(
                    "GET",
                    zip_url,
                    headers=auth_headers,
                    timeout=httpx.Timeout(90.0),
                ) as resp:
                    if resp.status_code == 200:
                        buf = bytearray()
                        too_big = False
                        async for chunk in resp.aiter_bytes(65536):
                            buf.extend(chunk)
                            if len(buf) > 250 * 1024 * 1024:
                                too_big = True
                                break
                        if not too_big:
                            try:
                                zf = zipfile.ZipFile(io.BytesIO(buf))
                                inner_map: dict[str, str] = {}
                                for name in zf.namelist():
                                    if name.endswith("/"):
                                        continue
                                    rel = name.split("/", 1)[1] if "/" in name else name
                                    inner_map[rel] = name
                                owner, repo_name = (
                                    repo_full_name.split("/", 1)
                                    if "/" in repo_full_name
                                    else ("unknown", repo_full_name)
                                )
                                for file_key, url, raw_url, _, file_path, _ in items:
                                    zname = inner_map.get(file_path)
                                    if not zname:
                                        continue
                                    data = zf.read(zname)
                                    rel_parts = [p for p in file_path.split("/") if p]
                                    target = build_target_path(gh_root, [owner, repo_name, *rel_parts], file_key)
                                    nbytes, sha = write_bytes_file(target, data)
                                    rel_saved = str(target.relative_to(out_dir)).replace("\\", "/")
                                    record_download(
                                        dl_conn,
                                        file_key,
                                        "github",
                                        raw_url or url,
                                        rel_saved,
                                        "ok",
                                        200,
                                        nbytes,
                                        sha,
                                        looks_like_pine(data),
                                    )
                                    recovered_keys.add(file_key)
                                    gh_rec += 1
                                dl_conn.commit()
                                print(
                                    f"[Retry-404 GitHub ZIP] {repo_full_name}: recovered {len(recovered_keys)}/{len(items)}",
                                    flush=True,
                                )
                            except zipfile.BadZipFile:
                                pass
            except (httpx.TransportError, httpx.TimeoutException):
                pass

        # Fallback: try commit-SHA raw URL and branch raw URL (with auth if available)
        rem_items = [r for r in pending if r[0] not in recovered_keys]
        if rem_items:
            sem = asyncio.Semaphore(max(1, min(concurrency, 8)))
            db_lock = asyncio.Lock()

            async def try_gh_item(row: tuple[str, str, str, str, str, str]) -> None:
                nonlocal gh_rec
                file_key, url, raw_url, repo_full_name, file_path, _ = row
                candidates: list[str] = []
                sha_raw = blob_to_github_raw(url)
                if sha_raw and sha_raw not in candidates:
                    candidates.append(sha_raw)
                if raw_url and raw_url not in candidates:
                    candidates.append(raw_url)
                content: bytes | None = None
                used_url = candidates[0] if candidates else url
                async with sem:
                    for cand in candidates:
                        try:
                            resp = await client.get(cand, headers=auth_headers)
                            if resp.status_code == 200:
                                content = resp.content
                                used_url = cand
                                break
                        except (httpx.TransportError, httpx.TimeoutException):
                            continue
                if content is not None:
                    owner, repo_name = (
                        repo_full_name.split("/", 1)
                        if "/" in repo_full_name
                        else ("unknown", repo_full_name)
                    )
                    rel_parts = [p for p in file_path.split("/") if p]
                    target = build_target_path(gh_root, [owner, repo_name, *rel_parts], file_key)
                    nbytes, sha = write_bytes_file(target, content)
                    rel_saved = str(target.relative_to(out_dir)).replace("\\", "/")
                    async with db_lock:
                        record_download(
                            dl_conn,
                            file_key,
                            "github",
                            used_url,
                            rel_saved,
                            "ok",
                            200,
                            nbytes,
                            sha,
                            looks_like_pine(content),
                        )
                        gh_rec += 1

            await asyncio.gather(*(try_gh_item(r) for r in rem_items))
            dl_conn.commit()
        print(
            f"[Retry-404 GitHub] Recovered {gh_rec}/{len(gh_404_keys)} (still 404: {len(gh_404_keys) - gh_rec})",
            flush=True,
        )

    # 2. Retry Gist 404s
    gist_404 = dl_conn.execute(
        "SELECT item_key, url FROM downloads WHERE source = 'gists' AND status = 'not_found_404'"
    ).fetchall()
    gist_rec = 0
    gist_root = out_dir / "downloaded" / "gists"
    for item_key, raw_url in gist_404:
        st, content, _, _ = await fetch_with_retry(client, raw_url)
        if st == 200 and content is not None:
            parts = raw_url.replace("https://gist.githubusercontent.com/", "").split("/")
            user, gist_id = (parts[0], parts[1]) if len(parts) >= 2 else ("unknown", "gist")
            target = build_target_path(gist_root, [user, f"{gist_id}.pine"], item_key)
            nbytes, sha = write_bytes_file(target, content)
            rel_saved = str(target.relative_to(out_dir)).replace("\\", "/")
            record_download(
                dl_conn, item_key, "gists", raw_url, rel_saved, "ok", 200, nbytes, sha, looks_like_pine(content)
            )
            gist_rec += 1
    dl_conn.commit()
    print(f"[Retry-404 Gists] Recovered {gist_rec}/{len(gist_404)}", flush=True)

    # 3. Retry TradingView 404s
    tv_404_keys = [
        r[0]
        for r in dl_conn.execute(
            "SELECT item_key FROM downloads WHERE source = 'tradingview' AND status = 'not_found_404'"
        ).fetchall()
    ]
    print(f"[Retry-404 TradingView] Retrying {len(tv_404_keys)} items...", flush=True)
    if tv_404_keys and (out_dir / "catalog.sqlite").exists():
        # Temporarily delete 404 rows? Better: pass explicit retry queue directly
        tconn = sqlite3.connect(str(out_dir / "catalog.sqlite"), timeout=30.0)
        id_set = {k[3:] for k in tv_404_keys if k.startswith("tv:")}
        rows = [
            r
            for r in tconn.execute("SELECT id, url, title FROM scripts WHERE access_code = 1").fetchall()
            if r[0] in id_set
        ]
        tconn.close()

        tv_root = out_dir / "downloaded" / "tradingview"
        worker_count = max(1, min(concurrency, 4))
        pace_lock = asyncio.Lock()
        db_lock = asyncio.Lock()
        stop_event = asyncio.Event()
        tv_stats = {"done": 0, "ok": 0, "404": 0, "err": 0}
        queue: asyncio.Queue[tuple[str, str, str] | None] = asyncio.Queue()
        for row in rows:
            queue.put_nowait(row)
        for _ in range(worker_count):
            queue.put_nowait(None)

        async def tv_worker() -> None:
            while True:
                item = await queue.get()
                try:
                    if item is None:
                        return
                    if stop_event.is_set():
                        continue
                    sid, url, title = item
                    item_key = f"tv:{sid}"
                    async with pace_lock:
                        if stop_event.is_set():
                            continue
                        await asyncio.sleep(max(0.05, tv_pace))
                    try:
                        pr = await client.get(url)
                    except (httpx.TransportError, httpx.TimeoutException):
                        tv_stats["err"] += 1
                        tv_stats["done"] += 1
                        continue
                    if pr.status_code in (403, 429):
                        print(f"[Retry-404 TradingView] HTTP {pr.status_code}, stopping cleanly.", flush=True)
                        stop_event.set()
                        continue
                    if pr.status_code != 200:
                        tv_stats["404"] += 1
                        tv_stats["done"] += 1
                        continue
                    m = PUB_RE.search(pr.text)
                    if not m:
                        tv_stats["404"] += 1
                        tv_stats["done"] += 1
                        continue
                    facade_url = f"https://pine-facade.tradingview.com/pine-facade/get/{m.group(0)}/last"
                    try:
                        fr = await client.get(facade_url)
                    except (httpx.TransportError, httpx.TimeoutException):
                        tv_stats["err"] += 1
                        tv_stats["done"] += 1
                        continue
                    if fr.status_code in (403, 429):
                        stop_event.set()
                        continue
                    if fr.status_code != 200:
                        tv_stats["404"] += 1
                        tv_stats["done"] += 1
                        continue
                    src_code = (fr.json() or {}).get("source") or ""
                    if not src_code.strip():
                        tv_stats["404"] += 1
                        tv_stats["done"] += 1
                        continue
                    content = src_code.encode("utf-8")
                    target = build_target_path(tv_root, [f"{sid}_{safe_segment(title or sid)[:80]}.pine"], item_key)
                    nbytes, sha = write_bytes_file(target, content)
                    rel_saved = str(target.relative_to(out_dir)).replace("\\", "/")
                    async with db_lock:
                        record_download(
                            dl_conn,
                            item_key,
                            "tradingview",
                            facade_url,
                            rel_saved,
                            "ok",
                            200,
                            nbytes,
                            sha,
                            looks_like_pine(content),
                        )
                        tv_stats["ok"] += 1
                        tv_stats["done"] += 1
                finally:
                    queue.task_done()

        await asyncio.gather(*(tv_worker() for _ in range(worker_count)))
        dl_conn.commit()
        print(
            f"[Retry-404 TradingView] Recovered {tv_stats['ok']}/{len(rows)} (still 404: {tv_stats['404']}, err: {tv_stats['err']})",
            flush=True,
        )


async def async_main(args: argparse.Namespace) -> int:
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    dl_conn = init_downloads_db(out_dir / "downloads_catalog.sqlite")
    selected = {s.strip().lower() for s in args.sources.split(",") if s.strip()}

    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(30.0),
            headers={"User-Agent": USER_AGENT},
            follow_redirects=True,
        ) as client:
            if args.retry_404:
                await retry_404_downloads(
                    client,
                    out_dir,
                    dl_conn,
                    concurrency=args.concurrency,
                    tv_pace=args.tv_pace,
                )
            else:
                if "github" in selected:
                    await download_github(
                        client,
                        out_dir,
                        out_dir / "git_pine_catalog.sqlite",
                        dl_conn,
                        concurrency=args.concurrency,
                        smoke_test=args.smoke_test,
                    )
                if "gitlab" in selected:
                    await download_gitlab(
                        client,
                        out_dir,
                        out_dir / "git_pine_catalog.sqlite",
                        dl_conn,
                        smoke_test=args.smoke_test,
                    )
                if "gists" in selected:
                    await download_gists(
                        client,
                        out_dir,
                        out_dir / "other_pine_sources.sqlite",
                        dl_conn,
                        concurrency=args.concurrency,
                        smoke_test=args.smoke_test,
                    )
                if "huggingface" in selected:
                    await download_huggingface(
                        client,
                        out_dir,
                        out_dir / "other_pine_sources.sqlite",
                        dl_conn,
                        smoke_test=args.smoke_test,
                    )
                if "tradingview" in selected:
                    await download_tradingview(
                        client,
                        out_dir,
                        out_dir / "catalog.sqlite",
                        dl_conn,
                        concurrency=args.concurrency,
                        tv_limit=args.tv_limit,
                        tv_pace=args.tv_pace,
                        smoke_test=args.smoke_test,
                    )
        write_summary(dl_conn, out_dir)
    finally:
        dl_conn.close()
    return 0


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Download open-source Pine Script files from collected catalogs."
    )
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    parser.add_argument(
        "--sources",
        default="github,gitlab,gists,huggingface,tradingview",
        help="Comma-separated sources to download.",
    )
    parser.add_argument("--concurrency", type=int, default=12)
    parser.add_argument("--tv-limit", type=int, default=2000)
    parser.add_argument("--tv-pace", type=float, default=0.3)
    parser.add_argument("--retry-404", action="store_true")
    parser.add_argument("--smoke-test", action="store_true")
    return parser.parse_args(argv)


if __name__ == "__main__":
    raise SystemExit(asyncio.run(async_main(parse_args(sys.argv[1:]))))
