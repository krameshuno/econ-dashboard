"""Real GDP growth in each presidential term, and whether that growth was broad, mixed or narrow.

Each four-year term is shown on its own, so a president with two terms has two rows. When a
president left office mid-term, the rest of that term belongs to the successor. A quarter
counts toward whoever was in office for most of it; a calendar year likewise, for the annual
industry data.

Inflation compares consumer prices (CPI-U, seasonally adjusted) in a term's last month with the
month before its first; a month counts toward whoever was in office for most of it.

Debt added is total public debt (nominal dollars) at the end of a term minus at its start. It
uses the most precise source each term allows: Treasury's daily Debt to the Penny (from April
1993, on the start and end dates themselves), FRED's quarterly total (from 1966, at the ends of
the quarters around the term), or Treasury's fiscal-year totals (earlier; fiscal years ended
June 30 until 1976, so those terms are approximate). Debt as a share of GDP uses FRED's
quarterly ratio (from 1966).

Interest rates are simple averages over the months a president held office: the effective
federal funds rate (FRED FEDFUNDS, from July 1954), the 10-year Treasury yield (GS10, from April
1953) and the 30-year fixed mortgage rate (Freddie Mac via FRED, weekly from 1971, averaged by
month). A term that starts before a series begins is averaged only over the months covered, and
the coverage is recorded.

Unemployment (BLS, via FRED UNRATE, monthly from 1948) is averaged over the months in office, and
also given for the month before the term began and the term's last month.

Jobs added is total nonfarm payroll employment (BLS Current Employment Statistics, seasonally
adjusted, via FRED PAYEMS, monthly from 1939) in a term's last month minus the month before its
first; a month counts toward whoever was in office for most of it, the same rule as inflation. For
the term in progress it runs to the latest month BLS has published. Jobs per month divides by the
months counted, so short and long terms compare fairly.

Overall growth compares real GDP (chained dollars) in a term's last quarter with the quarter
before its first. Growth type uses the dashboard's own broad / mixed / narrow rule
(insights.classify_breadth) on the industry contributions added up over the term: quarterly
detail where BEA publishes it (2005 on), annual detail for 1998 to 2004, and none earlier.
"""

from __future__ import annotations

import pandas as pd

import config

TERMS = [  # president, term label, start, end (end is the day the next term or successor began)
    ("Harry S. Truman", "2nd term", "1949-01-20", "1953-01-20"),
    ("Dwight D. Eisenhower", "1st term", "1953-01-20", "1957-01-20"),
    ("Dwight D. Eisenhower", "2nd term", "1957-01-20", "1961-01-20"),
    ("John F. Kennedy", "Term (to Nov 1963)", "1961-01-20", "1963-11-22"),
    ("Lyndon B. Johnson", "Rest of Kennedy term", "1963-11-22", "1965-01-20"),
    ("Lyndon B. Johnson", "Full term", "1965-01-20", "1969-01-20"),
    ("Richard Nixon", "1st term", "1969-01-20", "1973-01-20"),
    ("Richard Nixon", "2nd term (to Aug 1974)", "1973-01-20", "1974-08-09"),
    ("Gerald Ford", "Rest of Nixon term", "1974-08-09", "1977-01-20"),
    ("Jimmy Carter", "Term", "1977-01-20", "1981-01-20"),
    ("Ronald Reagan", "1st term", "1981-01-20", "1985-01-20"),
    ("Ronald Reagan", "2nd term", "1985-01-20", "1989-01-20"),
    ("George H. W. Bush", "Term", "1989-01-20", "1993-01-20"),
    ("Bill Clinton", "1st term", "1993-01-20", "1997-01-20"),
    ("Bill Clinton", "2nd term", "1997-01-20", "2001-01-20"),
    ("George W. Bush", "1st term", "2001-01-20", "2005-01-20"),
    ("George W. Bush", "2nd term", "2005-01-20", "2009-01-20"),
    ("Barack Obama", "1st term", "2009-01-20", "2013-01-20"),
    ("Barack Obama", "2nd term", "2013-01-20", "2017-01-20"),
    ("Donald Trump", "1st term", "2017-01-20", "2021-01-20"),
    ("Joe Biden", "Term", "2021-01-20", "2025-01-20"),
    ("Donald Trump", "2nd term (in progress)", "2025-01-20", "2029-01-20"),
]

LEVEL_FILE = config.RAW_DIR / "bea_gdp_level_hist.csv"
INDUSTRY_Q_FILE = config.RAW_DIR / "bea_industry_q_hist.csv"
INDUSTRY_A_FILE = config.RAW_DIR / "bea_industry_a_hist.csv"
CPI_FILE = config.RAW_DIR / "cpi_hist.csv"
DEBT_Q_FILE = config.RAW_DIR / "debt_q_hist.csv"
RATES_FILE = config.RAW_DIR / "rates_hist.csv"


