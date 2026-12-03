"""
rainfall.py: each place's rain page, weather/almanac/<place>/rainfall/ (Dec 3, 2026).

What it answers, in a reader's words: "How much rain has <city> gotten this year?" and "How much rain does
<city> get in a year?" Built from the same official record as the place's other pages (NOAA via RCC-ACIS), right
after its overview.

Decisions (Shawn, Dec 3, 2026; plan in the "Weather intelligence" Project doc almanac-branch-pages-proposal.md):
  * "Usual" is the 1991-2020 average to the same date. A year is called wetter (or drier) than usual only when it
    is in the wettest (or driest) fifth of 1991-2020 years by that date; otherwise "a little more/less than usual"
    or "about the usual amount" (within 5% of the average).
  * Totals are rain plus melted snow, as official totals are kept; the page says so.
  * Calendar year everywhere. Places in California, Oregon and Washington also get a switch to the rain season
    (October 1 to September 30), the way people there count rain; the headline, title and description stay on
    the calendar year.
  * No claims about long-term change here (the overview page has the checked trend), and no causes.
  * The first 30 days of a year (or season) aren't ranked: the page says it has just started.
  * Written to docs/plain-language-standard.md (tallorderdigital-site): finding in the headline, question headings
    answered in their first sentence, no analysis terms in the text or chart titles.

Every sentence is chosen from the place's numbers and checked (RainError if a check fails: the page isn't written
that day, and carry_over.py keeps the last good one). The checks recount from the raw daily rows, not from the
tables the sentences were written from.
"""
import calendar
import html
import math
from datetime import date, timedelta

import numpy as np
import pandas as pd

NORMALS = (1991, 2020)
MAX_MISSING = 9            # a month (or a stretch to date) counts with no more than 9 missing days, like the overview
MIN_NORMAL_YEARS = 25      # 1991-2020 years counted by the date, for a "typical" amount
MIN_RANK_YEARS = 30        # years counted by the date, for a rank
MIN_DAYS = 30              # a year or season younger than this isn't compared or ranked
ABOUT_SHARE = 0.05         # within 5% of the average: "about the usual amount"
SEASON_STATES = ("CA", "OR", "WA")   # also get the rain-season view (Oct 1 - Sep 30)
SUFFIX = " · Tall Order Digital"
TITLE_MAX = 62
MONTHS = list(calendar.month_name)[1:]


class RainError(Exception):
    pass


# ------------------------------------------------------------------ words
def possessive(name):
    return name + ("'" if name.endswith("s") else "'s")


def md(d):
    return f"{d:%B} {d.day}"


def md_short(d):
    return f"{d:%b} {d.day}"


def ordinal(n):
    n = int(n)
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def inches(v, d=1):
    """'38.3 inches', '1 inch', 'no rain'."""
    if d == 1 and 0 < v < 0.05:
        d = 2
    s = f"{v:.{d}f}"
    if float(s) == 0:
        return "no rain" if d == 1 else "0.00 inches"
    if float(s) == 1:
        return f"{s} inch" if d == 2 else "1 inch"
    return f"{s} inches"


def inches_round(v):
    """Headline form: whole inches from 10 up, one decimal below."""
    if v >= 9.95:
        return f"{int(round(v)):,} inches"
    w = inches(v)
    return w.replace(".0 inches", " inches") if w != "1.0 inches" else "1 inch"


def season_name(p):
    """The rain season that starts Oct 1 of year p: '2025–26'."""
    return f"{p}–{str(p + 1)[-2:]}"


# ------------------------------------------------------------------ the numbers
class Period:
    """Calendar years (start Jan 1) or rain seasons (start Oct 1). A period is labeled by the year it starts in."""

    def __init__(self, kind):
        self.kind = kind
        self.sm = 1 if kind == "year" else 10
        start = date(2001, self.sm, 1)
        # 365 day positions from the start date, in a non-leap year; Feb 29 shares Feb 28's position
        self.mds = [(start + timedelta(days=i)).strftime("%m-%d") for i in range(365)]
        self.pos = {m: i for i, m in enumerate(self.mds)}
        self.pos["02-29"] = self.pos["02-28"]

    def label(self, d):
        return d.year if d.month >= self.sm else d.year - 1

    def start(self, p):
        return date(p, self.sm, 1)

    def end(self, p):
        return date(p + (self.sm != 1), self.sm, 1) - timedelta(days=1) if self.sm != 1 else date(p, 12, 31)

    def normals(self):
        # calendar years 1991-2020; seasons Oct 1990 - Sep 2020 (NOAA's "water years" 1991-2020)
        return range(NORMALS[0], NORMALS[1] + 1) if self.kind == "year" else range(NORMALS[0] - 1, NORMALS[1])

    def name(self, p):
        return str(p) if self.kind == "year" else season_name(p)

    def date_at(self, p, i):
        """The calendar date of position i in period p (Feb 28 for the leap-day position)."""
        m, d = map(int, self.mds[i].split("-"))
        return date(p + (self.sm != 1 and m < self.sm), m, d)


def daily(h, asof):
    """Every calendar day from the record's first day to asof, with precipitation (NaN when missing)."""
    s = h.dropna(subset=["D"]).set_index("D")["Pr"]
    s = s[~s.index.duplicated(keep="last")]
    idx = pd.date_range(s.index.min().normalize(), pd.Timestamp(asof))
    return s.reindex(idx)


def cumulative(s, per):
    """Running totals by day position: (totals, missing) DataFrames, one row per period, one column per position.
    A period's first position is its start date; a record that starts mid-period counts the days before as missing."""
    df = pd.DataFrame({"v": s.fillna(0.0).to_numpy(), "miss": s.isna().to_numpy()}, index=s.index)
    df["P"] = [per.label(d) for d in df.index.date] if per.sm != 1 else df.index.year
    df["pos"] = df.index.strftime("%m-%d").map(per.pos)
    df["cum"] = df.groupby("P")["v"].cumsum()
    df["cmiss"] = df.groupby("P")["miss"].cumsum()
    first = s.index.min().date()
    # days of the first period before the record starts are missing
    p0 = per.label(first)
    lead = (first - per.start(p0)).days
    df.loc[df["P"] == p0, "cmiss"] += lead
    tot = df.groupby(["P", "pos"])["cum"].last().unstack()
    miss = df.groupby(["P", "pos"])["cmiss"].last().unstack()
    # a leap year's Feb 29 shares a position; positions with no row (record ends) stay NaN
    return tot.round(2), miss


def month_totals(s, asof):
    """{(year, month): total} for months with no more than 9 missing days that have finished by asof."""
    g = pd.DataFrame({"v": s, "Y": s.index.year, "M": s.index.month})
    out = {}
    for (y, m), x in g.groupby(["Y", "M"]):
        dim = calendar.monthrange(y, m)[1]
        if date(y, m, dim) > asof:
            continue
        if dim - x["v"].count() <= MAX_MISSING:
            out[(int(y), int(m))] = round(float(x["v"].sum()), 2)
    return out


