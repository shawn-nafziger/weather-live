"""Offline tests of the frost-dates pages (almanac/frost.py, Dec 1, 2026). Uses the real history/ files."""
import re, shutil, sys, tempfile, unittest
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "almanac"))
import build as a  # noqa: E402
import frost  # noqa: E402

TODAY = date(2026, 12, 1)


def fd_for(slug):
    h = a.load(slug)
    return frost.build_frost(a.build(slug, h=h), h, today=TODAY)


class TestNumbers(unittest.TestCase):
    def test_typical_dates_split_the_years_in_half(self):
        fd = fd_for("chicago")
        last = [frost.doy_spring(v) for y, v in fd["spring"].items() if 1991 <= y <= 2020 and v]
        k = frost.doy_spring(fd["last_typ"])
        self.assertGreaterEqual(sum(v <= k for v in last) / fd["sp_n"], 0.5)
        self.assertLess(sum(v < k for v in last) / fd["sp_n"], 0.5)

    def test_a_frost_is_31_or_colder(self):
        fd = fd_for("chicago")
        h = a.load("chicago")
        for y in (2000, 2010, 2020):
            d = fd["spring"][y]
            self.assertLessEqual(h.loc[h["D"].dt.date == d, "Lo"].iloc[0], 31)
            later = h[(h["Y"] == y) & (h["D"].dt.date > d) & (h["M"] <= 6)]
            self.assertTrue((later["Lo"] > 31).all())

    def test_first_frost_in_january_counts_for_the_fall_before(self):
        fd = fd_for("houston")
        self.assertTrue(any(v is not None and v.month in (1, 2) for v in fd["fall"].values()))

    def test_places_that_rarely_freeze_get_no_page(self):
        with self.assertRaises(frost.FrostError):
            fd_for("phoenix")

    def test_words_match_the_numbers(self):
        for s in ("chicago", "seattle", "houston", "denver"):
            fd = fd_for(s)
            t = fd["text"]
            self.assertIn(frost.md(fd["last_typ"]), t["h1"])
            self.assertIn(frost.md(fd["first_typ"]), t["dek"])
            ch = fd["change"]
            if ch:   # Shawn's three luck phrases (Dec 2, 2026)
                phrase = {"signal": "a change too big to be luck", "edge": "almost too big to be luck",
                          "noise": "could still be luck"}[ch["class"]]
                self.assertIn(phrase, t["p_change"])
            self.assertLessEqual(len(fd["title"]) + len(frost.SUFFIX), frost.TITLE_MAX)
            self.assertLessEqual(len(fd["description"]), 160)

    def test_plain_words_only_in_the_story_text(self):
        t = fd_for("chicago")["text"]
        text = " ".join(t.values())
        for word in ("percentile", "signal", "noise", "95%", "regression", "trend line", "ThreadEx", "RCC-ACIS"):
            self.assertNotIn(word, text)


class TestPage(unittest.TestCase):
    def test_page_tabs_and_sitemap(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            sys.argv = ["build.py", "chicago", "--out", str(tmp)]
            self.assertEqual(a.main(), 0)
            page = (tmp / "almanac" / "chicago" / "frost-dates" / "index.html").read_text(encoding="utf-8")
            self.assertNotIn("{{", page)
            self.assertEqual(page.count("<h1>"), 1)
            for cid in ("last-spring-frost", "first-fall-frost", "frost-free-season"):
                self.assertIn(f'id="{cid}"', page)
            self.assertIn('<title>Chicago Last and First Frost Dates · Tall Order Digital</title>', page)
            self.assertIn('href="https://tallorderdigital.com/weather/almanac/chicago/frost-dates/"', page)
            self.assertIn(f'"datePublished":"{a.published("frost-dates")}"', page)
            for sub in ("", "records/", "every-day/"):
                other = (tmp / "almanac" / "chicago" / sub / "index.html").read_text(encoding="utf-8")
                self.assertRegex(other, r'href="(\.\./)?frost-dates/"', sub)
            # every chart's numbers are also a table in the HTML
            self.assertEqual(len(re.findall(r"<details><summary>Show the data as a table", page)), 3)
        finally:
            shutil.rmtree(tmp)


if __name__ == "__main__":
    unittest.main()
