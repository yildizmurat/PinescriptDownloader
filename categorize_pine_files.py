#!/usr/bin/env python3
"""Categorize all downloaded Pine Script files by type, version, and trading domain."""

from __future__ import annotations

import csv
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_OUT_DIR = Path(r"c:\Users\Anon\Desktop\openshorts\tradingview_pinescripts")

VERSION_RE = re.compile(r"//@version\s*=\s*(\d+)", re.I)
STRATEGY_RE = re.compile(r"\bstrategy\s*\(", re.I)
LIBRARY_RE = re.compile(r"\blibrary\s*\(", re.I)
INDICATOR_RE = re.compile(r"\b(?:indicator|study)\s*\(", re.I)
PINE_MARKERS = (
    "//@version",
    "indicator(",
    "strategy(",
    "study(",
    "library(",
    "plot(",
    "plotshape(",
    "ta.",
    "alertcondition(",
    "request.security(",
    "input.",
)

DOMAIN_RULES: list[tuple[str, re.Pattern[str]]] = [
    (
        "smart_money_ict_smc",
        re.compile(
            r"\bsmc\b|\bict\b|smart\s*money|order\s*block|orderblock|\bfvg\b|fair\s*value\s*gap|"
            r"\bchoch\b|\bbos\b|liquidity\s*sweep|breaker\s*block|mitigation\s*block|market\s*structure",
            re.I,
        ),
    ),
    (
        "volume_orderflow",
        re.compile(
            r"\bvwap\b|volume\s*profile|\bvpvr\b|\bcvd\b|order\s*flow|orderflow|footprint|"
            r"delta\s*volume|ta\.obv\b|\bobv\b|money\s*flow|ta\.mfi\b|volume\s*delta",
            re.I,
        ),
    ),
    (
        "volatility_bands",
        re.compile(
            r"bollinger|ta\.bb\b|keltner|ta\.kc\b|donchian|squeeze|ta\.atr\b|\batr\b|"
            r"volatility|envelope|standard\s*deviation|ta\.stdev\b",
            re.I,
        ),
    ),
    (
        "oscillators_momentum",
        re.compile(
            r"ta\.rsi\b|\brsi\b|ta\.macd\b|\bmacd\b|ta\.stoch\b|stochastic|ta\.cci\b|\bcci\b|"
            r"wavetrend|divergence|momentum|williams|fisher|ta\.tsi\b|oscillator|roc\b",
            re.I,
        ),
    ),
    (
        "trend_moving_averages",
        re.compile(
            r"supertrend|ta\.supertrend\b|ichimoku|ta\.ema\b|ta\.sma\b|ta\.wma\b|ta\.hma\b|"
            r"hull\s*ma|moving\s*average|\bema\b|\bsma\b|crossover|ta\.adx\b|ta\.dmi\b|"
            r"parabolic\s*sar|ta\.sar\b|ribbon|alligator|kalman|regression",
            re.I,
        ),
    ),
    (
        "support_resistance_pivots",
        re.compile(
            r"pivot|ta\.pivothigh\b|ta\.pivotlow\b|support|resistance|supply\s*(?:and|&)?\s*demand|"
            r"fibonacci|\bfib\b|trend\s*line|trendline|channel|key\s*level|swing\s*high|swing\s*low",
            re.I,
        ),
    ),
    (
        "candlestick_patterns",
        re.compile(
            r"candlestick|engulfing|\bdoji\b|hammer|harmonic|gartley|butterfly|heikin\s*ashi|"
            r"\brenko\b|\bkagi\b|chart\s*pattern|head\s*and\s*shoulders|pin\s*bar|pinbar|inside\s*bar",
            re.I,
        ),
    ),
    (
        "alerts_screener_dashboard",
        re.compile(
            r"screener|scanner|dashboard|table\.new\b|webhook|alertcondition|multi[\s-]*timeframe|\bmtf\b",
            re.I,
        ),
    ),
]