def period_totals(mt, per, asof):
    """Totals of finished periods whose 12 months all count."""
    out = {}
    years = sorted({y for y, _ in mt})
    for p in range(years[0] - 1, years[-1] + 1):
        if per.end(p) > asof:
            continue
        ms = [(p + (per.sm != 1 and m < per.sm), m) for m in range(1, 13)]
        if all(k in mt for k in ms):
            out[p] = round(sum(mt[k] for k in ms), 2)
    return out


def level(total, typ, p20, p80):
    """How this year compares with 1991-2020 by the same date (Shawn, Dec 3, 2026)."""
    if total > p80:
        return "more"
    if total < p20:
        return "less"
    if typ > 0 and abs(total - typ) <= ABOUT_SHARE * typ:
        return "about"
    return "little-more" if total > typ else "little-less"


LEVEL_WORDS = {"more": "more than usual", "little-more": "a little more than usual", "about": "about the usual amount",
               "little-less": "a little less than usual", "less": "less than usual"}
LEVEL_ANSWER = {"more": "Wetter than usual.", "little-more": "A little wetter than usual.",
                "about": "About the same as usual.", "little-less": "A little drier than usual.",
                "less": "Drier than usual."}


def view(h, per, asof, mt, cur_p):
    """Everything one view (calendar year or rain season) shows."""
    s = daily(h, asof)
    tot, miss = cumulative(s, per)
    i_now = per.pos[asof.strftime("%m-%d")]
    days_in = (asof - per.start(cur_p)).days + 1
    if cur_p not in tot.index:
        raise RainError(f"no rows for the current {per.kind}")
    total = float(tot.loc[cur_p, i_now])
    missing = int(miss.loc[cur_p, i_now])
    if missing > MAX_MISSING:
        raise RainError(f"{missing} days missing in the current {per.kind} (more than {MAX_MISSING})")

    # to date, every period counted by this date (no more than 9 missing days)
    col_t, col_m = tot[i_now], miss[i_now]
    counted = {int(p): float(col_t[p]) for p in tot.index
               if p <= cur_p and not pd.isna(col_t[p]) and col_m[p] <= MAX_MISSING}
    norm = [counted[p] for p in per.normals() if p in counted]
    if len(norm) < MIN_NORMAL_YEARS:
        raise RainError(f"only {len(norm)} {per.kind}s in 1991-2020 counted by this date (needs {MIN_NORMAL_YEARS})")
    typ = round(float(np.mean(norm)), 2)
    p20, p80 = (round(float(v), 2) for v in np.percentile(norm, [20, 80]))
    lev = level(round(total, 2), typ, p20, p80)
    n = len(counted)
    wetter = sum(1 for v in counted.values() if v > round(total, 2))
    drier = sum(1 for v in counted.values() if v < round(total, 2))
    rank = None
    if n >= MIN_RANK_YEARS and days_in >= MIN_DAYS:
        rank = ({"word": "wettest", "k": wetter + 1} if wetter + 1 <= drier + 1 else {"word": "driest", "k": drier + 1})
        rank["n"] = n

    # the typical running total and the usual range, every day position (for the chart)
    norm_rows = [p for p in per.normals() if p in tot.index]
    T = tot.loc[norm_rows].reindex(columns=range(365)).to_numpy(dtype=float, copy=True)
    M = miss.loc[norm_rows].reindex(columns=range(365)).to_numpy(dtype=float, copy=True)
    T[~(M <= MAX_MISSING)] = np.nan
    ok = (~np.isnan(T)).sum(axis=0)
    with np.errstate(all="ignore"):
        mean = np.nanmean(T, axis=0)
        q = np.nanpercentile(T, [20, 80], axis=0)
    curve = [round(float(mean[i]), 2) if ok[i] >= MIN_NORMAL_YEARS else None for i in range(365)]
    band = [[round(float(q[0, i]), 2), round(float(q[1, i]), 2)] if ok[i] >= MIN_NORMAL_YEARS else None for i in range(365)]
    row = tot.loc[cur_p].reindex(range(365))
    this = [None if pd.isna(row[i]) else float(row[i]) for i in range(i_now + 1)]

    # when this period last crossed the typical line (for the chart title)
    side = [None if v is None or c is None else (v > c) - (v < c) for v, c in zip(this, curve)]
    since = None
    now_side = side[i_now]
    if now_side and days_in >= MIN_DAYS:
        j = i_now
        while j > 0 and side[j - 1] == now_side:
            j -= 1
        if i_now - j >= MIN_DAYS:
            since = {"i": j, "date": per.date_at(cur_p, j), "side": "ahead" if now_side > 0 else "behind"}

    full = period_totals(mt, per, asof)
    if len(full) < MIN_RANK_YEARS:
        raise RainError(f"only {len(full)} complete {per.kind}s")
    normal_full = [full[p] for p in per.normals() if p in full]
    if len(normal_full) < MIN_NORMAL_YEARS:
        raise RainError(f"only {len(normal_full)} complete {per.kind}s in 1991-2020")
    normal = round(float(np.mean(normal_full)), 2)
    order = sorted(full.items(), key=lambda kv: (-kv[1], kv[0]))
    wettest, driest = order[:5], sorted(full.items(), key=lambda kv: (kv[1], kv[0]))[:5]
    beaten = sum(1 for v in full.values() if v < round(total, 2))
    return {"kind": per.kind, "cur": cur_p, "name": per.name(cur_p), "start": per.start(cur_p), "i_now": i_now,
            "days_in": days_in, "days_left": (per.end(cur_p) - asof).days,
            "total": round(total, 2), "missing": missing, "typ": typ, "p20": p20, "p80": p80, "level": lev,
            "n_norm": len(norm), "counted": counted, "rank": rank,
            "curve": curve, "band": band, "this": this, "since": since,
            "full": full, "normal": normal, "n_normal_full": len(normal_full),
            "wettest": wettest, "driest": driest, "beaten": beaten, "first": min(full)}


