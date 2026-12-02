"""
frost.py: each place's frost-dates page, weather/almanac/<place>/frost-dates/ (Dec 1, 2026).

What it answers, in a reader's words: "When is the last frost date in <city>?" and "When is the first frost?"
Built from the same official record as the place's other pages (NOAA via RCC-ACIS), right after its overview.

Decisions (Shawn, Dec 1, 2026; plan in the "Weather intelligence" Project doc almanac-branch-pages-proposal.md):
  * A frost is a night whose official low is 31 °F or colder. In whole degrees that matches NOAA's published
    1991-2020 freeze dates within a few days (32 °F runs about 3 days early; see weather-intelligence
    knowledge/findings/2026-11-09_first-freeze-running-late.md). The page says so, and says real frost can form on
    plants a few degrees warmer on clear, calm nights.
  * A page only where it freezes in at least half of springs (1991-2020), with at least 25 of those springs counted.
  * Any claim about change uses the last 40 years only: many records moved from a downtown rooftop to a colder
    airport, which can make the full record show a shorter frost-free season that isn't real (Chicago does).
  * Written to docs/plain-language-standard.md (tallorderdigital-site): finding in the headline, question headings
    answered in their first sentence, no analysis terms in the text or chart titles.

Every sentence is chosen from the place's numbers and checked (FrostError if a check fails: the page isn't
written that day, and carry_over.py keeps the last good one).
"""
import html
import math
from datetime import date, timedelta

import numpy as np

FREEZE_F = 31             # a frost: the night's low at or below this, °F
MIN_NORMAL_YEARS = 25     # springs counted in 1991-2020 for a page
MIN_FREEZE_SHARE = 0.5    # it must freeze in at least half of those springs
MAX_MISSING_PER_MONTH = 9 # methods: a month counts with no more than 9 missing days
CHANGE_FROM = 1986        # the last 40 years (overview pages use the same window for their period check)
MIN_CHANGE_YEARS = 30     # years with both frosts in the window, for a change claim
SUFFIX = " · Tall Order Digital"
TITLE_MAX = 62
SEASON_START = (7, 1)     # a fall season runs July 1 to June 30, so a first frost in January still counts
STORY_FIRST_FREEZE = ("Fall's first freeze is running late", "weather/first-freeze-running-late/")


class FrostError(Exception):
    pass


# ------------------------------------------------------------------ dates and words
def doy_spring(d):
    """Day of the year for a spring date (Jan 1 = 0), in a fixed non-leap year so years compare."""
    return (date(2001, d.month, min(d.day, 28 if d.month == 2 else d.day)) - date(2001, 1, 1)).days


def doy_fall(d):
    """Days after July 1 for a fall/winter date (July 1 = 0), in a fixed year."""
    base = date(2001, 7, 1)
    y = 2001 if d.month >= 7 else 2002
    return (date(y, d.month, min(d.day, 28 if d.month == 2 else d.day)) - base).days


def spring_date(n):
    return date(2001, 1, 1) + timedelta(days=int(round(n)))


def fall_date(n):
    return date(2001, 7, 1) + timedelta(days=int(round(n)))


def md(d):
    return f"{d:%B} {d.day}"


def md_short(d):
    return f"{d:%b} {d.day}"


def possessive(name):
    return name + ("'" if name.endswith("s") else "'s")


def plural(n, one, many=None):
    return f"{n:,} {one if n == 1 else (many or one + 's')}"


def weeks_words(days):
    days = abs(int(round(days)))
    if days < 10:
        return plural(days, "day")
    w = days / 7
    half = round(w * 2) / 2
    if half == int(half):
        return f"about {int(half)} weeks" if half != 1 else "about a week"
    return f"about {int(half)}½ weeks"


