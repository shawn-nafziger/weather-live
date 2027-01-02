"""
snow.py: each place's snowfall page, weather/almanac/<place>/snowfall/ (Dec 3, 2026).

What it answers, in a reader's words: "What is the average snowfall in <city>?" and "When does it first snow?"
Built from the same official record as the place's other pages (NOAA via RCC-ACIS), right after its overview.

Decisions (Shawn, Dec 3, 2026; plan in the "Weather intelligence" Project doc almanac-branch-pages-proposal.md):
  * A page only where snow was measured in at least 25 of the 1991-2020 winters, the 1991-2020 average is at
    least 6 inches, and the place still measures snow (a counted winter within the last two). About 140 places.
    Places with a long gap (Denver has no snowfall 1995-2006) get no page: their average wouldn't match NOAA's.
  * The page shows our own 1991-2020 average, with the number of winters it covers (NOAA's published normals
    fill gaps with estimates; ours match them within about an inch where we have 25+ winters).
  * No claim that snowfall has gone up or down: how snow is measured has changed (how often the snow board is
    cleared, airports that moved or stopped measuring), so old and new totals don't compare well.
  * Title phrase "average snowfall" (keyword library: "average snowfall <city>", 43 cities).

Which winters count (methods: a month counts with no more than 9 missing days):
  * A winter (July 1 to June 30, named by its two years) counts when October through April all count, and none of
    its months looks like missing snow recorded as zero: a month averaging lows of 20 °F or colder with at least
    1.5 inches of precipitation but under an inch of snow (Syracuse, 1922-24).
  * A first-snow date counts when every month from September to that date counts; a counted winter with no
    measurable snow is later than any date.

Every sentence is chosen from the place's numbers and checked (SnowError if a check fails: the page isn't written
that day, and carry_over.py keeps the last good one).
"""
import calendar
import html
import math
from datetime import date

import numpy as np

from frost import (chance_dates, doy_fall, fall_date, md, md_short, possessive, plural, table,
                   W, H, PAD, _ticks_days)

MEASURABLE = 0.1          # inches: the first "measurable" snow
MIN_NORMAL_WINTERS = 25   # winters counted in 1991-2020 for a page
MIN_AVG_IN = 6            # inches a winter (Shawn, Nov 12, 2026)
MAX_MISSING_PER_MONTH = 9
SUFFIX = " · Tall Order Digital"
TITLE_MAX = 62
COMPLETE_MONTHS = (10, 11, 12, 1, 2, 3, 4)
FIRST_FROM_MONTH = 9      # first-snow dates need September onward complete
BAD_MONTH = {"lo_max": 20, "pr_min": 1.5, "sn_max": 1.0}


class SnowError(Exception):
    pass


def season_name(s):
    return f"{s}–{str(s + 1)[2:]}"


def inches(v):
    """Whole inches for anything 10 or more, one decimal below that."""
    return f"{v:.0f}" if v >= 10 else f"{v:.1f}"


def _months(h):
    """{(year, month): {"ok": complete, "bad": snow looks missing, "sn": total}} from the snowfall column."""
    g = h.groupby(["Y", "M"]).agg(n=("Sn", "count"), sn=("Sn", "sum"), pr=("Pr", "sum"), lo=("Lo", "mean"))
    out = {}
    for (y, m), r in g.iterrows():
        dim = calendar.monthrange(int(y), int(m))[1]
        bad = bool(r.lo <= BAD_MONTH["lo_max"] and r.pr >= BAD_MONTH["pr_min"] and r.sn < BAD_MONTH["sn_max"])
        out[(int(y), int(m))] = {"ok": dim - int(r.n) <= MAX_MISSING_PER_MONTH, "bad": bad, "sn": float(r.sn)}
    return out


def _ym(s, m):
    return (s if m >= 7 else s + 1, m)


