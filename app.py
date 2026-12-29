"""Streamlit dashboard: U.S. jobs, inflation, and GDP.

The app only reads the CSV files in data/processed. It never calls an API, so it
loads fast; GitHub Actions refreshes the files when new data is released.
Charts are drawn with D3.js (see d3charts.py) on a dark, colorblind-safe theme.

Run locally:  streamlit run app.py
"""

from __future__ import annotations

import calendar
import os
import json
from datetime import date
from pathlib import Path

import pandas as pd
import streamlit as st

import importlib

import config
import d3charts as d3
import insights
import treasury

# Streamlit Cloud reruns app.py after each push but can keep older copies of the project's
# own modules in memory; reloading them keeps settings, charts, and rules in step with app.py.
for _module in (config, d3, insights, treasury):
    importlib.reload(_module)
from d3charts import BLUE, GOLD, MAGENTA, ORANGE, PURPLE  # noqa: E402

st.set_page_config(page_title="U.S. Jobs, Inflation, and GDP", layout="wide")

SECTOR_LABELS = {key: config.BLS_SERIES[key][1] for key in config.SECTOR_KEYS}
MONTHS = [calendar.month_abbr[i] for i in range(1, 13)]


# ---------------------------------------------------------------------------
# Data loading (cached until the file on disk changes)
# ---------------------------------------------------------------------------
@st.cache_data
def _read_csv(path: str, mtime: float) -> pd.DataFrame:
    return pd.read_csv(path, dtype={"industry_code": str})


def load(path: Path) -> pd.DataFrame | None:
    if not path.exists():
        return None
    df = _read_csv(str(path), path.stat().st_mtime).copy()
    if "date" in df:
        df["date"] = pd.to_datetime(df["date"])
    return df


def load_metadata() -> dict:
    if config.METADATA_FILE.exists():
        return json.loads(config.METADATA_FILE.read_text())
    return {}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def latest(df: pd.DataFrame, col: str):
    """Latest non-missing value, the one before it, and its date."""
    s = df[["date", col]].dropna()
    if s.empty:
        return None, None, None
    prev = s[col].iloc[-2] if len(s) > 1 else None
    return s[col].iloc[-1], prev, s["date"].iloc[-1]


def month_label(ts) -> str:
    return ts.strftime("%b %Y") if ts is not None else ""


def tone(change, higher_is_good: bool) -> str:
    """Blue for a favorable change, orange for an unfavorable one (colorblind-safe)."""
    if change is None or change == 0:
        return "gray"
    return "blue" if (change > 0) == higher_is_good else "orange"


def calendar_grid(df: pd.DataFrame, col: str):
    """Year x month grid for a calendar heat map; months after the data ends are hidden."""
    years = sorted(df["date"].dt.year.unique())
    last = df["date"].max()
    values, hide = [], []
    lookup = df.set_index("date")[col]
    for yr in years:
        row, hrow = [], []
        for mo in range(1, 13):
            ts = pd.Timestamp(year=yr, month=mo, day=1)
            row.append(lookup.get(ts))
            hrow.append(ts > last or ts < df["date"].min())
        values.append(row)
        hide.append(hrow)
    return [str(y) for y in years], values, hide


def table_view(df: pd.DataFrame, columns: dict[str, str], key: str) -> None:
    with st.expander("View the data behind these charts"):
        view = df[["date", *columns]].rename(columns=columns)
        view["date"] = view["date"].dt.strftime("%Y-%m")
        st.dataframe(view.iloc[::-1], hide_index=True, key=key)


# ---------------------------------------------------------------------------
# Page
# ---------------------------------------------------------------------------
monthly = load(config.MONTHLY_FILE)
claims = load(config.CLAIMS_FILE)
rates = load(config.RATES_FILE)
if rates is not None:
    for _key in config.RATE_SERIES:        # a newly added maturity is blank until the next data run
        if _key not in rates:
            rates[_key] = np.nan
buffett = load(config.VALUATION_FILE)
buffett_est = load(config.VALUATION_ESTIMATE_FILE)
gdp_q = load(config.GDP_QUARTERLY_FILE)
contrib = load(config.GDP_CONTRIB_FILE)
debt_daily = load(config.DEBT_DAILY_FILE)
debt_monthly = load(config.DEBT_MONTHLY_FILE)
debt_gdp = load(config.DEBT_GDP_FILE)
debt_sum = load(config.DEBT_SUMMARY_FILE)
tech_m = load(config.TECH_MONTHLY_FILE)
tech_d = load(config.TECH_POSTINGS_FILE)
job_types = load(config.JOB_TYPES_FILE)
job_latest = load(config.JOB_TYPES_LATEST_FILE)
jolts = load(config.JOLTS_FILE)
for _df in (job_types, job_latest):
    if _df is not None and "is_tech" in _df:
        _df["is_tech"] = _df["is_tech"].astype(str).str.lower().eq("true")
meta = load_metadata()

st.title("U.S. Jobs, Inflation, and GDP")
if not os.environ.get("BUILDING_STATIC_SITE"):
    @st.cache_data(ttl=300, show_spinner=False)
    def _last_update():
        """Time of the last successful data update (GitHub Actions), cached five minutes."""
        import requests
        try:
            r = requests.get("https://api.github.com/repos/krameshuno/econ-dashboard/actions/workflows/update_data.yml/runs"
                             "?per_page=1&status=success", timeout=8)
            return r.json()["workflow_runs"][0]["updated_at"]
        except Exception:
            return None
    _lu = _last_update()
    if _lu:
        _t = pd.Timestamp(_lu).tz_convert("America/New_York")
        _now = pd.Timestamp.now(tz="America/New_York")
        _allow = 2
        _ok = (_now - _t) < pd.Timedelta(hours=_allow)
        _nx = _now.floor('min').replace(minute=15) + (pd.Timedelta(hours=1) if _now.minute >= 15 else pd.Timedelta(0))
        _next = _nx.strftime('%-I:%M %p')
        st.markdown(f'<p style="margin:-8px 0 8px;color:#A8A8A8;font-size:0.85rem">'
                    f'<span style="color:{"#24a148" if _ok else "#6f6f6f"};margin-right:6px">●</span>'
                    f'Data last checked {_t.strftime("%b %-d, %-I:%M %p")} · next check about {_next} (every hour)</p>',
                    unsafe_allow_html=True)
st.caption(
    "Data from the Bureau of Labor Statistics, the Department of Labor, the Federal Reserve, "
    "the Bureau of Economic Analysis, the U.S. Treasury, and Indeed Hiring Lab, "
    "updated automatically when new data is released. Blue marks growth or improvement, "
    "orange marks decline or pressure. Hover any chart for exact values."
)

if monthly is None:
    st.info(
        "No data yet. Run `python collect_bls.py`, `python collect_bea.py`, and "
        "`python process.py`, or trigger the GitHub Action once."
    )
    st.stop()

# Sidebar --------------------------------------------------------------------
with st.sidebar:
    st.header("Filters")
    first, last = monthly["date"].min().date(), monthly["date"].max().date()
    default_start = max(first, date(last.year - 3, 1, 1))
    start, end = st.slider(
        "Date range", min_value=first, max_value=last, value=(default_start, last),
        format="MMM YYYY",
    )
    st.divider()
    st.subheader("Data status")
    for source, label in (("bls", "BLS monthly"), ("claims", "Weekly claims"), ("rates", "Interest rates (FRED)"),
                          ("bea_gdp", "BEA GDP"),
                          ("bea_industry", "BEA GDP by industry"), ("debt", "Federal debt"),
                          ("treasury_curve", "Treasury yield curve"), ("tech", "Job openings (Indeed postings)"),
                          ("adp", "ADP private payrolls (FRED)")):
        if source in meta:
            period = meta[source]["latest_period"]
            period = (f"week ending {period}" if source == "claims"
                      else period if source in ("rates", "debt", "treasury_curve", "tech", "adp") else period[:7])
            extra = ""
            if source == "rates" and "treasury_curve" in meta and meta["treasury_curve"]["latest_period"] > period:
                extra = (f"; yields after that come from Treasury.gov, through "
                         f"{meta['treasury_curve']['latest_period']}")
            st.caption(f"{label}: through {period}, updated {meta[source]['updated_at']}{extra}")
    st.download_button(
        "Download monthly data (CSV)", monthly.to_csv(index=False), "monthly.csv", "text/csv",
    )

in_range = (monthly["date"].dt.date >= start) & (monthly["date"].dt.date <= end)
m = monthly.loc[in_range].reset_index(drop=True)
c = None
if claims is not None:
    # Weekly claims run ahead of the monthly data, so at the slider's end show every week
    # on file; otherwise keep the weeks through the end of the chosen month.
    claims_end = claims["date"].max() if end == last else pd.Timestamp(end) + pd.offsets.MonthEnd(1)
    c = claims[(claims["date"] >= pd.Timestamp(start)) & (claims["date"] <= claims_end)].reset_index(drop=True)
r = None
if rates is not None:
    rates_end = rates["date"].max() if end == last else pd.Timestamp(end) + pd.offsets.MonthEnd(1)
    r = rates[(rates["date"] >= pd.Timestamp(start)) & (rates["date"] <= rates_end)].reset_index(drop=True)

# What is new: a one-row strip of the data that arrived in the last 10 days, and a mark on the tabs that show it
import recent_updates as ru
import adp
_TAB_NAMES = ["Overview", "Insights", "Jobs and claims", "Sectors", "Job openings", "Inflation", "Interest rates",
              "GDP growth", "Federal debt", "Wages and slack", "Affordability", "Presidential terms"]
if os.environ.get("BUILDING_STATIC_SITE"):
    st.html(ru.static_html(meta))          # the page counts the 10 days and badges the tabs itself
    _tab_labels = _TAB_NAMES
else:
    if ru.streamlit_html(meta):
        st.html(ru.streamlit_html(meta))
    st.html(ru.streamlit_tab_css(meta, _TAB_NAMES, "main_tabs"))   # a "New" pill on the tabs with fresh data
    _tab_labels = _TAB_NAMES
_tabs_box = st if os.environ.get("BUILDING_STATIC_SITE") else st.container(key="main_tabs")
(tab_overview, tab_insights, tab_jobs, tab_sectors, tab_tech, tab_inflation, tab_rates, tab_gdp, tab_debt,
 tab_wages, tab_afford, tab_pres) = _tabs_box.tabs(_tab_labels)

# ---------------------------------------------------------------------------
# Overview
# ---------------------------------------------------------------------------
with tab_overview:
    cols = st.columns(3) + st.columns(3)

    val, prev, when = latest(monthly, "payroll_change")
    avg3, _, _ = latest(monthly, "payroll_change_3mo")
    prelim = bool(monthly.loc[monthly["date"] == when, "nonfarm_preliminary"].any()) if when is not None else False
    cols[0].metric(
        f"Payroll change, {month_label(when)}", f"{val:+,.0f}K" if val is not None else "n/a",
        delta=f"3-month avg {avg3:+,.0f}K" if avg3 is not None else None,
        delta_color=tone(avg3, True), delta_arrow="off",
        help="Jobs added or lost in the month (thousands). "
             + ("BLS marks this month as preliminary." if prelim else ""),
    )

    val, prev, when = latest(monthly, "unemployment")
    chg = val - prev if prev is not None else None
    cols[1].metric(
        f"Unemployment rate, {month_label(when)}", f"{val:.1f}%" if val is not None else "n/a",
        delta=f"{chg:+.1f} pts" if chg is not None else None, delta_color=tone(chg, False),
    )

    if claims is not None and claims["initial_claims"].notna().any():
        val, prev, when = latest(claims, "initial_claims")
        chg = val - prev if prev is not None else None
        cols[2].metric(
            f"Jobless claims, week of {when:%b} {when.day}", f"{val / 1000:,.0f}K",
            delta=f"{chg / 1000:+,.0f}K" if chg is not None else None, delta_color=tone(chg, False),
            help="New filings for unemployment benefits in the week, seasonally adjusted. "
                 "Released every Thursday by the Department of Labor.",
        )
    else:
        cols[2].metric("Jobless claims", "n/a", help="Run collect_claims.py to load weekly claims.")

    val, prev, when = latest(monthly, "cpi_yoy")
    chg = val - prev if prev is not None else None
    cols[3].metric(
        f"Inflation (CPI), {month_label(when)}", f"{val:.1f}%" if val is not None else "n/a",
        delta=f"{chg:+.1f} pts" if chg is not None else None, delta_color=tone(chg, False),
        help="Year-over-year change in the Consumer Price Index.",
    )

    val, prev, when = latest(monthly, "ahe_yoy")
    chg = val - prev if prev is not None else None
    cols[4].metric(
        f"Wage growth, {month_label(when)}", f"{val:.1f}%" if val is not None else "n/a",
        delta=f"{chg:+.1f} pts" if chg is not None else None, delta_color=tone(chg, True),
        help="Year-over-year change in average hourly earnings, private sector.",
    )

    if gdp_q is not None and gdp_q["gdp_growth"].notna().any():
        g = gdp_q.dropna(subset=["gdp_growth"])
        val, q = g["gdp_growth"].iloc[-1], g["quarter"].iloc[-1]
        chg = val - g["gdp_growth"].iloc[-2] if len(g) > 1 else None
        cols[5].metric(
            f"Real GDP growth, {q}", f"{val:.1f}%",
            delta=f"{chg:+.1f} pts" if chg is not None else None, delta_color=tone(chg, True),
            help="Quarterly change in real GDP, seasonally adjusted annual rate.",
        )
    else:
        cols[5].metric("Real GDP growth", "n/a", help="Add a BEA API key to load GDP data.")

    left, right = st.columns(2)
    with left:
        st.subheader("Total nonfarm employment")
        d3.line_chart(m["date"], [{"label": "Employment", "color": BLUE, "values": m["nonfarm"] / 1000}],
                      y_label="Millions of jobs", fmt=".2f", suffix="M")
    with right:
        st.subheader("Unemployment rate")
        d3.line_chart(m["date"], [{"label": "Unemployment rate", "color": MAGENTA, "values": m["unemployment"]}],
                      y_label="Percent", suffix="%")
    table_view(m, {"nonfarm": "Nonfarm employment (K)", "payroll_change": "Payroll change (K)",
                   "unemployment": "Unemployment rate (%)"}, "t_overview")