# ------------------------------------------------------------------ the numbers
def _complete_months(h):
    """{(year, month): True} for months with no more than 9 missing lows."""
    lo = h.dropna(subset=["Lo"])
    counts = lo.groupby(["Y", "M"]).size()
    out = {}
    for (y, m), n in counts.items():
        dim = (date(y + (m == 12), m % 12 + 1, 1) - date(y, m, 1)).days
        out[(int(y), int(m))] = dim - n <= MAX_MISSING_PER_MONTH
    return out


def frost_years(h, today):
    """Per year: the last spring frost (Jan-Jun) and the first fall frost (from July 1, into the next spring if
    needed). None means the season was counted and had no frost; missing years aren't listed."""
    full = _complete_months(h)
    ok = lambda y, months: all(full.get((y, m), False) for m in months)  # noqa: E731
    fz = h[(h["Lo"] <= FREEZE_F)]
    spring, fall = {}, {}
    years = sorted(int(y) for y in h["Y"].unique())
    for y in years:
        # spring: Jan-Jun complete, and the season is over (a spring is final once June 30 has passed)
        if date(y, 6, 30) < today and ok(y, range(1, 7)):
            s = fz[(fz["Y"] == y) & (fz["M"] <= 6)]
            spring[y] = s["D"].max().date() if len(s) else None
        # fall: July 1 of y to June 30 of y+1; the first frost ends the search
        f = fz[((fz["Y"] == y) & (fz["M"] >= 7)) | ((fz["Y"] == y + 1) & (fz["M"] <= 6))]
        first = f["D"].min().date() if len(f) else None
        if first is not None:
            months_before = [(y, m) for m in range(7, 13)] + [(y + 1, m) for m in range(1, 7)]
            needed = [ym for ym in months_before if date(ym[0], ym[1], 1) <= first]
            if all(full.get(ym, False) for ym in needed):
                fall[y] = first
        elif date(y + 1, 6, 30) < today and ok(y, range(7, 13)) and ok(y + 1, range(1, 7)):
            fall[y] = None
    return spring, fall


def chance_dates(values, no_frost, kind):
    """Dates by which a share of years had their last spring frost (or their first fall frost).
    values: day numbers of years that froze; no_frost: years counted with no frost. Years with no spring frost
    count as earlier than any date (their last frost "came" before Jan 1); years with no fall frost as later
    than any date. Returns {0.1, 0.5, 0.9: day number or None (that share is reached only by no-frost years)}."""
    n = len(values) + no_frost
    out = {}
    if kind == "spring":   # share of years whose last frost had passed by the date
        seq = [-math.inf] * no_frost + sorted(values)
    else:                  # share of years whose first frost had come by the date
        seq = sorted(values) + [math.inf] * no_frost
    for q in (0.1, 0.5, 0.9):
        v = float(np.quantile(seq, q, method="inverted_cdf")) if n else math.inf
        out[q] = None if math.isinf(v) else v
    return out


def trend(xs, ys):
    """Straight-line trend with its 95% range (same method as the overview pages)."""
    from scipy import stats
    r = stats.linregress(xs, ys)
    half = stats.t.ppf(0.975, len(xs) - 2) * r.stderr
    b = r.slope
    cls = "signal" if abs(b) > half else ("edge" if abs(b) >= 0.8 * half else "noise")
    return {"slope": b, "lo": b - half, "hi": b + half, "class": cls, "n": len(xs),
            "first": int(min(xs)), "last": int(max(xs)), "total": b * (max(xs) - min(xs)),
            "intercept": r.intercept}


def has_frost_page(spring, cities=None):
    normal = {y: v for y, v in spring.items() if 1991 <= y <= 2020}
    if len(normal) < MIN_NORMAL_YEARS:
        return False, f"only {len(normal)} springs counted in 1991-2020 (needs {MIN_NORMAL_YEARS})"
    share = sum(v is not None for v in normal.values()) / len(normal)
    if share < MIN_FREEZE_SHARE:
        return False, f"freezes in only {share:.0%} of springs (needs half)"
    return True, ""


