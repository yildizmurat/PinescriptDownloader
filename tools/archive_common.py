"""Shared paths, naming, classification, HTTP, and storage helpers for the archive tools."""

from __future__ import annotations

import asyncio
import csv
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import unicodedata
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

import httpx

from privacy import scrub, scrub_bytes

ROOT = Path(__file__).resolve().parent.parent
USER_AGENT = "PinescriptDownloader/2.0"
BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    f"AppleWebKit/537.36 (KHTML, like Gecko) {USER_AGENT}"
)

# Catalog locations, relative to the archive root.
TRADINGVIEW_CATALOG = "catalogs/tradingview"
GIT_CATALOG = "catalogs/github_gitlab"
OTHER_CATALOG = "catalogs/other_sources"
DOWNLOADS_DB = "catalogs/downloads.sqlite"

# Longest archive path, relative to the root. Leaves room for the checkout
# folder under the 260-character limit on Windows.
MAX_RELATIVE_PATH = 170

# Accounts whose scripts must never enter the archive, in lower case.
EXCLUDED_OWNERS = {"yildizmurat"}

PINE_EXTENSIONS = (".pine", ".pinescript")
WINDOWS_RESERVED = {"CON", "PRN", "AUX", "NUL"} | {
    f"{name}{number}" for name in ("COM", "LPT") for number in range(1, 10)
}

# --------------------------------------------------------------------------
# Classification
# --------------------------------------------------------------------------

VERSION_RE = re.compile(r"^[ \t\ufeff]*//\s*@version\s*=\s*(\d+)", re.I | re.M)
_DECLARATION = r"^[ \t\ufeff]*(?:{names})[ \t]*\("
STRATEGY_RE = re.compile(_DECLARATION.format(names="strategy"), re.M)
LIBRARY_RE = re.compile(_DECLARATION.format(names="library"), re.M)
INDICATOR_RE = re.compile(_DECLARATION.format(names="indicator|study"), re.M)

DECLARATION_RE = re.compile(_DECLARATION.format(names="indicator|study|strategy|library"), re.M)
# A version comment behind a byte order mark or other text on its line.
INLINE_VERSION_RE = re.compile(r"//\s*@version\s*=\s*(\d+)", re.I)

