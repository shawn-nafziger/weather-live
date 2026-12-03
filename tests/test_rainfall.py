"""Offline tests of the Almanac's rainfall pages (almanac/rainfall.py, Dec 3, 2026). No network; uses the real
history/ files.

    python -m unittest tests.test_rainfall
"""
import html, json, re, shutil, sys, tempfile, unittest
from datetime import date
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "almanac"))
import build as a  # noqa: E402
import rainfall as rf  # noqa: E402
import history_store as store  # noqa: E402

REAL_HISTORY = REPO / "history"
TODAY = date(2026, 12, 3)


def real(slug):
    return store.read_rows(REAL_HISTORY, slug)


def visible_text(page):
    t = re.sub(r"<(script|style)\b.*?</\1>", " ", page, flags=re.S)
    t = re.sub(r"<svg\b.*?</svg>", " ", t, flags=re.S)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", t)))


def cut(rows, last):
    """The record as it stood on an earlier day (rows through `last`)."""
    return [r for r in rows if r["Date"] <= last]


class Test(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.hist = self.tmp / "history"
        self.hist.mkdir()
        self.out = self.tmp / "site"
        a.HISTORY_DIR = self.hist

    def tearDown(self):
        a.HISTORY_DIR = REAL_HISTORY
        shutil.rmtree(self.tmp)

    def one(self, slug, rows=None):
        if rows is not None:
            store.write_rows(self.hist, slug, rows)
        h = a.load(slug, None)
        d = a.build(slug, h=h)
        return d, h, rf.build_rain(d, h, today=TODAY)

    def test_totals_recounted_by_hand(self):
        store.write_rows(self.hist, "chicago", real("chicago"))
        d, h, rn = self.one("chicago")
        df = pd.DataFrame(real("chicago"))
        asof = rn["asof"]
        ytd = pd.to_numeric(df[(df["Date"] >= asof[:4] + "-01-01") & (df["Date"] <= asof)]["PrecipIn"], errors="coerce").sum()
        self.assertAlmostEqual(rn["yr"]["total"], round(float(ytd), 2), places=2)
        # a full year, summed from its days, matches the every-year chart
        y08 = pd.to_numeric(df[df["Date"].str.startswith("2008")]["PrecipIn"], errors="coerce").sum()
        self.assertAlmostEqual(rn["yr"]["full"][2008], round(float(y08), 2), places=2)
        self.assertEqual(rn["yr"]["wettest"][0][0], 2008)
        # the overview page and the rainfall page agree on the year so far and the typical year
        self.assertAlmostEqual(d["season"]["ytd_pr"], rn["yr"]["total"], places=2)
        self.assertAlmostEqual(d["season"]["norm_ytd_pr"], rn["yr"]["typ"], places=2)
        self.assertAlmostEqual(d["rain"]["normal"], rn["yr"]["normal"], places=2)

    def test_usual_follows_the_fifths_rule(self):
        self.assertEqual(rf.level(50, 36, 30, 43), "more")
        self.assertEqual(rf.level(25, 36, 30, 43), "less")
        self.assertEqual(rf.level(37, 36, 30, 43), "about")        # within 5% of the average
        self.assertEqual(rf.level(40, 36, 30, 43), "little-more")
        self.assertEqual(rf.level(32, 36, 30, 43), "little-less")

    def test_sentences_match_the_numbers(self):
        store.write_rows(self.hist, "chicago", real("chicago"))
        _, _, rn = self.one("chicago")
        t, yr = rn["text"], rn["yr"]
        self.assertIn(rf.LEVEL_WORDS[yr["level"]], t["h1"])
        self.assertIn(rf.inches(yr["total"]), t["lede"])
        self.assertIn(f"{yr['rank']['word']} of {yr['rank']['n']}", t["p_now"])
        self.assertTrue(t["h2_now"].endswith("?") and t["h2_all"].endswith("?") and t["h2_days"].endswith("?"))
        self.assertIsNone(rn["se"])        # Chicago counts the calendar year only
        self.assertEqual(rn["title"], "Chicago Rainfall Totals and Averages")
        self.assertTrue(120 <= len(rn["description"]) <= 160, rn["description"])

    def test_early_in_the_year_nothing_is_ranked(self):
        rows = cut(real("chicago"), "2026-01-12")
        store.write_rows(self.hist, "chicago", rows)
        h = a.load("chicago", None)
        stale, a.STALE_DAYS = a.STALE_DAYS, 10 ** 6   # the overview refuses an old record; this test needs one
        try:
            d = a.build("chicago", h=h)
        finally:
            a.STALE_DAYS = stale
        rn = rf.build_rain(d, h, today=date(2026, 1, 13))
        self.assertIsNone(rn["yr"]["rank"])
        self.assertIn("in a typical year", rn["text"]["h1"])
        self.assertIn("just started", rn["text"]["dek"])

    def test_west_coast_gets_the_rain_season_too(self):
        store.write_rows(self.hist, "los-angeles", real("los-angeles"))
        _, _, rn = self.one("los-angeles")
        se = rn["se"]
        self.assertIsNotNone(se)
        self.assertEqual(se["start"], date(2026, 10, 1))
        df = pd.DataFrame(real("los-angeles"))
        tot = pd.to_numeric(df[(df["Date"] >= "2026-10-01") & (df["Date"] <= rn["asof"])]["PrecipIn"], errors="coerce").sum()
        self.assertAlmostEqual(se["total"], round(float(tot), 2), places=2)
        # a season runs Oct 1 to Sep 30: 1997-98 summed from its days
        s97 = pd.to_numeric(df[(df["Date"] >= "1997-10-01") & (df["Date"] <= "1998-09-30")]["PrecipIn"], errors="coerce").sum()
        self.assertAlmostEqual(se["full"][1997], round(float(s97), 2), places=2)
        self.assertIn("since October 1", rn["text"]["why"] + rn["text"]["p_now_s"].replace("From October 1", "since October 1"))

    def test_pages_are_built_linked_and_readable_without_scripts(self):
        for s in ("chicago", "milwaukee", "rockford", "los-angeles", "long-beach", "new-york", "new-york-jfk"):
            store.write_rows(self.hist, s, real(s))
        sys.argv = ["build.py", "--all", "--out", str(self.out)]
        self.assertEqual(a.main(), 0)
        alm = self.out / "almanac"
        for s in ("chicago", "milwaukee", "rockford", "los-angeles", "new-york"):
            page = (alm / s / "rainfall" / "index.html").read_text(encoding="utf-8")
            self.assertNotIn("{{", page)
            self.assertEqual(page.count("<h1"), 1)
            self.assertNotIn("noindex", page)
            self.assertIn(f'<link rel="canonical" href="{a.ALMANAC}{s}/rainfall/">', page)
            ld = json.loads(re.search(r'<script type="application/ld\+json">(.*?)</script>', page, re.S).group(1))
            types = {n["@type"] for n in ld["@graph"]}
            self.assertTrue({"WebPage", "Dataset", "Place", "BreadcrumbList"} <= types, s)
            self.assertEqual(next(n for n in ld["@graph"] if n["@type"] == "WebPage")["datePublished"], a.published("rainfall"))
            title = re.search(r"<title>(.*?)</title>", page).group(1)
            self.assertLessEqual(len(html.unescape(title)), 62, title)
            desc = html.unescape(re.search(r'<meta name="description" content="([^"]*)"', page).group(1))
            self.assertTrue(120 <= len(desc) <= 160, desc)
            # every chart has its fixed id, and its finding, its table and the wettest tables are in the HTML
            for fid in ("rain-so-far", "rain-by-month", "rain-every-year"):
                self.assertIn(f'<figure id="{fid}"', page)
            text = visible_text(page)
            self.assertIn("so far this year", text)
            self.assertIn("Wettest days in", text)
            self.assertIn("Show the data as a table", text)
            # tabs and links
            for target in ("../", "../records/", "../../"):
                self.assertIn(f'href="{target}"', page)
            ov = (alm / s / "index.html").read_text(encoding="utf-8")
            self.assertIn('href="rainfall/"', ov)
            self.assertIn('href="../rainfall/"', (alm / s / "records" / "index.html").read_text(encoding="utf-8"))
            self.assertIn(f"<loc>{a.ALMANAC}{s}/rainfall/</loc>", (alm / "sitemap.xml").read_text())
        # the season switch only on the West Coast, and the season view starts hidden (calendar year without scripts)
        la = (alm / "los-angeles" / "rainfall" / "index.html").read_text(encoding="utf-8")
        self.assertIn('class="view-switch"', la)
        self.assertIn('<div class="view" data-view="season" hidden>', la)
        self.assertIn('<figure id="rain-so-far-season"', la)
        chi = (alm / "chicago" / "rainfall" / "index.html").read_text(encoding="utf-8")
        self.assertNotIn('class="view-switch"', chi)
        # nearby links point only at rainfall pages that were built
        for target in re.findall(r'href="\.\./\.\./([^/]+)/rainfall/"', chi):
            self.assertTrue((alm / target / "rainfall" / "index.html").exists(), target)
        # a second station gets no rainfall page
        self.assertFalse((alm / "new-york-jfk" / "rainfall").exists())

    def test_neighbors_pages_differ(self):
        # A rainfall page should be mostly its own place's numbers (seo-standards §6): two neighbors share well under
        # half of their readable text, in 5-word runs. Built with a few more neighbors, so the "nearby" lists are as
        # full as in a real run.
        for s in ("chicago", "rockford", "milwaukee", "madison", "south-bend", "peoria"):
            store.write_rows(self.hist, s, real(s))
        sys.argv = ["build.py", "--all", "--out", str(self.out)]
        self.assertEqual(a.main(), 0)

        def runs(s):
            w = visible_text((self.out / "almanac" / s / "rainfall" / "index.html").read_text(encoding="utf-8")).split()
            return {tuple(w[i:i + 5]) for i in range(len(w) - 4)}
        A, B = runs("chicago"), runs("rockford")
        self.assertLess(len(A & B) / len(A), 0.4)

    def test_carry_over_keeps_rainfall_pages(self):
        import carry_over as co
        self.assertIn("rainfall", co.SUBPAGES)


if __name__ == "__main__":
    unittest.main()