def build_frost(ov, h, today=None):
    """ov: the overview's data; h: the loaded record. Returns everything the page shows, or raises FrostError."""
    today = today or date.today()
    city = ov["city"]
    C, Cs = city["name"], possessive(city["name"])
    spring, fall = frost_years(h, today)
    ok, why = has_frost_page(spring)
    if not ok:
        raise FrostError(why)

    def normals(d, conv, kind):
        yrs = {y: v for y, v in d.items() if 1991 <= y <= 2020}
        vals = [conv(v) for v in yrs.values() if v is not None]
        none = sum(v is None for v in yrs.values())
        return chance_dates(vals, none, kind), len(yrs), none

    sp_q, sp_n, sp_none = normals(spring, doy_spring, "spring")
    fa_q, fa_n, fa_none = normals(fall, doy_fall, "fall")
    if sp_q[0.5] is None or fa_q[0.5] is None:
        raise FrostError("no typical frost date (too many years without one)")
    last_typ, first_typ = spring_date(sp_q[0.5]), fall_date(fa_q[0.5])
    safe = spring_date(sp_q[0.9]) if sp_q[0.9] is not None else None
    early_spring = spring_date(sp_q[0.1]) if sp_q[0.1] is not None else None
    early_fall = fall_date(fa_q[0.1]) if fa_q[0.1] is not None else None
    late_fall = fall_date(fa_q[0.9]) if fa_q[0.9] is not None else None
    season_typ = (date(2001, 7, 1) + timedelta(days=int(round(fa_q[0.5]))) - (date(2001, 1, 1) + timedelta(days=int(round(sp_q[0.5]))))).days

    # ---- change in the frost-free season, last 40 years ----
    span = [(y, doy_fall(fall[y]) + 181 - doy_spring(spring[y]))   # July 1 is day 181 of a non-leap year
            for y in range(CHANGE_FROM, today.year)
            if spring.get(y) is not None and fall.get(y) is not None]
    change = None
    if len(span) >= MIN_CHANGE_YEARS:
        t = trend([y for y, _ in span], [v for _, v in span])
        change = t | {"years": span}

    # ---- this year ----
    y = today.year
    this = {"spring": spring.get(y, "missing"), "fall": fall.get(y, "missing")}
    asof = date.fromisoformat(ov["asof"])
    fall_so_far = None
    if this["fall"] == "missing":
        fz = h[(h["Lo"] <= FREEZE_F) & (h["D"].dt.date >= date(y, 7, 1)) & (h["D"].dt.date <= asof)]
        if len(fz):
            this["fall"] = fz["D"].min().date()
        else:
            # not yet: how many counted falls had frozen by this date (same day count after July 1)
            k = doy_fall(asof)
            past = [v for yy, v in fall.items() if yy < y]
            n_froze = sum(1 for v in past if v is not None and doy_fall(v) <= k)
            fall_so_far = {"asof": asof, "froze_by_now": n_froze, "of": len(past)}
            this["fall"] = None

    # ---- words ----
    first_year = min(min(spring), min(fall))
    title = f"{C} Last and First Frost Dates"
    if len(title) + len(SUFFIX) > TITLE_MAX:
        title = f"{C} Frost Dates"
    h1 = f"{Cs} last spring frost usually comes around {md(last_typ)}"
    if safe is not None and safe != last_typ:
        dek = (f"The first fall frost usually comes around {md(first_typ)}. To be safe, gardeners can wait until "
               f"{md(safe)}: by then, 9 of 10 springs have had their last frost.")
    else:
        dek = f"The first fall frost usually comes around {md(first_typ)}."
    change_words, change_short = change_sentences(C, Cs, change)
    if change_short:
        dek += " " + change_short
    lede = (f"In a typical year, {Cs} last spring frost comes around {md(last_typ)} and its first fall frost "
            f"around {md(first_typ)}, leaving about {plural(season_typ, 'day')} in between without one.")
    why_care = ("That matters if you grow anything: a frost kills tender plants like tomatoes and peppers, so "
                "gardeners plant after the last frost and harvest before the first.")
    definition = (f"Here a frost means a night when the official thermometer fell to {FREEZE_F} degrees or colder. "
                  "On clear, calm nights, frost can also form on plants a few degrees above that. Low spots and the "
                  "countryside often get frost earlier in fall and later in spring than the airport does.")

    # spring section
    sp_counted = {k: v for k, v in spring.items()}
    sp_last = max(sp_counted)
    p_spring = (f"In half of springs from 1991 to 2020, {Cs} last frost came by {md(last_typ)}"
                + (f", and in 9 of 10 springs it came by {md(safe)}." if safe else ".")
                + (f" In an early year (1 spring in 10), the last frost was over by {md(early_spring)}." if early_spring else ""))
    if sp_none:
        p_spring += f" {plural(sp_none, 'spring')} of those {sp_n} had no frost at all."
    this_spring = this["spring"]
    if this_spring not in ("missing",):
        if this_spring is None:
            t_this_spring = f"This spring ({y}) had no frost at all."
        else:
            diff = doy_spring(this_spring) - sp_q[0.5]
            t_this_spring = (f"This year the last spring frost came on {md(this_spring)}, "
                             + (f"{weeks_words(diff)} {'later' if diff > 0 else 'earlier'} than usual." if abs(diff) >= 1
                                else "right on the usual date."))
        p_spring += " " + t_this_spring

    p_fall = (f"In half of falls from 1991 to 2020, {Cs} first frost had come by {md(first_typ)}"
              + (f". In 1 fall in 10 it came as early as {md(early_fall)}" if early_fall else "")
              + (f", and in 1 in 10 it held off until {md(late_fall)}." if late_fall else
                 ", and in some winters it never came at all."))
    if fa_none:
        p_fall += f" {plural(fa_none, 'winter')} of those {fa_n} had no frost at all."
    if this["fall"] not in ("missing", None):
        diff = doy_fall(this["fall"]) - fa_q[0.5]
        p_fall += (f" This year the first frost came on {md(this['fall'])}, "
                   + (f"{weeks_words(diff)} {'later' if diff > 0 else 'earlier'} than usual." if abs(diff) >= 1
                      else "right on the usual date."))
    elif fall_so_far:
        f = fall_so_far
        p_fall += (f" This year there hasn't been a frost yet, as of {md(f['asof'])}. In {f['froze_by_now']} of "
                   f"{f['of']} earlier falls, the first frost had come by this date.")

    h2_spring = f"When is the last frost in {C}?"
    h2_fall = f"When does the first fall frost come in {C}?"
    h2_change = f"Is {Cs} frost-free season getting longer?"
    t_spring = (f"{Cs} last spring frost, every year since {min(spring)}")
    t_fall = (f"{Cs} first fall frost, every year since {min(fall)}")
    t_change = change_title(C, Cs, change)

    fd = {
        "slug": ov["slug"], "city": city, "asof": ov["asof"], "built": today.isoformat(), "year": y,
        "first_year": first_year, "spring": spring, "fall": fall,
        "sp_q": sp_q, "fa_q": fa_q, "sp_n": sp_n, "fa_n": fa_n, "sp_none": sp_none, "fa_none": fa_none,
        "last_typ": last_typ, "first_typ": first_typ, "safe": safe, "early_spring": early_spring,
        "early_fall": early_fall, "late_fall": late_fall, "season_typ": season_typ,
        "change": change, "this": this, "fall_so_far": fall_so_far,
        "title": title,
        "description": description(C, last_typ, first_typ, safe),
        "text": {"h1": h1, "dek": dek, "lede": lede, "why": why_care, "definition": definition,
                 "h2_spring": h2_spring, "p_spring": p_spring, "t_spring": t_spring,
                 "h2_fall": h2_fall, "p_fall": p_fall, "t_fall": t_fall,
                 "h2_change": h2_change, "p_change": change_words, "t_change": t_change},
    }
    check(fd)
    return fd