# ---------------------------------------------------------------------------
# Insights
# ---------------------------------------------------------------------------
def insight_card(ins) -> None:
    with st.container(border=True):
        st.markdown(f"**{ins.title}**")
        st.badge(ins.status, color=ins.tone)
        st.markdown(ins.headline)
        st.markdown("  \n".join(f"{label}: **{value}**" for label, value in ins.facts))
        if ins.note:
            st.caption(ins.note)


with tab_insights:
    st.caption("Plain-language readings of the latest data, for the current quarter and for the year so far. "
               "Each verdict follows a fixed rule, listed under \"How we decide\" at the bottom. "
               "This tab always uses the latest data; the date range filter does not apply.")
    q_period, ytd_period = insights.make_periods(monthly)
    q_cards = insights.all_insights(monthly, claims, rates, gdp_q, contrib, q_period, buffett, buffett_est,
                                    debt_daily, debt_sum)
    y_cards = insights.all_insights(monthly, claims, rates, gdp_q, contrib, ytd_period, buffett, buffett_est,
                                    debt_daily, debt_sum)
    head_l, head_r = st.columns(2)
    head_l.subheader(f"This quarter: {q_period.label}")
    head_l.caption(f"Compared with {q_period.compare_label}")
    head_r.subheader(f"Year to date: {ytd_period.label}")
    head_r.caption(f"Compared with {ytd_period.compare_label}")
    for q_ins, y_ins in zip(q_cards, y_cards):
        left, right = st.columns(2)
        with left:
            insight_card(q_ins)
        with right:
            insight_card(y_ins)

    if buffett is not None and not buffett.empty:
        st.subheader("Buffett Indicator since 1950")
        st.caption("Market value of U.S. corporate equities as a percent of GDP, quarterly, with its long-run "
                   "trend. The shaded band is the classic fair-value range; the gold dashes carry the latest "
                   "official quarter forward to today using the S&P 500.")
        dates = list(buffett["date"])
        main = list(buffett["buffett_pct"])
        trend = list(buffett["trend_pct"])
        est_series = [None] * len(main)
        if buffett_est is not None and not buffett_est.empty:
            dates.append(pd.Timestamp(buffett_est["as_of"].iloc[0]))
            main.append(None)
            trend.append(None)
            est_series = [None] * (len(main) - 2) + [buffett["buffett_pct"].iloc[-1], buffett_est["buffett_pct"].iloc[0]]
        fair_lo = config.BUFFETT_BANDS[1][0]
        fair_hi = next(u for u, lbl, _ in config.BUFFETT_BANDS if lbl == "Fair value")
        series = [{"label": "Buffett Indicator", "color": BLUE, "values": main},
                  {"label": "Long-run trend", "color": PURPLE, "dashed": True, "annotate": False, "values": trend}]
        if any(v is not None for v in est_series):
            series.append({"label": "Estimate", "color": GOLD, "dashed": True, "values": est_series})
        d3.line_chart(dates, series, y_label="Percent of GDP", fmt=".0f", suffix="%", height=380,
                      band={"label": f"Fair value ({fair_lo:.0f}\u2013{fair_hi:.0f}%)", "color": "#8D8D8D",
                            "lower": [fair_lo] * len(dates), "upper": [fair_hi] * len(dates)},
                      date_format="Q%q %Y", tip_date_format="Q%q %Y")

    with st.expander("How we decide"):
        st.markdown(f"""
**GDP growth: broad, mixed, or narrow.** For each quarter, BEA reports how much each of 22 industry
groups added to real GDP growth. We count the industries that added to growth (breadth) and the
share of total growth supplied by the three biggest contributors (concentration).

| Verdict | Rule |
| --- | --- |
| Broad | At least {config.BROAD_MIN_BREADTH}% of industries grew (14 or more of 22) **and** the top three supplied no more than {config.BROAD_MAX_TOP3}% of growth |
| Narrow | Fewer than {config.NARROW_MAX_BREADTH}% of industries grew (10 or fewer of 22) **or** the top three supplied more than {config.NARROW_MIN_TOP3}% of growth |
| Mixed | Anything in between |
| Shrinking | The industry contributions add up to zero or less |

When total growth is under 0.5 points, the top-three share is not meaningful (it divides by a number
near zero), so only breadth decides. Year to date averages each industry's contribution over the
quarters published so far.

**Job growth.** Compares the average monthly payroll gain with the comparison period: higher is
"picking up", lower is "slowing", and a negative average is "losing jobs".

**Unemployment claims.** Compares average weekly initial claims with the same span of weeks in the
comparison period. A change of more than {config.CLAIMS_CHANGE_PCT}% either way counts as rising
or falling; anything smaller is steady.

**Wages vs. inflation.** Averages year-over-year wage growth and CPI inflation over the months that
have both, and reports the gap. A positive gap means pay is beating inflation. Months without
published inflation are left out rather than estimated.

**Yield curve.** The curve is inverted when the 10-year Treasury yield is below the 2-year yield.
The card also counts the trading days the curve was inverted during the period.

**Stock market valuation (Buffett Indicator).** The market value of U.S. corporate equities (Federal
Reserve Financial Accounts, Z.1) divided by nominal GDP. The verdict uses the classic rule-of-thumb
bands: up to 50% significantly undervalued, 50 to 75% modestly undervalued, 75 to 90% fair value,
90 to 115% modestly overvalued, and above 115% significantly overvalued. Because those bands date from
a time when the ratio was far lower, the card also reports how far the ratio sits from its own
long-run exponential trend and where it ranks against every quarter since 1950. The Fed publishes the
equity value about ten weeks after each quarter ends, so today's figure is an estimate: the latest
official value moved by the S&P 500's change since that quarter ended.

**Federal debt added.** The change in total public debt (Treasury's Debt to the Penny) from the day
before the period began to the latest business day. To compare like with like, the card measures the
same number of days from the start of the comparison period: the same stretch of the previous quarter,
or of the previous year for year to date. A difference of more than {config.DEBT_CHANGE_PCT}% either
way is "borrowing faster" or "borrowing slower"; anything smaller is "a similar pace". When total debt
moves less than ${config.DEBT_LIMIT_RANGE_B} billion over {config.DEBT_LIMIT_DAYS} business days, the
card treats it as a debt-limit freeze: borrowing is held down by law and jumps once the limit is
lifted. If a freeze is still on at the end of the period, the verdict is "held by the debt limit", and
the card notes any freeze that affects the comparison.

The thresholds live in `config.py`, so they can be changed in one place.
""")

# ---------------------------------------------------------------------------
# Jobs and claims
# ---------------------------------------------------------------------------
with tab_jobs:
    st.subheader("Jobs created each month")
    st.caption("Net change in nonfarm payroll employment, in thousands, with the three-month average. "
               "The latest two months are preliminary and are revised in the next two reports.")
    d3.bar_chart(m["date"], m["payroll_change"], fmt=",.0f", suffix="K", y_label="Thousands of jobs",
                 value_label="Jobs created",
                 overlay={"label": "Three-month average", "color": GOLD, "values": m["payroll_change_3mo"]})

    st.subheader("Jobs created by year")
    yearly = m.dropna(subset=["payroll_change"]).groupby(m["date"].dt.year)
    totals = yearly["payroll_change"].sum()
    labels = []
    for yr, grp in yearly:
        months = grp["date"].dt.month
        if len(grp) == 12:
            labels.append(str(yr))
        else:
            labels.append(f"{yr} ({calendar.month_abbr[months.min()]}–{calendar.month_abbr[months.max()]})")
    st.caption("Total net jobs added in each calendar year within the date range. "
               "Partial years show the months included.")
    d3.bar_chart(labels, totals.values, dates=False, fmt=",.0f", suffix="K",
                 y_label="Thousands of jobs", value_label="Jobs created", height=300)

    st.subheader("Hiring calendar")
    st.caption("Each cell is one month's net job gain or loss. Read across a row to compare months within a year.")
    years, grid, hide = calendar_grid(m, "payroll_change")
    d3.heatmap(years, MONTHS, grid, hide=hide, fmt=",.0f", suffix="K", signed=True, calendar=True,
               legend_label="Jobs added (thousands)", row_height=34)

    # ADP National Employment Report: an early read on private hiring from ADP's payroll records.
    st.subheader("Private payrolls from ADP (early read)")
    _adp_raw = adp.load()
    _adp_m, _adp_w = adp.monthly(_adp_raw), adp.weekly(_adp_raw)
    if _adp_m is None:
        st.info("ADP data is not loaded yet. Run the workflow to collect it.")
    else:
        _rng_end = pd.Timestamp(end) + pd.offsets.MonthEnd(1)
        _am = _adp_m[(_adp_m["date"] >= pd.Timestamp(start)) & (_adp_m["date"] <= _rng_end)]
        _last = _adp_m.dropna(subset=["adp_change"]).iloc[-1]
        st.caption(f"ADP counts private-sector jobs from the payrolls it runs and publishes the count the "
                   f"Wednesday before the government jobs report. Latest: {_last['adp_change']:+,.0f}K jobs in "
                   f"{month_label(_last['date'])}. Source: ADP National Employment Report, via FRED.")
        left, right = st.columns(2)
        with left:
            st.markdown("**Private jobs added each month (ADP)**")
            d3.bar_chart(_am["date"], _am["adp_change"], fmt=",.0f", suffix="K", y_label="Thousands of jobs",
                         value_label="Jobs added (ADP)", height=280,
                         overlay={"label": "Three-month average", "color": GOLD, "values": _am["adp_change_3mo"]})
        with right:
            if _adp_w is not None and _adp_w["change_4wk"].notna().any():
                _aw = _adp_w[_adp_w["date"] >= pd.Timestamp(start)]
                _wl = _adp_w.dropna(subset=["change_4wk"]).iloc[-1]
                st.markdown(f"**Weekly estimate: {_wl['change_4wk']:+,.1f}K jobs a week, 4 weeks to "
                            f"{_wl['date']:%b} {_wl['date'].day}**")
                d3.line_chart(_aw["date"], [{"label": "Average weekly change, 4 weeks", "color": BLUE,
                                             "values": _aw["change_4wk"], "annotate": True}],
                              y_label="Thousands of jobs a week", fmt=",.1f", suffix="K", height=280,
                              ref_line={"value": 0, "label": ""},
                              date_format="%b %-d, %Y", tip_date_format="Week ending %b %-d, %Y")
            else:
                st.info("ADP's weekly estimate is not loaded yet.")
        _ind = adp.latest_breakdown(_adp_raw, config.ADP_INDUSTRIES)
        _siz = adp.latest_breakdown(_adp_raw, config.ADP_SIZES)
        if _ind is not None or _siz is not None:
            left, right = st.columns(2)
            if _ind is not None:
                with left:
                    _ind = _ind.sort_values("change", ascending=False)
                    st.markdown(f"**Jobs added by industry (ADP), {month_label(_ind['month'].iloc[0])}**")
                    d3.hbar_chart(_ind["label"], _ind["change"], fmt=",.0f", suffix="K", row_height=22)
            if _siz is not None:
                with right:
                    st.markdown(f"**Jobs added by company size (ADP), {month_label(_siz['month'].iloc[0])}**")
                    d3.hbar_chart(_siz["label"], _siz["change"], fmt=",.0f", suffix="K", row_height=22)

    st.subheader("Weekly unemployment claims")
    if c is None or c.empty:
        st.info("Claims data is not loaded yet. Run the workflow to collect it.")
    else:
        st.caption("Initial claims are new filings for unemployment benefits, an early sign of layoffs. "
                   "The 4-week average smooths out holiday and weather swings. Seasonally adjusted.")
        d3.line_chart(c["date"], [
            {"label": "Initial claims", "color": PURPLE, "values": c["initial_claims"] / 1000},
            {"label": "4-week average", "color": GOLD, "values": c["initial_claims_4wk"] / 1000},
        ], y_label="Thousands of claims", fmt=",.0f", suffix="K",
            date_format="%b %-d, %Y", tip_date_format="Week ending %b %-d, %Y")

        st.subheader("Claims calendar")
        st.caption("Average weekly initial claims in each month, compared with the typical level for the "
                   "whole period: orange means more layoffs than usual, blue fewer.")
        cm = (c.set_index("date")["initial_claims"].resample("MS").mean() / 1000).rename("claims").reset_index()
        years, grid, hide = calendar_grid(cm, "claims")
        d3.heatmap(years, MONTHS, grid, hide=hide, fmt=",.0f", suffix="K", calendar=True,
                   center=float(cm["claims"].median()), low_color=BLUE, high_color=ORANGE,
                   legend_label="Average weekly claims vs. typical", row_height=34)

        st.subheader("Continuing claims")
        st.caption("People still receiving unemployment benefits after their first week. "
                   "A rising count means laid-off workers are taking longer to find jobs.")
        d3.line_chart(c["date"], [{"label": "Continuing claims", "color": MAGENTA,
                                   "values": c["continued_claims"] / 1e6}],
                      y_label="Millions of people", fmt=".2f", suffix="M",
                      date_format="%b %-d, %Y", tip_date_format="Week ending %b %-d, %Y")
        with st.expander("View the weekly claims data"):
            view = c.rename(columns={"initial_claims": "Initial claims", "continued_claims": "Continuing claims",
                                     "initial_claims_4wk": "Initial claims, 4-week avg"})
            view["date"] = view["date"].dt.strftime("%Y-%m-%d")
            st.dataframe(view.rename(columns={"date": "Week ending"}).iloc[::-1], hide_index=True, key="t_claims")
    table_view(m, {"payroll_change": "Jobs created (K)", "payroll_change_3mo": "3-month average (K)"}, "t_jobs")

