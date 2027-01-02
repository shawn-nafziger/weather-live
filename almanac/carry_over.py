"""
Keep the Almanac steady between builds (Nov 10, 2026). Run by the daily workflow after build.py, before the
pages are handed to the main site:

    python almanac/carry_over.py site/almanac prev

site/almanac is today's build; prev is the last published build (the almanac-build branch), if there is one.

- A place whose checks fail today (build.py skips it rather than publish a wrong sentence) keeps its last good
  page, and its sitemap entry keeps that page's date. Search engines never see a page flicker to "not found",
  and the "Nearby" links on other pages keep working. Its page says which day its numbers are through.
- If today's build has far fewer pages than the last one (under 90%), something is wrong with the run, not the
  weather: this stops with an error, nothing is handed over, and the site keeps yesterday's Almanac.
- A place no longer in config/almanac_cities.json is not carried over (its page is retired on purpose).
- Branch pages under each place (records/, Nov 12, 2026; every-day/, Nov 16, 2026) follow the same rules on their own: a records page that
  fails today's checks keeps its last good version even when the place's overview built, and the 90% guard counts
  each kind of page separately.
"""
import re
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from build import CITIES  # noqa: E402

MIN_SHARE = 0.9
SUBPAGES = ("records", "every-day", "frost-dates", "rainfall")   # branch pages under each place: <place>/<sub>/index.html


FORECAST = re.compile(r'<section class="forecast".*?</section>', re.S)


def _drop_forecast(page):
    """A carried-over page keeps its numbers (dated) but not its forecast, which would be out of date (Nov 21, 2026)."""
    if page.exists():
        page.write_text(FORECAST.sub("", page.read_text(encoding="utf-8")), encoding="utf-8")


def places(d):
    return {p.parent.name for p in d.glob("*/index.html")} if d.is_dir() else set()


def subpages(d, sub):
    return {p.parent.parent.name for p in d.glob(f"*/{sub}/index.html")} if d.is_dir() else set()


def _sitemap_entries(prev, urls):
    old_map = prev / "sitemap.xml"
    old = old_map.read_text(encoding="utf-8") if old_map.exists() else ""
    return [m.group(0) for u in urls for m in [re.search(rf"  <url><loc>[^<]*/{re.escape(u)}</loc>.*?</url>", old)] if m]


def carry_over(new, prev, cities=None):
    """Copy pages missing from today's build back from the previous one. Returns the slugs carried over
    (a branch page carried alone shows as "<place>/<sub>")."""
    cities = CITIES if cities is None else cities
    built, before = places(new), places(prev)
    if before and len(built) < MIN_SHARE * len(before):
        raise SystemExit(f"Only {len(built)} Almanac pages built, against {len(before)} last time. "
                         "Not publishing; the site keeps the last good Almanac.")
    for sub in SUBPAGES:
        b_sub, p_sub = subpages(new, sub), subpages(prev, sub)
        if p_sub and len(b_sub) < MIN_SHARE * len(p_sub):
            raise SystemExit(f"Only {len(b_sub)} Almanac {sub} pages built, against {len(p_sub)} last time. "
                             "Not publishing; the site keeps the last good Almanac.")
    kept = sorted(s for s in before - built if s in cities)
    urls = []
    for slug in kept:
        shutil.copytree(prev / slug, new / slug)
        _drop_forecast(new / slug / "index.html")
        urls.append(f"{slug}/")
        urls += [f"{slug}/{sub}/" for sub in SUBPAGES if (prev / slug / sub / "index.html").exists()]
    for sub in SUBPAGES:
        for slug in sorted(subpages(prev, sub) - subpages(new, sub)):
            if slug in cities and slug not in kept and (new / slug / "index.html").exists():
                shutil.copytree(prev / slug / sub, new / slug / sub)
                kept.append(f"{slug}/{sub}")
                urls.append(f"{slug}/{sub}/")
    entries = _sitemap_entries(prev, urls)
    new_map = new / "sitemap.xml"
    if entries and new_map.exists():
        text = new_map.read_text(encoding="utf-8").replace("</urlset>", "\n".join(entries) + "\n</urlset>", 1)
        new_map.write_text(text, encoding="utf-8")
    return kept


def main():
    new, prev = Path(sys.argv[1]), Path(sys.argv[2])
    if not (new / "index.html").exists():
        raise SystemExit(f"No Almanac build in {new}.")
    kept = carry_over(new, prev)
    for s in kept:
        slug, _, sub = s.partition("/")
        what = f"{sub} page" if sub else "page"
        print(f"{CITIES[slug]['name']:<14} KEPT  today's checks didn't pass; last good {what} kept")
    print(f"{len(places(new))} Almanac pages ready ({len(kept)} kept from the last build).")


if __name__ == "__main__":
    main()