def description(C, last_typ, first_typ, safe):
    d = (f"{C}'s last spring frost usually comes around {md_short(last_typ)} and the first fall frost around "
         f"{md_short(first_typ)}"
         + (f"; 9 of 10 springs are frost-free by {md_short(safe)}." if safe else ".")
         + " From NOAA's official record.")
    if len(d) > 160:
        d = d.replace(" From NOAA's official record.", "")
    return d


def change_sentences(C, Cs, change):
    """(paragraph, one short sentence for the dek or '')."""
    if change is None:
        return (f"There aren't enough years with both a spring and a fall frost since {CHANGE_FROM} to tell whether "
                f"{Cs} frost-free season has changed.", "")
    total = change["total"]
    span = f"since {change['first']}"
    if change["class"] == "signal":
        word = "longer" if total > 0 else "shorter"
        p = (f"Yes{'' if total > 0 else ', but the other way'}: {Cs} frost-free season is {weeks_words(total)} {word} "
             f"than in the mid-1980s, a change too big to be luck. The last spring frost now tends to come earlier "
             f"or the first fall frost later, or both.") if total > 0 else (
             f"No, it has gotten shorter: {Cs} frost-free season is {weeks_words(total)} shorter than in the mid-1980s, "
             f"a change too big to be luck.")
        short = f"{Cs} frost-free season is {weeks_words(total)} {word} than in the mid-1980s."
    elif change["class"] == "edge":
        word = "longer" if total > 0 else "shorter"
        p = (f"Probably: {Cs} frost-free season looks {weeks_words(total)} {word} than in the mid-1980s, "
             f"a change almost too big to be luck.")
        short = ""
    else:
        p = (f"Not clearly. {Cs} frost-free season goes up and down from year to year, and the change over the "
             f"last 40 years could still be luck.")
        short = ""
    p += (" These numbers come from one thermometer, usually at an airport. Towns growing up around it can keep "
          "nights warmer too, so the data can't say how much of any change is the climate.")
    return p, short


