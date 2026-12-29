# PinescriptDownloader

An archive of 148,654 open-source [Pine Script](https://www.tradingview.com/pine-script-docs/) files, sorted by source site, script type, and trading topic, together with the tools that collect and download them.

## Contents

| Site | Folder | Files |
| --- | --- | ---: |
| GitHub | `scripts/github/` | 75,048 |
| TradingView | `scripts/tradingview/` | 71,180 |
| GitHub Gist | `scripts/github_gist/` | 1,323 |
| LuxAlgo library | `scripts/luxalgo/` | 854 |
| GitLab | `scripts/gitlab/` | 134 |
| Quant Nomad | `scripts/quantnomad/` | 76 |
| The Art of Trading | `scripts/zenandtheartoftrading/` | 37 |
| Hugging Face | `scripts/huggingface/` | 2 |

By type, the archive holds 120,732 indicators, 23,775 strategies, and 3,389 libraries. Another 758 files have a Pine extension but no recognizable Pine code; they are in `non_pine` folders.

## Folder structure

```text
scripts/<site>/<type>/<topic>/<a-z>/[<owner>/<repository>/]<title>_<id>.pine
```

- **Type:** `indicators`, `strategies`, `libraries`, or `non_pine`.
- **Topic:** `trend_moving_averages`, `volatility_bands`, `oscillators_momentum`, `support_resistance_pivots`, `smart_money_ict_smc`, `volume_orderflow`, `alerts_screener_dashboard`, `candlestick_patterns`, or `general_other`.
- **Letter:** the first letter of the owner or title. `0-9` and `other` hold the rest.
- **ID:** the TradingView script ID or gist ID, or a short hash for other sites.

Scripts keep their original code and language. Personal contact details, payment addresses, and credentials are replaced with notes such as `[email removed]`. Author names and license notices stay, because the licenses require them.

`scripts/tradingview/most_popular/` holds an extra copy of the 2,000 most-liked TradingView scripts, numbered by rank. These copies are not counted above.

Topics are assigned automatically from the title first and the source code second, so some files may fit another topic better.

## Finding a script

| File | Contents |
| --- | --- |
| `catalogs/index/<site>.csv` | Every archived file with its type, Pine version, topic, original URL, and path |
| `catalogs/tradingview/popular_scripts.csv` | The 2,000 most-liked TradingView scripts, with likes, author, Pine version, link, and path |
| `catalogs/tradingview/strategies.csv` | All archived TradingView strategies, ranked by likes, with their Pine version |
| `catalogs/summary.json` | Totals by site, type, version, and topic |

`catalogs/tradingview/`, `catalogs/github_gitlab/`, and `catalogs/other_sources/` also hold the full link lists found by the collectors. For closed-source TradingView scripts, only the public link and metadata are listed, never the source.

The `pine_version` column holds `v1` to `v6`. It comes from the `//@version` line of the script. About 4% of the archived scripts have no such line, so their version is detected from their code: from an identical script that has the line, from the syntax, or from the other scripts of the same repository. When the code fits several versions, the lowest one is listed. `unknown` marks files without recognizable Pine code. In the link lists, the column is blank for entries whose code is not available.

## Tools

The tools need Python 3.10 or later.

```bash
pip install -r requirements.txt
```

**Collectors** find scripts and update the catalogs:

| Command | Source |
| --- | --- |
| `python tools/collect_tradingview.py` | TradingView public script listings |
| `python tools/collect_github_gitlab.py` | GitHub and GitLab repositories |
| `python tools/collect_other_sources.py` | GitHub Gist, Hugging Face, Stack Overflow, Dev.to, Kaggle, PineCoders, and others |

**Downloaders** fetch what the archive does not have yet and file it in the right folder:

| Command | Source |
| --- | --- |
| `python tools/download_archive.py` | Everything in the catalogs |
| `python tools/download_luxalgo.py` | The LuxAlgo library |
| `python tools/download_blogs.py` | Quant Nomad and The Art of Trading |
| `python tools/download_repositories.py owner/name` | GitHub repositories you name |

`python tools/detect_versions.py` detects the Pine version of scripts that do not declare one and updates the index files.

`python tools/build_index.py --verify` rebuilds the index files and checks that every file is present. Run any tool with `--help` to see its options.

Some examples:

```bash
# Add new TradingView scripts from the 10 most recent pages, then download them
python tools/collect_tradingview.py --skip-feeds --skip-suggest --refresh-recent-pages 10
python tools/download_archive.py --sites tradingview

# Download at most 500 new files from GitHub and GitLab
python tools/download_archive.py --sites github,gitlab --limit 500

# Try files again that failed or had disappeared
python tools/download_archive.py --retry-missing
```

Every download is recorded in `catalogs/downloads.sqlite`, so you can stop a run at any time and start it again. The tools pause between requests and stop when a site limits access.

The GitHub collector needs a token. It reads `GITHUB_TOKEN`, or uses the GitHub CLI if you are signed in with `gh auth login`.

### Tests

```bash
python -m unittest discover tests
```

## Cloning

The archive is large. On Windows, turn on long paths first:

```bash
git config --global core.longpaths true
```

To get only the tools and catalogs:

```bash
git clone --filter=blob:none --sparse https://github.com/yildizmurat/PinescriptDownloader.git
cd PinescriptDownloader
git sparse-checkout set tools tests catalogs
```

## Licenses

Each script belongs to its author and keeps its original license, which is usually stated at the top of the file. Check it before you reuse a script. The original URL of every file is in `catalogs/index/`.

If you are the author of a script and want it removed, please open an issue.