# ---------------------------------------------------------------------------
# Sectors
# ---------------------------------------------------------------------------
with tab_sectors:
    st.subheader("Which sectors are hiring fastest?")
    snap = m.dropna(subset=[f"{k}_yoy" for k in config.SECTOR_KEYS], how="all")
    if snap.empty:
        st.info("No sector data in the selected range.")
    else:
        snap = snap.iloc[-1]
        order = sorted(config.SECTOR_KEYS, key=lambda k: -(snap[f"{k}_yoy"] if pd.notna(snap[f"{k}_yoy"]) else -99))
        st.caption(f"Employment growth from a year earlier, {month_label(snap['date'])}.")
        d3.hbar_chart([SECTOR_LABELS[k] for k in order], [snap[f"{k}_yoy"] for k in order],
                      x_label="Percent change from a year earlier", suffix="%")

        st.subheader("Sector hiring over time")
        st.caption("Year-over-year employment growth by sector and month, sorted by the latest month. "
                   "Blue is growth, orange is shrinking.")
        d3.heatmap([SECTOR_LABELS[k] for k in order], m["date"], [m[f"{k}_yoy"].tolist() for k in order],
                   cols_are_dates=True, suffix="%", signed=True, row_height=30,
                   legend_label="Growth from a year earlier")
    table_view(m, {f"{k}_yoy": f"{SECTOR_LABELS[k]} (% y/y)" for k in config.SECTOR_KEYS}, "t_sectors")

# ---------------------------------------------------------------------------
# Tech jobs
# ---------------------------------------------------------------------------
def year_ago(df: pd.DataFrame, col: str):
    """Value of `col` on the last date at least a year before the latest one."""
    s = df[["date", col]].dropna()
    if s.empty:
        return None
    before = s[s["date"] <= s["date"].iloc[-1] - pd.DateOffset(years=1)]
    return before[col].iloc[-1] if not before.empty else None


with tab_tech:
    st.caption("Where the job openings are: how many positions are open in each industry (BLS Job Openings and "
               "Labor Turnover Survey, JOLTS), which types of jobs employers are posting more or fewer of "
               "(Indeed Hiring Lab), and a closer look at tech jobs. All series are seasonally adjusted.")
    st.caption("**Reading the Indeed numbers:** Indeed reports postings as an index, not a count. 100 is the number "
               "of postings on Feb 1, 2020, so 82 means 18% fewer postings than then and 120 means 20% more. "
               "**How often each updates:** Indeed postings once a week (a few days behind); JOLTS openings and "
               "hires monthly, about five weeks after the month ends; BLS jobs monthly, with the jobs report on "
               "the first Friday. The dashboard checks every source every hour and adds new data as soon as it "
               "appears.")
    if tech_m is None or tech_m.empty:
        st.info("Job openings data is not loaded yet. Run `python collect_tech.py` and `python process.py`, "
                "or run the workflow once.")
    else:
        tech_end = tech_m["date"].max() if end == last else pd.Timestamp(end)
        tm = tech_m[(tech_m["date"] >= pd.Timestamp(start)) & (tech_m["date"] <= tech_end)].reset_index(drop=True)
        tp = None
        if tech_d is not None and not tech_d.empty:
            tp_end = tech_d["date"].max() if end == last else pd.Timestamp(end) + pd.offsets.MonthEnd(1)
            tp = tech_d[(tech_d["date"] >= pd.Timestamp(start)) & (tech_d["date"] <= tp_end)].reset_index(drop=True)

        # ---- All job openings ------------------------------------------------
        st.header("All job openings")
        cols = st.columns(4)
        jt = jolts[jolts["key"] == "total"] if jolts is not None else None
        if jt is not None and not jt.empty:
            val, prev, when = latest(jt, "openings")
            chg = val - prev if prev is not None else None
            cols[0].metric(f"Job openings, {month_label(when)}", f"{val / 1000:,.2f}M",
                           delta=f"{chg:+,.0f}K from the month before" if chg is not None else None,
                           delta_color=tone(chg, True),
                           help="Unfilled positions on the last business day of the month, all industries (BLS JOLTS).")
        else:
            cols[0].metric("Job openings", "n/a")
        if tech_d is not None and tech_d["all_postings"].notna().any():
            val, _, when = latest(tech_d, "all_postings")
            ago = year_ago(tech_d, "all_postings")
            chg = (val / ago - 1) * 100 if ago else None
            cols[1].metric(f"All job postings vs. Feb 2020, week of {when:%b} {when.day}", f"{val - 100:+.0f}%",
                           delta=f"{chg:+.0f}% from a year ago" if chg is not None else None,
                           delta_color=tone(chg, True),
                           help=f"Indeed's index of all job postings is {val:.0f}, where 100 is the number of postings "
                                "on Feb 1, 2020.")
        if job_latest is not None and not job_latest.empty:
            jl = job_latest.dropna(subset=["total_vs_year_ago_pct"])
            grew = int((jl["total_vs_year_ago_pct"] > 0).sum())
            top = jl.sort_values("total_vs_year_ago_pct", ascending=False).iloc[0]
            cols[2].metric("Job types with growing demand", f"{grew} of {len(jl)}",
                           delta="more postings than a year ago", delta_color="off", delta_arrow="off",
                           help="Indeed job types with more postings than in the same week a year earlier.")
            cols[3].metric("Fastest-growing job type", str(top["category"]),
                           delta=f"{top['total_vs_year_ago_pct']:+.0f}% from a year ago", delta_color="normal",
                           help="The Indeed job type whose postings grew most over the last year.")

            ranked = jl.sort_values("total_vs_year_ago_pct", ascending=False)
            name = lambda r: f"{r['category']} (tech)" if r["is_tech"] else r["category"]   # noqa: E731
            asof = jl["date"].max()
            left, right = st.columns(2)
            with left:
                st.subheader("Where demand grew the most")
                st.caption(f"The 12 job types with the biggest rise in Indeed postings from a year earlier, week of "
                           f"{asof:%b} {asof.day}, {asof.year}. Tech job types are marked.")
                hot = ranked.head(12)
                d3.hbar_chart([name(r) for _, r in hot.iterrows()], hot["total_vs_year_ago_pct"],
                              x_label="Percent change from a year earlier", fmt="+.0f", suffix="%", row_height=26)
            with right:
                st.subheader("Where demand fell or grew least")
                st.caption("The 12 job types at the bottom of the same ranking. Orange bars mean fewer postings "
                           "than a year earlier. The full list is in the table at the bottom of this tab.")
                cold = ranked.tail(12).iloc[::-1]
                d3.hbar_chart([name(r) for _, r in cold.iterrows()], cold["total_vs_year_ago_pct"],
                              x_label="Percent change from a year earlier", fmt="+.0f", suffix="%", row_height=26)

        if jolts is not None and not jolts.empty:
            ji = jolts[jolts["key"] != "total"]
            last_m = ji.dropna(subset=["openings"])["date"].max()
            snap = ji[ji["date"] == last_m].sort_values("openings", ascending=False)
            order = list(snap["industry"])
            left, right = st.columns(2)
            with left:
                st.subheader("Open positions by industry")
                st.caption(f"Unfilled job openings, thousands, {month_label(last_m)} (BLS JOLTS). This is the official "
                           "count of open positions; BLS counts openings by industry, not by job title.")
                d3.hbar_chart(order, snap["openings"], x_label="Thousands of openings", fmt=",.0f", suffix="K",
                              row_height=26)
            with right:
                st.subheader("Openings by industry vs. a year earlier")
                st.caption("Each cell is an industry's openings compared with the same month a year earlier: blue "
                           "means more open positions, orange fewer.")
                jr = ji[(ji["date"] >= pd.Timestamp(start)) & (ji["date"] <= tech_end)]
                months = sorted(jr["date"].unique())
                grid = jr.pivot_table(index="industry", columns="date", values="openings_yoy", aggfunc="last")
                grid = grid.reindex(index=order, columns=months)
                d3.heatmap(order, months, [[None if pd.isna(v) else v for v in row] for row in grid.values.tolist()],
                           cols_are_dates=True, fmt="+.0f", suffix="%", signed=True, row_height=26,
                           legend_label="Openings vs. a year earlier")

        # ---- Tech jobs ------------------------------------------------------
        st.divider()
        st.header("Tech jobs")
        st.caption("Tech here means four Indeed job types (software development, data and analytics, IT systems and "
                   "solutions, and IT operations and support), plus BLS counts for the information sector and for "
                   "computer systems design firms (software and IT services).")
        cols = st.columns(4)
        if tech_d is not None and tech_d["softdev_postings"].notna().any():
            val, _, when = latest(tech_d, "softdev_postings")
            ago = year_ago(tech_d, "softdev_postings")
            chg = (val / ago - 1) * 100 if ago else None
            cols[0].metric(
                f"Software job postings vs. Feb 2020, week of {when:%b} {when.day}", f"{val - 100:+.0f}%",
                delta=f"{chg:+.0f}% from a year ago" if chg is not None else None,
                delta_color=tone(chg, True),
                help=f"Indeed's index of software development job postings is {val:.0f}, where 100 is the number "
                     f"of postings on Feb 1, 2020. So there are {abs(val - 100):.0f}% "
                     f"{'fewer' if val < 100 else 'more'} software postings than before the pandemic. "
                     "Indeed updates it once a week.",
            )
        else:
            cols[0].metric("Software job postings", "n/a")
        val, prev, when = latest(tech_m, "info_openings")
        chg = val - prev if prev is not None else None
        cols[1].metric(
            f"Tech job openings, {month_label(when)}" if when is not None else "Tech job openings",
            f"{val:,.0f}K" if val is not None else "n/a",
            delta=f"{chg:+,.0f}K from the month before" if chg is not None else None,
            delta_color=tone(chg, True),
            help="Unfilled job openings in the information sector (software publishing, data processing and "
                 "hosting, telecommunications, internet and media), BLS JOLTS.",
        )
        val, _, when = latest(tech_m, "compsys_change")
        avg3, _, _ = latest(tech_m, "compsys_change_3mo")
        cols[2].metric(
            f"New tech jobs, {month_label(when)}", f"{val:+,.1f}K" if val is not None else "n/a",
            delta=f"3-month avg {avg3:+,.1f}K" if avg3 is not None else None,
            delta_color=tone(avg3, True), delta_arrow="off",
            help="Net change in jobs at computer systems design and related services firms "
                 "(software and IT services), in thousands. The latest two months are preliminary.",
        )
        emp, _, when = latest(tech_m, "emp_compsys")
        ago = year_ago(tech_m, "emp_compsys")
        added = emp - ago if emp is not None and ago is not None else None
        cols[3].metric(
            "Tech jobs added, last 12 months", f"{added:+,.0f}K" if added is not None else "n/a",
            delta=f"{(emp / ago - 1) * 100:+.1f}% to {emp / 1000:,.2f}M" if added is not None else None,
            delta_color=tone(added, True),
            help="Change in computer systems design and related services employment over the "
                 f"12 months to {month_label(when)}.",
        )

        left, right = st.columns(2)
        with left:
            st.subheader("Tech job postings")
            st.caption("Indeed job postings, 7-day average, 100 = Feb 1, 2020. Software development "
                       "against all postings. Data: Indeed Hiring Lab (CC BY 4.0).")
            if tp is not None and not tp.empty:
                d3.line_chart(tp["date"], [
                    {"label": "Software development", "color": BLUE, "values": tp["softdev_postings"]},
                    {"label": "All jobs", "color": GOLD, "values": tp["all_postings"]},
                ], y_label="Index (Feb 1, 2020 = 100)", fmt=".0f", height=300,
                    ref_line={"value": 100, "label": "Feb 2020 level"},
                    date_format="%b %-d, %Y", tip_date_format="%b %-d, %Y")
            else:
                st.info("Indeed postings are not loaded yet.")
        with right:
            st.subheader("Open tech positions and hires")
            st.caption("How many jobs are open on the last business day of each month, and how many people "
                       "were hired, information sector, in thousands (BLS JOLTS).")
            d3.line_chart(tm["date"], [
                {"label": "Job openings", "color": MAGENTA, "values": tm["info_openings"]},
                {"label": "Hires", "color": PURPLE, "values": tm["info_hires"]},
            ], y_label="Thousands", fmt=",.0f", suffix="K", height=300)

        if job_latest is not None and job_latest["is_tech"].any():
            lt = job_latest[job_latest["is_tech"]].sort_values("total_vs_year_ago_pct", ascending=False)
            asof = lt["date"].max()
            left, right = st.columns(2)
            with left:
                st.subheader("Which tech jobs are in demand")
                st.caption(f"Change in Indeed postings from a year earlier for each tech job type, week of "
                           f"{asof:%b} {asof.day}, {asof.year}.")
                d3.hbar_chart(lt["category"], lt["total_vs_year_ago_pct"], x_label="Percent change from a year earlier",
                              fmt="+.0f", suffix="%", row_height=30)
            with right:
                st.subheader("Tech demand compared with before the pandemic")
                st.caption("Postings for each tech job type compared with Feb 1, 2020: orange means fewer postings "
                           "than then, blue more.")
                d3.hbar_chart(lt["category"], lt["total_vs_feb2020_pct"], x_label="Percent above or below Feb 2020",
                              fmt="+.0f", suffix="%", row_height=30)

        left, right = st.columns(2)
        with left:
            st.subheader("New tech job postings by type")
            st.caption("Postings first seen each month compared with the same month a year earlier: blue means more "
                       "new openings than a year before, orange fewer. The latest month is partial.")
            if job_types is not None and job_latest is not None and job_types["is_tech"].any():
                order = list(job_latest[job_latest["is_tech"]].sort_values("total_vs_year_ago_pct",
                                                                            ascending=False)["category"])
                tt = job_types[job_types["is_tech"] & (job_types["date"] >= pd.Timestamp(start))
                               & (job_types["date"] <= tech_end)]
                months = sorted(tt["date"].unique())
                grid = tt.pivot_table(index="category", columns="date", values="new_yoy", aggfunc="last")
                grid = grid.reindex(index=order, columns=months)
                d3.heatmap(order, months, [[None if pd.isna(v) else v for v in row] for row in grid.values.tolist()],
                           cols_are_dates=True, fmt="+.0f", suffix="%", signed=True, row_height=30,
                           legend_label="New postings vs. a year earlier")
        with right:
            st.subheader("New tech jobs each month")
            st.caption("Net jobs added at computer systems design and related services firms, thousands, "
                       "with the three-month average (BLS).")
            d3.bar_chart(tm["date"], tm["compsys_change"], fmt=",.1f", suffix="K", y_label="Thousands of jobs",
                         value_label="New tech jobs", height=300,
                         overlay={"label": "Three-month average", "color": GOLD, "values": tm["compsys_change_3mo"]})

        left, right = st.columns(2)
        with left:
            st.subheader("Tech hiring calendar")
            st.caption("Each cell is one month's net tech job gain (blue) or loss (orange).")
            tj = tm.dropna(subset=["compsys_change"])
            if not tj.empty:
                years, grid, hide = calendar_grid(tj, "compsys_change")
                d3.heatmap(years, MONTHS, grid, hide=hide, fmt=",.1f", suffix="K", signed=True, calendar=True,
                           legend_label="Tech jobs added (thousands)", row_height=30)
        with right:
            st.subheader("Tech openings calendar")
            st.caption("Information sector job openings each month, compared with the period's typical "
                       "level: blue means more openings than usual, orange fewer.")
            to = tm.dropna(subset=["info_openings"])
            if not to.empty:
                years, grid, hide = calendar_grid(to, "info_openings")
                d3.heatmap(years, MONTHS, grid, hide=hide, fmt=",.0f", suffix="K", calendar=True,
                           center=float(to["info_openings"].median()), low_color=ORANGE, high_color=BLUE,
                           legend_label="Openings vs. typical (thousands)", row_height=30)

        st.caption("What counts as tech: JOLTS publishes openings by industry, and the information sector is the "
                   "closest one to tech, though it also includes publishing, broadcasting, and telecom. Computer "
                   "systems design and related services (NAICS 5415) covers software and IT services firms. Tech "
                   "workers at banks, retailers, and other industries are not in either series. Indeed's index counts "
                   "postings, not unique jobs. Data: Indeed Hiring Lab (CC BY 4.0), BLS.")
        table_view(tm, {"info_openings": "Openings, info sector (K)", "info_hires": "Hires, info sector (K)",
                        "emp_compsys": "Computer systems design jobs (K)",
                        "compsys_change": "New tech jobs (K)", "softdev_postings_avg": "Software postings index"},
                   "t_tech")
        if job_latest is not None and not job_latest.empty:
            with st.expander("All Indeed job types, latest week"):
                view = job_latest.rename(columns={
                    "category": "Job type", "total": "Postings index", "total_vs_year_ago_pct": "Change from a year ago (%)",
                    "total_vs_feb2020_pct": "Change from Feb 2020 (%)", "new_vs_year_ago_pct": "New postings vs. a year ago (%)"})
                view["Tech"] = view["is_tech"].map({True: "Yes", False: ""})
                st.dataframe(view[["Job type", "Tech", "Postings index", "Change from a year ago (%)",
                                   "Change from Feb 2020 (%)", "New postings vs. a year ago (%)"]],
                             hide_index=True, key="t_jobtypes")