def change_title(C, Cs, change):
    if change is None:
        return f"{Cs} frost-free season, year by year"
    if change["class"] == "signal":
        return (f"{Cs} frost-free season is {'longer' if change['total'] > 0 else 'shorter'} than in the 1980s")
    return f"{Cs} frost-free season since {change['first']}: no clear change"


def check(fd):
    """Each sentence's numbers, checked against the data (FrostError if one is wrong)."""
    sp = [doy_spring(v) for y, v in fd["spring"].items() if 1991 <= y <= 2020 and v is not None]
    fa = [doy_fall(v) for y, v in fd["fall"].items() if 1991 <= y <= 2020 and v is not None]
    n_sp, n_fa = fd["sp_n"], fd["fa_n"]
    # typical last frost: at least half of springs (no-frost springs included) had their last frost by then
    k = doy_spring(fd["last_typ"])
    if not (sum(1 for v in sp if v <= k) + fd["sp_none"]) / n_sp >= 0.5:
        raise FrostError("typical last frost date is wrong")
    if fd["safe"] is not None:
        k = doy_spring(fd["safe"])
        if not (sum(1 for v in sp if v <= k) + fd["sp_none"]) / n_sp >= 0.9:
            raise FrostError("9-in-10 spring date is wrong")
        if fd["safe"] < fd["last_typ"]:
            raise FrostError("safe date earlier than typical")
    k = doy_fall(fd["first_typ"])
    if not sum(1 for v in fa if v <= k) / n_fa >= 0.5:
        raise FrostError("typical first frost date is wrong")
    if fd["early_fall"] and fd["early_fall"] > fd["first_typ"]:
        raise FrostError("early fall date later than typical")
    if fd["late_fall"] and fd["late_fall"] < fd["first_typ"]:
        raise FrostError("late fall date earlier than typical")
    ch = fd["change"]
    if ch is not None:
        b, lo, hi = ch["slope"], ch["lo"], ch["hi"]
        if ch["class"] == "signal" and not (lo > 0 or hi < 0):
            raise FrostError("'too big to be luck' but the range includes zero")
        if ch["class"] != "signal" and (lo > 0 or hi < 0):
            raise FrostError("a real change is described as unclear")
        t = fd["text"]
        phrase = {"signal": "a change too big to be luck", "edge": "almost too big to be luck",
                  "noise": "could still be luck"}[ch["class"]]
        if phrase not in t["p_change"]:
            raise FrostError(f"change sentence lacks {phrase!r}")
        if ch["class"] == "signal" and weeks_words(ch["total"]) not in t["p_change"]:
            raise FrostError("change sentence doesn't match the trend")
    t = fd["text"]
    if md(fd["last_typ"]) not in t["h1"] or md(fd["first_typ"]) not in t["dek"]:
        raise FrostError("headline and dates disagree")
    if md(fd["last_typ"]) not in t["p_spring"] or md(fd["first_typ"]) not in t["p_fall"]:
        raise FrostError("section text and dates disagree")


