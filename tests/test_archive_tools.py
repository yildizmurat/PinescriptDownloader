"""Offline tests for the archive tools. Run with: python -m unittest discover tests"""

from __future__ import annotations

import argparse
import asyncio
import csv
import io
import sqlite3
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import archive_common as common  # noqa: E402
import build_index as index  # noqa: E402
import detect_versions as versions  # noqa: E402
import collect_github_gitlab as git_collector  # noqa: E402
import download_archive as downloader  # noqa: E402
import download_blogs as blogs  # noqa: E402
import download_luxalgo as luxalgo  # noqa: E402
import download_repositories as repositories  # noqa: E402
import privacy  # noqa: E402

PINE = '//@version=5\nindicator("RSI Pro", overlay=true)\nplot(ta.rsi(close, 14))\n'


class ClassificationTests(unittest.TestCase):
    def test_types_versions_and_domains(self) -> None:
        self.assertEqual(common.classify(PINE), ("indicators", "v5", "oscillators_momentum"))
        self.assertEqual(common.classify('//@version=6\nstrategy("X")\n')[:2], ("strategies", "v6"))
        self.assertEqual(common.classify('// @version=5\nlibrary("X")\n')[:2], ("libraries", "v5"))

    def test_untagged_study_is_version_one(self) -> None:
        source = 'study("Cross", overlay=true)\nplot(ema(close, 9))'
        self.assertEqual(common.classify(source), ("indicators", "v1", "trend_moving_averages"))

    def test_syntax_dates_untagged_scripts(self) -> None:
        for code, expected in {
            'study("A")\nplot(sma(close, 9), color=red)': (1, 3),
            'study("A")\nx = 0\nx := 1': (2, 4),
            'study("A")\nplot(close, color=color.red)': (4, 4),
            'indicator("A")\nplot(ta.sma(close, 9))': (5, 6),
            'strategy("A")\nx = ta.rsi(close, 9)\nstrategy.entry("L", strategy.long, when = x > 1)': (5, 5),
            'enum Side\n    buy\nx = ta.sma(close, 9)': (6, 6),
            "// ta.sma(close, 9)\nx = 'ta.sma(1)'": (1, 6),
            # A function of the script may share its name with an old built-in.
            "sma(x) => x\nplot(sma(close))": (1, 6),
        }.items():
            with self.subTest(code):
                self.assertEqual(common.version_range(common.strip_comments(code)), expected)
        self.assertEqual(common.pine_version("\ufeff\ufeff//@version=6\nplot(close)"), "v6")
        self.assertEqual(common.pine_version("//@version=9\nx = ta.sma(close, 9)"), "v5")

    def test_title_decides_domain_before_body(self) -> None:
        self.assertEqual(common.classify(PINE, "Order_Block_Finder")[2], "smart_money_ict_smc")

    def test_other_languages_are_not_pine(self) -> None:
        python_bot = "import pandas_ta as ta\nx = ta.rsi(c)\ny = ta.ema(c)\nz = ta.atr(c)\n"
        self.assertFalse(common.is_pine_text(python_bot))
        self.assertFalse(common.is_pine_text("data.append(1)\nmeta.change = 2\n"))
        self.assertFalse(common.is_pine_text('import os\nCODE = """\n//@version=5\nindicator("x")\n"""\n'))
        self.assertEqual(common.classify("")[0], "non_pine")

    def test_long_leading_comments_do_not_hide_a_script(self) -> None:
        source = "// change log\r\n\r\n" * common.CLASSIFY_LIMIT + PINE
        self.assertEqual(common.classify(source), ("indicators", "v5", "oscillators_momentum"))
        self.assertEqual(common.declared_title(source), "RSI Pro")
        self.assertEqual(common.classify("x = 1\n" * common.CLASSIFY_LIMIT + PINE)[0], "non_pine")

    def test_pine_import_is_not_foreign(self) -> None:
        self.assertTrue(common.is_pine_text('import TradingView/ta/7 as tv\n//@version=5\nindicator("x")'))


