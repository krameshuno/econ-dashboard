"""Real GDP growth in each presidential term, and whether that growth was broad, mixed or narrow.

Each four-year term is shown on its own, so a president with two terms has two rows. When a
president left office mid-term, the rest of that term belongs to the successor. A quarter
counts toward whoever was in office for most of it; a calendar year likewise, for the annual
industry data.

Inflation compares consumer prices (CPI-U, seasonally adjusted) in a term's last month with the
month before its first; a month counts toward whoever was in office for most of it.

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
OUT_FILE = config.PROCESSED_DIR / "presidential_terms.csv"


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