# ---------------------------------------------------------------------------
# Inflation
# ---------------------------------------------------------------------------
with tab_inflation:
    st.subheader("Inflation by component")
    st.caption("Year-over-year change in each CPI index, centered on the Federal Reserve's 2% target: "
               "orange runs hotter than 2%, blue cooler. Hatched cells are months BLS did not publish.")
    components = [("cpi_yoy", "Headline"), ("cpi_core_yoy", "Core"),
                  ("cpi_food_yoy", "Food"), ("cpi_energy_yoy", "Energy")]
    d3.heatmap([lbl for _, lbl in components], m["date"], [m[c].tolist() for c, _ in components],
               cols_are_dates=True, suffix="%", center=2.0, low_color=BLUE, high_color=ORANGE,
               row_height=34, legend_label="Inflation vs. 2% target")

    st.subheader("Headline and core inflation")
    st.caption("Core excludes food and energy, which swing the most. A break in a line marks an unpublished month.")
    d3.line_chart(m["date"], [{"label": "Headline", "color": BLUE, "values": m["cpi_yoy"]},
                              {"label": "Core", "color": MAGENTA, "values": m["cpi_core_yoy"]}],
                  y_label="Percent", suffix="%", ref_line={"value": 2.0, "label": "2% target"})
    table_view(m, {"cpi_yoy": "Headline (%)", "cpi_core_yoy": "Core (%)",
                   "cpi_food_yoy": "Food (%)", "cpi_energy_yoy": "Energy (%)"}, "t_infl")

# ---------------------------------------------------------------------------
# Interest rates
# ---------------------------------------------------------------------------
MATURITIES = [(k, config.TREASURY_SERIES[k][1]) for k in config.TREASURY_SERIES]


def rate_delta(val, prev):
    if val is None or prev is None:
        return None
    return "unchanged" if abs(val - prev) < 0.005 else f"{val - prev:+.2f} pts"


def last_change(df: pd.DataFrame, col: str):
    """Date and size of the most recent change in a step series such as the Fed's target."""
    sv = df[["date", col]].dropna()
    moved = sv[sv[col].diff().fillna(0) != 0]
    if moved.empty:
        return None, None
    row = moved.iloc[-1]
    prev = sv.loc[sv["date"] < row["date"], col].iloc[-1]
    return row["date"], row[col] - prev


with tab_rates:
    if rates is None or rates.empty:
        st.info("Interest-rate data is not loaded yet. Run the workflow to collect it.")
    else:
        def _tsy(when):
            """' (Treasury published Dec 24)' when that day's yields came straight from Treasury.gov."""
            if when is None or "yield_source" not in rates:
                return ""
            hit = rates.loc[pd.to_datetime(rates["date"]) == when, "yield_source"]
            return f" (Treasury published {when:%b} {when.day})" if len(hit) and hit.iloc[-1] == "Treasury" else ""

        st.caption("Daily data from the Federal Reserve and the Treasury market, refreshed twice each weekday. "
                   "FRED posts Treasury yields a business day or more after Treasury does (longer around "
                   "holidays), so days FRED has not posted yet come straight from Treasury.gov's daily yield "
                   "curve and are marked \"(Treasury published …)\". FRED's figures replace them once they arrive.")
        t1 = st.columns(3) + st.columns(4)
        lo_v, _, when = latest(rates, "fed_lower")
        hi_v, _, _ = latest(rates, "fed_upper")
        moved_on, moved_by = last_change(rates, "fed_upper")
        t1[0].metric(
            "Fed funds target range", f"{lo_v:.2f}–{hi_v:.2f}%" if lo_v is not None else "n/a",
            delta=(f"{'Cut' if moved_by < 0 else 'Raised'} {abs(moved_by):.2f} pts on {moved_on:%b} {moved_on.day}, {moved_on.year}"
                   if moved_on is not None else None),
            delta_color="gray", delta_arrow="off",
            help="Set by the Federal Open Market Committee, which meets eight times a year.",
        )
        val, prev, when = latest(rates, "effr")
        t1[1].metric(f"Effective fed funds rate, {when:%b} {when.day}" if when is not None else "Effective fed funds rate",
                     f"{val:.2f}%" if val is not None else "n/a",
                     delta=rate_delta(val, prev), delta_color="gray",
                     help="The rate banks actually charge each other overnight, published by the New York Fed.")
        val, prev, when = latest(rates, "spread_10y2y")
        t1[2].metric(f"10-year minus 2-year, {when:%b} {when.day}{_tsy(when)}" if when is not None else "10-year minus 2-year",
                     f"{val:+.2f} pts" if val is not None else "n/a",
                     delta="Inverted curve" if val is not None and val < 0 else "Normal curve",
                     delta_color="orange" if val is not None and val < 0 else "blue", delta_arrow="off",
                     help="Below zero, short-term yields exceed long-term yields (an inverted yield curve), "
                          "which has often come before recessions.")
        for col, key, name in ((t1[3], "y2", "2-year"), (t1[4], "y10", "10-year"), (t1[5], "y20", "20-year"),
                               (t1[6], "y30", "30-year")):
            val, prev, when = latest(rates, key)
            col.metric(f"{name} Treasury yield, {when:%b} {when.day}{_tsy(when)}" if when is not None else f"{name} Treasury yield",
                       f"{val:.2f}%" if val is not None else "n/a",
                       delta=rate_delta(val, prev), delta_color="gray",
                       help="Change from the previous trading day.")

        # Which maturity pays the most right now?
        curve_now = rates.dropna(subset=["y10"]).iloc[-1]
        yields_now = {name: curve_now[k] for k, name in MATURITIES if pd.notna(curve_now[k])}
        if yields_now:
            top_name = max(yields_now, key=yields_now.get)
            low_name = min(yields_now, key=yields_now.get)
            others = sorted(((v, n) for n, v in yields_now.items() if n != top_name), reverse=True)
            runner_v, runner_n = others[0] if others else (None, None)
            msg = (f"**Highest Treasury yield on {curve_now['date']:%b} {curve_now['date'].day}, {curve_now['date'].year}: "
                   f"the {top_name} at {yields_now[top_name]:.2f}%**")
            if runner_n:
                msg += f", {yields_now[top_name] - runner_v:.2f} pts above the next highest ({runner_n}, {runner_v:.2f}%)"
            if low_name != top_name:
                msg += (f" and {yields_now[top_name] - yields_now[low_name]:.2f} pts above the lowest "
                        f"({low_name}, {yields_now[low_name]:.2f}%).")
            if top_name not in ("30-year",):
                msg += (" Investors are paid more for this maturity than for the longest one, a sign the long end of "
                        "the curve is humped rather than rising steadily.")
            st.info(msg)

        # Every Treasury yield, with the highest one marked and each one's next auction.
        tcurve = load(config.TREASURY_CURVE_RAW_FILE)
        tauctions = load(config.TREASURY_AUCTIONS_RAW_FILE)
        if tcurve is not None or tauctions is not None:
            ttable = treasury.build_table(tcurve, tauctions, date.today())
            as_of = ttable.attrs.get("as_of")
            st.subheader("All Treasury yields and auction dates")
            top = ttable.loc[ttable["highest"]]
            if len(top):
                best = top.iloc[0]
                when_txt = f" on {as_of:%b} {as_of.day}, {as_of.year}" if as_of is not None else ""
                st.caption(f"Every maturity the Treasury publishes, from 1 month to 30 years. The highlighted row, "
                           f"the {treasury.maturity_label(best['maturity'])} ({best['sold_as']}) at "
                           f"{best['yield']:.2f}%, pays the highest yield{when_txt}; the highlighted row is always "
                           "the highest. Bills are sold by their length in weeks. \"Next auction (announced)\" shows "
                           "only dates the Treasury has officially announced (TreasuryDirect). \"Predicted next "
                           "auction\" is an estimate from each security's past auctions and regular schedule "
                           "(weekly, every 4 weeks, or monthly on the same weekday); holidays can move it a few days.")
            view = pd.DataFrame({
                "Maturity": [treasury.maturity_label(k) for k in ttable["maturity"]],
                "Sold as": ttable["sold_as"],
                "Yield (%)": ttable["yield"],
                "Change from prior day (pts)": ttable["change"],
                "Auctioned": ttable["schedule"],
                "Last auction": [f"{d:%a, %b} {d.day}, {d.year}" if d is not None else "Not on file"
                                 for d in ttable["last_auction"]],
                "Next auction (announced)": [f"{d:%a, %b} {d.day}, {d.year}" if d is not None else "Not yet announced"
                                             for d in ttable["next_auction"]],
                "Predicted next auction": [f"{d:%a, %b} {d.day}, {d.year}" if d is not None else ""
                                           for d in ttable["predicted_next"]],
            })
            highest_rows = set(ttable.index[ttable["highest"]])

            def _mark(row):
                on = row.name in highest_rows
                return [f"background-color: {GOLD}; color: #14161C; font-weight: 600" if on else ""] * len(row)

            styled = (view.style.apply(_mark, axis=1)
                      .format({"Yield (%)": "{:.2f}", "Change from prior day (pts)": "{:+.2f}"}, na_rep="n/a"))
            st.dataframe(styled, hide_index=True, width="stretch", key="t_treasury_table")
            st.caption("Sources: U.S. Treasury, Daily Treasury Par Yield Curve Rates and the Fiscal Data API's "
                       "Treasury Securities Auctions data, and TreasuryDirect's announced auctions. Yields are percent per year.")

        st.subheader("Federal funds rate")
        st.caption("The shaded band is the target range the Fed sets; the line is the rate banks actually pay.")
        d3.line_chart(r["date"], [{"label": "Effective rate", "color": BLUE, "values": r["effr"]}],
                      band={"label": "Target range", "color": PURPLE, "lower": r["fed_lower"], "upper": r["fed_upper"]},
                      y_label="Percent", fmt=".2f", suffix="%", step=True,
                      date_format="%b %-d, %Y", tip_date_format="%a %b %-d, %Y")

        st.subheader("Treasury yields")
        st.caption("Market yields on Treasury securities at constant maturity.")
        d3.line_chart(r["date"], [
            {"label": "3-month", "color": MAGENTA, "values": r["y3m"]},
            {"label": "2-year", "color": PURPLE, "values": r["y2"]},
            {"label": "10-year", "color": BLUE, "values": r["y10"]},
            {"label": "20-year", "color": ORANGE, "values": r["y20"], "annotate": False},
            {"label": "30-year", "color": GOLD, "values": r["y30"], "annotate": False},
        ], y_label="Percent", fmt=".2f", suffix="%", height=380,
            date_format="%b %-d, %Y", tip_date_format="%a %b %-d, %Y")

        st.subheader("Yield curve")
        latest_row = rates.dropna(subset=["y10"]).iloc[-1]
        year_ago = rates[(rates["date"] <= latest_row["date"] - pd.Timedelta(days=365))].dropna(subset=["y10"])
        curve_series = [{"label": f"{latest_row['date']:%b} {latest_row['date'].day}, {latest_row['date'].year}",
                         "color": BLUE, "values": [latest_row[k] for k, _ in MATURITIES]}]
        if not year_ago.empty:
            ya = year_ago.iloc[-1]
            curve_series.append({"label": f"{ya['date']:%b} {ya['date'].day}, {ya['date'].year}", "color": GOLD,
                                 "dashed": True, "values": [ya[k] for k, _ in MATURITIES]})
        st.caption("Yields across maturities today and one year earlier. A curve that slopes down "
                   "(short rates above long rates) is inverted.")
        d3.line_chart([name for _, name in MATURITIES], curve_series, categories=True,
                      y_label="Percent", fmt=".2f", suffix="%", height=320)

        st.subheader("Yield curve spreads")
        st.caption("Long-term minus short-term yields. Below zero means the curve is inverted.")
        d3.line_chart(r["date"], [
            {"label": "10-year minus 2-year", "color": BLUE, "values": r["spread_10y2y"]},
            {"label": "10-year minus 3-month", "color": ORANGE, "values": r["spread_10y3m"]},
        ], y_label="Percentage points", fmt=".2f", suffix=" pts",
            date_format="%b %-d, %Y", tip_date_format="%a %b %-d, %Y")

        st.subheader("Yields by maturity and month")
        st.caption("Average yield in each month. Orange is above the period's typical level, blue below.")
        monthly_avg = r.set_index("date")[[k for k, _ in MATURITIES]].resample("MS").mean()
        if not monthly_avg.empty:
            d3.heatmap([name for _, name in MATURITIES], monthly_avg.index,
                       [monthly_avg[k].tolist() for k, _ in MATURITIES], cols_are_dates=True,
                       fmt=".2f", suffix="%", center=float(pd.Series(monthly_avg.values.ravel()).median()),
                       low_color=BLUE, high_color=ORANGE, row_height=28,
                       legend_label="Monthly average yield")
        with st.expander("View the daily rates data"):
            labels = {k: f"{v[1]} (%)" for k, v in config.RATE_SERIES.items()}
            labels.update({"spread_10y2y": "10y minus 2y (pts)", "spread_10y3m": "10y minus 3m (pts)"})
            view = r.rename(columns=labels)
            view["date"] = view["date"].dt.strftime("%Y-%m-%d")
            st.dataframe(view.iloc[::-1], hide_index=True, key="t_rates")