class PrivacyTests(unittest.TestCase):
    """All names, numbers, and keys below are made up."""

    def test_personal_details_are_removed(self) -> None:
        cases = {
            "// Author: Jane Doe (jane.doe@gmail.com)": "// Author: Jane Doe ([email removed])",
            "// jane.doe at gmail dot com": "// [email removed]",
            '"BTC/USDT_jane.doe@gmail.com_EXIT"': '"BTC/USDT_[email removed]_EXIT"',
            "// WhatsApp : +44 7700 900123": "// WhatsApp : [phone removed]",
            'table.cell(t, 0, 0, "Join Telegram @jane_doe")': 'table.cell(t, 0, 0, "Join Telegram [contact removed]")',
            "// https://t.me/jane_doe": "// [contact removed]",
            "// https://x.com/jane_doe/status/123": "// https://x.com/i/status/123",
            "// BTC: 1BoatSLRHtKNngkdXEeobR76b53LETtpyT": "// BTC: [payment address removed]",
            "// see C:\\Users\\jane\\bot.pine": "// see C:\\Users\\[user]\\bot.pine",
            'secret = input.string("k3y9x2m7q1")': 'secret = input.string("[credential removed]")',
            '\'{"bot_id": 7654321}\'': '\'{"bot_id": 0}\'',
            "// by @jane_doe on twitter": "// by [contact removed] on twitter",
            "// @jane_doe and @john.doe on X": "// [contact removed] and [contact removed] on X",
            "// idea: @jane_doe on Instagram\n// thanks @jane_doe": "// idea: [contact removed] on Instagram\n// thanks [contact removed]",
            "// Contact: @jane_doe": "// Contact: [contact removed]",
            "title = 'Pro | IG: janedoe'": "title = 'Pro | IG: [contact removed]'",
            "// Instagram : jane.doe": "// Instagram : [contact removed]",
            "// [TIP]  1BoatSLRHtKNngkdXEeobR76b53LETtpyT": "// [TIP]  [payment address removed]",
            "//1BoatSLRHtKNngkdXEeobR76b53LETtpyT @ BTC": "//[payment address removed] @ BTC",
            '"Hi\\nInstagram: @jane_doe"': '"Hi\\nInstagram: [contact removed]"',
            '"Hi\\njane.doe@gmail.com"': '"Hi\\n[email removed]"',
            "// x.com@jane_doe": "// [contact removed]",
            "// https://tippin.me/@jane": "// [payment address removed]",
            '"ENTER-LONG_BINANCE_ETHUSDT_jane_1M_0123456789abcdef01234567"': '"ENTER-LONG_BINANCE_ETHUSDT_BOT_1M_[credential removed]"',
            'account = input.string("APEX9990001")': 'account = input.string("[credential removed]")',
            "// https://203.0.113.9:8000/api/hook": "// [server removed]",
            "// https://jane-bot.duckdns.org/webhook": "// [server removed]",
        }
        for source, expected in cases.items():
            with self.subTest(source):
                self.assertEqual(privacy.scrub(source), expected)
                self.assertEqual(privacy.scrub(expected), expected)

    def test_code_and_credits_are_kept(self) -> None:
        for source in (
            "// © JaneDoe, Mozilla Public License 2.0",
            "z = x + 2147483647.0 - 17179869184",
            "// q = floor(x/17179869184) + floor(x%17179869184/2147483648)",
            "// win rate +0.14 (2010-13), +0.18 (2022-26)",
            "color c = isUp ? tG : color_tG",
            'secret = input.string("YOUR_WEBHOOK_SECRET")',
            'a = input.symbol("IG:NASDAQ")',
            "// @function X.GetTF(TF)",
            "// Contact: @JaneDoe on TradingView",
            "// 1BoatSLRHtKNngkdXEeobR76b53LETtpyU has a wrong checksum",
            "// http://127.0.0.1:8000/api/hook",
            'pack("Q0E;&@Ab.cd%s")' % ("x9!" * 80),
            "https://pine-facade.tradingview.com/pine-facade/get/PUB;bc10096fe0e84ccaa396862a7f14b7a0/last",
        ):
            with self.subTest(source):
                self.assertEqual(privacy.scrub(source), source)

    def test_catalog_titles_lose_phone_numbers(self) -> None:
        base = "https://www.tradingview.com/script/"
        cases = {
            (base + "AbCd1234-Trend-JaneDoe-920000000000/", "Trend[JaneDoe+920000000000]"): (base + "AbCd1234/", "Trend[JaneDoe[phone removed]]"),
            (base + "AbCd1234-Trend-9000000000/", "Trend 9000000000"): (base + "AbCd1234/", "Trend [phone removed]"),
            (base + "AbCd1234/", "\u5468\u7ebf2000000000"): (base + "AbCd1234/", "\u5468\u7ebf[phone removed]"),
        }
        for source, expected in cases.items():
            with self.subTest(source):
                self.assertEqual(privacy.scrub_listing(*source), expected)
        for title in ("X4815162342", "MA 1050100200", "EMA 100-300-600-1000", "Moving Averages (350, 700, 1400)"):
            with self.subTest(title):
                url = base + "AbCd1234-" + title.replace(" ", "-") + "/"
                self.assertEqual(privacy.scrub_listing(url, title), (url, title))

    def test_other_bytes_are_untouched(self) -> None:
        self.assertEqual(privacy.scrub_bytes(b"\xff\r\n// a.b@gmail.com\r\n"), b"\xff\r\n// [email removed]\r\n")

    def test_saved_files_are_clean(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            store = common.DownloadStore(Path(folder))
            path = store.save("k", "github", "u", (PINE + "// a.b@gmail.com\n").encode(), "RSI by a.b@gmail.com")
            store.conn.close()
            self.assertNotIn("gmail", path)
            self.assertNotIn("gmail", (Path(folder) / path).read_text(encoding="utf-8"))


class PathTests(unittest.TestCase):
    def test_layout(self) -> None:
        path = common.archive_path("tradingview", "indicators", "volatility_bands", "BB: Pro?", "tv:Ab1", label="Ab1")
        self.assertEqual(path, "scripts/tradingview/indicators/volatility_bands/b/BB_ Pro__Ab1.pine")

    def test_unsafe_names(self) -> None:
        self.assertEqual(common.safe_segment(".."), "unnamed")
        self.assertEqual(common.safe_segment("con.pine"), "_con.pine")
        self.assertEqual(common.safe_segment("a/b\\c\n"), "a_b_c_")

    def test_long_paths_are_shortened_and_unique(self) -> None:
        folders = ("o" * 90, "r" * 90)
        first = common.archive_path("github", "indicators", "support_resistance_pivots", "t" * 300, "a", folders)
        second = common.archive_path("github", "indicators", "support_resistance_pivots", "t" * 300, "b", folders)
        self.assertLessEqual(len(first), common.MAX_RELATIVE_PATH)
        self.assertNotEqual(first, second)

    def test_buckets(self) -> None:
        self.assertEqual([common.bucket(name) for name in ("[Alpha]", "3EMA", "Élan", "指标")], ["a", "0-9", "e", "other"])


class StoreTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def test_progress_survives_an_error(self) -> None:
        with self.assertRaises(RuntimeError):
            with common.DownloadStore(self.root) as store:
                store.save("k", "github", "u", PINE.encode(), "a.pine")
                raise RuntimeError
        with common.DownloadStore(self.root) as store:
            self.assertEqual(store.finished("github"), {"k"})

    def test_failure_keeps_archived_file_and_errors_are_retried(self) -> None:
        with common.DownloadStore(self.root) as store:
            path = store.save("k", "github", "u", PINE.encode(), "a.pine")
            store.fail("k", "github", "u", 404)
            store.fail("gone", "github", "u", 404)
            store.fail("busy", "github", "u", 503)
            self.assertTrue((self.root / path).is_file())
            self.assertEqual(store.finished("github"), {"k", "gone"})

    def test_reclassified_file_moves(self) -> None:
        with common.DownloadStore(self.root) as store:
            old = store.save("k", "github", "u", PINE.encode(), "a.pine")
            new = store.save("k", "github", "u", b'//@version=5\nstrategy("RSI")\n', "a.pine")
            self.assertFalse((self.root / old).exists())
            self.assertTrue((self.root / new).is_file())

    def test_pine_only_skips_other_languages(self) -> None:
        with common.DownloadStore(self.root) as store:
            self.assertIsNone(store.save("g", "github_gist", "u", b"import os\n", "", pine_only=True))
            self.assertEqual(store.finished("github_gist"), {"g"})

    def test_excluded_owners_never_enter_the_archive(self) -> None:
        with common.DownloadStore(self.root) as store:
            for owner in common.EXCLUDED_OWNERS:
                self.assertIsNone(store.save("k", "github", "u", PINE.encode(), "a.pine", folders=(owner.upper(), "r")))
            self.assertEqual(store.conn.execute("SELECT COUNT(*) FROM downloads").fetchone(), (0,))
        self.assertFalse((self.root / "scripts").exists())
        conn = git_collector.init_db(self.root / "git.sqlite")
        try:
            for owner in ("Yildizmurat", "someone"):
                git_collector.upsert_repo(conn, "github", f"{owner}/r", None, "main", 0, "u")
                git_collector.upsert_pine_file(conn, "github", f"{owner}/r", "a.pine", f"u/{owner}", "main", None, 0, 1)
            for table in ("repos", "pine_files"):
                self.assertEqual(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone(), (1,))
        finally:
            conn.close()

    def test_undeclared_versions_are_detected(self) -> None:
        body = 'indicator("Same")\nplot(ta.sma(close, 20))\nplot(ta.ema(close, 50))\nplot(ta.rma(close, 9))\n'
        files = {
            "github:o/r:a.pine": ('//@version=6\nindicator("A")\nplot(open)\n', "v6"),
            "github:o/r:b.pine": ("plot(ta.sma(close, 9))\n", "v6"),
            "github:o/lone:b.pine": ("plot(ta.sma(close, 9))\n", "v5"),
            "github:x/tagged:s.pine": ("//@version=6\n" + body, "v6"),
            "gists:copy": (body, "v6"),
            "tv:old": ('study("Old")\nplot(sma(close, 9))\n', "v1"),
            "github:o/r:empty.pine": ("", "unknown"),
            "github:o/r:other.pine": ("i32 main() {\n    x := 1;\n}\n", "unknown"),
        }
        with common.DownloadStore(self.root) as store:
            for key, (code, _) in files.items():
                store.save(key, key.split(":")[0], "u", code.encode(), "a.pine")
            rows = store.conn.execute("SELECT item_key, local_path, script_type, pine_version FROM downloads").fetchall()
        scripts = versions.read_batch(self.root, rows)
        found = {script.key: script.recorded for script in scripts}
        found.update({key: version for key, (version, _) in versions.detect(scripts).items()})
        self.assertEqual(found, {key: version for key, (_, version) in files.items()})

    def test_catalog_lists_get_the_pine_version(self) -> None:
        gist = "https://gist.github.com/O/1"
        lists = {
            f"{common.TRADINGVIEW_CATALOG}/open_source_scripts.csv": "id,title\nabc,\"One, two\"\ngone,Three\n",
            f"{common.GIT_CATALOG}/github_gitlab_pine_files.csv": (
                "platform,repo_full_name,file_path\ngithub,O/R,Dir/A.pine\ngithub,O/R,dir/a.pine\n"
            ),
            f"{common.OTHER_CATALOG}/other_sources_pine_catalog.csv": f"source,url\ngithub_gist,{gist}\ndevto,u\n",
        }
        for name, content in lists.items():
            path = self.root / name
            path.parent.mkdir(parents=True)
            path.write_text(content, encoding="utf-8", newline="")
        with common.DownloadStore(self.root) as store:
            store.save("tv:abc", "tradingview", "u", b'//@version=5\nindicator("One")\n', "One")
            store.save("github:o/r:Dir/A.pine", "github", "u", b'//@version=4\nstudy("A")\n', "A.pine")
            store.save(f"gists:{gist.lower()}", "github_gist", "u", b'study("G")\n', "G")
        # The second run must update the column, not add another one.
        for _ in range(2):
            index.build_index(self.root)
        found = []
        for name, content in lists.items():
            with (self.root / name).open(encoding="utf-8", newline="") as handle:
                rows = list(csv.reader(handle))
            self.assertEqual([row[:-1] for row in rows], list(csv.reader(content.splitlines())))
            found.append([row[-1] for row in rows])
        self.assertEqual(found, [["pine_version", "v5", ""], ["pine_version", "v4", ""], ["pine_version", "v1", ""]])


class NetworkTests(unittest.IsolatedAsyncioTestCase):
    """Exercise the downloaders against a fake server."""

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.args = argparse.Namespace(root=self.root, retry_missing=False, limit=0, concurrency=4, tv_interval=0.1)

    def client(self, handler) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(handler))

    def git_catalog(self, count: int) -> None:
        path = self.root / common.GIT_CATALOG / "git_pine_catalog.sqlite"
        path.parent.mkdir(parents=True)
        conn = git_collector.init_db(path)
        for number in range(count):
            web, raw = git_collector.build_github_urls("o/r", "main", f"d/s{number}.pine")
            git_collector.upsert_pine_file(conn, "github", "o/r", f"d/s{number}.pine", web, "main", raw, 1, 9)
        conn.commit()
        conn.close()

    async def test_fetch_reports_the_final_status(self) -> None:
        async with self.client(lambda request: httpx.Response(429, headers={"Retry-After": "500"})) as client:
            status, response, _ = await common.fetch(client, "https://x.test/")
        self.assertEqual((status, response), (429, None))

    async def test_github_zip_with_single_file_fallback(self) -> None:
        self.git_catalog(11)
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            for number in range(10):
                archive.writestr(f"r-main/d/s{number}.pine", PINE)

        def handler(request: httpx.Request) -> httpx.Response:
            if request.url.host == "codeload.github.com":
                return httpx.Response(200, content=buffer.getvalue())
            self.assertEqual(request.url.path, "/o/r/main/d/s10.pine")
            return httpx.Response(200, text=PINE)

        with common.DownloadStore(self.root) as store:
            async with self.client(handler) as client:
                await downloader.download_github(client, store, self.args)
            self.assertEqual(len(store.finished("github")), 11)
        self.assertEqual(len(list((self.root / "scripts").rglob("*.pine"))), 11)

    async def tradingview(self, handler) -> common.DownloadStore:
        path = self.root / common.TRADINGVIEW_CATALOG / "catalog.sqlite"
        path.parent.mkdir(parents=True)
        conn = sqlite3.connect(path)
        conn.execute("CREATE TABLE scripts (id, url, title, script_type, access_code, likes)")
        conn.execute("INSERT INTO scripts VALUES ('Ab1', 'https://tv.test/script/Ab1/', 'RSI', 'indicator', 1, 5)")
        conn.execute("INSERT INTO scripts VALUES ('Cd2', 'https://tv.test/script/Cd2/', 'X', 'indicator', 2, 9)")
        conn.commit()
        conn.close()
        store = common.DownloadStore(self.root)
        self.addCleanup(store.conn.close)
        async with self.client(handler) as client:
            await downloader.download_tradingview(client, store, self.args)
        return store

    async def test_tradingview_downloads_open_source_only(self) -> None:
        def handler(request: httpx.Request) -> httpx.Response:
            self.assertNotIn("Cd2", str(request.url))
            if request.url.host == "tv.test":
                return httpx.Response(200, text='{"id":"PUB;abc123"}')
            return httpx.Response(200, json={"source": PINE})

        store = await self.tradingview(handler)
        path = store.conn.execute("SELECT local_path FROM downloads").fetchone()[0]
        self.assertEqual(path, "scripts/tradingview/indicators/oscillators_momentum/r/RSI_Ab1.pine")

    async def test_tradingview_stops_when_blocked(self) -> None:
        store = await self.tradingview(lambda request: httpx.Response(403))
        self.assertEqual(store.conn.execute("SELECT COUNT(*) FROM downloads").fetchone()[0], 0)

    async def test_temporary_scan_failure_keeps_repository_queued(self) -> None:
        conn = git_collector.init_db(self.root / "git.sqlite")
        self.addCleanup(conn.close)
        for name in ("a/busy", "a/gone"):
            git_collector.upsert_repo(conn, "github", name, "1", "main", 1, "u")

        def handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(401 if "busy" in request.url.path else 404)

        async with self.client(handler) as client:
            await git_collector.run_github_tree_scan(client, conn, 10, 2, False)
        self.assertEqual(
            dict(conn.execute("SELECT full_name, scanned FROM repos").fetchall()), {"a/busy": 0, "a/gone": 1}
        )