def winters(h, today):
    """Counted winters: {season start year: total inches}, plus the first-snow dates
    {season: date or None (no measurable snow)} and the reason each other winter was left out."""
    mon = _months(h)
    snowy = h[h["Sn"] >= MEASURABLE]
    first_by = snowy.assign(S=np.where(snowy["M"] >= 7, snowy["Y"], snowy["Y"] - 1)).groupby("S")["D"].min()
    tot = h.assign(S=np.where(h["M"] >= 7, h["Y"], h["Y"] - 1)).groupby("S")["Sn"].sum()
    totals, firsts, left_out = {}, {}, {}
    cur = today.year if today.month >= 7 else today.year - 1
    for s in range(int(h["Y"].min()) - 1, cur):
        if date(s + 1, 6, 30) >= today:
            continue
        ms = [mon.get(_ym(s, m)) for m in range(7, 13)] + [mon.get(_ym(s, m)) for m in range(1, 7)]
        if any(x and x["bad"] for x in ms):
            left_out[s] = "snow looks missing"
            continue
        if not all(mon.get(_ym(s, m), {}).get("ok") for m in COMPLETE_MONTHS):
            if s in tot.index:
                left_out[s] = "months missing"
            continue
        totals[s] = float(tot.get(s, 0.0))
    # first snow: also for the season in progress
    for s in range(int(h["Y"].min()) - 1, cur + 1):
        ms = [mon.get(_ym(s, m)) for m in range(7, 13)] + [mon.get(_ym(s, m)) for m in range(1, 7)]
        if any(x and x["bad"] for x in ms):
            continue
        f = first_by.get(s)
        if f is not None:
            f = f.date()
            needed = [_ym(s, m) for m in list(range(FIRST_FROM_MONTH, 13)) + list(range(1, 7))
                      if date(*_ym(s, m), 1) <= f]
            if all(mon.get(ym, {}).get("ok") for ym in needed):
                firsts[s] = f
        elif s in totals:
            firsts[s] = None
    return totals, firsts, left_out


def has_snow_page(totals, today):
    normal = [v for s, v in totals.items() if 1991 <= s <= 2020]
    if len(normal) < MIN_NORMAL_WINTERS:
        return False, f"only {len(normal)} winters measured in 1991-2020 (needs {MIN_NORMAL_WINTERS})"
    avg = sum(normal) / len(normal)
    if avg < MIN_AVG_IN:
        return False, f"averages {avg:.1f} inches a winter (needs {MIN_AVG_IN})"
    cur = today.year if today.month >= 7 else today.year - 1
    if max(totals) < cur - 2:
        return False, f"snow last measured in the {season_name(max(totals))} winter"
    return True, ""