def _load_rates() -> dict:
    if not RATES_FILE.exists():
        return {}
    r = pd.read_csv(RATES_FILE, parse_dates=["date"])
    out = {}
    for key, g in r.groupby("key"):
        m = g.set_index("date")["value"].dropna().resample("MS").mean().dropna()
        out[key] = m
    return out


def _rates(months: list[str], rates: dict) -> dict:
    out = {}
    for key in ("fed_funds", "treasury_10y", "mortgage_30y"):
        s = rates.get(key)
        if s is None:
            continue
        vals = s.reindex(pd.to_datetime(months)).dropna()
        if len(vals) == 0:
            continue
        out[f"{key}_avg_pct"] = round(float(vals.mean()), 2)
        if len(vals) < len(months):
            out[f"{key}_months"] = f"{len(vals)} of {len(months)} months"
    return out
DEBT_A_FILE = config.RAW_DIR / "debt_a_hist.csv"


def _load_debt():
    daily = pd.read_csv(config.DEBT_RAW_FILE, parse_dates=["date"]).set_index("date")["total_m"] * 1e6 \
        if config.DEBT_RAW_FILE.exists() else pd.Series(dtype=float)
    q = pd.read_csv(DEBT_Q_FILE, parse_dates=["date"]).set_index("date")["value"] * 1e6 \
        if DEBT_Q_FILE.exists() else pd.Series(dtype=float)
    a = pd.read_csv(DEBT_A_FILE, parse_dates=["record_date"]).set_index("record_date")["debt_dollars"] \
        if DEBT_A_FILE.exists() else pd.Series(dtype=float)
    ratio = pd.Series(dtype=float)
    if config.DEBT_GDP_RAW_FILE.exists():
        r = pd.read_csv(config.DEBT_GDP_RAW_FILE, parse_dates=["date"])
        ratio = r[r["key"] == "debt_gdp_total"].set_index("date")["value"]
    return daily.dropna().sort_index(), q.dropna().sort_index(), a.dropna().sort_index(), ratio.sort_index()


def _at_or_before(series: pd.Series, when: pd.Timestamp):
    s = series[series.index <= when]
    return (s.index[-1], s.iloc[-1]) if len(s) else (None, None)


def _debt(start: str, end: str, qs: list[str], debt):
    """Debt at the start and end of a term, from the most precise source available."""
    daily, q, a, ratio = debt
    s, e = pd.Timestamp(start), min(pd.Timestamp(end), pd.Timestamp.now().normalize())
    q_start = (pd.Period(qs[0], freq="Q") - 1).start_time      # FRED dates a quarter by its first day
    q_end = pd.Period(qs[-1], freq="Q").start_time
    if len(daily) and daily.index[0] <= s:
        d0, v0 = _at_or_before(daily, s)
        d1, v1 = _at_or_before(daily, e)
        basis = "daily Treasury data"
    elif len(q) and q.index[0] <= q_start:
        d0, v0 = q_start, q.get(q_start)
        d1, v1 = _at_or_before(q, q_end)
        basis = "quarterly data (end of the quarter before the term to the end of its last quarter)"
    elif len(a) and a.index[0] <= s:
        d0, v0 = _at_or_before(a, s)
        d1, v1 = _at_or_before(a, e)
        basis = "fiscal-year totals (approximate)"
    else:
        return {}
    if v0 is None or v1 is None or d1 is None or d1 <= d0:
        return {}
    years = (d1 - d0).days / 365.25
    out = {"debt_start_t": round(v0 / 1e12, 3), "debt_end_t": round(v1 / 1e12, 3),
           "debt_added_t": round((v1 - v0) / 1e12, 3), "debt_increase_pct": round((v1 / v0 - 1) * 100, 1),
           "debt_added_per_year_t": round((v1 - v0) / 1e12 / years, 3) if years > 0 else None,
           "debt_from": d0.strftime("%Y-%m-%d"), "debt_to": d1.strftime("%Y-%m-%d"), "debt_basis": basis}
    if len(ratio) and ratio.index[0] <= q_start:
        r0, r1 = ratio.get(q_start), _at_or_before(ratio, q_end)[1]
        if r0 is not None and r1 is not None:
            out.update({"debt_gdp_start_pct": round(r0, 1), "debt_gdp_end_pct": round(r1, 1),
                        "debt_gdp_change_pts": round(r1 - r0, 1)})
    return out
OUT_FILE = config.PROCESSED_DIR / "presidential_terms.csv"


COST_ITEMS = ["cpi_rent", "cpi_food_home", "cpi_gasoline", "cpi_electricity", "cpi_car_insurance"]