# Syntax that dates a script without a version line. SYNTAX_SINCE lists what a
# version introduced, newest first. SYNTAX_UNTIL lists what the next version removed.
STRING_OR_COMMENT_RE = re.compile(r'"(?:\\.|[^"\\\n])*"|' r"'(?:\\.|[^'\\\n])*'|//[^\n]*")
_COLORS = "red|green|blue|black|white|gray|orange|yellow|purple|lime|aqua|teal|navy|maroon|olive|silver|fuchsia"
SYNTAX_SINCE: tuple[tuple[int, re.Pattern[str]], ...] = tuple(
    (version, re.compile(pattern, re.M))
    for version, pattern in (
        (
            6,
            r"^[ \t]*(?:export[ \t]+)?enum[ \t]+\w+[ \t]*$|\b(?:dynamic_requests|behind_chart|text_formatting)\s*=|"
            r"\btext\.format_|\bplot\.linestyle_|\brequest\.footprint\b|\bstrategy\.closedtrades\.first_index\b|"
            r"\bsyminfo\.(?:main_tickerid|mincontract|current_contract|isin)\b",
        ),
        (
            5,
            r"(?<![\w.])(?:ta|math|request|ticker)\.[a-z]\w*|"
            r"(?<![\w.])input\.(?:int|float|bool|string|source|color|timeframe|session|symbol|price|time|text_area)\s*\(|"
            r"^[ \t]*(?:indicator|library)[ \t]*\(|^[ \t]*(?:\w+[ \t]*:?=[ \t]*)?switch\b(?!\s*[=(,])|"
            r"^[ \t]*while[ \t]+[^=\s]|^[ \t]*(?:export[ \t]+)?(?:type|method)[ \t]+\w+|^[ \t]*import[ \t]+\w+/|"
            r"^[ \t]*export[ \t]|(?<![\w.])(?:matrix|map|polyline|chart\.point|linefill|log)\.\w+|"
            r"\bstr\.tostring\b|\bvarip\b",
        ),
        (
            4,
            r"(?<![\w.])(?:color|line|label|array|table|box|xloc|yloc|extend|size|location|shape|text|display|hline|plot)\."
            rf"(?:new|{_COLORS}|set_\w+|get_\w+|delete|style_\w+|bar_index|push|size)\b|"
            r"(?<![\w.])input\.(?:integer|resolution)\b|^[ \t]*var[ \t]+\w|"
            r"^[ \t]*(?:var[ \t]+)?(?:float|int|bool|string|color)[ \t]+\w+[ \t]*=|"
            r"\bsyminfo\.tickerid\b|\btimeframe\.\w+|\bbar_index\b",
        ),
        (3, r"\blookahead\s*=|\bbarmerge\.lookahead"),
        (2, r":=|^[ \t]*(?:\w+[ \t]*=[ \t]*)?if[ \t(]|^[ \t]*(?:\w+[ \t]*=[ \t]*)?for[ \t]+\w+[ \t]*="),
    )
)
SYNTAX_UNTIL: tuple[tuple[int, re.Pattern[str]], ...] = tuple(
    (version, re.compile(pattern, re.M))
    for version, pattern in (
        (
            3,
            rf"\b(?:color|c)\s*=\s*(?:{_COLORS})\b(?!\s*\()|"
            r"\bstyle\s*=\s*(?:line|histogram|circles|columns|cross|area|areabr|linebr|stepline|dashed|dotted|solid)\b|"
            r"\btype\s*=\s*(?:integer|bool|float|string|resolution|source|session|symbol)\b(?!\.)|"
            r"\b(?:isintraday|isdaily|isweekly|ismonthly|interval|tickerid)\b(?!\s*=[^=])",
        ),
        (
            4,
            r"^[ \t]*study[ \t]*\(|\b(?:transp|resolution)\s*=|(?<![\w.])input\.(?:integer|resolution)\b|"
            r"\binput\s*\([^)\n]*\btype\s*=",
        ),
        (5, r"\bstrategy\.(?:entry|exit|close|order|close_all|cancel)\s*\([^\n]*\bwhen\s*="),
    )
)
# Built-ins that moved into a namespace such as "ta." in v5.
OLD_FUNCTION_RE = re.compile(
    r"(?<![\w.])(sma|ema|rma|wma|vwma|rsi|macd|atr|tr|stoch|cci|mfi|crossover|crossunder|highest|lowest|pivothigh|"
    r"pivotlow|change|sar|stdev|barssince|valuewhen|linreg|abs|max|min|round|floor|ceil|sqrt|pow|exp|log|avg|sum|cum|"
    r"tostring|iff|security|rising|falling|swma|alma|cross|highestbars|lowestbars|dmi|variance|correlation|mom|roc|"
    r"tsi|heikinashi)\s*\("
)
FUNCTION_DEFINITION_RE = re.compile(r"^[ \t]*(?:export[ \t]+|method[ \t]+)*(\w+)[ \t]*\([^\n]*=>", re.M)
# A declaration whose first argument is a title: study("Name", ...).
TITLED_DECLARATION_RE = re.compile(
    r"^[ \t\ufeff]*(?:indicator|study|strategy|library)[ \t]*\(\s*(?:(?:short)?title\s*=\s*)?(?:\"([^\"\n]+)\"|'([^'\n]+)')", re.M
)

# Lines that open a file in another language. Pine imports look like
# "import User/Library/1", so a bare module name is never Pine.
OTHER_LANGUAGE_RE = re.compile(
    r"^(?:import [\w.]+(?: as \w+)?\s*$|import .+ from ['\"]|from [\w.]+ import |def \w+\(|class \w+[(:{ ]|#include\b|#property\b|"
    r"#!/|<\?php|<!DOCTYPE|<html|using [\w.]+;|package \w+|function \w+\s*\(|const \w+ =|require\(|require ['\"])",
    re.M | re.I,
)

