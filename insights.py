"""Turn the processed data into plain-language insights for the dashboard.

Every function returns an Insight: a short verdict (status), a color for it, a one-sentence
headline, the numbers behind it, and any caveat about data timing. The rules are fixed
and documented (see config.py), so a reader can check every verdict against the data.

Two periods are compared side by side:
    this quarter   the calendar quarter of the latest monthly data, vs the quarter before
    year to date   January through the latest month, vs the same months a year earlier
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

import config


@dataclass
class Period:
    label: str                 # "Q4 2026" or "2026 through November"
    start: pd.Timestamp
    end: pd.Timestamp          # inclusive end of the period (quarter end, or latest date)
    compare_start: pd.Timestamp
    compare_end: pd.Timestamp
    compare_label: str         # "Q3 2026" or "same months of 2025"
    kind: str                  # "quarter" or "ytd"


@dataclass
class Insight:
    title: str
    status: str
    tone: str                  # "blue" (favorable/healthy), "orange" (unfavorable), "gray" (neutral)
    headline: str
    facts: list = field(default_factory=list)      # (label, value) pairs
    note: str | None = None


def _q(ts: pd.Timestamp) -> str:
    return f"Q{ts.quarter} {ts.year}"


def _quarter_start(ts: pd.Timestamp) -> pd.Timestamp:
    return pd.Timestamp(year=ts.year, month=3 * (ts.quarter - 1) + 1, day=1)


def make_periods(monthly: pd.DataFrame) -> tuple[Period, Period]:
    last = monthly.dropna(subset=["nonfarm"])["date"].max()
    qs = _quarter_start(last)
    qe = qs + pd.offsets.QuarterEnd(0)
    pqs = qs - pd.DateOffset(months=3)
    quarter = Period(
        label=_q(last), start=qs, end=qe,
        compare_start=pqs, compare_end=qs - pd.Timedelta(days=1), compare_label=_q(pqs),
        kind="quarter",
    )
    ys = pd.Timestamp(year=last.year, month=1, day=1)
    ytd = Period(
        # The period runs to the end of the year, so daily and weekly data (rates, claims)
        # count right up to their latest observation.
        label=f"{last.year} through {last:%B}", start=ys, end=pd.Timestamp(year=last.year, month=12, day=31),
        compare_start=ys - pd.DateOffset(years=1),
        compare_end=last + pd.offsets.MonthEnd(0) - pd.DateOffset(years=1),
        compare_label=f"the same months of {last.year - 1}", kind="ytd",
    )
    return quarter, ytd


def _between(df: pd.DataFrame, start, end) -> pd.DataFrame:
    return df[(df["date"] >= start) & (df["date"] <= end)]


def _months(df: pd.DataFrame) -> str:
    if df.empty:
        return "no months"
    a, b = df["date"].min(), df["date"].max()
    return f"{a:%b}" if a == b else f"{a:%b}–{b:%b} {b.year}"


# ---------------------------------------------------------------------------
# Jobs
# ---------------------------------------------------------------------------
def jobs_insight(monthly: pd.DataFrame, p: Period) -> Insight:
    cur = _between(monthly, p.start, p.end).dropna(subset=["payroll_change"])
    prev = _between(monthly, p.compare_start, p.compare_end).dropna(subset=["payroll_change"])
    if cur.empty:
        return Insight("Job growth", "No data", "gray", "No payroll data for this period yet.")
    total, avg = cur["payroll_change"].sum(), cur["payroll_change"].mean()
    prev_avg = prev["payroll_change"].mean() if not prev.empty else np.nan
    losing = int((cur["payroll_change"] < 0).sum())

    if avg < 0:
        status, tone = "Losing jobs", "orange"
    elif np.isnan(prev_avg):
        status, tone = "Adding jobs", "blue"
    elif avg >= prev_avg:
        status, tone = "Hiring picking up", "blue"
    else:
        status, tone = "Hiring slowing", "orange"

    comp = (f", {'up' if avg >= prev_avg else 'down'} from {prev_avg:+,.0f}K a month in {p.compare_label}"
            if not np.isnan(prev_avg) else "")
    verb = "added" if total >= 0 else "lost"
    headline = f"The economy {verb} {abs(total):,.0f}K jobs ({_months(cur)}), {avg:+,.0f}K a month on average{comp}."

    unemp = _between(monthly, p.start, p.end).dropna(subset=["unemployment"])
    before = monthly[monthly["date"] < p.start].dropna(subset=["unemployment"])
    facts = [("Jobs created", f"{total:+,.0f}K"), ("Monthly average", f"{avg:+,.0f}K")]
    if not np.isnan(prev_avg):
        facts.append((f"Monthly average, {p.compare_label}", f"{prev_avg:+,.0f}K"))
    facts.append(("Months with job losses", f"{losing} of {len(cur)}"))
    if not unemp.empty and not before.empty:
        u_now, u_then = unemp["unemployment"].iloc[-1], before["unemployment"].iloc[-1]
        facts.append(("Unemployment rate", f"{u_now:.1f}% ({u_now - u_then:+.1f} pts since "
                                           f"{before['date'].iloc[-1]:%b %Y})"))
    note = None
    if cur["nonfarm_preliminary"].any():
        note = "The latest two months are preliminary and will be revised."
    return Insight("Job growth", status, tone, headline, facts, note)


# ---------------------------------------------------------------------------
# Claims
# ---------------------------------------------------------------------------
def claims_insight(claims: pd.DataFrame | None, p: Period) -> Insight:
    if claims is None or claims.empty:
        return Insight("Unemployment claims", "No data", "gray", "Weekly claims are not loaded yet.")
    last_week = claims.dropna(subset=["initial_claims"])["date"].max()
    cur = _between(claims, p.start, min(p.end, last_week)).dropna(subset=["initial_claims"])
    # Compare like with like: the same span of weeks in the comparison period.
    span_end = p.compare_end if p.kind == "quarter" else last_week - pd.DateOffset(years=1)
    prev = _between(claims, p.compare_start, span_end).dropna(subset=["initial_claims"])
    if cur.empty:
        return Insight("Unemployment claims", "No data", "gray", "No weekly claims in this period yet.")
    avg = cur["initial_claims"].mean() / 1000
    prev_avg = prev["initial_claims"].mean() / 1000 if not prev.empty else np.nan
    chg = (avg / prev_avg - 1) * 100 if not np.isnan(prev_avg) else np.nan
    th = config.CLAIMS_CHANGE_PCT
    if np.isnan(chg):
        status, tone = "Claims reported", "gray"
    elif chg > th:
        status, tone = "Layoffs rising", "orange"
    elif chg < -th:
        status, tone = "Layoffs falling", "blue"
    else:
        status, tone = "Layoffs steady", "gray"
    clabel = p.compare_label.replace("months", "weeks")
    comp = f", {abs(chg):.0f}% {'above' if chg > 0 else 'below'} {clabel} ({prev_avg:,.0f}K)" if not np.isnan(chg) else ""
    headline = f"Initial jobless claims averaged {avg:,.0f}K a week over {len(cur)} weeks{comp}."
    facts = [("Average weekly initial claims", f"{avg:,.0f}K")]
    if not np.isnan(prev_avg):
        facts.append((f"Average, {clabel}", f"{prev_avg:,.0f}K ({chg:+.1f}%)"))
    hi = cur.loc[cur["initial_claims"].idxmax()]
    facts.append(("Highest week", f"{hi['initial_claims'] / 1000:,.0f}K (week ending {hi['date']:%b} {hi['date'].day})"))
    cont = cur.dropna(subset=["continued_claims"])
    if not cont.empty:
        facts.append(("Latest continuing claims", f"{cont['continued_claims'].iloc[-1] / 1e6:.2f}M"))
    note = f"Through the week ending {last_week:%b} {last_week.day}, {last_week.year}."
    return Insight("Unemployment claims", status, tone, headline, facts, note)


# ---------------------------------------------------------------------------
# Wages vs inflation
# ---------------------------------------------------------------------------
def wages_insight(monthly: pd.DataFrame, p: Period) -> Insight:
    both = _between(monthly, p.start, p.end).dropna(subset=["ahe_yoy", "cpi_yoy"])
    note = None
    if both.empty and p.kind == "quarter":
        # CPI runs behind the jobs report; use the latest quarter that has both.
        avail = monthly.dropna(subset=["ahe_yoy", "cpi_yoy"])
        if avail.empty:
            return Insight("Wages vs. inflation", "No data", "gray", "Wage and inflation data are not loaded yet.")
        qs = _quarter_start(avail["date"].max())
        both = _between(avail, qs, qs + pd.offsets.QuarterEnd(0))
        note = (f"Inflation for {p.label} is not available yet (CPI comes out mid-month, and "
                f"a missing month blocks the year-over-year change), so this uses {_q(qs)}.")
    if both.empty:
        return Insight("Wages vs. inflation", "No data", "gray", "No months with both wage and inflation data.")
    wage, infl = both["ahe_yoy"].mean(), both["cpi_yoy"].mean()
    gap = wage - infl
    if gap >= 0:
        status, tone = "Pay beating inflation", "blue"
        verdict = f"Wages grew {gap:.1f} points faster than prices"
    else:
        status, tone = "Inflation outpacing pay", "orange"
        verdict = f"Prices rose {abs(gap):.1f} points faster than wages"
    headline = f"{verdict} ({_months(both)}): wage growth averaged {wage:.1f}% and inflation {infl:.1f}%."
    ahead = int((both["real_wage_growth"] > 0).sum())
    facts = [
        ("Average wage growth", f"{wage:.1f}%"),
        ("Average inflation (CPI)", f"{infl:.1f}%"),
        ("Gap (wages minus inflation)", f"{gap:+.1f} pts"),
        ("Months pay beat inflation", f"{ahead} of {len(both)}"),
    ]
    latest = both.iloc[-1]
    facts.append((f"Latest month ({latest['date']:%b %Y})", f"{latest['real_wage_growth']:+.1f} pts"))
    notes = [note] if note else []
    # The average can hide a turn: say so when recent months point the other way.
    if np.sign(latest["real_wage_growth"]) != np.sign(gap) and latest["real_wage_growth"] != 0:
        sign = np.sign(latest["real_wage_growth"])
        run = 0
        for v in both["real_wage_growth"].iloc[::-1]:
            if np.sign(v) != sign:
                break
            run += 1
        since = both["date"].iloc[-run]
        who = "Pay has beaten inflation" if sign > 0 else "Inflation has outpaced pay"
        notes.append(f"{who} in each month since {since:%B %Y}, so the average hides a recent turn.")
    skipped = len(_between(monthly, p.start, p.end).dropna(subset=["ahe_yoy"])) - len(both)
    if not note and skipped > 0:
        notes.append(f"{skipped} month(s) left out because inflation for them is not available yet.")
    note = " ".join(notes) or None
    return Insight("Wages vs. inflation", status, tone, headline, facts, note)


# ---------------------------------------------------------------------------
# GDP breadth
# ---------------------------------------------------------------------------
def classify_breadth(breadth: float, top3: float | None, total: float) -> tuple[str, str, str]:
    """Return (status, tone, reason) using the thresholds in config.py."""
    if total <= 0:
        return "Economy shrinking", "orange", f"industry contributions sum to {total:+.2f} points"
    reasons = []
    has_top3 = top3 is not None and not np.isnan(top3)
    if breadth < config.NARROW_MAX_BREADTH:
        reasons.append(f"fewer than {config.NARROW_MAX_BREADTH}% of industries grew")
    if has_top3 and top3 > config.NARROW_MIN_TOP3:
        reasons.append(f"the top three supplied more than {config.NARROW_MIN_TOP3}% of growth")
    if reasons:
        return "Narrow growth", "orange", " and ".join(reasons)
    broad_breadth = breadth >= config.BROAD_MIN_BREADTH
    broad_top3 = (not has_top3) or top3 <= config.BROAD_MAX_TOP3
    if broad_breadth and broad_top3:
        why = f"at least {config.BROAD_MIN_BREADTH}% of industries grew"
        if has_top3:
            why += f" and the top three supplied no more than {config.BROAD_MAX_TOP3}% of growth"
        return "Broad growth", "blue", why
    if not broad_breadth:
        why = f"{breadth:.0f}% of industries grew, between the {config.NARROW_MAX_BREADTH}% and {config.BROAD_MIN_BREADTH}% cutoffs"
    else:
        why = f"most industries grew, but the top three supplied {top3:.0f}% of growth (over {config.BROAD_MAX_TOP3}%)"
    return "Mixed growth", "gray", why


def gdp_insight(gdp_q: pd.DataFrame | None, contrib: pd.DataFrame | None, p: Period) -> Insight:
    title = "GDP growth: broad or narrow?"
    if contrib is None or contrib.empty or gdp_q is None:
        return Insight(title, "No data", "gray", "GDP by industry is not loaded yet.")
    q_of = lambda s: pd.PeriodIndex(s, freq="Q").start_time
    contrib = contrib.assign(qdate=q_of(contrib["quarter"]))
    note = None
    if p.kind == "quarter":
        want = p.start
        sel = contrib[contrib["qdate"] == want]
        if sel.empty:
            latest_q = contrib["qdate"].max()
            sel = contrib[contrib["qdate"] == latest_q]
            note = (f"Industry detail for {_q(want)} is not published yet, so this uses "
                    f"{_q(latest_q)}, the latest quarter BEA has broken down by industry.")
        quarters = sorted(sel["quarter"].unique())
        per_industry = sel.groupby("industry")["contribution"].sum()
    else:
        sel = contrib[contrib["qdate"].dt.year == p.start.year]
        if sel.empty:
            return Insight(title, "No data", "gray", f"No industry detail for {p.start.year} yet.")
        quarters = sorted(sel["quarter"].unique())
        # Average contribution per quarter, so the year-to-date figure is on the same scale.
        per_industry = sel.groupby("industry")["contribution"].sum() / len(quarters)
        note = (f"Average of {', '.join(f'Q{q[-1]}' for q in quarters)} {p.start.year}; later quarters "
                f"are not broken down by industry yet.")

    n = len(per_industry)
    growing = int((per_industry > 0).sum())
    breadth = 100 * growing / n
    total = per_industry.sum()
    top = per_industry.sort_values(ascending=False).head(3)
    top3 = 100 * top.sum() / total if total >= 0.5 else np.nan
    status, tone, reason = classify_breadth(breadth, top3, total)
    nice = lambda qs: f"Q{qs[-1]} {qs[:4]}"
    span = nice(quarters[0]) if len(quarters) == 1 else f"{nice(quarters[0])}–{nice(quarters[-1])}"
    headline = (f"{status.split()[0]} in {span}: {growing} of {n} industries added to growth"
                + (f", and the top three supplied {top3:.0f}% of it." if not np.isnan(top3) else ".")
                if total > 0 else f"Real GDP shrank in {span}; {growing} of {n} industries grew.")
    facts = [
        ("Industries adding to growth", f"{growing} of {n} ({breadth:.0f}%)"),
        ("Share of growth from top three", f"{top3:.0f}%" if not np.isnan(top3) else "n/a (growth under 0.5 pts)"),
        ("Top three industries", ", ".join(f"{k} ({v:+.2f})" for k, v in top.items())),
        ("Growth from all industries", f"{total:+.2f} pts (annual rate" + (", average per quarter)" if p.kind == "ytd" else ")")),
        ("Why", reason[0].upper() + reason[1:] + "."),
    ]
    g = gdp_q.dropna(subset=["gdp_growth"])
    if not g.empty:
        lq = g["quarter"].iloc[-1]
        facts.append(("Latest headline GDP growth", f"{g['gdp_growth'].iloc[-1]:.1f}% (Q{lq[-1]} {lq[:4]})"))
    return Insight(title, status, tone, headline, facts, note)


# ---------------------------------------------------------------------------
# Yield curve
# ---------------------------------------------------------------------------
def yield_insight(rates: pd.DataFrame | None, p: Period) -> Insight:
    title = "Yield curve"
    if rates is None or rates.empty:
        return Insight(title, "No data", "gray", "Interest-rate data is not loaded yet.")
    cur = _between(rates, p.start, p.end).dropna(subset=["spread_10y2y"])
    if cur.empty:
        return Insight(title, "No data", "gray", "No trading days with yields in this period yet.")
    last = cur.iloc[-1]
    inverted_now = last["spread_10y2y"] < 0
    days_inv = int((cur["spread_10y2y"] < 0).sum())
    status, tone = ("Inverted", "orange") if inverted_now else ("Not inverted", "blue")
    low = cur.loc[cur["spread_10y2y"].idxmin()]
    when = f"{last['date']:%b} {last['date'].day}"
    headline = (f"The 10-year yield is {abs(last['spread_10y2y']):.2f} points "
                f"{'below' if inverted_now else 'above'} the 2-year ({when}); the curve was inverted on "
                f"{days_inv} of {len(cur)} trading days this period.")
    facts = [
        ("10-year minus 2-year", f"{last['spread_10y2y']:+.2f} pts"),
        ("10-year minus 3-month", f"{last['spread_10y3m']:+.2f} pts"),
        ("Days inverted (10y–2y below zero)", f"{days_inv} of {len(cur)}"),
        ("Lowest 10y–2y spread", f"{low['spread_10y2y']:+.2f} pts ({low['date']:%b} {low['date'].day})"),
    ]
    fed = _between(rates, p.start, p.end).dropna(subset=["fed_upper"])
    before = rates[rates["date"] < p.start].dropna(subset=["fed_upper"])
    if not fed.empty:
        hi_now = fed["fed_upper"].iloc[-1]
        moved = hi_now - before["fed_upper"].iloc[-1] if not before.empty else 0
        rng = f"{fed['fed_lower'].iloc[-1]:.2f}–{hi_now:.2f}%"
        facts.append(("Fed funds target range", rng + (f" ({'raised' if moved > 0 else 'cut'} {abs(moved):.2f} pts this period)"
                                                     if abs(moved) > 0.001 else " (unchanged this period)")))
    note = "An inverted curve (short-term yields above long-term) has preceded most U.S. recessions."
    return Insight(title, status, tone, headline, facts, note)


# ---------------------------------------------------------------------------
# Buffett Indicator
# ---------------------------------------------------------------------------
def buffett_band(ratio: float) -> tuple[str, str]:
    for upper, label, tone in config.BUFFETT_BANDS:
        if ratio <= upper:
            return label, tone
    return config.BUFFETT_BANDS[-1][1], config.BUFFETT_BANDS[-1][2]


def rank_text(val_q: pd.DataFrame, ratio: float) -> str:
    """Plain-language rank of a reading against every official quarter."""
    n = len(val_q)
    higher = int((val_q["buffett_pct"] > ratio).sum())
    since = pd.Timestamp(val_q["date"].iloc[0]).year
    if higher == 0:
        return f"highest of all {n} quarters since {since}"
    if higher <= 3:
        top = val_q.nlargest(higher, "buffett_pct")["quarter"].map(_qlabel).tolist()
        return f"above all but {higher} of {n} quarters since {since} ({', '.join(top)})"
    return f"higher than {n - higher} of {n} quarters since {since}"


def _qlabel(q: str) -> str:
    return f"Q{q[-1]} {q[:4]}"


def valuation_insight(val_q: pd.DataFrame | None, est: pd.DataFrame | None, p: Period) -> Insight:
    title = "Stock market valuation (Buffett Indicator)"
    if val_q is None or val_q.empty:
        return Insight(title, "No data", "gray", "Buffett Indicator data is not loaded yet.")
    last = val_q.iloc[-1]
    if est is not None and not est.empty:
        e = est.iloc[0]
        ratio, vs, sd, pct = e["buffett_pct"], e["vs_trend_pct"], e["trend_sd"], e["percentile"]
        as_of = pd.Timestamp(e["as_of"])
        now_label = f"estimate for {as_of:%b} {as_of.day}, {as_of.year}"
        eq_t, gdp_t = e["equities_t"], e["gdp_t"]
    else:
        ratio, vs, sd = last["buffett_pct"], last["vs_trend_pct"], last["trend_sd"]
        pct = 100 * float((val_q["buffett_pct"] < ratio).mean())
        now_label = f"{_qlabel(last['quarter'])}, latest official reading"
        eq_t, gdp_t = last["equities_t"], last["gdp_t"]
    status, tone = buffett_band(ratio)

    # Starting point: the last official quarter ending before the period began
    # (or the latest one published, if that quarter is not out yet).
    q_end = pd.to_datetime(val_q["date"]) + pd.offsets.QuarterEnd(0)
    before = val_q[q_end < p.start]
    base = before.iloc[-1] if not before.empty else last
    move = ratio - base["buffett_pct"]

    lo_fair = next(u for u, lbl, _ in config.BUFFETT_BANDS if lbl == "Fair value")
    headline = (f"Stocks are worth about {ratio:.0f}% of GDP ({now_label}), which the classic rule of thumb "
                f"calls {status.lower()}. The ratio is {abs(vs):.0f}% {'above' if vs >= 0 else 'below'} its "
                f"long-run trend and {'up' if move >= 0 else 'down'} {abs(move):.0f} points since the end of "
                f"{_qlabel(base['quarter'])}.")
    bands = "; ".join(
        f"{'up to ' + format(u, '.0f') + '%' if u != float('inf') else 'above ' + format(config.BUFFETT_BANDS[-2][0], '.0f') + '%'} {lbl.lower()}"
        for u, lbl, _ in config.BUFFETT_BANDS)
    facts = [
        ("Buffett Indicator", f"{ratio:.0f}% ({now_label})"),
        ("Latest official reading", f"{last['buffett_pct']:.0f}% ({_qlabel(last['quarter'])})"),
        (f"End of {_qlabel(base['quarter'])}", f"{base['buffett_pct']:.0f}% ({move:+.0f} pts since)"),
        ("Versus long-run trend", f"{vs:+.0f}% ({sd:+.1f} standard deviations)"),
        ("Historical rank", rank_text(val_q, ratio)),
        ("Stock market value / GDP", f"${eq_t:.1f}T / ${gdp_t:.1f}T"),
        ("Rule-of-thumb bands", bands),
    ]
    fair_or_below = val_q[val_q["buffett_pct"] <= lo_fair]
    notes = []
    if status != "Fair value" and not fair_or_below.empty:
        notes.append(f"The ratio was last at or below the {lo_fair:.0f}% fair-value ceiling in "
                     f"{_qlabel(fair_or_below['quarter'].iloc[-1])}. The classic bands come from a time when "
                     f"the ratio was much lower; the trend comparison accounts for its long rise.")
    if est is not None and not est.empty:
        notes.append(f"The estimate moves the Fed's {_qlabel(e['based_on_quarter'])} equity value by the "
                     f"S&P 500's {e['index_change_pct']:+.1f}% change since that quarter ended, divided by "
                     f"{_qlabel(e['gdp_quarter'])} GDP.")
    return Insight(title, status, tone, headline, facts, " ".join(notes) or None)


# ---------------------------------------------------------------------------
# Federal debt
# ---------------------------------------------------------------------------
def _money(b: float, signed: bool = True) -> str:
    sign = ("+" if b >= 0 else "-") if signed else ("-" if b < 0 else "")
    a = abs(b)
    return f"{sign}${a / 1000:,.2f}T" if a >= 1000 else f"{sign}${a:,.0f}B" if a >= 10 else f"{sign}${a:,.1f}B"


def _day(ts) -> str:
    ts = pd.Timestamp(ts)
    return f"{ts:%b} {ts.day}, {ts.year}"


def debt_limit_days(daily: pd.DataFrame) -> pd.Series:
    """True on business days inside a debt-limit freeze (see DEBT_LIMIT_* in config.py)."""
    total = daily.set_index("date")["total_b"]
    n = config.DEBT_LIMIT_DAYS
    spread = total.rolling(n).max() - total.rolling(n).min()
    flat = np.zeros(len(total), dtype=bool)
    for i in np.flatnonzero((spread < config.DEBT_LIMIT_RANGE_B).to_numpy()):
        flat[i - n + 1:i + 1] = True
    return pd.Series(flat, index=total.index)


def _level(daily: pd.DataFrame, when) -> tuple[float, pd.Timestamp] | None:
    """Debt at the close of `when` (or the business day before)."""
    rows = daily[daily["date"] <= when]
    return None if rows.empty else (float(rows["total_b"].iloc[-1]), rows["date"].iloc[-1])


def debt_insight(daily: pd.DataFrame | None, p: Period, summary: pd.DataFrame | None = None) -> Insight:
    title = "Federal debt added"
    if daily is None or daily.empty:
        return Insight(title, "No data", "gray", "Debt data is not loaded yet.")
    daily = daily.dropna(subset=["total_b"]).sort_values("date")
    last_day = daily["date"].max()
    end = min(p.end, last_day)
    base, now = _level(daily, p.start - pd.Timedelta(days=1)), _level(daily, end)
    if base is None or now is None or now[1] <= base[1]:
        return Insight(title, "No data", "gray", "No debt data for this period yet.")
    added = now[0] - base[0]
    days = (now[1] - base[1]).days
    # Like with like: the same number of calendar days from the start of the comparison period.
    c_base = _level(daily, p.compare_start - pd.Timedelta(days=1))
    c_end_day = p.compare_start - pd.Timedelta(days=1) + pd.Timedelta(days=days)
    c_now = _level(daily, c_end_day)
    prev = c_now[0] - c_base[0] if c_base and c_now else np.nan
    span = "the same span of " + (p.compare_label if p.kind == "quarter" else str(p.compare_start.year))
    chg = (added / prev - 1) * 100 if not np.isnan(prev) and prev > 0 else np.nan

    frozen = debt_limit_days(daily)
    cur_days = frozen[(frozen.index > base[1]) & (frozen.index <= now[1])]
    th = config.DEBT_CHANGE_PCT
    if len(cur_days) >= 5 and cur_days.iloc[-5:].all():      # still frozen at the end of the period
        status, tone = "Held by the debt limit", "gray"
    elif added < 0:
        status, tone = "Debt paid down", "blue"
    elif np.isnan(prev):
        status, tone = "Debt rising", "orange"
    elif prev <= 0 or chg > th:
        status, tone = "Borrowing faster", "orange"
    elif chg < -th:
        status, tone = "Borrowing slower", "blue"
    else:
        status, tone = "Borrowing at a similar pace", "gray"

    where = f"in {p.label}" if p.kind == "quarter" else f"in {p.start.year}"
    so_far = " so far" if now[1] < p.end - pd.Timedelta(days=3) else ""
    if np.isnan(prev):
        comp = ""
    elif prev <= 0:
        comp = f", while debt fell {_money(-prev, signed=False)} over {span}"
    elif added < 0:
        comp = f", after {_money(prev, signed=False)} was added over {span}"
    elif chg > 200:
        comp = f", far more than the {_money(prev, signed=False)} added over {span}"
    elif abs(chg) <= th:
        comp = f", about the same as the {_money(prev, signed=False)} added over {span}"
    else:
        comp = (f", {abs(chg):.0f}% {'more' if chg > 0 else 'less'} than the {_money(prev, signed=False)} "
                f"added over {span}")
    verb = "rose" if added >= 0 else "fell"
    rate = f", or {_money(added / days, signed=False)} a day" if added > 0 else ""
    headline = (f"Federal debt {verb} {_money(abs(added), signed=False)} {where}{so_far} "
                f"({p.start:%b} {p.start.day} to {now[1]:%b} {now[1].day}){rate}{comp}.")

    facts = [("Debt added", _money(added) + (f" ({_money(added / days, signed=False)} a day)" if added > 0 else ""))]
    if not np.isnan(prev):
        facts.append((f"Same span, {p.compare_label if p.kind == 'quarter' else p.compare_start.year}",
                      f"{_money(prev)}" + (f" ({chg:+.0f}%)" if not np.isnan(chg) and added >= 0 and abs(chg) <= 200 else "")))
    # The whole comparison period, for scale.
    full_end = p.compare_end if p.kind == "quarter" else pd.Timestamp(year=p.compare_start.year, month=12, day=31)
    full = _level(daily, full_end)
    if c_base and full and full[1] > c_end_day:
        name = f"All of {p.compare_label}" if p.kind == "quarter" else f"All of {p.compare_start.year}"
        facts.append((name, _money(full[0] - c_base[0])))
    debt_line = f"{_money(now[0], signed=False)} on {_day(now[1])}"
    if summary is not None and not summary.empty and pd.notna(summary.iloc[0].get("debt_gdp_est_pct")):
        debt_line += f" (about {summary.iloc[0]['debt_gdp_est_pct']:.0f}% of GDP)"
    facts.append(("Total debt", debt_line))

    notes = []

    def frozen_in(a, b):
        return bool(frozen[(frozen.index > a) & (frozen.index <= b)].any())
    if c_base and c_now and frozen_in(c_base[1], c_now[1]):
        cmp_name = span.replace("the same span of ", "")
        in_span = frozen[(frozen.index > c_base[1]) & (frozen.index <= c_now[1])]
        if in_span.iloc[-5:].all():
            notes.append(f"The debt limit froze borrowing during part of {cmp_name}, which holds that "
                         "comparison down; borrowing jumps once a limit is lifted.")
        else:
            notes.append(f"The debt limit froze borrowing during part of {cmp_name}, but the catch-up "
                         "after it was lifted falls in the same span, so the totals are comparable.")
    if frozen_in(base[1], now[1]):
        notes.append("The debt limit froze borrowing for part of this period.")
    notes.append(f"Treasury's Debt to the Penny through {_day(last_day)}.")
    return Insight(title, status, tone, headline, facts, " ".join(notes))


def all_insights(monthly, claims, rates, gdp_q, contrib, p: Period,
                 val_q=None, val_est=None, debt_daily=None, debt_sum=None) -> list[Insight]:
    return [
        gdp_insight(gdp_q, contrib, p),
        jobs_insight(monthly, p),
        claims_insight(claims, p),
        wages_insight(monthly, p),
        yield_insight(rates, p),
        valuation_insight(val_q, val_est, p),
        debt_insight(debt_daily, p, debt_sum),
    ]