class ParserTests(unittest.TestCase):
    def test_luxalgo_page(self) -> None:
        page = (
            '<script id="__NEXT_DATA__" type="application/json">'
            '{"props":{"pageProps":{"indicator":{"title":"T"},"pineScriptCode":"code"}}}</script>'
        )
        self.assertEqual(luxalgo.parse_script_page(page, "slug"), ("T", "code"))
        self.assertEqual(luxalgo.parse_script_page("<html>", "slug"), ("slug", ""))

    def test_blog_code_keeps_comparisons(self) -> None:
        page = '<pre class="x"><span>//@version=5</span><br>indicator("Demo script")<br/>plot(close &lt; open ? 1 : 0)</pre>'
        self.assertEqual(
            blogs.extract_scripts(page), ['//@version=5\nindicator("Demo script")\nplot(close < open ? 1 : 0)']
        )

    def test_repository_names(self) -> None:
        for value in ("o/r", "https://github.com/o/r", "https://github.com/o/r.git", "https://github.com/o/r/tree/x"):
            self.assertEqual(repositories.parse_repository(value), "o/r")
        with self.assertRaises(argparse.ArgumentTypeError):
            repositories.parse_repository("https://example.com/")
        with self.assertRaises(argparse.ArgumentTypeError):
            repositories.parse_repository("https://github.com/YildizMurat/any")

    def test_site_list_rejects_unknown_sites(self) -> None:
        self.assertEqual(downloader.site_list("github, gitlab"), ["github", "gitlab"])
        with self.assertRaises(argparse.ArgumentTypeError):
            downloader.site_list("nope")


if __name__ == "__main__":
    unittest.main()