def build_rain(ov, h, today=None):
    """ov: the overview's data; h: the loaded record. Returns everything the page shows, or raises RainError."""
    today = today or date.today()
    city = ov["city"]
    C, Cs = city["name"], possessive(city["name"])
    asof = date.fromisoformat(ov["asof"])
    if h["Pr"].notna().sum() == 0:
        raise RainError("no rain readings")
    s = daily(h, asof)
    mt = month_totals(s, asof)
    yr = view(h, Period("year"), asof, mt, asof.year)
    se = None
    if city["st"] in SEASON_STATES:
        p = Period("season")
        se = view(h, p, asof, mt, p.label(asof))

    # months: typical (1991-2020 average of counted months) and this year's
    month_typ, month_n = {}, {}
    for m in range(1, 13):
        vals = [mt[(y, m)] for y in range(NORMALS[0], NORMALS[1] + 1) if (y, m) in mt]
        if len(vals) < MIN_NORMAL_YEARS:
            raise RainError(f"only {len(vals)} counted {MONTHS[m - 1]}s in 1991-2020")
        month_typ[m], month_n[m] = round(float(np.mean(vals)), 2), len(vals)
    this_months = {m: mt[(asof.year, m)] for m in range(1, 13) if (asof.year, m) in mt}
    part = None
    if asof.day < calendar.monthrange(asof.year, asof.month)[1]:
        x = s[(s.index.year == asof.year) & (s.index.month == asof.month)]
        part = {"m": asof.month, "v": round(float(x.sum()), 2), "missing": int(x.isna().sum()), "through": asof}

    # wettest days and months
    d = s.dropna().round(2)
    d = d[d > 0]
    top_days = sorted(((float(v), k.date()) for k, v in d.items()), key=lambda t: (-t[0], t[1]))[:10]
    top_months = sorted(((v, y, m) for (y, m), v in mt.items()), key=lambda t: (-t[0], t[1], t[2]))[:10]
    wet_day_v = top_days[0][0]
    wet_day_dates = [k.date() for k, v in d.items() if v == wet_day_v]
    last = d[d.index.date <= asof]
    last_rain = {"date": last.index[-1].date(), "v": float(last.iloc[-1])} if len(last) else None

    rd = {"slug": ov["slug"], "city": city, "asof": ov["asof"], "built": today.isoformat(), "year": asof.year,
          "first_year": int(s.index[0].year), "yr": yr, "se": se, "month_typ": month_typ, "month_n": month_n,
          "this_months": this_months, "part": part, "top_days": top_days, "top_months": top_months,
          "wet_day_dates": wet_day_dates, "last_rain": last_rain}
    rd["title"] = title(C)
    rd["text"] = words(rd)
    rd["description"] = description(rd)
    check(rd, h, ov)
    return rd


# ------------------------------------------------------------------ sentences
def title(C):
    for t in (f"{C} Rainfall Totals and Averages", f"{C} Rainfall Totals", f"{C} Rainfall"):
        if len(t) + len(SUFFIX) <= TITLE_MAX:
            return t
    return f"{C} Rainfall"


def day_compare(v, m, month_typ):
    """'more than a typical June gets in the whole month' and the like."""
    t = month_typ[m]
    name = MONTHS[m - 1]
    r = v / t if t > 0 else math.inf
    if r >= 1.05:
        if r >= 1.9:
            k = int(r + 0.05)   # whole times, rounded down ("more than twice")
            times = {2: "twice", 3: "three times", 4: "four times", 5: "five times", 6: "six times",
                     7: "seven times", 8: "eight times", 9: "nine times", 10: "ten times"}.get(k, f"{k} times")
            return f"more than {times} what a typical {name} gets in the whole month"
        return f"more than a typical {name} gets in the whole month"
    if r >= 0.95:
        return f"about as much as a typical {name} gets in the whole month"
    return f"about {int(round(r * 100))}% of what a typical {name} gets in the whole month"


def view_words(C, Cs, v, asof, first_rank_year):
    """(paragraph, chart title, notice) for the running-total chart; and (paragraph, title, notice) for every year."""
    yr = v["kind"] == "year"
    unit = "year" if yr else "rain season"
    since_when = "January 1" if yr else "October 1"
    total, typ = v["total"], v["typ"]
    if v["days_in"] < MIN_DAYS:
        p_now = (f"The {unit} has just started. Since {since_when}, {C} has had {inches(total)}. "
                 f"A typical {unit} brings {inches(v['normal'])} in all.")
        t_now = f"{Cs} rain this {unit} so far, compared with a typical {unit}"
    else:
        diff = abs(total - typ)
        p_now = (f"{LEVEL_ANSWER[v['level']]} From {since_when} through {md(asof)}, {C} has had {inches(total)}, "
                 f"compared with {inches(typ)} in a typical {unit} by this date.")
        r = v["rank"]
        if r:
            nm = "this year" if yr else "this season"
            p_now += (f" It makes {nm} the {ordinal(r['k']) + ' ' if r['k'] > 1 else ''}{r['word']} of "
                      f"{r['n']} {unit}s by this date, going back to {first_rank_year}.")
        p_now += (f" In 3 of every 5 {unit}s from 1991 to 2020, {C} had between {inches(v['p20'])} and "
                  f"{inches(v['p80'])} by now.")
        sn = v["since"]
        if sn:
            side = "ahead of" if sn["side"] == "ahead" else "behind"
            when = f"all {'year' if yr else 'season'}" if sn["i"] == 0 else f"since {md(sn['date'])}"
            t_now = f"{Cs} rain has run {side} a typical {unit} {when}"
        elif v["level"] == "about":
            t_now = f"{Cs} rain this {unit} is close to a typical {unit}"
        else:
            t_now = f"{Cs} rain this {unit}, compared with a typical {unit}"
    where = {"more": "above the gray band: wetter than 4 in 5 {u}s by now",
             "less": "below the gray band: drier than 4 in 5 {u}s by now"}.get(
        v["level"], "inside the gray band, the usual range for {u}s by now").format(u=unit)
    n_now = f"Notice that {Cs} orange line ends {where}, at {inches(total)}." if v["days_in"] >= MIN_DAYS else (
             f"The orange line has only just started; the dashed line shows how a typical {unit} in {C} builds up.")

    w, dr = v["wettest"][0], v["driest"][0]
    nm = (lambda p: str(p)) if yr else season_name
    p_all = (f"In a typical {unit}, {C} gets {inches(v['normal'])} of rain and melted snow. Its wettest "
             f"{unit} on record was {nm(w[0])}, with {inches(w[1])}, and its driest was {nm(dr[0])}, "
             f"with {inches(dr[1])}.")
    if v["beaten"] and v["days_in"] >= MIN_DAYS:
        cur = "This year" if yr else "This season"
        p_all += (f" {cur} has already had more rain than {v['beaten']} of the {len(v['full'])} full {unit}s on record"
                  f"{', with ' + str(v['days_left']) + ' days still to go' if v['days_left'] > 0 else ''}.")
    t_all = f"{Cs} wettest {unit} was {nm(w[0])}; its driest was {nm(dr[0])}"
    n_all = (f"Each bar is one full {unit} in {C}. The dashed line is a typical {unit}, {inches(v['normal'])}; "
             f"the orange bar is this {'year' if yr else 'season'} so far, {inches(total)}.")
    return p_now, t_now, n_now, p_all, t_all, n_all