# ------------------------------------------------------------------ charts (drawn here as SVG, so they need no script)
W, H = 760, 300
PAD = {"l": 64, "r": 16, "t": 16, "b": 30}


def _ticks_days(lo, hi, to_date):
    """Month-start tick positions between two day numbers."""
    out = []
    for n in range(int(math.floor(lo)), int(math.ceil(hi)) + 1):
        d = to_date(n)
        if d.day == 1:
            out.append((n, f"{d:%b} 1"))
    return out


def dots_svg(points, kind, typ, safe_or_late, label_line2, this_year, first_year, last_year):
    """One dot per year: x = year, y = date. points: [(year, day number or None for no frost)]."""
    to_date = spring_date if kind == "spring" else fall_date
    vals = [v for _, v in points if v is not None]
    lo, hi = min(vals) - 6, max(vals) + 6
    x0, x1 = first_year - 1, last_year + 1
    iw, ih = W - PAD["l"] - PAD["r"], H - PAD["t"] - PAD["b"]
    X = lambda y: PAD["l"] + (y - x0) / (x1 - x0) * iw  # noqa: E731
    Y = lambda v: PAD["t"] + (v - lo) / (hi - lo) * ih   # later dates lower  # noqa: E731
    parts = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-hidden="true">']
    for n, lab in _ticks_days(lo, hi, to_date):
        parts.append(f'<line class="grid" x1="{PAD["l"]}" x2="{W - PAD["r"]}" y1="{Y(n):.1f}" y2="{Y(n):.1f}"/>'
                     f'<text x="{PAD["l"] - 8}" y="{Y(n) + 4:.1f}" text-anchor="end">{lab}</text>')
    step = 20 if x1 - x0 > 80 else 10
    for yr in range((x0 // step + 1) * step, x1 + 1, step):
        parts.append(f'<text x="{X(yr):.1f}" y="{H - 8}" text-anchor="middle">{yr}</text>')
    labels = []   # drawn last, over the dots, on a background halo (Dec 1, 2026: the dots hid them)
    for v, cls, lab in ((typ, "typ", "Typical"), (safe_or_late, "safe", label_line2)):
        if v is None:
            continue
        parts.append(f'<line class="fz-{cls}" x1="{PAD["l"]}" x2="{W - PAD["r"]}" y1="{Y(v):.1f}" y2="{Y(v):.1f}"/>')
        labels.append(f'<text class="lbl fz-halo" x="{W - PAD["r"] - 14}" y="{Y(v) - 6:.1f}" text-anchor="end">{html.escape(lab)}: {md_short(to_date(v))}</text>')
    for yr, v in points:
        if v is None:
            continue
        cls = "fz-now" if yr == this_year else "fz-dot"
        r = 6 if yr == this_year else 3.4
        parts.append(f'<circle class="{cls}" cx="{X(yr):.1f}" cy="{Y(v):.1f}" r="{r}"><title>{yr}: {md(to_date(v))}</title></circle>')
    parts += labels
    parts.append("</svg>")
    return "".join(parts)


def bars_svg(change):
    years = change["years"]
    vals = [v for _, v in years]
    lo, hi = min(vals) - 10, max(vals) + 10
    lo = max(0, lo)
    x0, x1 = years[0][0] - 1, years[-1][0] + 1
    iw, ih = W - PAD["l"] - PAD["r"], H - PAD["t"] - PAD["b"]
    X = lambda y: PAD["l"] + (y - x0) / (x1 - x0) * iw  # noqa: E731
    Y = lambda v: PAD["t"] + ih - (v - lo) / (hi - lo) * ih  # noqa: E731
    bw = iw / (x1 - x0) * 0.7
    parts = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-hidden="true">']
    step = 20 if hi - lo > 80 else 10
    for v in range(int(math.ceil(lo / step) * step), int(hi) + 1, step):
        parts.append(f'<line class="grid" x1="{PAD["l"]}" x2="{W - PAD["r"]}" y1="{Y(v):.1f}" y2="{Y(v):.1f}"/>'
                     f'<text x="{PAD["l"] - 8}" y="{Y(v) + 4:.1f}" text-anchor="end">{v}</text>')
    for yr in range((x0 // 5 + 1) * 5, x1 + 1, 5):
        parts.append(f'<text x="{X(yr):.1f}" y="{H - 8}" text-anchor="middle">{yr}</text>')
    for yr, v in years:
        parts.append(f'<rect class="fz-bar" x="{X(yr) - bw / 2:.1f}" y="{Y(v):.1f}" width="{bw:.1f}" height="{Y(lo) - Y(v):.1f}">'
                     f'<title>{yr}: {v} days without frost</title></rect>')
    a, b = change["first"], change["last"]
    ya = change["intercept"] + change["slope"] * a
    yb = change["intercept"] + change["slope"] * b
    cls = {"signal": "fz-sig", "edge": "fz-edge", "noise": "fz-noise"}[change["class"]]
    parts.append(f'<line class="{cls}" x1="{X(a):.1f}" x2="{X(b):.1f}" y1="{Y(ya):.1f}" y2="{Y(yb):.1f}"/>')
    parts.append("</svg>")
    return "".join(parts)


def table(head, rows, caption):
    return (f'<table><caption>{html.escape(caption)}</caption><thead><tr>'
            + "".join(f'<th scope="col">{h}</th>' for h in head) + "</tr></thead><tbody>"
            + "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows) + "</tbody></table>")


def chance_rows(fd):
    q, f = fd["sp_q"], fd["fa_q"]
    sd = lambda v: md(spring_date(v)) if v is not None else "No frost that year"  # noqa: E731
    fd_ = lambda v: md(fall_date(v)) if v is not None else "No frost that winter"  # noqa: E731
    return [["1 year in 10", sd(q[0.1]), fd_(f[0.1])],
            ["Half of years", sd(q[0.5]), fd_(f[0.5])],
            ["9 years in 10", sd(q[0.9]), fd_(f[0.9])]]


def render_frost(fd, seo_head, nearby, tabs, main_site, template):
    c, t = fd["city"], fd["text"]
    asof = date.fromisoformat(fd["asof"])
    y0, y1 = fd["first_year"], asof.year
    sp_pts = sorted((y, doy_spring(v) if v else None) for y, v in fd["spring"].items())
    fa_pts = sorted((y, doy_fall(v) if v else None) for y, v in fd["fall"].items())
    this_y = fd["year"]
    if fd["this"]["fall"] not in ("missing", None) and this_y not in fd["fall"]:
        fa_pts.append((this_y, doy_fall(fd["this"]["fall"])))
    sp_tab = [[y, md(spring_date(v)) if v is not None else "No frost"] for y, v in reversed(sp_pts)]
    fa_tab = [[y, md(fall_date(v)) if v is not None else "No frost"] for y, v in reversed(fa_pts)]
    ch = fd["change"]
    if ch:
        key = {"signal": ('k-sig line', 'Orange line', 'the trend: a change too big to be luck'),
               "edge": ('k-edge line', 'Light orange line', 'the trend: almost too big to be luck'),
               "noise": ('k-noise line', 'Gray line', 'the trend: could still be luck')}[ch["class"]]
        change_fig = (
            f'<figure id="frost-free-season" class="figure" style="margin:0">'
            f'<p class="fig-title">{html.escape(t["t_change"])}</p>'
            f'<div class="keys"><span class="k-noise"><b>Bars</b> days between the last spring frost and the first fall frost, each year</span>'
            f'<span class="{key[0]}"><b>{key[1]}</b> {key[2]}</span></div>'
            f'<div class="chart" aria-label="{html.escape(t["t_change"])}">{bars_svg(ch)}</div>'
            f'<p class="notice">Days without frost, each year since {ch["first"]}. Years missing a frost date are left out.</p>'
            f'<details><summary>Show the data as a table</summary><div class="tablewrap">'
            + table(["Year", "Days without frost"], [[y, v] for y, v in reversed(ch["years"])], f"{c['name']} frost-free days by year")
            + '</div></details></figure>')
    else:
        change_fig = ""
    safe_lab = "9 in 10 springs done by"
    late_lab = "9 in 10 falls frozen by"
    fill = {
        "TITLE": html.escape(fd["title"]), "DESCRIPTION": html.escape(fd["description"], quote=True),
        "HEAD_SEO": seo_head, "MAIN": main_site, "CITY": html.escape(c["name"]), "STATE": html.escape(c["state"]),
        "TABS": tabs, "PUBLISHED": fd.get("published_html", ""), "ASOF_WORDS": f"{asof:%B} {asof.day}, {asof.year}",
        "H1": html.escape(t["h1"]), "DEK": html.escape(t["dek"]),
        "LEDE": html.escape(t["lede"]), "WHY": html.escape(t["why"]), "DEFINITION": html.escape(t["definition"]),
        "CHANCE_TABLE": table(["How often", "Last spring frost by", "First fall frost by"], chance_rows(fd),
                              f"{c['name']} frost dates, 1991–2020"),
        "H2_SPRING": html.escape(t["h2_spring"]), "P_SPRING": html.escape(t["p_spring"]), "T_SPRING": html.escape(t["t_spring"]),
        "SVG_SPRING": dots_svg(sp_pts, "spring", fd["sp_q"][0.5], fd["sp_q"][0.9], safe_lab, this_y, y0, y1),
        "TAB_SPRING": table(["Year", "Last spring frost"], sp_tab, f"{c['name']} last spring frost by year"),
        "H2_FALL": html.escape(t["h2_fall"]), "P_FALL": html.escape(t["p_fall"]), "T_FALL": html.escape(t["t_fall"]),
        "SVG_FALL": dots_svg(fa_pts, "fall", fd["fa_q"][0.5], fd["fa_q"][0.9], late_lab, this_y, y0, y1),
        "TAB_FALL": table(["Season starting", "First fall frost"], fa_tab, f"{c['name']} first fall frost by year"),
        "H2_CHANGE": html.escape(t["h2_change"]), "P_CHANGE": html.escape(t["p_change"]), "CHANGE_FIG": change_fig,
        "NEARBY": nearby, "STORY": f'<a href="{main_site}{STORY_FIRST_FREEZE[1]}">{STORY_FIRST_FREEZE[0]}</a>',
        "RECORD_NAME": html.escape(c["record_name"]), "CAVEAT": html.escape(c["caveat"]),
        "FREEZE_F": str(FREEZE_F), "FIRST_YEAR": str(y0),
    }
    tpl = template
    for k, v in fill.items():
        tpl = tpl.replace("{{" + k + "}}", v)
    left = [p for p in tpl.split("{{")[1:] if "}}" in p[:40]]
    if left:
        raise RuntimeError(f"Unfilled placeholders on the frost page: {[p.split('}}')[0] for p in left]}")
    return tpl