# Built-ins that identify a Pine fragment without a version tag or declaration.
# The look-behind stops "data.append" from counting as the "ta." namespace.
PINE_BUILTIN_RE = re.compile(
    r"(?<![\w.])(?:"
    r"ta\.(?:sma|ema|rma|wma|hma|vwma|rsi|macd|atr|stoch|cci|mfi|crossover|crossunder|highest|lowest|"
    r"pivothigh|pivotlow|change|supertrend|vwap|bb|kc|dmi|sar|stdev|barssince|valuewhen)\b"
    r"|request\.security\s*\(|security\s*\(\s*(?:tickerid|syminfo)"
    r"|strategy\.(?:entry|exit|close|order|long|short|position_size)\b"
    r"|input\.(?:int|float|bool|source|string|timeframe|color|session|symbol)\s*\("
    r"|plotshape\s*\(|plotchar\s*\(|plotcandle\s*\(|alertcondition\s*\(|barcolor\s*\(|bgcolor\s*\("
    r"|barstate\.is\w+|syminfo\.\w+|timeframe\.\w+|(?:line|label|box|table)\.new\s*\("
    r")"
)

DOMAIN_RULES: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (name, re.compile(pattern, re.I))
    for name, pattern in (
        (
            "smart_money_ict_smc",
            r"\bsmc\b|\bict\b|smart\s*money|order\s*block|\bfvg\b|fair\s*value\s*gap|\bchoch\b|\bbos\b|"
            r"liquidity\s*sweep|breaker\s*block|mitigation\s*block|market\s*structure",
        ),
        (
            "volume_orderflow",
            r"\bvwap\b|volume\s*profile|\bvpvr\b|\bcvd\b|order\s*flow|footprint|delta\s*volume|\bobv\b|"
            r"money\s*flow|\bta\.mfi\b|volume\s*delta",
        ),
        (
            "volatility_bands",
            r"bollinger|\bta\.bb\b|keltner|\bta\.kc\b|donchian|squeeze|\batr\b|volatility|envelope|"
            r"standard\s*deviation|\bta\.stdev\b",
        ),
        (
            "oscillators_momentum",
            r"\brsi\b|\bmacd\b|\bta\.stoch\b|stochastic|\bcci\b|wavetrend|divergence|momentum|williams|"
            r"fisher|\bta\.tsi\b|oscillator|\broc\b",
        ),
        (
            "trend_moving_averages",
            r"supertrend|ichimoku|\bta\.[ewh]ma\b|hull\s*ma|moving\s*average|\bema\b|\bsma\b|crossover|"
            r"\bta\.dmi\b|\badx\b|parabolic\s*sar|\bta\.sar\b|ribbon|alligator|kalman|regression",
        ),
        (
            "support_resistance_pivots",
            r"pivot|support|resistance|supply\s*(?:and|&)?\s*demand|fibonacci|\bfib\b|trend\s*line|channel|"
            r"key\s*level|swing\s*(?:high|low)",
        ),
        (
            "candlestick_patterns",
            r"candlestick|engulfing|\bdoji\b|hammer|harmonic|gartley|butterfly|heikin\s*ashi|\brenko\b|"
            r"\bkagi\b|chart\s*pattern|head\s*and\s*shoulders|pin\s*bar|inside\s*bar",
        ),
        (
            "alerts_screener_dashboard",
            r"screener|scanner|dashboard|table\.new\b|webhook|alertcondition|multi[\s-]*timeframe|\bmtf\b",
        ),
    )
)

# Generated data files run to many megabytes; a script declares itself early,
# but some open with a change log longer than this limit.
CLASSIFY_LIMIT = 64 * 1024
CODE_AFTER_COMMENTS = 8 * 1024
LEADING_COMMENTS_RE = re.compile(r"(?:[ \t\r\ufeff]*(?://(?!\s*@version)[^\n]*)?\n)*")