# ---------------------------------------------------------------------------
# GDP growth
# ---------------------------------------------------------------------------
with tab_gdp:
    if gdp_q is None or gdp_q.empty:
        st.info("GDP data is not loaded yet. Add a BEA_API_KEY secret and run the workflow.")
    else:
        gq = gdp_q[(gdp_q["date"].dt.date >= start) & (gdp_q["date"].dt.date <= end)]
        st.subheader("Real GDP growth")
        st.caption("Percent change from the previous quarter, seasonally adjusted annual rate.")
        d3.bar_chart(gq["quarter"], gq["gdp_growth"], dates=False, suffix="%", y_label="Percent",
                     value_label="GDP growth")

        if contrib is None or contrib.empty:
            st.info("Industry contributions are not loaded yet.")
        else:
            st.subheader("Is growth broad or narrow?")
            st.caption("Each industry's contribution to real GDP growth, in percentage points. "
                       "A column of mostly blue means broad growth; a few blue cells means narrow growth.")
            cq = contrib[contrib["quarter"].isin(gq["quarter"])]
            if not cq.empty:
                wide = cq.pivot_table(index="industry", columns="quarter", values="contribution")
                wide = wide.loc[wide.mean(axis=1).sort_values(ascending=False).index]
                d3.heatmap(wide.index.tolist(), wide.columns.tolist(), wide.values.tolist(),
                           fmt=".2f", signed=True, row_height=22,
                           legend_label="Contribution (percentage points)")

            quarters = sorted(contrib["quarter"].unique(), reverse=True)
            q = st.selectbox("Quarter", quarters, index=0)
            row = gdp_q.loc[gdp_q["quarter"] == q].iloc[0]
            k1, k2, k3 = st.columns(3)
            k1.metric("Growth from all industries", f"{row['industry_total']:.1f}%",
                      help="Sum of the 22 industry contributions, in percentage points.")
            k2.metric("Industries growing",
                      f"{int(row['industries_growing'])} of {int(row['industries_reported'])}")
            k3.metric("Share of growth from top three",
                      f"{row['top3_share_pct']:.0f}%" if pd.notna(row["top3_share_pct"]) else "n/a",
                      help="Not shown when total growth is below 0.5 points. "
                           "Above 100% means the other industries pulled growth down.")
            qc = contrib[contrib["quarter"] == q].sort_values("contribution", ascending=False)
            d3.hbar_chart(qc["industry"], qc["contribution"], fmt=".2f",
                          x_label=f"Contribution to real GDP growth in {q} (percentage points)", row_height=22)

            trend = gq.dropna(subset=["breadth_pct"])
            if len(trend) >= 2:
                left, right = st.columns(2)
                with left:
                    st.markdown("**Breadth: share of industries growing**")
                    d3.line_chart(trend["date"], [{"label": "Breadth", "color": BLUE, "values": trend["breadth_pct"]}],
                                  y_label="Percent", fmt=".0f", suffix="%", height=280)
                with right:
                    st.markdown("**Concentration: share of growth from top three**")
                    d3.line_chart(trend["date"], [{"label": "Top three", "color": PURPLE, "values": trend["top3_share_pct"]}],
                                  y_label="Percent", fmt=".0f", suffix="%", height=280)
            st.caption("BEA publishes industry detail later than the first GDP estimate, "
                       "so the newest quarter can appear above before its industry breakdown.")
        with st.expander("View the data behind these charts"):
            st.dataframe(gq.drop(columns=["date"]).iloc[::-1], hide_index=True, key="t_gdp")



# ---------------------------------------------------------------------------
# Federal debt
# ---------------------------------------------------------------------------
def money(billions, signed: bool = False) -> str:
    """$ billions as $X.XXT or $XXXB."""
    if billions is None or pd.isna(billions):
        return "n/a"
    sign = ("+" if billions > 0 else "-" if billions < 0 else "") if signed else ("-" if billions < 0 else "")
    b = abs(billions)
    return f"{sign}${b / 1000:,.2f}T" if b >= 1000 else f"{sign}${b:,.0f}B" if b >= 10 else f"{sign}${b:,.1f}B"


def day_label(ts) -> str:
    ts = pd.Timestamp(ts)
    return f"{ts:%b} {ts.day}, {ts.year}"


