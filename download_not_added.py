#!/usr/bin/env python3
"""Download Pine Script files from repos in Borsa-ai/library/not-added.md that are not yet downloaded."""

from __future__ import annotations

import asyncio
import csv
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

import httpx

NOT_ADDED_MD = Path(r"c:\Users\Anon\Documents\Github\Borsa-ai\library\not-added.md")
OUT_DIR = Path(r"c:\Users\Anon\Desktop\openshorts\tradingview_pinescripts")
NOT_ADDED_DIR = OUT_DIR / "not-added"
MAX_ZIP_BYTES = 80 * 1024 * 1024

PINE_EXTS = (".pine", ".pinescript")
TEXT_CANDIDATE_EXTS = (".txt", ".ps", ".pinescript.txt", ".pine.txt")
PINE_MARKERS = (
    "//@version",
    "indicator(",
    "strategy(",
    "study(",
    "library(",
)
WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
    "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
}


def load_github_token() -> str | None:
    tok = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if tok and tok.strip():
        return tok.strip()
    try:
        proc = subprocess.run(
            ["gh", "auth", "token"],
            capture_output=True,
            text=True,
            check=True,
            timeout=15,
        )
        return proc.stdout.strip() or None
    except Exception:
        return None


def safe_segment(seg: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", seg).strip(" .")
    if not cleaned:
        cleaned = "unnamed"
    if cleaned.split(".", 1)[0].upper() in WINDOWS_RESERVED:
        cleaned = f"_{cleaned}"
    return cleaned


def build_target_path(base_dir: Path, parts: list[str], seed: str) -> Path:
    safe_parts = [safe_segment(p) for p in parts if p]
    target = base_dir.joinpath(*safe_parts)
    if len(str(target)) <= 220:
        return target
    fname = safe_parts[-1]
    ext = Path(fname).suffix or ".pine"
    stem = fname[: -len(ext)] if ext else fname
    short_hash = hashlib.sha1(seed.encode("utf-8")).hexdigest()[:12]
    return base_dir.joinpath(*safe_parts[:2], f"{stem[:40]}_{short_hash}{ext}")


def is_pine_content(data: bytes) -> bool:
    try:
        text = data[:8192].decode("utf-8", errors="ignore").lower()
    except Exception:
        return False
    return any(m in text for m in PINE_MARKERS)


async def main() -> int:
    md_text = NOT_ADDED_MD.read_text(encoding="utf-8")
    entries = re.findall(
        r"\|\s*(\d+)\s*\|\s*\[([^\]]+)\]\((https?://[^)]+)\)\s*\(([^)]+)\)\s*\|",
        md_text,
    )

    dconn = sqlite3.connect(str(OUT_DIR / "downloads_catalog.sqlite"), timeout=30.0)
    already_gh = set()
    for (ik,) in dconn.execute("SELECT item_key FROM downloads WHERE source='github' AND status='ok'"):
        parts = ik.split(":")
        if len(parts) >= 2:
            already_gh.add(parts[1].lower())
    dconn.close()

    missing = [
        (int(stars), name.strip(), url.strip())
        for stars, name, url, plat in entries
        if plat.strip().lower() == "github" and name.strip().lower() not in already_gh
    ]
    print(
        f"[not-added] total={len(entries)}, already_downloaded={len(entries) - len(missing)}, missing_to_fetch={len(missing)}",
        flush=True,
    )

    NOT_ADDED_DIR.mkdir(parents=True, exist_ok=True)
    token = load_github_token()
    headers = {
        "User-Agent": "openshorts-pine-downloader/1.0",
        "Accept": "application/vnd.github+json",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    sem = asyncio.Semaphore(6)
    results_lock = asyncio.Lock()
    downloaded_records: list[dict[str, Any]] = []
    repo_stats = {
        "scanned": 0,
        "repos_with_pine": 0,
        "repos_no_pine": 0,
        "repos_404_or_err": 0,
        "repos_too_big": 0,
        "files_written": 0,
        "bytes_written": 0,
    }

    async with httpx.AsyncClient(
        timeout=httpx.Timeout(60.0),
        headers=headers,
        follow_redirects=True,
    ) as client:

        async def process_repo(stars: int, full_name: str, repo_url: str) -> None:
            zip_url = f"https://api.github.com/repos/{full_name}/zipball"
            async with sem:
                try:
                    async with client.stream("GET", zip_url) as resp:
                        if resp.status_code != 200:
                            async with results_lock:
                                repo_stats["scanned"] += 1
                                repo_stats["repos_404_or_err"] += 1
                            return
                        cl = resp.headers.get("Content-Length")
                        if cl and cl.isdigit() and int(cl) > MAX_ZIP_BYTES:
                            async with results_lock:
                                repo_stats["scanned"] += 1
                                repo_stats["repos_too_big"] += 1
                            return
                        buf = bytearray()
                        async for chunk in resp.aiter_bytes(65536):
                            buf.extend(chunk)
                            if len(buf) > MAX_ZIP_BYTES:
                                async with results_lock:
                                    repo_stats["scanned"] += 1
                                    repo_stats["repos_too_big"] += 1
                                return
                except (httpx.TransportError, httpx.TimeoutException):
                    async with results_lock:
                        repo_stats["scanned"] += 1
                        repo_stats["repos_404_or_err"] += 1
                    return

            try:
                zf = zipfile.ZipFile(io.BytesIO(buf))
            except zipfile.BadZipFile:
                async with results_lock:
                    repo_stats["scanned"] += 1
                    repo_stats["repos_404_or_err"] += 1
                return

            owner, repo_name = full_name.split("/", 1) if "/" in full_name else ("unknown", full_name)
            found_here: list[dict[str, Any]] = []
            for zname in zf.namelist():
                if zname.endswith("/"):
                    continue
                rel = zname.split("/", 1)[1] if "/" in zname else zname
                low_rel = rel.lower()
                is_direct_ext = any(low_rel.endswith(ext) for ext in PINE_EXTS)
                is_text_cand = any(low_rel.endswith(ext) for ext in TEXT_CANDIDATE_EXTS)
                if not is_direct_ext and not is_text_cand:
                    continue
                try:
                    data = zf.read(zname)
                except Exception:
                    continue
                if not data.strip():
                    continue
                if is_text_cand and not is_direct_ext and not is_pine_content(data):
                    continue

                rel_parts = [p for p in rel.split("/") if p]
                target = build_target_path(
                    NOT_ADDED_DIR, [owner, repo_name, *rel_parts], f"{full_name}:{rel}"
                )
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
                rel_saved = str(target.relative_to(OUT_DIR)).replace("\\", "/")
                found_here.append(
                    {
                        "repo": full_name,
                        "stars": stars,
                        "repo_url": repo_url,
                        "file_path": rel,
                        "local_path": rel_saved,
                        "bytes": len(data),
                        "ext": Path(rel).suffix.lower(),
                    }
                )

            async with results_lock:
                repo_stats["scanned"] += 1
                if found_here:
                    repo_stats["repos_with_pine"] += 1
                    repo_stats["files_written"] += len(found_here)
                    repo_stats["bytes_written"] += sum(x["bytes"] for x in found_here)
                    downloaded_records.extend(found_here)
                else:
                    repo_stats["repos_no_pine"] += 1
                if repo_stats["scanned"] % 25 == 0:
                    print(
                        f"[not-added] {repo_stats['scanned']}/{len(missing)} repos | with_pine={repo_stats['repos_with_pine']} | files={repo_stats['files_written']}",
                        flush=True,
                    )

        await asyncio.gather(*(process_repo(st, fn, u) for st, fn, u in missing))

    downloaded_records.sort(key=lambda x: (-x["stars"], x["repo"].lower(), x["file_path"]))
    csv_path = NOT_ADDED_DIR / "not_added_downloaded.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(
            f, fieldnames=["repo", "stars", "repo_url", "file_path", "local_path", "bytes", "ext"]
        )
        w.writeheader()
        w.writerows(downloaded_records)

    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source_md": str(NOT_ADDED_MD),
        "total_repos_in_md": len(entries),
        "already_downloaded_in_main_archive": len(entries) - len(missing),
        "missing_repos_checked": len(missing),
        "repos_with_pine_files": repo_stats["repos_with_pine"],
        "repos_without_pine_files": repo_stats["repos_no_pine"],
        "repos_404_or_error": repo_stats["repos_404_or_err"],
        "repos_skipped_too_large": repo_stats["repos_too_big"],
        "files_downloaded": repo_stats["files_written"],
        "bytes_downloaded": repo_stats["bytes_written"],
        "mb_downloaded": round(repo_stats["bytes_written"] / (1024 * 1024), 2),
    }
    (NOT_ADDED_DIR / "not_added_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"[not-added] Complete: {json.dumps(summary)}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