TYPE_FOLDERS = {"indicator": "indicators", "strategy": "strategies", "library": "libraries"}


def is_pine_text(text: str, fragment: bool = False) -> bool:
    """Return True for Pine Script source.

    ``fragment`` accepts weaker evidence. Use it for files that carry a Pine
    extension, which can hold a few lines cut from a larger script.
    """
    header = min((m.start() for m in (VERSION_RE.search(text), TITLED_DECLARATION_RE.search(text)) if m), default=None)
    foreign = OTHER_LANGUAGE_RE.search(text)
    if foreign and (header is None or foreign.start() < header):
        return False
    if header is not None:
        return True
    builtins = {match.group(0).rstrip(" \t(") for match in PINE_BUILTIN_RE.finditer(text)}
    return len(builtins) >= (1 if fragment else 2)


def opening(text: str) -> str:
    """Return the part of a file used to classify it, extended when leading comments fill the limit."""
    return text[: max(CLASSIFY_LIMIT, LEADING_COMMENTS_RE.match(text).end() + CODE_AFTER_COMMENTS)]


def declared_title(text: str) -> str:
    """Return the title in the script's declaration, or an empty string."""
    match = TITLED_DECLARATION_RE.search(opening(text))
    return single_line(match.group(1) or match.group(2)) if match else ""


def declared_version(text: str) -> int | None:
    """Return the version named by the script itself, or None when it names none that exists."""
    match = VERSION_RE.search(text) or INLINE_VERSION_RE.search(text)
    return int(match.group(1)) if match and match.group(1) in {"1", "2", "3", "4", "5", "6"} else None


def strip_comments(text: str) -> str:
    """Return the code with its comments removed and its strings emptied."""
    return STRING_OR_COMMENT_RE.sub(lambda match: "" if match.group(0).startswith("//") else '""', text)


def version_range(code: str) -> tuple[int, int]:
    """Return the lowest and highest Pine version that the syntax of ``code`` allows.

    ``code`` must come from strip_comments().
    """
    low = next((version for version, pattern in SYNTAX_SINCE if pattern.search(code)), 1)
    high = next((version for version, pattern in SYNTAX_UNTIL if pattern.search(code)), 6)
    if high > 4:
        defined = set(FUNCTION_DEFINITION_RE.findall(code))
        if any(match.group(1) not in defined for match in OLD_FUNCTION_RE.finditer(code)):
            high = 4
    if high < low:
        # New syntax is the better evidence: an old name may be a variable of the script.
        high = 6 if low >= 5 else low
    return low, high


def pine_version(text: str) -> str:
    """Return v1 to v6: the declared version, or else the lowest one that supports the syntax."""
    return f"v{declared_version(text) or version_range(strip_comments(text))[0]}"


def classify(text: str, name: str = "", known_type: str = "") -> tuple[str, str, str]:
    """Return (script type, Pine version, trading domain) for one source file.

    ``known_type`` is the type published by the source site, when it has one. It
    settles files whose declaration cannot be found in the text.
    """
    text = opening(text)
    known = TYPE_FOLDERS.get(known_type.strip().lower(), "")
    if not text.strip() or not (known or is_pine_text(text, name.lower().endswith(PINE_EXTENSIONS))):
        return "non_pine", "unknown", ""

    if LIBRARY_RE.search(text):
        script_type = "libraries"
    elif STRATEGY_RE.search(text):
        script_type = "strategies"
    elif INDICATOR_RE.search(text):
        script_type = "indicators"
    else:
        script_type = known or "indicators"

    # The title says more about the purpose of a script than its body does.
    readable_name = re.sub(r"[_\-]+", " ", name)
    for blob in (readable_name, text):
        for domain, pattern in DOMAIN_RULES:
            if pattern.search(blob):
                return script_type, pine_version(text), domain
    return script_type, pine_version(text), "general_other"


def is_excluded(owner: str) -> bool:
    """Return True for an account, or an owner/name repository, that the archive leaves out."""
    return owner.strip("/").split("/", 1)[0].lower() in EXCLUDED_OWNERS