def build_snow(ov, h, today=None):
    """ov: the overview's data; h: the loaded record. Returns everything the page shows, or raises SnowError."""
    today = today or date.today()
    city = ov["city"]
    C, Cs = city["name"], possessive(city["name"])
    totals, firsts, left_out = winters(h, today)
    if not totals:
        raise SnowError("no counted winters")
    ok, why = has_snow_page(totals, today)
    if not ok:
        raise SnowError(why)
    asof = date.fromisoformat(ov["asof"])
    cur = asof.year if asof.month >= 7 else asof.year - 1

    normal = {s: v for s, v in totals.items() if 1991 <= s <= 2020}
    n_norm = len(normal)
    avg = sum(normal.values()) / n_norm

    # average by month, 1991-2020 (complete months that aren't flagged)
    mon = _months(h)
    by_month = {}
    for m in range(1, 13):
        vals = [mon[(y, m)]["sn"] for y in range(1991 if m >= 7 else 1992, 2021 if m >= 7 else 2021)
                if (y, m) in mon and mon[(y, m)]["ok"] and not mon[(y, m)]["bad"]]
        by_month[m] = sum(vals) / len(vals) if len(vals) >= MIN_NORMAL_WINTERS else None
    shown_months = [m for m in (9, 10, 11, 12, 1, 2, 3, 4, 5) if by_month.get(m) is not None and round(by_month[m], 1) > 0]
    top_month = max((m for m in shown_months), key=lambda m: by_month[m])

    # first snow, 1991-2020
    fn = {s: v for s, v in firsts.items() if 1991 <= s <= 2020}
    fvals = [doy_fall(v) for v in fn.values() if v is not None]
    fnone = sum(v is None for v in fn.values())
    if len(fn) < MIN_NORMAL_WINTERS:
        raise SnowError(f"only {len(fn)} first-snow dates in 1991-2020")
    fq = chance_dates(fvals, fnone, "fall")
    if fq[0.5] is None:
        raise SnowError("no typical first-snow date")
    first_typ = fall_date(fq[0.5])
    first_early = fall_date(fq[0.1]) if fq[0.1] is not None else None
    first_late = fall_date(fq[0.9]) if fq[0.9] is not None else None
    past_firsts = {s: v for s, v in firsts.items() if s < cur and v is not None}
    latest_s = max(past_firsts, key=lambda s: doy_fall(past_firsts[s]))
    earliest_s = min(past_firsts, key=lambda s: doy_fall(past_firsts[s]))

    # this winter so far
    so_far = float(h[(h["D"].dt.date >= date(cur, 7, 1)) & (h["D"].dt.date <= asof)]["Sn"].sum())
    k = doy_fall(asof)
    to_date = []
    for s in normal:
        g = h[(h["D"].dt.date >= date(s, 7, 1)) & (h["D"].dt.date <= fall_date(k).replace(year=s if asof.month >= 7 else s + 1))]
        to_date.append(float(g["Sn"].sum()))
    avg_to_date = sum(to_date) / len(to_date)
    this_first = firsts.get(cur, "missing")
    if this_first == "missing":
        snowy = h[(h["Sn"] >= MEASURABLE) & (h["D"].dt.date >= date(cur, 7, 1)) & (h["D"].dt.date <= asof)]
        this_first = snowy["D"].min().date() if len(snowy) else None
    first_so_far = None
    if this_first is None:
        earlier = {s: v for s, v in firsts.items() if s < cur}
        by_now = sum(1 for v in earlier.values() if v is not None and doy_fall(v) <= k)
        first_so_far = {"by_now": by_now, "of": len(earlier),
                        "past_latest": k > doy_fall(past_firsts[latest_s])}

    # snowiest winters and days
    ranked = sorted(totals.items(), key=lambda kv: -kv[1])
    most_s, most_v = ranked[0]
    least_s, least_v = ranked[-1]
    day = h.loc[h["Sn"].idxmax()]
    big_day = {"date": day["D"].date(), "v": float(day["Sn"])}

    # ---- words ----
    title = f"{C} Average Snowfall and First Snow"
    if len(title) + len(SUFFIX) > TITLE_MAX:
        title = f"{C} Average Snowfall"
    avg_w = inches(avg)
    h1 = f"{Cs} average snowfall is about {avg_w} inches a winter"
    dek = f"The first snow usually comes around {md(first_typ)}."
    if this_first is None:
        dek += (f" This winter it hasn't come yet, as of {md(asof)}"
                + (": later than any first snow on record." if first_so_far["past_latest"] else "."))
    else:
        dek += f" This winter it came on {md(this_first)}."
    lede = (f"From 1991 to 2020, {C} got an average of {avg_w} inches of snow a winter, counting the {n_norm} winters "
            f"with a full record. {MONTHS[top_month]} is usually the snowiest month, with about "
            f"{inches(by_month[top_month])} inches.")
    why_care = ("Knowing a normal winter helps you judge this one. Is it a big snow year or a quiet one, and how soon "
                "will the shovel come out?")
    diff = so_far - avg_to_date
    p_now = (f"So far this winter, as of {md(asof)}, {C} has had {inches(so_far) if so_far > 0 else 'no'}"
             f"{' inches of' if so_far > 0 else ''} snow. By this date, a typical winter has had about "
             f"{inches(avg_to_date)} inches.")

    h2_winters = f"How much snow does {C} get in a winter?"
    p_winters = (f"About {avg_w} inches in an average winter. The snowiest winter on record was {season_name(most_s)}, "
                 f"with {inches(most_v)} inches; the least snowy was {season_name(least_s)}, with "
                 f"{inches(least_v) if least_v > 0 else 'none'}{' inches' if least_v > 0 else ''}. ") + p_now
    p_no_trend = ("This page doesn't say whether snowfall has gone up or down. How snow is measured has changed over "
                  "the years, so old and new totals don't compare well.")
    t_winters = f"{Cs} snowfall, every winter since {season_name(min(totals))}"

    h2_month = f"Which month gets the most snow in {C}?"
    order = sorted(shown_months, key=lambda m: -by_month[m])
    second = order[1] if len(order) > 1 else None
    p_month = (f"{MONTHS[top_month]}, with about {inches(by_month[top_month])} inches in an average year"
               + (f", then {MONTHS[second]}, with about {inches(by_month[second])}." if second else ".")
               + f" Those averages cover 1991 to 2020.")
    t_month = f"{MONTHS[top_month]} is {Cs} snowiest month"

    h2_first = f"When does {C} get its first snow?"
    p_first = (f"In half of winters from 1991 to 2020, {Cs} first measurable snow had come by {md(first_typ)}"
               + (f". In 1 winter in 10 it came by {md(first_early)}" if first_early else "")
               + (f", and in 1 in 10 it held off until {md(first_late)}." if first_late else "."))
    p_first += (f" The earliest first snow on record came on {md(past_firsts[earliest_s])}, {past_firsts[earliest_s].year}; "
                f"the latest on {md(past_firsts[latest_s])}, {past_firsts[latest_s].year}.")
    if this_first is None:
        f = first_so_far
        p_first += (f" This winter it hasn't come yet. In {f['by_now']} of {f['of']} earlier winters, "
                    f"the first snow had come by {md(asof)}.")
    else:
        d = doy_fall(this_first) - fq[0.5]
        p_first += (f" This winter the first snow came on {md(this_first)}, "
                    + (f"{plural(abs(int(round(d))), 'day')} {'later' if d > 0 else 'earlier'} than usual." if abs(d) >= 1
                       else "right on the usual date."))
    t_first = f"{Cs} first measurable snow, every winter since {season_name(min(firsts))}"

    h2_records = f"What were {Cs} snowiest winters?"
    p_records = (f"{season_name(most_s)}, with {inches(most_v)} inches, tops the list. The most snow in a single day "
                 f"was {inches(big_day['v'])} inches, on {md(big_day['date'])}, {big_day['date'].year}.")

    desc = (f"{C} averages about {avg_w} inches of snow a winter (1991–2020), and the first snow usually comes around "
            f"{md_short(first_typ)}. Every winter since {min(totals)}, from NOAA's official record.")
    if len(desc) > 160:
        desc = (f"{C} averages about {avg_w} inches of snow a winter, and the first snow usually comes around "
                f"{md_short(first_typ)}. From NOAA's official record.")

    sd = {
        "slug": ov["slug"], "city": city, "asof": ov["asof"], "built": today.isoformat(), "season": cur,
        "totals": totals, "firsts": firsts, "left_out": left_out, "normal_n": n_norm, "avg": avg,
        "by_month": by_month, "shown_months": shown_months, "top_month": top_month,
        "fq": fq, "first_typ": first_typ, "first_early": first_early, "first_late": first_late,
        "earliest": (earliest_s, past_firsts[earliest_s]), "latest": (latest_s, past_firsts[latest_s]),
        "so_far": so_far, "avg_to_date": avg_to_date, "this_first": this_first, "first_so_far": first_so_far,
        "most": (most_s, most_v), "least": (least_s, least_v), "big_day": big_day, "ranked": ranked,
        "title": title, "description": desc,
        "text": {"h1": h1, "dek": dek, "lede": lede, "why": why_care,
                 "h2_winters": h2_winters, "p_winters": p_winters, "p_no_trend": p_no_trend, "t_winters": t_winters,
                 "h2_month": h2_month, "p_month": p_month, "t_month": t_month,
                 "h2_first": h2_first, "p_first": p_first, "t_first": t_first,
                 "h2_records": h2_records, "p_records": p_records},
    }
    check(sd)
    return sd