def words(rd):
    city, yr, se = rd["city"], rd["yr"], rd["se"]
    C, Cs = city["name"], possessive(city["name"])
    asof = date.fromisoformat(rd["asof"])
    y = asof.year
    total, typ, normal = yr["total"], yr["typ"], yr["normal"]
    t = {}
    if yr["days_in"] < MIN_DAYS:
        t["h1"] = f"{C} gets about {inches_round(normal)} of rain in a typical year"
        t["dek"] = (f"The year has just started: {C} has had {inches(total)} since January 1. "
                    f"The wettest month is usually {MONTHS[max(rd['month_typ'], key=rd['month_typ'].get) - 1]}.")
        t["lede"] = (f"{C} gets {inches(normal)} of rain and melted snow in a typical year (1991–2020). "
                     f"So far this year, through {md(asof)}, it has had {inches(total)}.")
    else:
        t["h1"] = f"{C} has had {inches_round(total)} of rain so far this year, {LEVEL_WORDS[yr['level']]}"
        diff = abs(total - typ)
        if yr["level"] == "about":
            tail = "so this year is close to usual"
        else:
            tail = f"so this year is about {inches(diff)} {'ahead' if total > typ else 'behind'}"
        t["dek"] = (f"By {md(asof)}, a typical year (1991–2020) has brought {inches(typ)}, {tail}. "
                    f"A whole year usually brings about {inches_round(normal)}.")
        t["lede"] = (f"{C} has had {inches(total)} of rain and melted snow from January 1 through {md(asof)}, {y}. "
                     + (f"That's about the same as the {inches(typ)} a typical year has by this date."
                        if yr["level"] == "about" else
                        f"That's {inches(diff)} {'more' if total > typ else 'less'} than a typical year has by this date."))
    t["why"] = (f"This tells you whether it has been a wet or dry year around {C} for lawns, gardens, farms and "
                f"basements. Like all official totals, {Cs} counts melted snow along with rain.")
    if se is not None:
        t["why"] += (" On the West Coast, where most rain falls in winter, people often count from October 1 instead: "
                     "the switch above the first chart shows that view.")
    lr = rd["last_rain"]
    if lr:
        when = md(lr["date"]) + ("" if lr["date"].year == y else f", {lr['date'].year}")
        t["last"] = (f"The last day with any measurable rain or snow (at least 0.01 inch) was {when}, "
                     f"with {inches(lr['v'], 2)}.")
    else:
        t["last"] = ""

    t["h2_now"] = f"Is {C} wetter or drier than usual this year?"
    t["p_now"], t["t_now"], t["n_now"], t["p_all"], t["t_all"], t["n_all"] = view_words(C, Cs, yr, asof, min(yr["counted"]))
    if se is not None:
        (t["p_now_s"], t["t_now_s"], t["n_now_s"], t["p_all_s"], t["t_all_s"],
         t["n_all_s"]) = view_words(C, Cs, se, asof, min(se["counted"]))
    t["h2_all"] = f"How much rain does {C} get in a year?"

    # months
    mt, tm = rd["month_typ"], rd["this_months"]
    wet_m = max(mt, key=mt.get)
    dry_m = min(mt, key=mt.get)
    typical = (f"In a typical year, {MONTHS[wet_m - 1]} is {Cs} wettest month ({inches(mt[wet_m])}) and "
               f"{MONTHS[dry_m - 1]} the driest ({inches(mt[dry_m]) if mt[dry_m] >= 0.005 else 'almost none'}).")
    t["h2_months"] = f"Which months bring the most rain in {C}?"
    if tm:
        diffs = {m: tm[m] - mt[m] for m in tm}
        big = max(diffs, key=lambda m: abs(diffs[m]))
        n_above = sum(1 for m in tm if tm[m] > mt[m])
        top = max(tm, key=tm.get)
        p = (f"{typical} So far this year, {n_above} of {len(tm)} finished months had more rain than usual. "
             f"{MONTHS[big - 1]} made the biggest difference: {inches(tm[big])}, "
             f"{inches(abs(diffs[big]))} {'more' if diffs[big] > 0 else 'less'} than a typical {MONTHS[big - 1]}.")
        if top != big:
            p += f" The wettest month this year was {MONTHS[top - 1]}, with {inches(tm[top])}."
        t["p_months"] = p
        t["t_months"] = (f"{MONTHS[big - 1]} brought {inches(abs(diffs[big]))} {'more' if diffs[big] > 0 else 'less'} "
                         f"rain than usual, the biggest difference this year")
        wet_list = [MONTHS[m - 1] for m in sorted(tm) if tm[m] > mt[m]]
        t["n_months"] = ("Notice which orange bars stand taller than the gray ones: " + (
            f"in {C} this year, " + (", ".join(wet_list[:-1]) + " and " + wet_list[-1] if len(wet_list) > 1 else wet_list[0])
            + (" had" if len(wet_list) > 1 else " had") + " more rain than usual." if wet_list else
            f"none of {Cs} months this year has had more rain than usual."))
        t["big_month"] = big
    else:
        t["p_months"] = typical
        t["t_months"] = f"{MONTHS[wet_m - 1]} is usually {Cs} wettest month"
        t["n_months"] = f"Each gray bar is a typical month's rain in {C}, 1991–2020."
        t["big_month"] = None
    t["wet_m"], t["dry_m"] = wet_m, dry_m

    # the wettest day
    v, dd = rd["top_days"][0]
    n_days = len(rd["wet_day_dates"])
    on = (f"on {md(dd)}, {dd.year}" if n_days == 1 else f"on {n_days} days, most recently "
          f"{md(max(rd['wet_day_dates']))}, {max(rd['wet_day_dates']).year}")
    t["h2_days"] = f"What's the most rain {C} has had in one day?"
    wm = rd["top_months"][0]
    t["p_days"] = (f"{Cs} wettest day on record brought {inches(v, 2)}, {on}. That's {day_compare(v, dd.month, mt)}. "
                   f"The wettest month on record was {MONTHS[wm[2] - 1]} {wm[1]}, with {inches(wm[0])}.")
    return t


def description(rd):
    C = rd["city"]["name"]
    yr, y = rd["yr"], rd["year"]
    if yr["days_in"] < MIN_DAYS:
        cands = [f"{C} gets {inches(yr['normal'])} of rain in a typical year. This year's total so far, every month's "
                 f"average and the wettest days on record, from NOAA's official record."]
    else:
        lw = LEVEL_WORDS[yr["level"]]
        cands = [f"{C} has had {inches(yr['total'])} of rain so far in {y}, {lw}. A typical year brings "
                 f"{inches(yr['normal'])}. Monthly averages and the wettest days on record, from NOAA.",
                 f"{C} has had {inches(yr['total'])} of rain so far in {y}, {lw}. A typical year brings "
                 f"{inches(yr['normal'])}. Monthly averages and wettest days, from NOAA.",
                 f"{C} has had {inches(yr['total'])} of rain so far in {y}, {lw}. A typical year brings "
                 f"{inches(yr['normal'])}. Averages and records, from NOAA.",
                 f"{C} has had {inches(yr['total'])} of rain so far in {y}, {lw}. A typical year brings "
                 f"{inches(yr['normal'])}. From NOAA.",
                 f"{C} has had {inches(yr['total'])} of rain so far in {y}, {lw}. A typical year brings "
                 f"{inches(yr['normal'])}."]
    ok = [c for c in cands if 120 <= len(c) <= 160]
    return ok[0] if ok else min(cands, key=lambda c: abs(len(c) - 140))