# --------------------------------------------------------------------------
# Archive paths
# --------------------------------------------------------------------------


def safe_segment(segment: str, limit: int = 80) -> str:
    """Return a file or folder name that is valid on Windows, macOS, and Linux."""
    cleaned = unicodedata.normalize("NFC", segment)
    cleaned = "".join("_" if unicodedata.category(ch) in {"Cc", "Cf", "Cs", "Co", "Cn"} else ch for ch in cleaned)
    cleaned = re.sub(r'[<>:"/\\|?*]', "_", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")[:limit].strip(" .")
    if not cleaned:
        cleaned = "unnamed"
    if cleaned.split(".", 1)[0].upper() in WINDOWS_RESERVED:
        cleaned = f"_{cleaned}"
    return cleaned


def bucket(name: str) -> str:
    """Return the alphabetical folder for a name: a-z, 0-9, or other."""
    for char in unicodedata.normalize("NFKD", name):
        if char.isascii() and char.isalnum():
            return "0-9" if char.isdigit() else char.lower()
        if char.isalpha():
            return "other"
    return "other"


def archive_path(
    site: str,
    script_type: str,
    domain: str,
    title: str,
    unique_key: str,
    folders: tuple[str, ...] = (),
    label: str = "",
) -> str:
    """Return the archive path for a file, relative to the root.

    Layout: ``scripts/<site>/<type>/<domain>/<a-z>/[<owner>/<repo>/]<title>_<label>.pine``.
    ``label`` is the script's own ID on the site. Without one, a short hash of
    ``unique_key`` keeps two files with the same title apart.
    """
    lower = title.lower()
    extension = next((ext for ext in PINE_EXTENSIONS if lower.endswith(ext)), "")
    stem = title[: -len(extension)] if extension else title
    extension = extension or (".txt" if script_type == "non_pine" else ".pine")

    label = label or hashlib.sha1(unique_key.encode("utf-8")).hexdigest()[:8]
    parts = ["scripts", site, script_type]
    if domain:
        parts.append(domain)
    parts.append(bucket(folders[0] if folders else stem))
    parts.extend(safe_segment(folder, 40) for folder in folders)

    room = MAX_RELATIVE_PATH - len("/".join(parts)) - len(label) - len(extension) - 2
    return "/".join([*parts, f"{safe_segment(stem, max(8, min(80, room)))}_{label}{extension}"])


def write_archive_file(root: Path, relative: str, data: bytes) -> tuple[int, str]:
    """Write a file atomically and return its size and SHA-256."""
    target = root / PurePosixPath(relative)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(target.name + ".tmp")
    temporary.write_bytes(data)
    os.replace(temporary, target)
    return len(data), hashlib.sha256(data).hexdigest()


# --------------------------------------------------------------------------
# Downloads database
# --------------------------------------------------------------------------


class DownloadStore:
    """Resumable record of every download attempt.

    Status values: ``ok`` (archived), ``error`` (retried by the next run),
    ``missing`` (gone from the site), ``not_pine`` (another language), and
    ``excluded`` (left out of the archive on purpose).
    """

    def __init__(self, root: Path) -> None:
        self.root = root
        path = root / DOWNLOADS_DB
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path, timeout=30.0)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS downloads (
                item_key TEXT PRIMARY KEY,
                site TEXT NOT NULL,
                url TEXT NOT NULL,
                local_path TEXT,
                status TEXT NOT NULL,
                http_status INTEGER DEFAULT 0,
                bytes INTEGER DEFAULT 0,
                sha256 TEXT,
                script_type TEXT,
                pine_version TEXT,
                domain TEXT,
                error TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_downloads_site_status ON downloads(site, status);
            """
        )
        self.conn.commit()
        self._uncommitted = 0

    def __enter__(self) -> "DownloadStore":
        return self

    def __exit__(self, *_: object) -> None:
        # Runs after errors and Ctrl+C too, so finished downloads are never lost.
        self.conn.commit()
        self.conn.close()

    def finished(self, site: str) -> set[str]:
        """Return the items that later runs skip."""
        return self.keys(site, "ok", "missing", "not_pine", "excluded")

    def keys(self, site: str, *statuses: str) -> set[str]:
        marks = ",".join("?" * len(statuses))
        rows = self.conn.execute(
            f"SELECT item_key FROM downloads WHERE site = ? AND status IN ({marks})", (site, *statuses)
        )
        return {row[0] for row in rows}

    def _write(self, row: tuple[Any, ...]) -> None:
        self.conn.execute(
            """
            INSERT INTO downloads VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(item_key) DO UPDATE SET
                url = excluded.url, local_path = excluded.local_path, status = excluded.status,
                http_status = excluded.http_status, bytes = excluded.bytes, sha256 = excluded.sha256,
                script_type = excluded.script_type, pine_version = excluded.pine_version,
                domain = excluded.domain, error = excluded.error
            """,
            row,
        )
        self._uncommitted += 1
        if self._uncommitted >= 100:
            self.conn.commit()
            self._uncommitted = 0

    def save(
        self,
        item_key: str,
        site: str,
        url: str,
        data: bytes,
        title: str,
        *,
        known_type: str = "",
        folders: tuple[str, ...] = (),
        label: str = "",
        pine_only: bool = False,
    ) -> str | None:
        """Remove personal details, classify the file, write it to its category folder, and record it.

        With ``pine_only``, a file in another language is recorded but not kept,
        and the result is None. Files of excluded owners are ignored.
        """
        if folders and is_excluded(folders[0]):
            return None
        data = scrub_bytes(data)
        text = data.decode("utf-8", errors="ignore")
        title = scrub(title or declared_title(text)) or "untitled"
        script_type, version, domain = classify(text, title, known_type)
        if pine_only and script_type == "non_pine":
            self._write((item_key, site, url, None, "not_pine", 200, len(data), None, None, None, None, None))
            return None
        relative = archive_path(site, script_type, domain, title, item_key, folders, label)
        previous = self.conn.execute(
            "SELECT local_path FROM downloads WHERE item_key = ?", (item_key,)
        ).fetchone()
        size, digest = write_archive_file(self.root, relative, data)
        if previous and previous[0] and previous[0] != relative:
            (self.root / PurePosixPath(previous[0])).unlink(missing_ok=True)
        self._write((item_key, site, url, relative, "ok", 200, size, digest, script_type, version, domain, None))
        return relative

    def fail(
        self, item_key: str, site: str, url: str, http_status: int, error: str | None = None, permanent: bool = False
    ) -> None:
        """Record a failure. A file that was archived earlier keeps its record.

        Permanent failures and deleted pages are skipped by later runs.
        """
        row = self.conn.execute("SELECT status, pine_version FROM downloads WHERE item_key = ?", (item_key,)).fetchone()
        if row and row[0] == "ok":
            return
        status = "missing" if permanent or http_status in (404, 410) else "error"
        version = row[1] if row else None
        self._write((item_key, site, url, None, status, http_status, 0, None, None, version, None, error))


_OTHER_PREFIXES = {"github_gist": "gists", "huggingface": "hf"}

# Catalog lists that get a pine_version column, and how a row maps to its download record.
VERSIONED_LISTS = {
    f"{TRADINGVIEW_CATALOG}/open_source_scripts.csv": lambda row: f"tv:{row['id']}",
    f"{GIT_CATALOG}/github_gitlab_pine_files.csv": lambda row: (
        f"{row['platform']}:{row['repo_full_name'].lower()}:{row['file_path']}"
    ),
    f"{OTHER_CATALOG}/other_sources_pine_catalog.csv": lambda row: (
        f"{_OTHER_PREFIXES.get(row['source'], row['source'])}:{row['url'].lower()}"
    ),
}


def add_pine_versions(root: Path, *names: str) -> None:
    """Fill the pine_version column of the catalog lists (default: all of them).

    Entries whose code was never read stay blank.
    """
    database = root / DOWNLOADS_DB
    paths = {root / name: VERSIONED_LISTS[name] for name in names or VERSIONED_LISTS}
    paths = {path: key for path, key in paths.items() if path.is_file()}
    if not paths or not database.is_file():
        return
    conn = sqlite3.connect(database, timeout=30.0)
    try:
        versions = dict(conn.execute("SELECT item_key, pine_version FROM downloads WHERE pine_version IS NOT NULL"))
    finally:
        conn.close()
    for path, key in paths.items():
        temporary = path.with_name(path.name + ".tmp")
        with (
            path.open(encoding="utf-8", newline="") as source,
            temporary.open("w", encoding="utf-8", newline="") as target,
        ):
            reader = csv.DictReader(source)
            columns = [name for name in reader.fieldnames or () if name != "pine_version"] + ["pine_version"]
            writer = csv.DictWriter(target, columns, lineterminator="\n")
            writer.writeheader()
            for row in reader:
                row["pine_version"] = versions.get(key(row)) or ""
                writer.writerow(row)
        os.replace(temporary, path)


# --------------------------------------------------------------------------
# HTTP and small utilities
# --------------------------------------------------------------------------


class Pacer:
    """Keep a minimum interval between requests across concurrent tasks."""

    def __init__(self, interval: float) -> None:
        self.interval = interval
        self._lock = asyncio.Lock()
        self._ready_at = 0.0

    async def wait(self) -> None:
        async with self._lock:
            loop = asyncio.get_running_loop()
            delay = self._ready_at - loop.time()
            if delay > 0:
                await asyncio.sleep(delay)
            self._ready_at = loop.time() + self.interval


def retry_delay(headers: httpx.Headers, attempt: int) -> float:
    retry_after = headers.get("Retry-After", "")
    return float(retry_after) + 1 if retry_after.isdigit() else 2.0 * (attempt + 1)


async def fetch(
    client: httpx.AsyncClient,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    retries: int = 3,
    max_wait: float = 90.0,
) -> tuple[int, httpx.Response | None, str | None]:
    """GET a URL, retrying network errors, HTTP 429, and HTTP 5xx.

    Returns (status, response, error). The response is set only for HTTP 200. The
    status is the last one received, or 0 when the server never answered.
    """
    status, error = 0, None
    for attempt in range(retries):
        delay = 2.0 * (attempt + 1)
        try:
            response = await client.get(url, params=params, headers=headers)
        except httpx.TransportError as exc:
            status, error = 0, f"{type(exc).__name__}: {exc}"
        else:
            status = response.status_code
            if status == 200:
                return status, response, None
            error = f"HTTP {status}"
            if status != 429 and status < 500:
                return status, None, error
            delay = retry_delay(response.headers, attempt)
            if delay > max_wait:
                return status, None, f"{error}, Retry-After={delay:.0f}s"
        if attempt < retries - 1:
            await asyncio.sleep(delay)
    return status, None, error


async def fetch_capped(
    client: httpx.AsyncClient, url: str, max_bytes: int, headers: dict[str, str] | None = None
) -> bytes | None:
    """Stream a download, returning None when it fails or exceeds ``max_bytes``."""
    try:
        async with client.stream("GET", url, headers=headers, timeout=90.0) as response:
            if response.status_code != 200:
                return None
            buffer = bytearray()
            async for chunk in response.aiter_bytes(65536):
                buffer.extend(chunk)
                if len(buffer) > max_bytes:
                    return None
            return bytes(buffer)
    except httpx.TransportError:
        return None


def github_token() -> str | None:
    """Return a token from the environment or the GitHub CLI, if there is one."""
    for name in ("GITHUB_TOKEN", "GH_TOKEN"):
        if os.environ.get(name, "").strip():
            return os.environ[name].strip()
    try:
        result = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, check=True, timeout=15)
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip() or None


def single_line(text: str | None) -> str:
    return re.sub(r"[\r\n]+", " ", text or "").strip()


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
