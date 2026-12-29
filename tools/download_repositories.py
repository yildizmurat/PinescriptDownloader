#!/usr/bin/env python3
"""Download Pine Scripts from GitHub repositories you name.

Unlike the catalog downloader, this also finds Pine source saved as .txt or .ps.
Pass owner/name pairs or GitHub URLs, or list them one per line in a file.
"""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import re
import zipfile
from pathlib import Path

import httpx

from archive_common import (
    PINE_EXTENSIONS,
    ROOT,
    USER_AGENT,
    DownloadStore,
    fetch_capped,
    github_token,
    is_excluded,
    is_pine_text,
)
from build_index import build_index

MAX_ZIP_BYTES = 80 * 1024 * 1024
TEXT_EXTENSIONS = (".txt", ".ps")
REPOSITORY_RE = re.compile(r"^(?:https?://(?:www\.)?github\.com/)?([\w.-]+)/([\w.-]+?)(?:\.git)?(?:[/?#].*)?$")


def parse_repository(value: str) -> str:
    match = REPOSITORY_RE.match(value.strip())
    if match is None:
        raise argparse.ArgumentTypeError(f"not a GitHub repository: {value!r}")
    if is_excluded(match.group(1)):
        raise argparse.ArgumentTypeError(f"this account is excluded from the archive: {match.group(1)}")
    return f"{match.group(1)}/{match.group(2)}"


def pine_members(archive: zipfile.ZipFile) -> list[tuple[str, bytes]]:
    """Return (path, content) for each Pine source file in a repository ZIP."""
    found = []
    for name in archive.namelist():
        path = name.partition("/")[2]
        lower = path.lower()
        if not lower.endswith(PINE_EXTENSIONS + TEXT_EXTENSIONS):
            continue
        data = archive.read(name)
        if data.strip() and (lower.endswith(PINE_EXTENSIONS) or is_pine_text(data.decode("utf-8", "ignore"))):
            found.append((path, data))
    return found


def archive_title(path: str) -> str:
    """Return the file name, without a text extension that hides its Pine type."""
    return re.sub(r"(?:\.txt|\.ps)$", "", path.rsplit("/", 1)[-1], flags=re.I)


async def run(args: argparse.Namespace) -> int:
    repositories = list(args.repositories)
    if args.from_file:
        lines = (line.strip() for line in args.from_file.read_text(encoding="utf-8").splitlines())
        repositories += [parse_repository(line) for line in lines if line and not line.startswith("#")]
    repositories = list(dict.fromkeys(repositories))
    if not repositories:
        print("Name at least one repository, or pass --from-file.")
        return 2

    headers = {"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"}
    if token := github_token():
        headers["Authorization"] = f"Bearer {token}"
    counts = {"repositories": len(repositories), "with_pine": 0, "files": 0, "failed": 0}
    slots = asyncio.Semaphore(4)

    with DownloadStore(args.root) as store:
        async with httpx.AsyncClient(headers=headers, follow_redirects=True) as client:

            async def handle(repository: str) -> None:
                async with slots:
                    url = f"https://api.github.com/repos/{repository}/zipball"
                    data = await fetch_capped(client, url, MAX_ZIP_BYTES)
                    if data is None:
                        print(f"[repositories] {repository}: unavailable or larger than 80 MB", flush=True)
                        counts["failed"] += 1
                        return
                    try:
                        with zipfile.ZipFile(io.BytesIO(data)) as archive:
                            files = pine_members(archive)
                    except (zipfile.BadZipFile, NotImplementedError, RuntimeError) as exc:
                        print(f"[repositories] {repository}: unreadable ZIP ({exc})", flush=True)
                        counts["failed"] += 1
                        return
                    for path, content in files:
                        key = f"github:{repository.lower()}:{path}"
                        page = f"https://github.com/{repository}/blob/HEAD/{path}"
                        store.save(key, "github", page, content, archive_title(path), folders=tuple(repository.split("/")))
                    counts["with_pine"] += bool(files)
                    counts["files"] += len(files)

            await asyncio.gather(*(handle(repository) for repository in repositories))
    print(f"[repositories] {json.dumps(counts)}", flush=True)
    build_index(args.root)
    return 1 if counts["failed"] == len(repositories) else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("repositories", nargs="*", type=parse_repository, help="owner/name or a GitHub URL.")
    parser.add_argument("--from-file", type=Path, help="Text file with one repository per line.")
    parser.add_argument("--root", type=Path, default=ROOT, help="Archive root (default: this repository).")
    return asyncio.run(run(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