MONTHS = {m: calendar.month_name[m] for m in range(1, 13)}


def check(sd):
    """Each sentence's numbers, checked against the data (SnowError if one is wrong)."""
    t = sd["text"]
    normal = [v for s, v in sd["totals"].items() if 1991 <= s <= 2020]
    if len(normal) != sd["normal_n"] or abs(sum(normal) / len(normal) - sd["avg"]) > 1e-9:
        raise SnowError("average doesn't match the winters")
    if f"about {inches(sd['avg'])} inches" not in t["h1"] or "average snowfall" not in t["h1"]:
        raise SnowError("headline lost the average or its search phrase")
    if not t["h1"].startswith(possessive(sd["city"]["name"]) + " average snowfall"):
        raise SnowError("headline must start with the place's average snowfall")
    if "Average Snowfall" not in sd["title"]:
        raise SnowError("title lost its search phrase")
    # typical first snow: at least half of 1991-2020 winters had it by then
    fn = {s: v for s, v in sd["firsts"].items() if 1991 <= s <= 2020}
    k = doy_fall(sd["first_typ"])
    if sum(1 for v in fn.values() if v is not None and doy_fall(v) <= k) / len(fn) < 0.5:
        raise SnowError("typical first-snow date is wrong")
    if md(sd["first_typ"]) not in t["dek"] or md(sd["first_typ"]) not in t["p_first"]:
        raise SnowError("first-snow date missing from the text")
    most_s, most_v = sd["most"]
    if any(v > most_v for v in sd["totals"].values()) or season_name(most_s) not in t["p_winters"]:
        raise SnowError("snowiest winter is wrong")
    least_s, least_v = sd["least"]
    if any(v < least_v for v in sd["totals"].values()):
        raise SnowError("least snowy winter is wrong")
    top = sd["top_month"]
    if any(sd["by_month"][m] > sd["by_month"][top] for m in sd["shown_months"]):
        raise SnowError("snowiest month is wrong")
    if MONTHS[top] not in t["lede"] or MONTHS[top] not in t["t_month"]:
        raise SnowError("snowiest month missing from the text")
    if sd["this_first"] is None:
        if "hasn't come yet" not in t["dek"]:
            raise SnowError("this winter's first snow: text and data disagree")
        latest = doy_fall(sd["latest"][1])
        says_record = "later than any first snow on record" in t["dek"]
        if says_record != (doy_fall(date.fromisoformat(sd["asof"])) > latest):
            raise SnowError("'later than any first snow on record' is wrong")
    elif md(sd["this_first"]) not in t["dek"]:
        raise SnowError("this winter's first snow missing from the headline area")
    for word in ("trend", "signal", "noise", "percentile", "luck"):
        if any(word in t[k] for k in t):
            raise SnowError(f"analysis word {word!r} in the story text")