def safe_name(name: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    return cleaned or "script.pine"


def classify_content(
    text: str,
    file_name: str,
    title: str,
    tv_script_type: str | None,
    size_bytes: int,
) -> tuple[str, str, str]:
    if size_bytes == 0 or not text.strip():
        return "non_pine", "unknown", "non_pine"

    low_text = text.lower()
    has_pine = any(m in low_text for m in PINE_MARKERS) or bool(tv_script_type)
    if not has_pine:
        return "non_pine", "unknown", "non_pine"

    # Version
    vm = VERSION_RE.search(text)
    if vm:
        vnum = vm.group(1)
        version = f"v{vnum}" if vnum in ("1", "2", "3", "4", "5", "6") else "unknown"
    else:
        version = "unknown"

    # Script type
    if STRATEGY_RE.search(text) or tv_script_type == "strategy":
        script_type = "strategies"
    elif LIBRARY_RE.search(text) or tv_script_type == "library":
        script_type = "libraries"
    elif INDICATOR_RE.search(text) or tv_script_type == "indicator" or has_pine:
        script_type = "indicators"
    else:
        script_type = "non_pine"

    # Domain (prioritize title + filename first, then full snippet)
    header_blob = f"{file_name} {title}"
    domain = "general_other"
    for dom_name, pattern in DOMAIN_RULES:
        if pattern.search(header_blob):
            domain = dom_name
            break
    if domain == "general_other":
        for dom_name, pattern in DOMAIN_RULES:
            if pattern.search(text):
                domain = dom_name
                break

    return script_type, version, domain


def link_or_copy(src: Path, dst: Path) -> str:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        return "exists"
    try:
        os.link(src, dst)
        return "hardlink"
    except OSError:
        shutil.copy2(src, dst)
        return "copy"


def main(out_dir: Path) -> int:
    dl_db = out_dir / "downloads_catalog.sqlite"
    tv_db = out_dir / "catalog.sqlite"
    cat_root = out_dir / "categorized"

    # Clean previous categorized dir if any so counts are exact
    if cat_root.exists():
        print("[Categorize] Cleaning existing categorized/ directory...", flush=True)
        shutil.rmtree(cat_root)
    cat_root.mkdir(parents=True, exist_ok=True)

    # Load TradingView metadata for accurate titles & script types
    tv_meta: dict[str, tuple[str, str]] = {}
    if tv_db.exists():
        tconn = sqlite3.connect(str(tv_db), timeout=30.0)
        for sid, title, stype in tconn.execute("SELECT id, title, script_type FROM scripts"):
            tv_meta[f"tv:{sid}"] = (title or "", stype or "")
        tconn.close()

    dconn = sqlite3.connect(str(dl_db), timeout=30.0)
    rows = dconn.execute(
        """
        SELECT item_key, source, url, local_path, bytes_written
        FROM downloads
        WHERE status = 'ok' AND local_path IS NOT NULL
        ORDER BY source ASC, item_key ASC
        """
    ).fetchall()
    dconn.close()

    print(f"[Categorize] Classifying {len(rows)} downloaded files...", flush=True)

    by_type: Counter[str] = Counter()
    by_version: Counter[str] = Counter()
    by_domain: Counter[str] = Counter()
    by_type_domain: dict[str, Counter[str]] = defaultdict(Counter)
    link_modes: Counter[str] = Counter()
    missing_src = 0
    seen_targets: set[str] = set()

    csv_path = out_dir / "categorized_pine_catalog.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as f_csv:
        writer = csv.writer(f_csv)
        writer.writerow(
            [
                "item_key",
                "source",
                "script_type",
                "pine_version",
                "domain",
                "bytes",
                "url",
                "original_path",
                "categorized_path",
            ]
        )

        for idx, (item_key, source, url, local_path, bytes_written) in enumerate(rows, 1):
            src_path = out_dir / local_path
            if not src_path.exists():
                missing_src += 1
                continue

            title, tv_stype = tv_meta.get(item_key, ("", ""))
            try:
                with src_path.open("rb") as fh:
                    raw_head = fh.read(16384)
                text = raw_head.decode("utf-8", errors="ignore")
            except Exception:
                text = ""

            script_type, version, domain = classify_content(
                text=text,
                file_name=src_path.name,
                title=title,
                tv_script_type=tv_stype or None,
                size_bytes=int(bytes_written or 0),
            )

            short_hash = hashlib.sha1(item_key.encode("utf-8")).hexdigest()[:10]
            base_fname = safe_name(src_path.name)
            ext = ".pinescript" if base_fname.lower().endswith(".pinescript") else ".pine"
            stem = base_fname[: -len(ext)] if base_fname.lower().endswith(ext) else base_fname
            dst_fname = f"{source}_{short_hash}_{stem[:60]}{ext}"

            if script_type == "non_pine":
                dst_path = cat_root / "non_pine" / dst_fname
            else:
                dst_path = cat_root / script_type / domain / dst_fname

            low_dst = str(dst_path).lower()
            if low_dst in seen_targets:
                dst_fname = f"{source}_{short_hash}_{idx}{ext}"
                dst_path = dst_path.parent / dst_fname
                low_dst = str(dst_path).lower()
            seen_targets.add(low_dst)

            mode = link_or_copy(src_path, dst_path)
            link_modes[mode] += 1

            by_type[script_type] += 1
            by_version[version] += 1
            by_domain[domain] += 1
            by_type_domain[script_type][domain] += 1

            rel_cat = str(dst_path.relative_to(out_dir)).replace("\\", "/")
            writer.writerow(
                [
                    item_key,
                    source,
                    script_type,
                    version,
                    domain,
                    int(bytes_written or 0),
                    url,
                    local_path,
                    rel_cat,
                ]
            )

            if idx % 20000 == 0:
                print(f"[Categorize] Processed {idx}/{len(rows)}...", flush=True)

    summary = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "total_categorized": sum(by_type.values()),
        "missing_source_files": missing_src,
        "link_modes": dict(link_modes),
        "by_script_type": dict(by_type.most_common()),
        "by_pine_version": dict(by_version.most_common()),
        "by_domain": dict(by_domain.most_common()),
        "by_type_and_domain": {k: dict(v.most_common()) for k, v in sorted(by_type_domain.items())},
    }
    (out_dir / "categorized_summary.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"[Categorize] Complete: {json.dumps(summary)}", flush=True)
    return 0


if __name__ == "__main__":
    target_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_OUT_DIR
    raise SystemExit(main(target_dir))