def _owner_months(start: str, end: str) -> list[str]:
    s, e = pd.Timestamp(start), pd.Timestamp(end)
    out = []
    for p in pd.period_range(s.to_period("M"), (e - pd.Timedelta(days=1)).to_period("M"), freq="M"):
        m0, m1 = p.start_time, p.end_time.normalize() + pd.Timedelta(days=1)
        if (min(m1, e) - max(m0, s)).days > (m1 - m0).days / 2:
            out.append(p.strftime("%Y-%m-01"))
    return out


def _owner_quarters(start: str, end: str) -> list[str]:
    """Quarters in which this term covers more than half the days."""
    s, e = pd.Timestamp(start), pd.Timestamp(end)
    out = []
    for p in pd.period_range(s.to_period("Q"), (e - pd.Timedelta(days=1)).to_period("Q"), freq="Q"):
        q0, q1 = p.start_time, p.end_time.normalize() + pd.Timedelta(days=1)
        overlap = (min(q1, e) - max(q0, s)).days
        if overlap > (q1 - q0).days / 2:
            out.append(str(p))
    return out


def _owner_years(start: str, end: str) -> list[int]:
    s, e = pd.Timestamp(start), pd.Timestamp(end)
    out = []
    for y in range(s.year, e.year + 1):
        y0, y1 = pd.Timestamp(f"{y}-01-01"), pd.Timestamp(f"{y + 1}-01-01")
        if (min(y1, e) - max(y0, s)).days > 365 / 2:
            out.append(y)
    return out


def _breadth(groups: pd.DataFrame, periods: list[str]):
    """Add up each industry's contributions over the periods; apply the dashboard's rule."""
    import numpy as np
    from insights import classify_breadth
    sel = groups[groups["quarter"].astype(str).isin(periods)]
    if sel.empty:
        return None
    per = sel.groupby("industry")["contribution"].sum()
    total = per.sum()
    breadth = 100 * (per > 0).mean()
    top3 = 100 * per.nlargest(3).sum() / total if total >= 0.5 else np.nan
    status, _tone, reason = classify_breadth(breadth, top3, total)
    return {"growth_type": status.replace(" growth", "").replace("Economy shrinking", "Shrinking"),
            "industries_growing": int((per > 0).sum()), "industries": int(len(per)),
            "breadth_pct": round(breadth, 1), "top3_share_pct": None if np.isnan(top3) else round(top3, 1),
            "top_industries": ", ".join(per.nlargest(3).index), "type_reason": reason}