with tab_debt:
    if debt_daily is None or debt_sum is None or debt_daily.empty:
        st.info("Debt data is not loaded yet. Run the workflow to collect it.")
    else:
        sm = debt_sum.iloc[0]
        as_of = pd.Timestamp(sm["as_of"])
        st.caption("Total public debt outstanding from the U.S. Treasury's Debt to the Penny, reported every "
                   "business day, with the official debt-to-GDP ratio. Orange marks debt being added, blue "
                   "marks debt paid down. Long-run charts show the full history; the monthly charts follow "
                   "the date range filter.")
        t = st.columns(3) + st.columns(3)
        t[0].metric(
            f"Total federal debt, {day_label(as_of)}", money(sm["total_b"]),
            delta=(f"{money(sm['change_day_b'], signed=True)} since {day_label(sm['prev_date'])}"
                   if pd.notna(sm.get("change_day_b")) else None),
            delta_color=tone(sm.get("change_day_b"), False), delta_arrow="off",
            help="Total public debt outstanding: debt held by the public plus intragovernmental holdings.",
        )
        if pd.notna(sm.get("debt_gdp_est_pct")):
            official = (f"Official {sm['official_quarter']}: {sm['official_total_pct']:.1f}%"
                        if pd.notna(sm.get("official_total_pct")) else None)
            t[1].metric(
                "Debt-to-GDP, today (estimate)", f"{sm['debt_gdp_est_pct']:.1f}%",
                delta=official, delta_color="gray", delta_arrow="off",
                help=f"Today's total debt divided by nominal GDP for {sm['gdp_quarter']} "
                     f"({money(sm['gdp_b'])} at an annual rate). The official ratio is published "
                     "quarterly after GDP comes out.",
            )
        elif pd.notna(sm.get("official_total_pct")):
            t[1].metric(f"Debt-to-GDP, {sm['official_quarter']}", f"{sm['official_total_pct']:.1f}%")
        else:
            t[1].metric("Debt-to-GDP", "n/a")
        t[2].metric(
            "Added in the last 12 months", money(sm["added_12m_b"], signed=True),
            delta=(f"{sm['growth_12m_pct']:+.1f}% in a year" if pd.notna(sm.get("growth_12m_pct")) else None),
            delta_color=tone(sm["added_12m_b"], False), delta_arrow="off",
            help=f"Change in total debt from {day_label(as_of - pd.Timedelta(days=365))} "
                 f"(or the business day before) to {day_label(as_of)}.",
        )
        per_day = sm.get("per_day_b")
        t[3].metric(
            "Added per day, 12-month average", money(per_day, signed=True) if pd.notna(per_day) else "n/a",
            delta=(f"A new trillion about every {int(sm['days_per_trillion'])} days"
                   if pd.notna(sm.get("days_per_trillion")) else None),
            delta_color="gray", delta_arrow="off",
            help="The last 12 months' increase divided by the calendar days in it, weekends included. "
                 f"Debt passed ${int(sm['milestone_t'])} trillion on {day_label(sm['milestone_date'])}."
                 if pd.notna(sm.get("milestone_date")) else None,
        )
        t[4].metric(
            f"Added this fiscal year (FY{int(sm['fiscal_year'])})", money(sm["added_fytd_b"], signed=True),
            delta=f"Calendar {as_of.year} so far: {money(sm['added_cytd_b'], signed=True)}",
            delta_color="gray", delta_arrow="off",
            help=f"The federal fiscal year runs from October 1 to September 30; FY{int(sm['fiscal_year'])} "
                 f"began on October 1, {int(sm['fiscal_year']) - 1}.",
        )
        t[5].metric(
            "Debt held by the public", money(sm["public_b"]),
            delta=f"Owed to government trust funds: {money(sm['intragov_b'])}",
            delta_color="gray", delta_arrow="off",
            help="Debt held by the public is owed to investors, including foreign governments and the "
                 "Federal Reserve. Intragovernmental holdings are owed to federal trust funds such as "
                 "Social Security.",
        )

        st.subheader("Total federal debt since 1993")
        # Month-end snapshots; the newest point is the latest business day.
        me = debt_daily.set_index("date").resample("MS").last().dropna(subset=["total_b"])
        me.index = list(me.index[:-1]) + [debt_daily["date"].iloc[-1]]
        # Treasury reported the public/intragovernmental split only once a year at first, then
        # monthly, then daily. Draw it from the point where every month has it, without filling gaps.
        has_split = me["public_b"].notna()
        gaps = [i for i, ok in enumerate(has_split) if not ok]
        split_from = me.index[gaps[-1] + 1] if gaps and gaps[-1] + 1 < len(me) else me.index[0]
        me.loc[me.index < split_from, ["public_b", "intragov_b"]] = None
        st.caption("Total public debt at the end of each month, in trillions of dollars, split into debt held "
                   f"by the public and intragovernmental holdings from {split_from:%B %Y}, when Treasury began "
                   "reporting the split every month. Flat stretches are periods when borrowing hit the legal "
                   "debt limit.")
        d3.line_chart(me.index, [
            {"label": "Total debt", "color": BLUE, "values": me["total_b"] / 1000},
            {"label": "Held by the public", "color": MAGENTA, "values": me["public_b"] / 1000},
            {"label": "Intragovernmental", "color": GOLD, "values": me["intragov_b"] / 1000,
             "annotate": False},
        ], y_label="Trillions of dollars", fmt=",.2f", suffix="T", height=380,
            date_format="%b %Y", tip_date_format="%b %Y")

        if debt_gdp is not None and not debt_gdp.empty:
            st.subheader("Debt as a share of the economy")
            st.caption("Official quarterly debt-to-GDP ratios since 1966. The gold dashes carry the latest "
                       "official quarter to today: total debt on the latest day divided by the latest GDP.")
            dates = list(debt_gdp["date"])
            tot = list(debt_gdp["debt_gdp_total"])
            pub = list(debt_gdp["debt_gdp_public"])
            series = [{"label": "Total debt", "color": BLUE, "values": tot},
                      {"label": "Held by the public", "color": MAGENTA, "values": pub}]
            last_off = debt_gdp.dropna(subset=["debt_gdp_total"]).iloc[-1]
            if pd.notna(sm.get("debt_gdp_est_pct")) and as_of > last_off["date"]:
                dates.append(as_of)
                tot.append(None)
                pub.append(None)
                est = [None] * len(dates)
                est[debt_gdp.index.get_loc(last_off.name)] = last_off["debt_gdp_total"]
                est[-1] = sm["debt_gdp_est_pct"]
                series.append({"label": "Estimate today", "color": GOLD, "dashed": True, "values": est})
            d3.line_chart(dates, series, y_label="Percent of GDP", fmt=".0f", suffix="%", height=360,
                          ref_line={"value": 100, "label": "Debt equals one year of GDP"},
                          date_format="Q%q %Y", tip_date_format="Q%q %Y")

        month_open = (as_of + pd.offsets.BDay(1)).month == as_of.month
        debt_end = debt_monthly["date"].max() if end == last else pd.Timestamp(end)
        dm = debt_monthly[(debt_monthly["date"].dt.date >= start)
                          & (debt_monthly["date"] <= debt_end)].reset_index(drop=True)
        if not dm.empty:
            st.subheader("Debt added each month")
            partial = f" The latest month runs only through {day_label(as_of)}." if month_open else ""
            st.caption("Change in total debt from the end of one month to the end of the next, in billions of "
                       "dollars, with the 12-month average." + partial)
            avg12 = debt_monthly.set_index("date")["added_b"].rolling(12).mean()
            d3.bar_chart(dm["date"], dm["added_b"], fmt=",.0f", suffix="B", y_label="Billions of dollars",
                         value_label="Debt added", up_color=ORANGE, down_color=BLUE,
                         overlay={"label": "12-month average", "color": GOLD,
                                  "values": avg12.reindex(dm["date"]).values})

        st.subheader("Debt added by fiscal year")
        fy = debt_monthly.dropna(subset=["added_b"]).groupby("fiscal_year")["added_b"].sum()
        fy = fy[fy.index >= 1994]
        cur_fy = int(sm["fiscal_year"])
        fy_labels = [f"FY{y}" if y != cur_fy else f"FY{y} to {as_of:%b} {as_of.day}" for y in fy.index]
        st.caption("Total debt added in each federal fiscal year (October through September), in billions of "
                   "dollars. Debt is added when the government spends more than it collects and when trust "
                   "funds invest their surpluses in Treasury securities.")
        d3.bar_chart(fy_labels, fy.values, dates=False, fmt=",.0f", suffix="B", y_label="Billions of dollars",
                     value_label="Debt added", up_color=ORANGE, down_color=BLUE, height=320)

        st.subheader("Borrowing calendar")
        st.caption("Debt added in each month of each year, in billions of dollars. Darker orange means more "
                   "borrowing; blue months are when debt fell, usually around April tax receipts. "
                   "The current month appears once it is complete.")
        cal = debt_monthly[debt_monthly["date"].dt.year >= as_of.year - 19]
        if month_open:          # leave the unfinished month out so it does not read as a low month
            cal = cal[cal["date"] < as_of.to_period("M").to_timestamp()]
        years, grid, hide = calendar_grid(cal, "added_b")
        d3.heatmap(years, MONTHS, grid, hide=hide, fmt=",.0f", suffix="B", signed=True, calendar=True,
                   low_color=BLUE, high_color=ORANGE, legend_label="Debt added (billions)", row_height=26)

        with st.expander("View the monthly debt data"):
            view = debt_monthly.rename(columns={
                "total_b": "Total debt ($B)", "added_b": "Added in month ($B)",
                "public_b": "Held by the public ($B)", "public_added_b": "Public debt added ($B)",
                "fiscal_year": "Fiscal year"})
            view["date"] = view["date"].dt.strftime("%Y-%m")
            st.dataframe(view.rename(columns={"date": "Month"}).iloc[::-1], hide_index=True, key="t_debt")

# ---------------------------------------------------------------------------
# Wages and slack
# ---------------------------------------------------------------------------
with tab_wages:
    st.subheader("Are wages keeping pace with prices?")
    st.caption("Year-over-year change in average hourly earnings and in the CPI.")
    d3.line_chart(m["date"], [{"label": "Wage growth", "color": BLUE, "values": m["ahe_yoy"]},
                              {"label": "Inflation", "color": ORANGE, "values": m["cpi_yoy"]}],
                  y_label="Percent", suffix="%")

    st.subheader("Real wage growth calendar")
    st.caption("Wage growth minus inflation, by month. Blue means pay rose faster than prices.")
    years, grid, hide = calendar_grid(m, "real_wage_growth")
    d3.heatmap(years, MONTHS, grid, hide=hide, suffix=" pts", signed=True, row_height=34, calendar=True,
               legend_label="Real wage growth (percentage points)")

    left, right = st.columns(2)
    with left:
        st.subheader("Unemployment and underemployment")
        d3.line_chart(m["date"], [{"label": "U-3", "color": MAGENTA, "values": m["unemployment"]},
                                  {"label": "U-6", "color": PURPLE, "values": m["u6"]}],
                      y_label="Percent", suffix="%")
    with right:
        st.subheader("Labor force participation")
        d3.line_chart(m["date"], [{"label": "Participation", "color": GOLD, "values": m["participation"]}],
                      y_label="Percent", suffix="%")
    table_view(m, {"ahe_yoy": "Wage growth (%)", "cpi_yoy": "Inflation (%)",
                   "real_wage_growth": "Real wage growth (pts)", "u6": "U-6 (%)",
                   "participation": "Participation (%)"}, "t_wages")

st.divider()
st.caption(
    "Sources: [BLS Public Data API](https://www.bls.gov/developers/), "
    "[BEA Data API](https://apps.bea.gov/api/), the Department of Labor's weekly claims report, "
    "Federal Reserve and Treasury rates, Fed Financial Accounts (Z.1) equity values, the S&P 500, and "
    "debt-to-GDP ratios via [FRED](https://fred.stlouisfed.org/), the ADP National Employment Report "
    "(private payrolls, also via FRED), and daily federal debt from the "
    "Treasury's [Debt to the Penny](https://fiscaldata.treasury.gov/datasets/debt-to-the-penny/). This product uses the BEA Data API "
    "but is not endorsed or certified by BEA. Charts use the IBM colorblind-safe palette."
)