# ------------------------------------------------------------------ charts (SVG in the HTML, no script needed)
def winters_svg(sd):
    tot = sd["totals"]
    s0, s1 = min(tot), sd["season"]
    vals = list(tot.values()) + [sd["so_far"]]
    hi = max(vals) * 1.08
    iw, ih = W - PAD["l"] - PAD["r"], H - PAD["t"] - PAD["b"]
    X = lambda s: PAD["l"] + (s - (s0 - 1)) / (s1 + 1 - (s0 - 1)) * iw  # noqa: E731
    Y = lambda v: PAD["t"] + ih - v / hi * ih  # noqa: E731
    bw = max(1.5, iw / (s1 - s0 + 2) * 0.72)
    parts = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-hidden="true">']
    step = next(st for st in (5, 10, 20, 25, 50, 100) if hi / st <= 6)
    for v in range(0, int(hi) + 1, step):
        parts.append(f'<line class="grid" x1="{PAD["l"]}" x2="{W - PAD["r"]}" y1="{Y(v):.1f}" y2="{Y(v):.1f}"/>'
                     f'<text x="{PAD["l"] - 8}" y="{Y(v) + 4:.1f}" text-anchor="end">{v}</text>')
    ystep = 20 if s1 - s0 > 80 else 10
    for yr in range((s0 // ystep + 1) * ystep, s1 + 1, ystep):
        parts.append(f'<text x="{X(yr):.1f}" y="{H - 8}" text-anchor="middle">{yr}</text>')
    for s, v in sorted(tot.items()):
        parts.append(f'<rect class="sn-bar" x="{X(s) - bw / 2:.1f}" y="{Y(v):.1f}" width="{bw:.1f}" height="{Y(0) - Y(v):.1f}">'
                     f'<title>{season_name(s)}: {inches(v)} inches</title></rect>')
    v = sd["so_far"]
    parts.append(f'<rect class="sn-now" x="{X(s1) - bw / 2:.1f}" y="{Y(v):.1f}" width="{bw:.1f}" height="{max(0.0, Y(0) - Y(v)):.1f}">'
                 f'<title>{season_name(s1)} so far: {inches(v)} inches</title></rect>')
    a = sd["avg"]
    parts.append(f'<line class="sn-avg" x1="{PAD["l"]}" x2="{W - PAD["r"]}" y1="{Y(a):.1f}" y2="{Y(a):.1f}"/>'
                 f'<text class="lbl sn-halo" x="{PAD["l"] + 8}" y="{Y(a) - 6:.1f}">Average, 1991–2020: {inches(a)} in</text>')
    parts.append("</svg>")
    return "".join(parts)


def months_svg(sd):
    ms, bm = sd["shown_months"], sd["by_month"]
    hi = max(bm[m] for m in ms) * 1.15
    iw, ih = W - PAD["l"] - PAD["r"], H - PAD["t"] - PAD["b"]
    slot = iw / len(ms)
    Y = lambda v: PAD["t"] + ih - v / hi * ih  # noqa: E731
    parts = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-hidden="true">']
    step = next(st for st in (1, 2, 5, 10, 20) if hi / st <= 6)
    for v in range(0, int(hi) + 1, step):
        parts.append(f'<line class="grid" x1="{PAD["l"]}" x2="{W - PAD["r"]}" y1="{Y(v):.1f}" y2="{Y(v):.1f}"/>'
                     f'<text x="{PAD["l"] - 8}" y="{Y(v) + 4:.1f}" text-anchor="end">{v}</text>')
    for i, m in enumerate(ms):
        x = PAD["l"] + slot * i + slot * 0.15
        v = bm[m]
        cls = "sn-top" if m == sd["top_month"] else "sn-bar"
        parts.append(f'<rect class="{cls}" x="{x:.1f}" y="{Y(v):.1f}" width="{slot * 0.7:.1f}" height="{Y(0) - Y(v):.1f}">'
                     f'<title>{MONTHS[m]}: {inches(v)} inches</title></rect>'
                     f'<text x="{x + slot * 0.35:.1f}" y="{Y(v) - 6:.1f}" text-anchor="middle" class="lbl">{inches(v)}</text>'
                     f'<text x="{x + slot * 0.35:.1f}" y="{H - 8}" text-anchor="middle">{calendar.month_abbr[m]}</text>')
    parts.append("</svg>")
    return "".join(parts)


def firsts_svg(sd):
    pts = sorted((s, doy_fall(v)) for s, v in sd["firsts"].items() if v is not None)
    if sd["this_first"] is not None and sd["season"] not in sd["firsts"]:
        pts.append((sd["season"], doy_fall(sd["this_first"])))
    vals = [v for _, v in pts]
    lo, hi = min(vals) - 6, max(vals) + 6
    x0, x1 = min(s for s, _ in pts) - 1, sd["season"] + 1
    iw, ih = W - PAD["l"] - PAD["r"], H - PAD["t"] - PAD["b"]
    X = lambda y: PAD["l"] + (y - x0) / (x1 - x0) * iw  # noqa: E731
    Y = lambda v: PAD["t"] + (v - lo) / (hi - lo) * ih  # noqa: E731
    parts = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-hidden="true">']
    for n, lab in _ticks_days(lo, hi, fall_date):
        parts.append(f'<line class="grid" x1="{PAD["l"]}" x2="{W - PAD["r"]}" y1="{Y(n):.1f}" y2="{Y(n):.1f}"/>'
                     f'<text x="{PAD["l"] - 8}" y="{Y(n) + 4:.1f}" text-anchor="end">{lab}</text>')
    step = 20 if x1 - x0 > 80 else 10
    for yr in range((x0 // step + 1) * step, x1 + 1, step):
        parts.append(f'<text x="{X(yr):.1f}" y="{H - 8}" text-anchor="middle">{yr}</text>')
    labels = []
    for v, cls, lab in ((sd["fq"][0.5], "typ", "Typical"), (sd["fq"][0.9], "late", "9 in 10 winters had snow by")):
        if v is None:
            continue
        parts.append(f'<line class="sn-{cls}" x1="{PAD["l"]}" x2="{W - PAD["r"]}" y1="{Y(v):.1f}" y2="{Y(v):.1f}"/>')
        labels.append(f'<text class="lbl sn-halo" x="{W - PAD["r"] - 14}" y="{Y(v) - 6:.1f}" text-anchor="end">{lab}: {md_short(fall_date(v))}</text>')
    for s, v in pts:
        now = s == sd["season"]
        parts.append(f'<circle class="{"sn-now" if now else "sn-dot"}" cx="{X(s):.1f}" cy="{Y(v):.1f}" r="{6 if now else 3.4}">'
                     f'<title>{season_name(s)}: {md(fall_date(v))}</title></circle>')
    parts += labels
    parts.append("</svg>")
    return "".join(parts)


def render_snow(sd, seo_head, nearby, tabs, main_site, template):
    c, t = sd["city"], sd["text"]
    asof = date.fromisoformat(sd["asof"])
    tot = sd["totals"]
    keyrows = [
        ["Average snowfall, 1991–2020", f"{inches(sd['avg'])} inches a winter ({sd['normal_n']} winters measured)"],
        ["Snowiest month", f"{MONTHS[sd['top_month']]}, about {inches(sd['by_month'][sd['top_month']])} inches"],
        ["Typical first snow", md(sd["first_typ"])],
        ["Snowiest winter", f"{season_name(sd['most'][0])}, {inches(sd['most'][1])} inches"],
        ["Most snow in one day", f"{inches(sd['big_day']['v'])} inches, {md(sd['big_day']['date'])}, {sd['big_day']['date'].year}"],
        ["This winter so far", (f"{inches(sd['so_far'])} inches" if sd["so_far"] > 0 else "No snow yet")
                               + f" (a typical winter has had {inches(sd['avg_to_date'])} by now)"],
    ]
    w_rows = [[season_name(s), inches(v)] for s, v in sorted(tot.items(), reverse=True)]
    w_rows.insert(0, [f"{season_name(sd['season'])} (so far)", inches(sd["so_far"])])
    m_rows = [[MONTHS[m], inches(sd["by_month"][m])] for m in sd["shown_months"]]
    f_rows = [[season_name(s), md(v) if v else "No measurable snow"] for s, v in sorted(sd["firsts"].items(), reverse=True)]
    if sd["season"] not in sd["firsts"]:
        f_rows.insert(0, [season_name(sd["season"]), md(sd["this_first"]) if sd["this_first"] else "Not yet"])
    top10 = [[i + 1, season_name(s), inches(v)] for i, (s, v) in enumerate(sd["ranked"][:10])]
    fill = {
        "TITLE": html.escape(sd["title"]), "DESCRIPTION": html.escape(sd["description"], quote=True),
        "HEAD_SEO": seo_head, "MAIN": main_site, "CITY": html.escape(c["name"]), "STATE": html.escape(c["state"]),
        "TABS": tabs, "PUBLISHED": sd.get("published_html", ""), "ASOF_WORDS": f"{asof:%B} {asof.day}, {asof.year}",
        "H1": html.escape(t["h1"]), "DEK": html.escape(t["dek"]),
        "LEDE": html.escape(t["lede"]), "WHY": html.escape(t["why"]),
        "KEY_TABLE": table(["", ""], keyrows, f"{c['name']} snowfall at a glance").replace(
            "<thead><tr><th scope=\"col\"></th><th scope=\"col\"></th></tr></thead>", ""),
        "H2_WINTERS": html.escape(t["h2_winters"]), "P_WINTERS": html.escape(t["p_winters"]),
        "P_NO_TREND": html.escape(t["p_no_trend"]), "T_WINTERS": html.escape(t["t_winters"]),
        "SVG_WINTERS": winters_svg(sd),
        "TAB_WINTERS": table(["Winter", "Inches of snow"], w_rows, f"{c['name']} snowfall by winter"),
        "H2_MONTH": html.escape(t["h2_month"]), "P_MONTH": html.escape(t["p_month"]), "T_MONTH": html.escape(t["t_month"]),
        "SVG_MONTH": months_svg(sd),
        "TAB_MONTH": table(["Month", "Average inches, 1991–2020"], m_rows, f"{c['name']} average snowfall by month"),
        "H2_FIRST": html.escape(t["h2_first"]), "P_FIRST": html.escape(t["p_first"]), "T_FIRST": html.escape(t["t_first"]),
        "SVG_FIRST": firsts_svg(sd),
        "TAB_FIRST": table(["Winter", "First measurable snow"], f_rows, f"{c['name']} first snow by winter"),
        "H2_RECORDS": html.escape(t["h2_records"]), "P_RECORDS": html.escape(t["p_records"]),
        "TOP_TABLE": table(["#", "Winter", "Inches"], top10, f"{c['name']}'s 10 snowiest winters"),
        "NEARBY": nearby, "RECORD_NAME": html.escape(c["record_name"]), "CAVEAT": html.escape(c["caveat"]),
        "FIRST_YEAR": str(min(tot)),
    }
    tpl = template
    for k, v in fill.items():
        tpl = tpl.replace("{{" + k + "}}", v)
    left = [p for p in tpl.split("{{")[1:] if "}}" in p[:40]]
    if left:
        raise RuntimeError(f"Unfilled placeholders on the snowfall page: {[p.split('}}')[0] for p in left]}")
    return tpl