def build() -> pd.DataFrame | None:
    if not LEVEL_FILE.exists():
        print("presidents: no GDP history yet (run collect_bea_history.py).")
        return None
    from process import select_industry_groups
    level = pd.read_csv(LEVEL_FILE).set_index("quarter")["real_gdp_b"]
    gq = select_industry_groups(pd.read_csv(INDUSTRY_Q_FILE, dtype={"industry_code": str})) \
        if INDUSTRY_Q_FILE.exists() else pd.DataFrame(columns=["quarter", "industry", "contribution"])
    ga = select_industry_groups(pd.read_csv(INDUSTRY_A_FILE, dtype={"industry_code": str, "quarter": str})) \
        if INDUSTRY_A_FILE.exists() else pd.DataFrame(columns=["quarter", "industry", "contribution"])
    q_have, a_have = set(gq["quarter"].astype(str)), set(ga["quarter"].astype(str))
    cpi = pd.read_csv(CPI_FILE).set_index("date")["value"] if CPI_FILE.exists() else pd.Series(dtype=float)
    debt = _load_debt()
    aff_file = config.PROCESSED_DIR / "affordability_quarterly.csv"
    aff = pd.read_csv(aff_file).set_index("quarter") if aff_file.exists() else pd.DataFrame()
    rates = _load_rates()
    am_file = config.PROCESSED_DIR / "affordability_monthly.csv"
    am = pd.read_csv(am_file).set_index("date") if am_file.exists() else pd.DataFrame()
    rows = []
    for name, label, start, end in TERMS:
        qs = [q for q in _owner_quarters(start, end) if q in level.index]
        if not qs:
            continue
        before = str(pd.Period(qs[0], freq="Q") - 1)
        if before not in level.index:
            continue
        ratio = level[qs[-1]] / level[before]
        n = len(qs)
        row = {"president": name, "term": label, "start": start, "end": end,
               "first_quarter": qs[0], "last_quarter": qs[-1], "quarters": n,
               "in_progress": pd.Timestamp(end) > pd.Timestamp.now(),
               "overall_growth_pct": round((ratio - 1) * 100, 2),
               "annualized_growth_pct": round((ratio ** (4 / n) - 1) * 100, 2)}
        ms = [m for m in _owner_months(start, end) if m in cpi.index]
        prev = (pd.Timestamp(ms[0]) - pd.DateOffset(months=1)).strftime("%Y-%m-01") if ms else None
        if ms and prev in cpi.index:
            r = cpi[ms[-1]] / cpi[prev]
            row.update({"first_month": ms[0][:7], "last_month": ms[-1][:7], "months": len(ms),
                        "inflation_overall_pct": round((r - 1) * 100, 2),
                        "inflation_annualized_pct": round((r ** (12 / len(ms)) - 1) * 100, 2)})
        row.update(_debt(start, end, qs, debt))
        if len(aff):
            q0 = str(pd.Period(qs[0], freq="Q") - 1)
            if q0 in aff.index and qs[-1] in aff.index:
                a0, a1 = aff.loc[q0], aff.loc[qs[-1]]
                row.update({"afford_index_start": round(float(a0["affordability_index"]), 1),
                            "afford_index_end": round(float(a1["affordability_index"]), 1),
                            "afford_index_change": round(float(a1["affordability_index"] - a0["affordability_index"]), 1),
                            "payment_share_start_pct": round(float(a0["payment_share_pct"]), 1),
                            "payment_share_end_pct": round(float(a1["payment_share_pct"]), 1),
                            "afford_end_estimated": bool(a1["income_estimated"])})
        # Everyday-cost affordability: how much more (or less) of each item an hour of wages bought at the
        # end of the term than in the month before it began. Positive = wages outran that price.
        if len(am) and "hourly_earnings" in am:
            for item in COST_ITEMS:
                if item not in am:
                    continue
                ok = am[["hourly_earnings", item]].dropna()
                tm = [m for m in _owner_months(start, end) if m in ok.index]
                prev_m = (pd.Timestamp(tm[0]) - pd.DateOffset(months=1)).strftime("%Y-%m-%d") if tm else None
                if tm and prev_m in ok.index:
                    w = ok.at[tm[-1], "hourly_earnings"] / ok.at[prev_m, "hourly_earnings"]
                    pr = ok.at[tm[-1], item] / ok.at[prev_m, item]
                    row[f"{item}_afford_pct"] = round((w / pr - 1) * 100, 1)
                    row[f"{item}_price_pct"] = round((pr - 1) * 100, 1)
                    if "wages_change_pct" not in row:
                        row["wages_change_pct"] = round((w - 1) * 100, 1)
        so_far = [m for m in _owner_months(start, end)                # months so far for a term in progress
                  if pd.Timestamp(m) < pd.Timestamp.now().normalize().replace(day=1)]
        row.update(_rates(so_far, rates))
        pay = rates.get("payrolls")
        if pay is not None and so_far:
            got = [m for m in so_far if pd.Timestamp(m) in pay.index]
            base = pd.Timestamp(so_far[0]) - pd.DateOffset(months=1)
            if got and base in pay.index:
                j0, j1 = float(pay[base]), float(pay[pd.Timestamp(got[-1])])
                row.update({"jobs_start_m": round(j0 / 1000, 2), "jobs_end_m": round(j1 / 1000, 2),
                            "jobs_added_m": round((j1 - j0) / 1000, 2),
                            "jobs_per_month_k": round((j1 - j0) / len(got), 0),
                            "jobs_change_pct": round((j1 / j0 - 1) * 100, 1),
                            "jobs_from": base.strftime("%Y-%m"), "jobs_to": got[-1][:7], "jobs_months": len(got)})
        un = rates.get("unemployment")
        if un is not None and so_far:
            vals = un.reindex(pd.to_datetime(so_far)).dropna()
            before = un.get(pd.Timestamp(so_far[0]) - pd.DateOffset(months=1))
            if len(vals):
                row.update({"unemployment_avg_pct": round(float(vals.mean()), 2),
                            "unemployment_start_pct": None if before is None or pd.isna(before) else float(before),
                            "unemployment_end_pct": float(vals.iloc[-1])})
                if before is not None and not pd.isna(before):
                    row["unemployment_change_pts"] = round(float(vals.iloc[-1]) - float(before), 1)
        b, source = None, ""
        if all(q in q_have for q in qs):
            b, source = _breadth(gq, qs), "quarterly industry data"
        else:
            yrs = [str(y) for y in _owner_years(start, end)]
            got = [y for y in yrs if y in a_have]
            if got:
                b = _breadth(ga, got)
                source = ("annual industry data" if len(got) == len(yrs)
                          else f"annual industry data for {len(got)} of {len(yrs)} years ({got[0]}-{got[-1]})")
        row.update(b or {"growth_type": "Not available", "type_reason": "BEA industry detail starts in 1998"})
        row["type_basis"] = source or "none"
        rows.append(row)
    out = pd.DataFrame(rows)
    out.to_csv(OUT_FILE, index=False)
    print(f"presidents: {len(out)} terms written")
    return out


if __name__ == "__main__":
    build()