# ---------------------------------------------------------------------------
# Ask AI: a chat window docked at the bottom right (like the AFISE and Buffett dashboards), answered by an
# NRP-hosted LLM. Skipped when build_site.py renders the static pages (its stand-in st has no popover).
# ---------------------------------------------------------------------------
if not os.environ.get("BUILDING_STATIC_SITE"):
    import html as _html
    import assistant
    st.markdown("""<style>
    /* launcher */
    .st-key-ai_fab { position: fixed; right: 24px; bottom: 22px; z-index: 1000; width: auto !important; }
    .st-key-ai_fab button[data-testid="stPopoverButton"], .st-key-ai_fab > div > div > button {
      border-radius: 999px; padding: 12px 20px; background: #0b57d0; color: #fff; border: 0;
      box-shadow: 0 6px 20px rgba(0,0,0,.45); font-weight: 600; font-size: 15px; }
    /* the window */
    div[data-baseweb="popover"]:has(.st-key-ai_head) { position: fixed !important; inset: auto 24px 84px auto !important;
      transform: none !important; z-index: 1001 !important; }
    div[data-testid="stPopoverBody"]:has(.st-key-ai_head) { width: min(440px, 94vw) !important; max-width: 94vw !important;
      height: min(660px, calc(100vh - 108px)) !important; max-height: none !important; padding: 0 !important;
      border-radius: 18px !important; overflow: hidden !important; display: flex !important; flex-direction: column;
      background: #1b1d22; border: 1px solid #34373e; box-shadow: 0 16px 48px rgba(0,0,0,.55); }
    /* one scroll only: the window is a fixed-height column and the conversation takes the space left */
    [data-testid="stVerticalBlock"]:has(> [data-testid="stLayoutWrapper"] > .st-key-ai_log) { height: 100% !important;
      flex: 1 1 auto; min-height: 0; flex-wrap: nowrap !important; gap: 0 !important; }
    [data-testid="stLayoutWrapper"]:has(> .st-key-ai_log) { flex: 1 1 auto !important; min-height: 0 !important;
      height: auto !important; }
    .st-key-ai_log { height: 100% !important; overscroll-behavior: contain; }
    .st-key-ai_log > * { flex-shrink: 0 !important; }
    /* Streamlit pulls markdown up by 1rem to hide paragraph margins; we remove those margins, so undo it
       or the last line of every bubble is cut off */
    .st-key-ai_log [data-testid="stMarkdownContainer"] { margin-bottom: 0 !important; }
    .st-key-ai_log { overflow-x: hidden !important; }   /* never squeeze messages; scroll instead */
    /* keep every character visible: wrap long words and numbers, let wide tables scroll sideways */
    .st-key-ai_log [data-testid="stChatMessage"], .st-key-ai_log [data-testid="stChatMessageContent"] {
      overflow-wrap: anywhere; word-break: break-word; min-width: 0; }
    .st-key-ai_log [data-testid="stChatMessageContent"] table { display: block; max-width: 100%; overflow-x: auto; }
    .st-key-ai_log [data-testid="stChatMessageContent"] pre { white-space: pre-wrap; }
    .st-key-ai_tools { position: relative; z-index: 2; background: #1b1d22; padding-bottom: 8px !important; }
    [data-testid="stLayoutWrapper"]:has(> .st-key-ai_log) { margin-top: 2px; }
    .st-key-ai_log { padding-top: 14px !important; padding-bottom: 14px !important; }
    /* header */
    .st-key-ai_head { background: #0b57d0; padding: 12px 16px; gap: 2px !important; }
    .st-key-ai_head p { margin: 0; color: #fff; }
    .ai-title { font-size: 16px; font-weight: 700; }
    .ai-sub { font-size: 12px; opacity: .85; }
    .st-key-ai_tools { padding: 8px 12px 0; }
    .st-key-ai_tools [data-baseweb="select"] > div { min-height: 34px; border-radius: 999px; font-size: 13px; }
    .st-key-ai_tools button { border-radius: 999px !important; min-height: 34px !important; font-size: 13px !important; }
    /* conversation */
    .st-key-ai_log { padding: 10px 12px !important; gap: 6px !important; scroll-behavior: smooth; }
    .st-key-ai_log [data-testid="stChatMessage"] { width: fit-content; max-width: 84%; padding: 9px 14px !important;
      border-radius: 20px; margin: 2px 0; line-height: 1.45; font-size: 14.5px; background: transparent; }
    .st-key-ai_log [data-testid="stChatMessage"] > div:first-child { display: none !important; }   /* no avatars */
    .st-key-ai_log [data-testid="stChatMessage"] p { margin: 0 0 6px; }
    .st-key-ai_log [data-testid="stChatMessage"] p:last-child { margin-bottom: 0; }
    .st-key-ai_log [data-testid="stChatMessage"]:has(.u-msg) { margin-left: auto; background: #0b57d0;
      border-bottom-right-radius: 6px; }
    .st-key-ai_log [data-testid="stChatMessage"]:has(.u-msg) * { color: #fff !important; }
    .st-key-ai_log [data-testid="stChatMessage"]:not(:has(.u-msg)) { background: #2d3038; border-bottom-left-radius: 6px; }
    .st-key-ai_log [data-testid="stChatMessage"] table { font-size: 12.5px; }
    .u-msg { display: none; }
    .ai-empty { text-align: center; color: #9aa0a6; padding: 34px 16px 10px; font-size: 13.5px; }
    .ai-empty .big { font-size: 34px; display: block; margin-bottom: 6px; }
    .ai-empty b { color: #e8eaed; font-size: 15px; }
    /* suggestion chips */
    .st-key-ai_hints { flex-direction: row !important; flex-wrap: wrap; gap: 6px !important; padding: 4px 12px 6px; }
    .st-key-ai_hints > div { width: auto !important; flex: 0 0 auto !important; }
    .st-key-ai_hints button { border-radius: 999px !important; font-size: 12.5px !important; padding: 2px 12px !important;
      min-height: 30px !important; background: #23324d !important; color: #c2d7ff !important; border: 1px solid #3b5584 !important; }
    /* composer */
    .st-key-ai_compose { padding: 6px 10px 10px; border-top: 1px solid #2d3038; }
    .st-key-ai_compose [data-testid="stChatInput"] { border-radius: 999px !important; }
    .st-key-ai_foot p { font-size: 11px; color: #80868b; text-align: center; margin: 0; padding: 0 0 8px; }
    </style>""", unsafe_allow_html=True)
    _token = ""
    try:
        _token = (st.secrets.get("NRP_LLM_TOKEN", "") or "").strip()
    except Exception:
        _token = ""
    HINTS = {"Latest jobs report": "What did the latest jobs report show?",
             "Inflation now": "What is inflation over the last 12 months, overall and core?",
             "GDP growth": "How fast did GDP grow last quarter, and which industries drove it?",
             "Yield curve": "Is the yield curve inverted right now?",
             "National debt": "How fast is the national debt growing?"}
    with st.container(key="ai_fab"):
        with st.popover("💬 Ask AI"):
            with st.container(key="ai_head"):
                st.markdown(f'<p class="ai-title">Economy dashboard assistant</p>'
                            '<p class="ai-sub">Jobs, inflation, GDP, rates and debt · Esc to close</p>', unsafe_allow_html=True)
            if not _token:
                st.info("The chat is not set up yet: add NRP_LLM_TOKEN to the app's secrets.")
            else:
                @st.cache_data(ttl=3600, show_spinner="Checking which NRP models are working…")
                def _models(tk: str) -> list[str]:
                    return assistant.list_models(tk)
                try:
                    models = _models(_token)
                except Exception as exc:
                    models = []
                    st.error(f"Could not reach the NRP models ({type(exc).__name__}).")
                if models:
                    st.session_state.setdefault("chat", [])
                    pref = next((m for want in ("gemma4-12b", "gemma4-small", "gemma-small", "gemma", "gpt-oss")
                                 for m in models if m == want), models[0])
                    with st.container(key="ai_tools"):
                        c1, c2 = st.columns([3, 1.2], vertical_alignment="center", gap="small")
                        model = c1.selectbox("Model", models, index=models.index(pref), key="nrp_model",
                                             label_visibility="collapsed", help="NRP-hosted models running now")
                        if c2.button("✎ New chat", key="chat_clear", width="stretch"):
                            st.session_state["chat"] = []
                    try:
                        log = st.container(height=290, key="ai_log", autoscroll=True)
                    except TypeError:
                        log = st.container(height=290, key="ai_log")
                    if not st.session_state["chat"]:
                        log.markdown('<div class="ai-empty"><span class="big">💬</span><b>Hi! Ask me about the '
                                     'economy data.</b><br>Jobs, unemployment, wages, inflation, GDP, jobless claims, '
                                     'interest rates and the national debt.<br><br><small>Answers come from '
                                     'NRP-hosted models and can be wrong.</small></div>', unsafe_allow_html=True)
                    for m in st.session_state["chat"]:
                        log.chat_message(m["role"]).markdown(
                            ('<span class="u-msg"></span>' + _html.escape(m["content"])) if m["role"] == "user"
                            else m["content"], unsafe_allow_html=m["role"] == "user")
                    pending = None
                    if not st.session_state["chat"]:
                        with st.container(key="ai_hints", horizontal=True):
                            for i, h in enumerate(HINTS):
                                if st.button(h, key=f"hint_{i}"):
                                    pending = HINTS[h]
                    with st.container(key="ai_compose"):
                        q = st.chat_input("Message", key="chat_q") or pending
                    if q:
                        st.session_state["chat"].append({"role": "user", "content": q})
                        log.chat_message("user").markdown('<span class="u-msg"></span>' + _html.escape(q),
                                                          unsafe_allow_html=True)
                        ctx = assistant.context()
                        msgs = [{"role": "system", "content": assistant.SYSTEM + "\n\nDATA\n" + ctx}] + \
                               st.session_state["chat"][-10:]
                        with log.chat_message("assistant"):
                            try:
                                answer = st.write_stream(assistant.stream_chat(_token, model, msgs))
                            except Exception as exc:
                                answer = f"The model did not answer ({type(exc).__name__}). Try again or pick another model."
                                st.error(answer)
                        st.session_state["chat"].append({"role": "assistant", "content": str(answer)})


# ---------------------------------------------------------------------------
# Affordability: housing and everyday costs measured against incomes and wages
# ---------------------------------------------------------------------------
with tab_afford:
    aq = load(config.PROCESSED_DIR / "affordability_quarterly.csv")
    am = load(config.PROCESSED_DIR / "affordability_monthly.csv")
    st.subheader("Can a typical family afford a typical home?")
    src = load(config.PROCESSED_DIR / "affordability_sources.csv")
    _hq = aq["quarter"].iloc[-1] if aq is not None and not aq.empty else "n/a"
    _mm = (pd.to_datetime(am["date"]).max().strftime("%B %Y") if am is not None and not am.empty else "n/a")
    _checked = max((v.get("updated_at", "") for v in meta.values() if isinstance(v, dict)), default="")
    st.warning(f"**Not real-time.** Every number on this tab comes from official releases that come out weeks "
               f"or months after the period they describe. **Housing figures are valid through {_hq}** "
               f"(income for the latest quarters is estimated until Census publishes it). **Everyday-cost "
               f"and wage comparisons are valid through {_mm}.** The table below lists each source, the latest "
               f"period it covers and when it is usually published."
               + (f" This dashboard last checked for new data on {_checked}." if _checked else ""))
    if src is not None and not src.empty:
        st.dataframe(src.rename(columns={"measure": "Measure", "source": "Source", "frequency": "How often",
                                         "latest_period": "Latest period covered", "published": "Usually published"}),
                     hide_index=True, width="stretch")
    st.info("**About these numbers.** They are national, computed here from public data: the median price of "
            "houses sold (Census/HUD, quarterly), Freddie Mac's average 30-year fixed mortgage rate, and median "
            "family income (Census). The payment is principal and interest with 20% down; property taxes, "
            "insurance and mortgage insurance are left out, so real costs are higher. **Delay:** Census publishes "
            "median income once a year, about nine months after the year ends, so the most recent quarters carry "
            "income forward with the growth in average hourly earnings (BLS) and are marked as estimates; "
            "they are revised when Census releases the next year. Home prices are quarterly and are also revised. "
            "Local affordability can differ a lot from the national figure.")
    if aq is None or aq.empty:
        st.info("Affordability data fills in after the next data run.")
    else:
        aq = aq.copy()
        aq["date"] = pd.PeriodIndex(aq["quarter"], freq="Q").start_time
        last = aq.iloc[-1]
        est = bool(last["income_estimated"])
        c1, c2, c3, c4 = st.columns(4)
        c1.metric(f"Affordability index, {last['quarter']}", f"{last['affordability_index']:.0f}",
                  "estimate" if est else "published income", delta_color="off",
                  help="100 means a median-income family can just afford the mortgage payment on the median-priced "
                       "home while spending 25% of income on it. Higher is more affordable.")
        c2.metric("Payment as a share of income", f"{last['payment_share_pct']:.1f}%",
                  f"${last['monthly_payment']:,.0f} a month", delta_color="off")
        c3.metric("Home price to income", f"{last['price_to_income']:.1f}×",
                  f"${last['median_home_price']:,.0f} median price", delta_color="off")
        c4.metric("30-year mortgage rate", f"{last['mortgage_rate_pct']:.2f}%", "quarterly average",
                  delta_color="off")
        st.markdown(f"**Housing affordability index** (100 = just affordable; higher is better), 1971 to {last['quarter']}")
        d3.line_chart(aq["date"], [{"label": "Affordability index", "color": BLUE,
                                    "values": aq["affordability_index"]}],
                      y_label="Index", fmt=".0f", ref_line={"value": 100, "label": "Just affordable (100)"},
                      date_format="%Y")
        a, b = st.columns(2)
        with a:
            st.markdown("**Mortgage payment as a share of median family income**")
            st.caption("Lower is more affordable. Many lenders and HUD treat 25% to 30% as the comfortable limit.")
            d3.line_chart(aq["date"], [{"label": "Payment share", "color": ORANGE, "values": aq["payment_share_pct"]}],
                          y_label="Percent", fmt=".1f", suffix="%", ref_line={"value": 25, "label": "25% of income"},
                          date_format="%Y", height=280)
        with b:
            st.markdown("**Median home price to median family income**")
            st.caption("How many years of income the median home costs. Lower is more affordable.")
            d3.line_chart(aq["date"], [{"label": "Price to income", "color": PURPLE, "values": aq["price_to_income"]}],
                          y_label="Years of income", fmt=".1f", date_format="%Y", height=280)
        if aq["income_estimated"].any():
            first_est = aq[aq["income_estimated"]]["quarter"].iloc[0]
            st.caption(f"Quarters from {first_est} on use estimated income (published income grown with hourly "
                       "earnings) until Census releases the next annual figure.")
    if am is not None and not am.empty:
        am = am.copy()
        am["date"] = pd.to_datetime(am["date"])
        rec = am[am["date"] >= am["date"].max() - pd.DateOffset(years=10)]
        st.subheader(f"Everyday costs compared with wages, through {am['date'].max():%B %Y}")
        st.caption("Year-over-year price change (BLS consumer price index) next to the year-over-year change in "
                   "average hourly earnings of production and nonsupervisory workers (BLS). When a price line is "
                   "above the wage line, that cost is taking a bigger bite of pay. Last 10 years shown.")
        st.markdown("**Rent and wages**")
        d3.line_chart(rec["date"], [{"label": "Wages", "color": BLUE, "values": rec["hourly_earnings_yoy"]},
                                    {"label": "Rent", "color": ORANGE, "values": rec.get("cpi_rent_yoy")}],
                      y_label="Change from a year earlier (%)", fmt=".1f", suffix="%", height=300)
        palette = {"cpi_food_home_yoy": ("Groceries", GOLD), "cpi_electricity_yoy": ("Electricity", PURPLE),
                   "cpi_car_insurance_yoy": ("Car insurance", MAGENTA), "cpi_gasoline_yoy": ("Gasoline", ORANGE)}
        series = [{"label": "Wages", "color": BLUE, "values": rec["hourly_earnings_yoy"]}] + [
            {"label": lab, "color": col, "values": rec[k], "dashed": k == "cpi_gasoline_yoy"}
            for k, (lab, col) in palette.items() if k in rec]
        st.markdown("**Groceries, electricity, car insurance and gasoline compared with wages**")
        st.caption("Gasoline (dashed) swings far more than the others.")
        d3.line_chart(rec["date"], series, y_label="Change from a year earlier (%)", fmt=".1f", suffix="%", height=320)
        lr = am.iloc[-1]
        rows = [("Wages (avg. hourly earnings)", lr["hourly_earnings_yoy"])] + [
            (lab, lr[k]) for k, (lab, _c) in {**{"cpi_rent_yoy": ("Rent", None)}, **palette}.items() if k in am]
        st.dataframe(pd.DataFrame(rows, columns=[f"Over the year to {lr['date']:%b %Y}", "Change (%)"]).round(1),
                     hide_index=True)

