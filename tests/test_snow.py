"""Offline tests of the snowfall pages (almanac/snow.py, Dec 3, 2026). Uses the real history/ files."""
import re, shutil, sys, tempfile, unittest
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "almanac"))
import build as a  # noqa: E402
import snow  # noqa: E402

TODAY = date(2026, 12, 3)
_cache = {}


def sd_for(slug):
    if slug not in _cache:
        h = a.load(slug)
        _cache[slug] = snow.build_snow(a.build(slug, h=h), h, today=TODAY)
    return _cache[slug]


class TestNumbers(unittest.TestCase):
    def test_averages_match_noaa_normals(self):
        # NOAA 1991-2020 normals (NCEI, via currentresults.com): our averages from the counted winters stay close
        for slug, noaa in (("buffalo", 95.4), ("boston", 49.2), ("indianapolis", 25.5), ("minneapolis", 51.2),
                           ("salt-lake-city", 51.9), ("chicago", 38.8)):
            self.assertLess(abs(sd_for(slug)["avg"] - noaa), 1.5, slug)

    def test_first_snow_records_match_the_weather_service(self):
        # NWS Chicago: latest first measurable snow Dec 28, 2021; normal first snow Nov 18
        sd = sd_for("chicago")
        self.assertEqual(sd["latest"][1], date(2021, 12, 28))
        self.assertLessEqual(abs((sd["first_typ"] - date(2001, 11, 18)).days), 3)
        # weather.com, Nov 30, 2026: Minneapolis's latest first snow was Dec 3, 1928
        self.assertEqual(sd_for("minneapolis")["latest"][1], date(1928, 12, 3))

    def test_a_gap_doesnt_make_a_late_first_snow(self):
        # Chicago's record is missing the 1995-97 winters; they must not show up as late first snows
        sd = sd_for("chicago")
        for s in (1995, 1996, 1997):
            self.assertNotIn(s, sd["totals"])
        # 1995's first snow (Nov 11) came before the gap began, so it counts; the gap winters' don't
        self.assertEqual(sd["firsts"][1995], date(1995, 11, 11))
        for s in (1996, 1997):
            self.assertNotIn(s, sd["firsts"])

    def test_missing_snow_recorded_as_zero_is_left_out(self):
        sd = sd_for("syracuse")
        for s in (1922, 1923):
            self.assertEqual(sd["left_out"].get(s), "snow looks missing")
        self.assertGreater(sd["least"][1], 20)

    def test_who_gets_a_page(self):
        for slug, why in (("denver", "winters measured"), ("nashville", "averages")):
            with self.assertRaises(snow.SnowError) as e:
                sd_for(slug)
            self.assertIn(why, str(e.exception))

    def test_words(self):
        for slug in ("chicago", "buffalo", "anchorage", "boston"):
            sd = sd_for(slug)
            t = sd["text"]
            self.assertTrue(t["h1"].startswith(f"{snow.possessive(sd['city']['name'])} average snowfall"))
            self.assertIn("Average Snowfall", sd["title"])
            self.assertLessEqual(len(sd["title"]) + len(snow.SUFFIX), snow.TITLE_MAX)
            self.assertLessEqual(len(sd["description"]), 160)
            text = " ".join(t.values())
            for word in ("percentile", "signal", "noise", "trend", "luck", "RCC-ACIS", "ThreadEx"):
                self.assertNotIn(word, text, slug)


class TestPage(unittest.TestCase):
    def test_page_tabs_and_tables(self):
        tmp = Path(tempfile.mkdtemp())
        try:
            sys.argv = ["build.py", "chicago", "--out", str(tmp)]
            self.assertEqual(a.main(), 0)
            page = (tmp / "almanac" / "chicago" / "snowfall" / "index.html").read_text(encoding="utf-8")
            self.assertNotIn("{{", page)
            self.assertEqual(page.count("<h1>"), 1)
            for cid in ("snow-every-winter", "snow-by-month", "first-snow"):
                self.assertIn(f'id="{cid}"', page)
            self.assertIn("<title>Chicago Average Snowfall and First Snow · Tall Order Digital</title>", page)
            self.assertIn('href="https://tallorderdigital.com/weather/almanac/chicago/snowfall/"', page)
            self.assertIn(f'"datePublished":"{a.published("snowfall")}"', page)
            self.assertEqual(len(re.findall(r"<details><summary>Show the data as a table", page)), 3)
            for sub in ("", "records/", "every-day/", "frost-dates/"):
                other = (tmp / "almanac" / "chicago" / sub / "index.html").read_text(encoding="utf-8")
                self.assertRegex(other, r'href="(\.\./)?snowfall/"', sub)
        finally:
            shutil.rmtree(tmp)


if __name__ == "__main__":
    unittest.main()