# ------------------------------------------------------------------ checks
def check(rd, h, ov):
    """Each sentence's numbers, recounted from the raw daily rows (RainError if one is wrong)."""
    asof = date.fromisoformat(rd["asof"])
    raw = h[["D", "Pr"]].copy()
    raw["d"] = raw["D"].dt.date
    raw = raw.drop_duplicates("d", keep="last")
    yr, t = rd["yr"], rd["text"]

    # this year's total, and the overview's own year-to-date numbers (the two pages must agree)
    this = raw[(raw["d"] >= date(asof.year, 1, 1)) & (raw["d"] <= asof)]["Pr"]
    if abs(round(float(this.sum()), 2) - yr["total"]) > 0.005:
        raise RainError(f"year total {yr['total']} vs recount {this.sum():.2f}")
    se = ov.get("season", {})
    if "ytd_pr" in se and abs(se["ytd_pr"] - yr["total"]) > 0.005:
        raise RainError("year total disagrees with the overview page")
    if "norm_ytd_pr" in se and abs(se["norm_ytd_pr"] - yr["typ"]) > 0.015:
        raise RainError(f"typical to date {yr['typ']} disagrees with the overview page ({se['norm_ytd_pr']})")
    if abs(ov["rain"]["normal"] - yr["normal"]) > 0.015:
        raise RainError(f"typical year {yr['normal']} disagrees with the overview page ({ov['rain']['normal']})")

    # every year's total to this date, recounted straight from the rows (a different route from the page's tables)
    key = asof.month * 100 + asof.day
    rk = raw["D"].dt.month * 100 + raw["D"].dt.day
    sub = raw[rk <= key]
    g = sub.groupby(sub["D"].dt.year)["Pr"].agg(["sum", "count"])
    exp = {y: (date(y, asof.month, min(asof.day, calendar.monthrange(y, asof.month)[1])) - date(y, 1, 1)).days + 1
           for y in g.index}
    # rows before the record starts don't exist, so they count as missing here too
    got = {int(y): round(float(r["sum"]), 2) for y, r in g.iterrows()
           if y <= asof.year and exp[y] - r["count"] <= MAX_MISSING}
    vals = [v for y, v in got.items() if NORMALS[0] <= y <= NORMALS[1]]
    if abs(round(float(np.mean(vals)), 2) - yr["typ"]) > 0.015:
        raise RainError("typical to date doesn't recount")
    if yr["days_in"] >= MIN_DAYS:
        lv = yr["level"]
        tot = yr["total"]
        lo, hi = np.percentile(vals, [20, 80])
        ok = {"more": tot > hi, "less": tot < lo,
              "about": lo <= tot <= hi and abs(tot - yr["typ"]) <= ABOUT_SHARE * yr["typ"],
              "little-more": lo <= tot <= hi and tot > yr["typ"], "little-less": lo <= tot <= hi and tot < yr["typ"]}[lv]
        if not ok:
            raise RainError(f"'{LEVEL_WORDS[lv]}' isn't true")
        if LEVEL_WORDS[lv] not in t["h1"]:
            raise RainError("headline doesn't say how this year compares")
        if inches_round(tot) not in t["h1"] or inches(tot) not in t["lede"]:
            raise RainError("headline or first sentence has the wrong total")
        r = yr["rank"]
        if r:
            if len(got) != r["n"]:
                raise RainError(f"rank is out of {r['n']} years, recount finds {len(got)}")
            better = sum(1 for v in got.values() if (v > tot if r["word"] == "wettest" else v < tot))
            if better + 1 != r["k"]:
                raise RainError("rank doesn't recount")
            if f"{r['word']} of {r['n']}" not in t["p_now"]:
                raise RainError("rank sentence is wrong")
    else:
        if inches_round(yr["normal"]) not in t["h1"]:
            raise RainError("early-year headline has the wrong typical total")

    # whole years: the wettest and driest, recounted from months
    full = yr["full"]
    w = max(full.items(), key=lambda kv: (kv[1], -kv[0]))
    d = min(full.items(), key=lambda kv: (kv[1], kv[0]))
    if (w[0], w[1]) != tuple(yr["wettest"][0]) or (d[0], d[1]) != tuple(yr["driest"][0]):
        raise RainError("wettest or driest year is wrong")
    for p, v in list(full.items())[:: max(1, len(full) // 12)]:   # a spread of years, summed from days
        x = raw[(raw["d"] >= date(p, 1, 1)) & (raw["d"] <= date(p, 12, 31))]["Pr"]
        if abs(round(float(x.sum()), 2) - v) > 0.011:
            raise RainError(f"{p} total doesn't recount")
    if str(w[0]) not in t["p_all"] or inches(w[1]) not in t["p_all"] or inches(yr["normal"]) not in t["p_all"]:
        raise RainError("every-year sentence doesn't match")
    if yr["beaten"] and yr["days_in"] >= MIN_DAYS:
        if sum(1 for v in full.values() if v < yr["total"]) != yr["beaten"]:
            raise RainError("'more than N full years' is wrong")

    # months
    mt = rd["month_typ"]
    # a sanity check only: months and years are averaged over slightly different sets of counted years
    if abs(sum(mt.values()) - yr["normal"]) > 0.06 * yr["normal"] + 0.2:
        raise RainError(f"typical months add to {sum(mt.values()):.2f}, typical year is {yr['normal']}")
    for m in (t["wet_m"], t["dry_m"]):
        x = raw[(raw["D"].dt.month == m) & (raw["D"].dt.year.between(*NORMALS))]
        g = x.groupby(x["D"].dt.year)["Pr"]
        ok = [float(s.sum()) for y, s in g if calendar.monthrange(y, m)[1] - s.count() <= MAX_MISSING]
        if abs(round(float(np.mean(ok)), 2) - mt[m]) > 0.011:
            raise RainError(f"typical {MONTHS[m - 1]} doesn't recount")
    if t["big_month"]:
        b = t["big_month"]
        x = raw[(raw["D"].dt.year == asof.year) & (raw["D"].dt.month == b)]["Pr"]
        if abs(round(float(x.sum()), 2) - rd["this_months"][b]) > 0.005:
            raise RainError("this year's month total doesn't recount")
        if inches(rd["this_months"][b]) not in t["p_months"]:
            raise RainError("month sentence doesn't match")

    # the wettest day
    v, dd = rd["top_days"][0]
    if abs(raw["Pr"].max() - v) > 0.005:
        raise RainError("wettest day is wrong")
    if inches(v, 2) not in t["p_days"]:
        raise RainError("wettest-day sentence doesn't match")
    r = v / mt[dd.month]
    want = "more than" if r >= 1.05 else ("about as much as" if r >= 0.95 else "about ")
    if want not in t["p_days"]:
        raise RainError("wettest-day comparison is wrong")

    # the last rain
    lr = rd["last_rain"]
    if lr:
        x = raw[(raw["d"] <= asof) & (raw["Pr"].round(2) > 0)]
        if x["d"].max() != lr["date"]:
            raise RainError("last rain date is wrong")

    # the rain season (West Coast)
    se_v = rd["se"]
    if se_v is not None:
        p = se_v["cur"]
        x = raw[(raw["d"] >= date(p, 10, 1)) & (raw["d"] <= asof)]["Pr"]
        if abs(round(float(x.sum()), 2) - se_v["total"]) > 0.005:
            raise RainError("season total doesn't recount")
        if inches(se_v["total"]) not in t["p_now_s"]:
            raise RainError("season sentence has the wrong total")
        if se_v["days_in"] >= MIN_DAYS and LEVEL_ANSWER[se_v["level"]] not in t["p_now_s"]:
            raise RainError("season sentence doesn't say how it compares")
        sw = se_v["wettest"][0]
        x = raw[(raw["d"] >= date(sw[0], 10, 1)) & (raw["d"] <= date(sw[0] + 1, 9, 30))]["Pr"]
        if abs(round(float(x.sum()), 2) - sw[1]) > 0.011:
            raise RainError("wettest season doesn't recount")

    # words we don't use in story text
    story = " ".join(str(t[k]) for k in t if isinstance(t[k], str))
    for bad in ("percentile", "median", "anomaly", "normals", "precipitation", "ThreadEx", "ACIS", "quintile"):
        if bad.lower() in story.lower():
            raise RainError(f"analysis word in the story text: {bad}")


# ------------------------------------------------------------------ charts (SVG in the HTML, so they need no script)
W, H = 760, 320
PAD = {"l": 52, "r": 16, "t": 18, "b": 30}


def _scale(lo, hi, a, b):
    return lambda v: a + (v - lo) / (hi - lo) * (b - a) if hi > lo else a


def _nice_step(span, target=5):
    raw = span / target
    k = 10 ** math.floor(math.log10(raw)) if raw > 0 else 1
    for m in (1, 2, 2.5, 5, 10):
        if raw <= m * k:
            return m * k
    return 10 * k


def _num(v):
    return f"{v:g}"


def running_svg(v, per):
    """This period's running total (orange) against a typical one (dashed) and the usual range (band)."""
    curve, band, this = v["curve"], v["band"], v["this"]
    hi = max([b[1] for b in band if b] + [x for x in this if x is not None] + [c for c in curve if c] + [0.5])
    step = _nice_step(hi)
    top = math.ceil(hi / step) * step
    iw, ih = W - PAD["l"] - PAD["r"], H - PAD["t"] - PAD["b"]
    X = _scale(0, 364, PAD["l"], PAD["l"] + iw)
    Y = _scale(0, top, PAD["t"] + ih, PAD["t"])
    out = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-hidden="true">']
    k = 0.0
    while k <= top + 1e-9:
        out.append(f'<line class="grid" x1="{PAD["l"]}" x2="{W - PAD["r"]}" y1="{Y(k):.1f}" y2="{Y(k):.1f}"/>'
                   f'<text x="{PAD["l"] - 8}" y="{Y(k) + 4:.1f}" text-anchor="end">{_num(round(k, 2))}</text>')
        k += step
    out.append(f'<text x="{PAD["l"]}" y="{PAD["t"] - 6}" class="axis-t">Inches since {"Jan" if per.sm == 1 else "Oct"} 1</text>')
    for i, m in enumerate(per.mds):
        if m.endswith("-01"):
            mon = int(m[:2])
            out.append(f'<line class="tick" x1="{X(i):.1f}" x2="{X(i):.1f}" y1="{PAD["t"] + ih}" y2="{PAD["t"] + ih + 4}"/>'
                       f'<text x="{X(i) + 3:.1f}" y="{H - 10}">{calendar.month_abbr[mon]}</text>')
    up = [(i, b[1]) for i, b in enumerate(band) if b]
    dn = [(i, b[0]) for i, b in enumerate(band) if b]
    if up:
        pts = " ".join(f"{X(i):.1f},{Y(b):.1f}" for i, b in up) + " " + " ".join(f"{X(i):.1f},{Y(b):.1f}" for i, b in reversed(dn))
        out.append(f'<polygon class="rn-band" points="{pts}"/>')
    cv = [(i, c) for i, c in enumerate(curve) if c is not None]
    out.append('<polyline class="rn-typ" points="' + " ".join(f"{X(i):.1f},{Y(c):.1f}" for i, c in cv) + '"/>')
    tv = [(i, x) for i, x in enumerate(this) if x is not None]
    cv_end = cv[-1] if cv else None
    if tv:
        out.append('<polyline class="rn-now" points="' + " ".join(f"{X(i):.1f},{Y(x):.1f}" for i, x in tv) + '"/>')
        i, x = tv[-1]
        out.append(f'<circle class="rn-dot" cx="{X(i):.1f}" cy="{Y(x):.1f}" r="5"/>')
        c_here = curve[i] if curve[i] is not None else x
        above = x >= c_here   # this period's label goes on its own side of the typical line
        anchor = "end" if i > 300 else "start"
        dx = -10 if anchor == "end" else 10
        ly = Y(x) - 12 if above else Y(x) + 20
        out.append(f'<text class="lbl rn-halo" x="{X(i) + dx:.1f}" y="{ly:.1f}" text-anchor="{anchor}">'
                   f'{html.escape(v["name"])}: {x:.1f} in</text>')
    else:
        above = True
    # end-of-period label for the typical line, on the other side from this period's label
    if cv_end:
        i, c = cv_end
        ly = Y(c) + 18 if above else Y(c) - 8
        out.append(f'<text class="lbl rn-halo-2" x="{X(i) - 4:.1f}" y="{ly:.1f}" text-anchor="end">Typical {"year" if per.sm == 1 else "season"}: {c:.1f} in</text>')
    # hover targets, one per week: through that date, this period and a typical one
    wk = iw / 52
    for i in range(6, 365, 7):
        d = per.date_at(v["cur"], i)
        parts = []
        if i < len(this) and this[i] is not None:
            parts.append(f"{v['name']}: {this[i]:.2f} in")
        if curve[i] is not None:
            parts.append(f"typical: {curve[i]:.2f} in")
        if band[i]:
            parts.append(f"3 in 5 years: {band[i][0]:.1f}–{band[i][1]:.1f} in")
        out.append(f'<rect class="hit" x="{X(i) - wk / 2:.1f}" y="{PAD["t"]}" width="{wk:.1f}" height="{ih}">'
                   f'<title>Through {md_short(d)}: {"; ".join(parts)}</title></rect>')
    out.append("</svg>")
    return "".join(out)


def months_svg(rd):
    """Typical month (gray) next to this year's month (orange); the current month so far is hatched."""
    mt, tm, part = rd["month_typ"], rd["this_months"], rd["part"]
    vals = list(mt.values()) + list(tm.values()) + ([part["v"]] if part else [])
    step = _nice_step(max(vals + [0.5]), 4)
    top = math.ceil(max(vals + [0.5]) / step) * step
    iw, ih = W - PAD["l"] - PAD["r"], H - PAD["t"] - PAD["b"]
    Y = _scale(0, top, PAD["t"] + ih, PAD["t"])
    slot = iw / 12
    bw = slot * 0.36
    out = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-hidden="true">']
    k = 0.0
    while k <= top + 1e-9:
        out.append(f'<line class="grid" x1="{PAD["l"]}" x2="{W - PAD["r"]}" y1="{Y(k):.1f}" y2="{Y(k):.1f}"/>'
                   f'<text x="{PAD["l"] - 8}" y="{Y(k) + 4:.1f}" text-anchor="end">{_num(round(k, 2))}</text>')
        k += step
    out.append(f'<text x="{PAD["l"]}" y="{PAD["t"] - 6}" class="axis-t">Inches</text>')
    for m in range(1, 13):
        x0 = PAD["l"] + (m - 1) * slot + slot * 0.12
        t = mt[m]
        out.append(f'<rect class="mo-typ" x="{x0:.1f}" y="{Y(t):.1f}" width="{bw:.1f}" height="{Y(0) - Y(t):.1f}">'
                   f'<title>Typical {MONTHS[m - 1]}: {t:.2f} in</title></rect>')
        if m in tm:
            v = tm[m]
            out.append(f'<rect class="mo-now" x="{x0 + bw + 2:.1f}" y="{Y(v):.1f}" width="{bw:.1f}" height="{Y(0) - Y(v):.1f}">'
                       f'<title>{MONTHS[m - 1]} {rd["year"]}: {v:.2f} in</title></rect>')
        elif part and m == part["m"]:
            v = part["v"]
            out.append(f'<rect class="mo-part" x="{x0 + bw + 2:.1f}" y="{Y(v):.1f}" width="{bw:.1f}" height="{max(Y(0) - Y(v), 0):.1f}">'
                       f'<title>{MONTHS[m - 1]} {rd["year"]} so far (through {md_short(part["through"])}): {v:.2f} in</title></rect>')
        out.append(f'<text x="{x0 + bw:.1f}" y="{H - 10}" text-anchor="middle">{calendar.month_abbr[m]}</text>')
    out.append("</svg>")
    return "".join(out)


def years_svg(v):
    """One bar per full year (or season), the typical one as a dashed line, this one so far in orange."""
    full = v["full"]
    first, last = min(full), v["cur"]
    vals = list(full.values()) + [v["total"]]
    step = _nice_step(max(vals), 5)
    top = math.ceil(max(vals) / step) * step
    iw, ih = W - PAD["l"] - PAD["r"], H - PAD["t"] - PAD["b"]
    X = _scale(first - 0.5, last + 0.5, PAD["l"], PAD["l"] + iw)
    Y = _scale(0, top, PAD["t"] + ih, PAD["t"])
    bw = max(iw / (last - first + 1) * 0.72, 1.2)
    nm = (lambda p: str(p)) if v["kind"] == "year" else season_name
    out = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-hidden="true">']
    k = 0.0
    while k <= top + 1e-9:
        out.append(f'<line class="grid" x1="{PAD["l"]}" x2="{W - PAD["r"]}" y1="{Y(k):.1f}" y2="{Y(k):.1f}"/>'
                   f'<text x="{PAD["l"] - 8}" y="{Y(k) + 4:.1f}" text-anchor="end">{_num(round(k, 2))}</text>')
        k += step
    out.append(f'<text x="{PAD["l"]}" y="{PAD["t"] - 6}" class="axis-t">Inches</text>')
    stepy = 20 if last - first > 80 else 10
    for yy in range((first // stepy + 1) * stepy, last + 1, stepy):
        out.append(f'<text x="{X(yy):.1f}" y="{H - 10}" text-anchor="middle">{yy}</text>')
    wet, dry = v["wettest"][0][0], v["driest"][0][0]
    for p, val in sorted(full.items()):
        cls = "yr-bar" + (" yr-mark" if p in (wet, dry) else "")
        out.append(f'<rect class="{cls}" x="{X(p) - bw / 2:.1f}" y="{Y(val):.1f}" width="{bw:.1f}" height="{Y(0) - Y(val):.1f}">'
                   f'<title>{nm(p)}: {val:.2f} in</title></rect>')
    out.append(f'<rect class="yr-now" x="{X(last) - bw / 2:.1f}" y="{Y(v["total"]):.1f}" width="{bw:.1f}" '
               f'height="{Y(0) - Y(v["total"]):.1f}"><title>{nm(last)} so far: {v["total"]:.2f} in</title></rect>')
    y_t = Y(v["normal"])
    out.append(f'<line class="yr-typ" x1="{PAD["l"]}" x2="{W - PAD["r"]}" y1="{y_t:.1f}" y2="{y_t:.1f}"/>')
    out.append(f'<text class="lbl rn-halo-2" x="{PAD["l"] + 6}" y="{y_t - 6:.1f}">Typical: {v["normal"]:.1f} in</text>')
    for p, word in ((wet, "Wettest"), (dry, "Driest")):
        val = full[p]
        x = X(p)
        anchor = "end" if x > W - 120 else ("start" if x < PAD["l"] + 60 else "middle")
        out.append(f'<text class="lbl rn-halo-2" x="{x:.1f}" y="{Y(val) - 6:.1f}" text-anchor="{anchor}">{word}: {nm(p)}</text>')
    out.append("</svg>")
    return "".join(out)


# ------------------------------------------------------------------ tables and page
def tbl(caption, head, rows, cls=""):
    return (f'<div class="tbl {cls}" data-no-save><table><caption>{html.escape(caption)}</caption><thead><tr>'
            + "".join(f'<th scope="col">{h}</th>' for h in head) + "</tr></thead><tbody>"
            + "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows) + "</tbody></table></div>")


def running_table(v, per):
    rows = []
    for i in range(per.pos[v["start"].strftime("%m-%d")], 365):
        d = per.date_at(v["cur"], i)
        if d.day != calendar.monthrange(d.year, d.month)[1] and i != v["i_now"]:
            continue
        this = f'{v["this"][i]:.2f}' if i < len(v["this"]) and v["this"][i] is not None else "–"
        b = v["band"][i]
        rows.append([f"{md_short(d)}", this, f'{v["curve"][i]:.2f}' if v["curve"][i] is not None else "–",
                     f"{b[0]:.2f}–{b[1]:.2f}" if b else "–"])
        if i == v["i_now"]:
            rows[-1][0] += " (latest)"
    return ("<table><thead><tr><th scope=\"col\">Through</th><th scope=\"col\">" + html.escape(v["name"])
            + " (in)</th><th scope=\"col\">Typical (in)</th><th scope=\"col\">3 in 5 years (in)</th></tr></thead><tbody>"
            + "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows) + "</tbody></table>")


def months_table(rd):
    mt, tm, part = rd["month_typ"], rd["this_months"], rd["part"]
    rows = []
    for m in range(1, 13):
        if m in tm:
            now = f"{tm[m]:.2f}"
        elif part and m == part["m"]:
            now = f"{part['v']:.2f} (so far)"
        else:
            now = "–"
        rows.append([MONTHS[m - 1], f"{mt[m]:.2f}", now])
    return ("<table><thead><tr><th scope=\"col\">Month</th><th scope=\"col\">Typical (in)</th><th scope=\"col\">"
            + str(rd["year"]) + " (in)</th></tr></thead><tbody>"
            + "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows) + "</tbody></table>")


def years_table(v):
    nm = (lambda p: str(p)) if v["kind"] == "year" else season_name
    rows = [[nm(v["cur"]) + " (so far)", f'{v["total"]:.2f}']] + [[nm(p), f"{x:.2f}"] for p, x in sorted(v["full"].items(), reverse=True)]
    head = "Year" if v["kind"] == "year" else "Season (Oct–Sep)"
    return (f"<table><thead><tr><th scope=\"col\">{head}</th><th scope=\"col\">Inches</th></tr></thead><tbody>"
            + "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows) + "</tbody></table>")


def figure(fid, title, keys, svg, notice, table_html, extra_cls=""):
    return (f'<figure id="{fid}" class="figure {extra_cls}" style="margin:0">'
            f'<p class="fig-title">{html.escape(title)}</p><div class="keys">{keys}</div>'
            f'<div class="chart" aria-label="{html.escape(title)}">{svg}</div>'
            f'<p class="notice">{html.escape(notice)}</p>'
            f'<details><summary>Show the data as a table</summary><div class="tablewrap">{table_html}</div></details>'
            '</figure>')


def keys_running(v, C):
    unit = "year" if v["kind"] == "year" else "season"
    return (f'<span class="k-sig line"><b>Orange line</b> rain in {html.escape(C)} this {unit} ({html.escape(v["name"])})</span>'
            f'<span class="k-ink line dash"><b>Dashed line</b> a typical {unit}, 1991–2020</span>'
            f'<span class="k-band"><b>Gray band</b> the middle 3 of every 5 {unit}s, 1991–2020</span>')


def keys_years(v, C):
    unit = "year" if v["kind"] == "year" else "season (October 1 to September 30)"
    return (f'<span class="k-noise"><b>Gray bars</b> each full {unit} on {html.escape(possessive(C))} record</span>'
            f'<span class="k-sig"><b>Orange bar</b> this {"year" if v["kind"] == "year" else "season"} so far</span>'
            f'<span class="k-ink line dash"><b>Dashed line</b> a typical {"year" if v["kind"] == "year" else "season"}, 1991–2020</span>')


def switch_html(se):
    return ('<div class="view-switch" role="group" aria-label="Count rain from" hidden>'
            '<button type="button" data-view="year" aria-pressed="true">Calendar year</button>'
            '<button type="button" data-view="season" aria-pressed="false">Rain season (since Oct 1)</button></div>')


def render_rain(rd, seo_head, nearby, tabs, main_site, template):
    c, t, yr, se = rd["city"], rd["text"], rd["yr"], rd["se"]
    asof = date.fromisoformat(rd["asof"])
    py, ps = Period("year"), Period("season")

    def now_block(v, per, sfx, hidden):
        return (f'<div class="view" data-view="{v["kind"]}"{" hidden" if hidden else ""}>'
                f'<div class="prose"><p>{html.escape(t["p_now" + sfx])}</p></div>'
                + figure("rain-so-far" if not sfx else "rain-so-far-season", t["t_now" + sfx], keys_running(v, c["name"]),
                         running_svg(v, per), t["n_now" + sfx], running_table(v, per))
                + "</div>")

    def all_block(v, sfx, hidden):
        return (f'<div class="view" data-view="{v["kind"]}"{" hidden" if hidden else ""}>'
                f'<div class="prose"><p>{html.escape(t["p_all" + sfx])}</p></div>'
                + figure("rain-every-year" if not sfx else "rain-every-season", t["t_all" + sfx], keys_years(v, c["name"]),
                         years_svg(v), t["n_all" + sfx], years_table(v))
                + "</div>")

    now_html = now_block(yr, py, "", False)
    all_html = all_block(yr, "", False)
    if se is not None:
        now_html = switch_html(se) + now_html + now_block(se, ps, "_s", True)
        all_html += all_block(se, "_s", True)

    days_rows = [[f"{md(d)}, {d.year}", f"{v:.2f}"] for v, d in rd["top_days"]]
    month_rows = [[f"{MONTHS[m - 1]} {y}", f"{v:.2f}"] for v, y, m in rd["top_months"]]
    wy = [[str(p), f"{v:.2f}"] for p, v in yr["wettest"]]
    dy = [[str(p), f"{v:.2f}"] for p, v in yr["driest"]]
    book = ('<div class="book">'
            + tbl(f"Wettest days in {c['name']}", ["Day", "Inches"], days_rows)
            + tbl(f"Wettest months in {c['name']}", ["Month", "Inches"], month_rows)
            + tbl(f"Wettest years in {c['name']}", ["Year", "Inches"], wy)
            + tbl(f"Driest years in {c['name']}", ["Year", "Inches"], dy)
            + "</div>")
    keys_m = ('<span class="k-noise"><b>Gray bars</b> a typical month, 1991–2020</span>'
              f'<span class="k-sig"><b>Orange bars</b> each month of {rd["year"]}</span>'
              + ('<span class="k-edge"><b>Light orange bar</b> this month so far</span>' if rd["part"] else ""))
    season_note = ("<li><strong>Rain season:</strong> October 1 to September 30, the way rain is counted on the West Coast. "
                   "A typical season is the average from October 1990 to September 2020.</li>") if se is not None else ""
    fill = {
        "TITLE": html.escape(rd["title"]), "DESCRIPTION": html.escape(rd["description"], quote=True),
        "HEAD_SEO": seo_head, "MAIN": main_site, "CITY": html.escape(c["name"]), "STATE": html.escape(c["state"]),
        "TABS": tabs, "PUBLISHED": rd.get("published_html", ""), "ASOF_WORDS": f"{asof:%B} {asof.day}, {asof.year}",
        "H1": html.escape(t["h1"]), "DEK": html.escape(t["dek"]), "LEDE": html.escape(t["lede"]),
        "WHY": html.escape(t["why"]), "LAST": html.escape(t["last"]),
        "H2_NOW": html.escape(t["h2_now"]), "NOW": now_html,
        "H2_MONTHS": html.escape(t["h2_months"]), "P_MONTHS": html.escape(t["p_months"]),
        "MONTHS_FIG": figure("rain-by-month", t["t_months"], keys_m, months_svg(rd), t["n_months"], months_table(rd)),
        "H2_ALL": html.escape(t["h2_all"]), "ALL": all_html,
        "H2_DAYS": html.escape(t["h2_days"]), "P_DAYS": html.escape(t["p_days"]), "BOOK": book,
        "NEARBY": nearby, "RECORD_NAME": html.escape(c["record_name"]), "CAVEAT": html.escape(c["caveat"]),
        "FIRST_YEAR": str(rd["first_year"]), "SEASON_NOTE": season_note,
    }
    tpl = template
    for k, v in fill.items():
        tpl = tpl.replace("{{" + k + "}}", v)
    left = [p for p in tpl.split("{{")[1:] if "}}" in p[:40]]
    if left:
        raise RuntimeError(f"Unfilled placeholders on the rain page: {[p.split('}}')[0] for p in left]}")
    return tpl