# ---------------------------------------------------------------------------
# Presidential terms: GDP growth, inflation, unemployment, debt and interest rates in each term
# ---------------------------------------------------------------------------
with tab_pres:
    st.subheader("The economy by presidential term")
    st.caption("One row per four-year term; when a president left office mid-term, the rest of that term is the "
               "successor's. These figures describe each period; the business cycle, Congress, the Federal Reserve "
               "and world events all shape them, so they do not credit or blame anyone. Notes on every measure are "
               "at the bottom of this tab.")
    pres = load(config.PROCESSED_DIR / "presidential_terms.csv")
    if pres is None or pres.empty:
        st.info("The presidential-terms history fills in after the next data run.")
    else:
        pres = pres.copy()
        pres["label"] = pres["president"] + " (" + pres["term"] + ")"
        _short_term = {"1st term": "1st", "2nd term": "2nd", "Term": "", "Full term": "full term",
                       "Term (to Nov 1963)": "to Nov 1963", "Rest of Kennedy term": "rest of JFK term",
                       "2nd term (to Aug 1974)": "2nd, to Aug 1974", "Rest of Nixon term": "rest of Nixon term",
                       "2nd term (in progress)": "2nd, so far"}
        _short_name = {"George H. W. Bush": "G.H.W. Bush", "George W. Bush": "G.W. Bush",
                       "Lyndon B. Johnson": "Johnson", "John F. Kennedy": "Kennedy"}

        def _short(r):
            n = _short_name.get(r["president"], r["president"].split()[-1])
            t = _short_term.get(r["term"], r["term"])
            return f"{n} {t}".strip()
        pres["short"] = pres.apply(_short, axis=1)

        # Search by president: pick one to see every measure of each of their terms in a pop-up
        import president_view as pv
        if os.environ.get("BUILDING_STATIC_SITE"):
            st.html(pv.static_html(pres))
        else:
            @st.dialog("The economy under one president", width="large")
            def _president_dialog(name):
                rows = pres[pres["president"] == name]
                st.markdown(f"### {name}")
                st.caption(" · ".join(f"{t['term']} ({t['first_quarter']} to {t['last_quarter']})"
                                      for _, t in rows.iterrows()))
                for tab, (label, _items) in zip(st.tabs([g for g, _ in pv.GROUPS]), pv.GROUPS):
                    with tab:
                        tr = pv.table_rows(pres, name, label)
                        if tr:
                            st.dataframe(pd.DataFrame(tr), hide_index=True, width="stretch")
                        else:
                            st.caption("No data on these measures for these years (several series start later).")
                st.caption(pv.NOTE)

            _pick = st.selectbox("Search by president", pv.presidents(pres), index=None,
                                 placeholder="Type a name, e.g. Reagan, and pick it to see all their numbers",
                                 key="pres_pick", on_change=lambda: st.session_state.update(_pres_open=True))
            if _pick and st.session_state.pop("_pres_open", False):
                _president_dialog(_pick)

        def _has(c):
            return c in pres and pres[c].notna().any()

        # 1) Every key number at a glance
        st.markdown("#### Scorecard: all key numbers at a glance")
        st.caption("Each column is colored on its own scale: 🟦 blue leans toward the better end for that measure, "
                   "🟧 orange toward the worse end. Interest-rate columns stay uncolored because neither direction is "
                   "simply better. A dash means no data for that period. The bar charts below show each measure term by term, in time order.")
        sc = [("annualized_growth_pct", "GDP growth per year", ".1f", "%", "high", False),
              ("inflation_annualized_pct", "Inflation per year", ".1f", "%", "low", False),
              ("debt_added_t", "Debt added ($ trillions)", ".2f", "", "low", False),
              ("debt_gdp_change_pts", "Debt / GDP change (pts)", ".1f", "", "low", True),
              ("jobs_added_m", "Jobs added (millions)", ".2f", "", "high", True),
              ("jobs_per_month_k", "Jobs added per month (thousands)", ".0f", "", "high", True),
              ("unemployment_avg_pct", "Average unemployment", ".1f", "%", "low", False),
              ("unemployment_change_pts", "Unemployment change (pts)", ".1f", "", "low", True),
              ("afford_index_change", "Housing index change (pts)", ".1f", "", "high", True),
              ("wages_change_pct", "Hourly wages change", ".1f", "%", "high", True),
              ("fed_funds_avg_pct", "Average fed funds rate", ".2f", "%", None, False),
              ("mortgage_30y_avg_pct", "Average 30-yr mortgage", ".2f", "%", None, False)]
        d3.scorecard(pres["short"], [{"label": lab, "values": pres[c].tolist(), "fmt": f, "suffix": suf,
                                      "better": b, "signed": sg}
                                     for c, lab, f, suf, b, sg in sc if c in pres], row_height=25)

        RH = 19  # compact rows for the ranked charts

        def _chart(col, c, title, note=None, **kw):
            with col:
                st.markdown(f"**{title}**")
                if note:
                    st.caption(note)
                dd = pres.dropna(subset=[c])
                d3.hbar_chart(dd["short"], dd[c], row_height=RH, **kw)

        # 2) Growth and prices
        st.markdown("#### Growth and prices")
        a, b = st.columns(2)
        _chart(a, "annualized_growth_pct", "Real GDP growth per year (%)", "Higher is better.",
               x_label="Percent per year", suffix="%")
        if _has("inflation_annualized_pct"):
            _chart(b, "inflation_annualized_pct", "Inflation per year (%)", "Lower is better.",
                   x_label="Percent per year", suffix="%")

        # 3) Debt
        if _has("debt_added_t"):
            st.markdown("#### Federal debt")
            a, b = st.columns(2)
            _chart(a, "debt_added_t", "Debt added ($ trillions, not inflation-adjusted)",
                   "🟧 Debt rose. 🟦 Debt fell.", x_label="Trillions of dollars", fmt=".2f",
                   up_color=ORANGE, down_color=BLUE)
            if _has("debt_gdp_change_pts"):
                _chart(b, "debt_gdp_change_pts", "Change in debt as a share of GDP (points)",
                       "🟦 Below zero is better: the economy outgrew the debt.", x_label="Percentage points",
                       fmt=".1f", up_color=ORANGE, down_color=BLUE)

        # 4) Jobs and interest rates
        if _has("unemployment_avg_pct") or _has("fed_funds_avg_pct") or _has("jobs_added_m"):
            st.markdown("#### Jobs and interest rates")
            if _has("jobs_added_m"):
                st.caption("New jobs: change in total nonfarm payroll jobs from the month before each term to its "
                           "last month (latest month published for the term in progress). Source: U.S. Bureau of "
                           "Labor Statistics, Current Employment Statistics (seasonally adjusted), via FRED series "
                           "PAYEMS. Jobs per month divides by the months counted, so short and long terms compare "
                           "fairly. Job counts also reflect the business cycle, the Federal Reserve and world events, "
                           "not just the president.")
                a, b = st.columns(2)
                _chart(a, "jobs_added_m", "New jobs added over the term (millions)",
                       "🟦 Jobs added. 🟧 Jobs lost.", x_label="Millions of jobs", fmt=".2f",
                       up_color=BLUE, down_color=ORANGE)
                _chart(b, "jobs_per_month_k", "New jobs per month in office (thousands)",
                       "🟦 Jobs added. 🟧 Jobs lost.", x_label="Thousands of jobs per month", fmt=".0f",
                       up_color=BLUE, down_color=ORANGE)
            a, b = st.columns(2)
            if _has("unemployment_avg_pct"):
                _chart(a, "unemployment_avg_pct", "Average unemployment rate (%)", "Lower is better.",
                       x_label="Percent", suffix="%", fmt=".1f")
            if _has("unemployment_change_pts"):
                _chart(b, "unemployment_change_pts", "Change in unemployment over the term (points)",
                       "🟦 Below zero is better: unemployment fell.", x_label="Percentage points", fmt=".1f",
                       up_color=ORANGE, down_color=BLUE)
            a, b = st.columns(2)
            if _has("fed_funds_avg_pct"):
                _chart(a, "fed_funds_avg_pct", "Average federal funds rate (%)", "Averaged over months in office.",
                       x_label="Percent", suffix="%", fmt=".2f")
            if _has("mortgage_30y_avg_pct"):
                _chart(b, "mortgage_30y_avg_pct", "Average 30-year mortgage rate (%)", "Freddie Mac, from 1971.",
                       x_label="Percent", suffix="%", fmt=".2f")

        # 5) Housing affordability
        if _has("afford_index_change"):
            st.markdown("#### Housing affordability (from 1971)")
            st.caption("Index: 100 means a median-income family can just afford the median home's mortgage payment "
                       "on 25% of income; higher is more affordable. Terms ending in the latest quarters use "
                       "estimated income.")
            a, b, c = st.columns(3)
            _chart(a, "afford_index_change", "Change over the term (index points)",
                   "🟦 Above zero: more affordable.", x_label="Index points", fmt=".1f",
                   up_color=BLUE, down_color=ORANGE)
            _chart(b, "afford_index_end", "Index at end of term", "Higher is better.", x_label="Index", fmt=".0f")
            if _has("payment_share_end_pct"):
                _chart(c, "payment_share_end_pct", "Payment share of income at end (%)", "Lower is better.",
                       x_label="Percent", suffix="%", fmt=".1f")

        # 6) Everyday costs
        _items = [("cpi_rent", "Rent"), ("cpi_food_home", "Groceries"), ("cpi_gasoline", "Gasoline"),
                  ("cpi_electricity", "Electricity"), ("cpi_car_insurance", "Car insurance")]
        _cols = [(f"{k}_afford_pct", n) for k, n in _items if f"{k}_afford_pct" in pres]
        if _cols:
            ev = pres.dropna(subset=[c for c, _ in _cols], how="all")
            if len(ev):
                st.markdown("#### Everyday costs: how much more an hour of pay bought by the end of the term")
                st.caption("Wage growth compared with each item's price growth, from the month before the term to "
                           "its last month (latest month for the term in progress). +10% means an hour of pay "
                           "bought 10% more of it. 🟦 Wages outpaced the price. 🟧 The price outpaced wages. A dash: "
                           "data starts later (wages 1965, rent 1981, car insurance 1987).")
                d3.scorecard(ev["short"], [{"label": n, "values": ev[c].tolist(), "fmt": ".1f", "suffix": "%",
                                            "better": "high", "signed": True, "center": 0} for c, n in _cols],
                             row_height=23)

        # 7) Full table and notes
        st.markdown("#### Every figure, by term")
        cols = {"president": "President", "term": "Term", "first_quarter": "From", "last_quarter": "To",
                "overall_growth_pct": "Real GDP growth, whole term (%)",
                "annualized_growth_pct": "Real GDP growth per year (%)", "growth_type": "Growth type",
                "industries_growing": "Industries adding to growth (of 22)",
                "inflation_overall_pct": "Inflation, whole term (%)",
                "inflation_annualized_pct": "Inflation per year (%)",
                "debt_start_t": "Debt at start ($T)", "debt_end_t": "Debt at end ($T)",
                "debt_added_t": "Debt added ($T)", "debt_increase_pct": "Debt increase (%)",
                "debt_added_per_year_t": "Debt added per year ($T)",
                "debt_gdp_start_pct": "Debt/GDP at start (%)", "debt_gdp_end_pct": "Debt/GDP at end (%)",
                "jobs_start_m": "Payroll jobs at start (millions)", "jobs_end_m": "Payroll jobs at end (millions)",
                "jobs_added_m": "Jobs added (millions)", "jobs_per_month_k": "Jobs added per month (thousands)",
                "jobs_change_pct": "Jobs change (%)", "jobs_from": "Jobs counted from", "jobs_to": "Jobs counted to",
                "unemployment_avg_pct": "Avg. unemployment (%)", "unemployment_start_pct": "Unemployment at start (%)",
                "unemployment_end_pct": "Unemployment at end (%)",
                "wages_change_pct": "Hourly wages change (%)",
                "cpi_rent_afford_pct": "Rent affordability change (%)", "cpi_food_home_afford_pct": "Grocery affordability change (%)",
                "cpi_gasoline_afford_pct": "Gasoline affordability change (%)", "cpi_electricity_afford_pct": "Electricity affordability change (%)",
                "cpi_car_insurance_afford_pct": "Car insurance affordability change (%)",
                "afford_index_start": "Affordability index at start", "afford_index_end": "Affordability index at end",
                "payment_share_start_pct": "Mortgage payment share at start (%)",
                "payment_share_end_pct": "Mortgage payment share at end (%)",
                "fed_funds_avg_pct": "Avg. fed funds rate (%)", "treasury_10y_avg_pct": "Avg. 10-year yield (%)",
                "mortgage_30y_avg_pct": "Avg. 30-year mortgage (%)",
                "type_basis": "Growth type based on", "debt_basis": "Debt based on"}
        view = pres[[c for c in cols if c in pres]].rename(columns=cols)
        st.dataframe(view, hide_index=True, key="t_presidents")
        st.markdown("**How each figure is measured**")
        st.caption("Each four-year term is its own row; when a president left office mid-term, the rest of that term "
                   "is the successor's. Real GDP growth compares real GDP (chained dollars, BEA) in a term's last "
                   "quarter with the quarter before its first, so a quarter counts for whoever was in office most of "
                   "it. Inflation does the same with consumer prices (CPI-U, BLS via FRED) by month. Growth type adds "
                   "up each of 22 industries' contributions over the term and applies this dashboard's broad / mixed "
                   "/ narrow rule; BEA's industry detail starts in 1998 (quarterly from 2005), so earlier terms show "
                   "'Not available'. The economy also depends on the business cycle, Congress, the Federal Reserve "
                   "and world events, so these figures describe each period rather than credit or blame anyone. "
                   "Debt added is total public debt (nominal dollars, not adjusted for inflation) at the end of a "
                   "term minus at its start: Treasury's daily figures from April 1993, FRED's quarterly totals from "
                   "1966, and Treasury's fiscal-year totals before that (approximate, since fiscal years then ended "
                   "June 30). Debt as a share of GDP is FRED's quarterly ratio, from 1966. Interest rates are "
                   "averages over the months each president held office: the effective federal funds rate (from "
                   "July 1954), the 10-year Treasury yield (from April 1953) and the 30-year fixed mortgage rate "
                   "(Freddie Mac, from 1971); a term that starts before a series does is averaged over the months "
                   "that are covered. Unemployment is the BLS rate (from 1948), averaged over the months in office. "
                   "Jobs added is total nonfarm payroll employment (BLS Current Employment Statistics, seasonally "
                   "adjusted, FRED PAYEMS) in a term's last month minus the month before it began, by the same "
                   "month rule as inflation.")
