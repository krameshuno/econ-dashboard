"""Clean the raw API data and compute the measures the dashboard shows.

Inputs  (data/raw):       bls_raw.csv, claims_raw.csv, rates_raw.csv, valuation_raw.csv,
                          bea_gdp_raw.csv, bea_industry_raw.csv, tech_raw.csv,
                          jolts_raw.csv, job_types_raw.csv
Outputs (data/processed): monthly.csv, claims_weekly.csv, rates_daily.csv,
                          buffett_quarterly.csv, buffett_estimate.csv,
                          gdp_quarterly.csv, gdp_contributions.csv,
                          tech_monthly.csv, tech_postings_daily.csv,
                          job_types_*.csv, jolts_industry_monthly.csv

Run:  python process.py
"""

from __future__ import annotations

import sys

import numpy as np
import pandas as pd

import config
from pipeline_utils import read_csv_or_none, write_csv_if_changed


# ---------------------------------------------------------------------------
# Monthly BLS measures
# ---------------------------------------------------------------------------
def yoy(series: pd.Series) -> pd.Series:
    """Percent change from the same month a year earlier. Gaps stay gaps."""
    return (series / series.shift(12) - 1) * 100


def build_monthly(raw: pd.DataFrame) -> pd.DataFrame:
    raw = raw.copy()
    raw["date"] = pd.to_datetime(raw["date"])
    wide = raw.pivot_table(index="date", columns="key", values="value", aggfunc="last")

    # Put every month on the index, so a missing month shows as a gap and
    # shift(12) always means "12 months earlier".
    full_range = pd.date_range(wide.index.min(), wide.index.max(), freq="MS")
    wide = wide.reindex(full_range)
    wide.index.name = "date"
    for key in config.BLS_SERIES:
        if key not in wide:
            wide[key] = np.nan

    out = wide[list(config.BLS_SERIES)].copy()
    out["payroll_change"] = out["nonfarm"].diff()
    out["payroll_change_3mo"] = out["payroll_change"].rolling(3, min_periods=3).mean()
    out["ahe_yoy"] = yoy(out["ahe"])
    for key in config.CPI_KEYS:
        out[f"{key}_yoy"] = yoy(out[key])
    for key in config.SECTOR_KEYS:
        out[f"{key}_yoy"] = yoy(out[key])
    out["real_wage_growth"] = out["ahe_yoy"] - out["cpi_yoy"]

    # Flag months BLS still marks as preliminary (the latest two payroll months).
    notes = raw[raw["key"] == "nonfarm"].set_index("date")["footnotes"].fillna("")
    out["nonfarm_preliminary"] = (
        notes.reindex(out.index).fillna("").str.contains("preliminary", case=False)
    )

    out = out.round(4).reset_index()
    out["date"] = out["date"].dt.strftime("%Y-%m-%d")
    return out


# ---------------------------------------------------------------------------
# Weekly claims
# ---------------------------------------------------------------------------
def build_claims(raw: pd.DataFrame) -> pd.DataFrame:
    """One row per week: initial and continuing claims, plus the 4-week average of initial claims."""
    raw = raw.copy()
    raw["date"] = pd.to_datetime(raw["date"])
    wide = raw.pivot_table(index="date", columns="key", values="value", aggfunc="last").sort_index()
    # Every week on the index, so a missing week stays a gap instead of being skipped.
    wide = wide.reindex(pd.date_range(wide.index.min(), wide.index.max(), freq="7D"))
    wide.index.name = "date"
    for key in config.CLAIMS_SERIES:
        if key not in wide:
            wide[key] = np.nan
    out = wide[list(config.CLAIMS_SERIES)].copy()
    # The 4-week average smooths holiday and weather swings in the weekly count.
    out["initial_claims_4wk"] = out["initial_claims"].rolling(4, min_periods=4).mean()
    out = out.round(1).reset_index()
    out.columns.name = None
    out["date"] = out["date"].dt.strftime("%Y-%m-%d")
    return out


# ---------------------------------------------------------------------------
# Tech jobs
# ---------------------------------------------------------------------------
def build_tech(raw: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Monthly tech table (JOLTS openings and hires, CES jobs, monthly averages of the
    Indeed postings indexes) and the daily Indeed postings indexes."""
    raw = raw.copy()
    raw["date"] = pd.to_datetime(raw["date"])
    wide = raw.pivot_table(index="date", columns="key", values="value", aggfunc="last").sort_index()
    for key in config.TECH_ALL_KEYS:
        if key not in wide:
            wide[key] = np.nan

    daily = wide[config.TECH_DAILY_KEYS].dropna(how="all").copy()
    monthly = wide[config.TECH_MONTHLY_KEYS].copy()
    monthly = monthly[monthly.index.day == 1].dropna(how="all")
    posted = daily.resample("MS").mean().add_suffix("_avg")
    out = monthly.join(posted, how="outer")
    if not out.empty:
        out = out.reindex(pd.date_range(out.index.min(), out.index.max(), freq="MS"))
    out.index.name = "date"
    # New jobs: the net change in employment from the month before (thousands).
    out["compsys_change"] = out["emp_compsys"].diff()
    out["compsys_change_3mo"] = out["compsys_change"].rolling(3, min_periods=3).mean()
    out["info_change"] = out["emp_info"].diff()
    out["compsys_yoy"] = yoy(out["emp_compsys"])
    out["softdev_postings_yoy"] = yoy(out["softdev_postings_avg"])
    out = out.round(3).reset_index()
    out.columns.name = None
    out["date"] = out["date"].dt.strftime("%Y-%m-%d")

    daily = daily.round(3).reset_index()
    daily.columns.name = None
    daily["date"] = daily["date"].dt.strftime("%Y-%m-%d")
    return out, daily


def build_job_types(raw: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Indeed postings for every job type: monthly averages with year-over-year change, and the
    latest week with its change from a year earlier and from Feb 2020. Tech types are flagged."""
    raw = raw.copy()
    raw["date"] = pd.to_datetime(raw["date"])
    wide = raw.pivot_table(index=["category", "date"], columns="variable", values="value",
                           aggfunc="last").reset_index()
    for col in ("total", "new"):
        if col not in wide:
            wide[col] = np.nan
    rows, latest = [], []
    for cat, g in wide.groupby("category"):
        g = g.set_index("date").sort_index()
        label = config.TECH_TYPES.get(cat, cat)
        m = g[["total", "new"]].resample("MS").mean()
        m = m.reindex(pd.date_range(m.index.min(), m.index.max(), freq="MS"))
        m["total_yoy"] = yoy(m["total"])
        m["new_yoy"] = yoy(m["new"])
        m["category"] = label
        m["is_tech"] = cat in config.TECH_TYPES
        rows.append(m)
        have = g.dropna(subset=["total"])
        if have.empty:
            continue
        when, last = have.index[-1], have.iloc[-1]
        ago = g.loc[:when - pd.Timedelta(days=364), "total"].dropna()
        new_ago = g.loc[:when - pd.Timedelta(days=364), "new"].dropna()
        latest.append({
            "category": label, "is_tech": cat in config.TECH_TYPES, "date": when.strftime("%Y-%m-%d"),
            "total": last["total"], "new": last["new"],
            "total_vs_year_ago_pct": (last["total"] / ago.iloc[-1] - 1) * 100 if len(ago) else np.nan,
            "new_vs_year_ago_pct": (last["new"] / new_ago.iloc[-1] - 1) * 100 if len(new_ago) else np.nan,
            "total_vs_feb2020_pct": last["total"] - 100,
        })
    monthly = pd.concat(rows).rename_axis("date").reset_index()
    monthly["date"] = monthly["date"].dt.strftime("%Y-%m-%d")
    monthly = monthly[["date", "category", "is_tech", "total", "new", "total_yoy", "new_yoy"]].round(3)
    latest = pd.DataFrame(latest).round(3).sort_values("total_vs_year_ago_pct", ascending=False)
    return monthly.reset_index(drop=True), latest.reset_index(drop=True)


def build_jolts(raw: pd.DataFrame) -> pd.DataFrame:
    """Job openings by industry (thousands), with the change from a year earlier."""
    raw = raw.copy()
    raw["date"] = pd.to_datetime(raw["date"])
    labels = {k: lbl for k, (_, lbl) in config.JOLTS_INDUSTRIES.items()}
    out = []
    for key, g in raw.dropna(subset=["value"]).groupby("key"):
        s = g.set_index("date")["value"].sort_index()
        s = s.reindex(pd.date_range(s.index.min(), s.index.max(), freq="MS"))
        out.append(pd.DataFrame({"date": s.index, "key": key, "industry": labels.get(key, key),
                                 "openings": s.values, "openings_yoy": yoy(s).values}))
    df = pd.concat(out, ignore_index=True)
    df["date"] = df["date"].dt.strftime("%Y-%m-%d")
    return df.round(3).sort_values(["key", "date"]).reset_index(drop=True)


# ---------------------------------------------------------------------------
# Daily interest rates
# ---------------------------------------------------------------------------
def build_rates(raw: pd.DataFrame) -> pd.DataFrame:
    """One row per Treasury trading day with the Fed's rates, yields, and curve spreads."""
    wide = raw.pivot_table(index="date", columns="key", values="value", aggfunc="last").sort_index()
    for key in config.RATE_SERIES:
        if key not in wide:
            wide[key] = np.nan
    out = wide[list(config.RATE_SERIES)].copy()
    out["yield_source"] = "FRED"
    # FRED posts Treasury yields a business day or more after Treasury does (longer around holidays).
    # Fill the days FRED has not posted yet from Treasury's own daily par yield curve, which is the
    # source of FRED's series; FRED's values replace these once they arrive.
    curve = read_csv_or_none(config.TREASURY_CURVE_RAW_FILE)
    if curve is not None and not curve.empty:
        cmap = {"1 Mo": "y1m", "3 Mo": "y3m", "6 Mo": "y6m", "1 Yr": "y1", "2 Yr": "y2", "5 Yr": "y5",
                "10 Yr": "y10", "20 Yr": "y20", "30 Yr": "y30"}
        c = curve.rename(columns=cmap).set_index("date")[[v for v in cmap.values() if v in curve.rename(columns=cmap)]]
        c = c.apply(pd.to_numeric, errors="coerce")
        last_fred = out[list(config.TREASURY_SERIES)].dropna(how="all").index.max()
        newer = c[c.index > last_fred] if isinstance(last_fred, str) else c
        if len(newer):
            out = out.reindex(out.index.union(newer.index))
            for col in newer.columns:
                out.loc[newer.index, col] = out.loc[newer.index, col].fillna(newer[col])
            out.loc[newer.index, "yield_source"] = "Treasury"
            for key in config.FED_SERIES:     # the Fed's rates carry forward to those days
                out[key] = out[key].ffill()
    # The target range is published for every calendar day; Treasury yields only for
    # trading days. Keep the trading days so weekends and bond-market holidays do not
    # break the yield lines.
    out = out[out[list(config.TREASURY_SERIES)].notna().any(axis=1)]
    out["spread_10y2y"] = out["y10"] - out["y2"]       # below zero = inverted curve
    out["spread_10y3m"] = out["y10"] - out["y3m"]
    out = out.round(3).reset_index()
    out.columns.name = None
    return out


# ---------------------------------------------------------------------------
# Buffett Indicator
# ---------------------------------------------------------------------------
def build_valuation(raw: pd.DataFrame):
    """Quarterly Buffett Indicator with its long-run trend, plus a current estimate.

    Ratio = market value of corporate equities / nominal GDP, in percent.
    Trend = exponential trend fitted to the whole history (a straight line in logs), the
    same way valuation trackers detrend the ratio; the deviation says how stretched today's
    reading is relative to the ratio's own rising path.
    """
    wide = raw.pivot_table(index="date", columns="key", values="value", aggfunc="last").sort_index()
    q = wide[["equities", "gdp_nominal"]].dropna().copy()
    q["equities_t"] = q["equities"] / 1e6          # $ millions -> $ trillions
    q["gdp_t"] = q["gdp_nominal"] / 1e3            # $ billions -> $ trillions
    q["buffett_pct"] = 100 * q["equities_t"] / q["gdp_t"]
    t = np.arange(len(q))
    slope, intercept = np.polyfit(t, np.log(q["buffett_pct"]), 1)
    q["trend_pct"] = np.exp(intercept + slope * t)
    resid = np.log(q["buffett_pct"]) - np.log(q["trend_pct"])
    q["vs_trend_pct"] = 100 * (q["buffett_pct"] / q["trend_pct"] - 1)
    q["trend_sd"] = resid / resid.std()           # standard deviations from trend
    q = q.reset_index()
    q["quarter"] = pd.PeriodIndex(q["date"], freq="Q").astype(str)
    out = q[["date", "quarter", "equities_t", "gdp_t", "buffett_pct", "trend_pct", "vs_trend_pct", "trend_sd"]].round(4)

    # Current estimate: move the latest quarter-end equity value by the S&P 500's change
    # since that quarter ended, and divide by the latest nominal GDP.
    est = pd.DataFrame()
    if "market_index" in wide:
        idx = wide["market_index"].dropna()
        last_eq = q.iloc[-1]
        q_end = pd.Timestamp(last_eq["date"]) + pd.offsets.QuarterEnd(0)
        at_end = idx[idx.index <= q_end.strftime("%Y-%m-%d")]
        if not at_end.empty and idx.index.max() > at_end.index.max():
            change = idx.iloc[-1] / at_end.iloc[-1] - 1
            gdp_all = wide["gdp_nominal"].dropna()
            gdp_latest_t = gdp_all.iloc[-1] / 1e3
            est_equities = last_eq["equities_t"] * (1 + change)
            n_hist = len(q)
            trend_now = float(np.exp(intercept + slope * (n_hist - 1)))
            ratio = 100 * est_equities / gdp_latest_t
            est = pd.DataFrame([{
                "as_of": idx.index.max(),
                "based_on_quarter": last_eq["quarter"],
                "index_change_pct": 100 * change,
                "equities_t": est_equities,
                "gdp_quarter": str(pd.Period(gdp_all.index[-1], freq="Q")),
                "gdp_t": gdp_latest_t,
                "buffett_pct": ratio,
                "vs_trend_pct": 100 * (ratio / trend_now - 1),
                "trend_sd": float(np.log(ratio / trend_now) / resid.std()),
                "percentile": 100 * float((q["buffett_pct"] < ratio).mean()),
            }]).round(4)
    return out, est


# ---------------------------------------------------------------------------
# Federal debt
# ---------------------------------------------------------------------------
def fiscal_year(ts: pd.Timestamp) -> int:
    """The federal fiscal year runs October 1 to September 30 and is named for its end."""
    return ts.year + 1 if ts.month >= 10 else ts.year


def _on_or_before(daily: pd.DataFrame, when: pd.Timestamp) -> pd.Series | None:
    rows = daily[daily["date"] <= when]
    return None if rows.empty else rows.iloc[-1]


def build_debt(raw: pd.DataFrame, ratios: pd.DataFrame | None = None, gdp_raw: pd.DataFrame | None = None):
    """Daily, monthly, and quarterly debt tables, plus a one-row summary of the latest pace.

    raw:     debt_raw.csv (whole millions of dollars)
    ratios:  debt_gdp_raw.csv (official quarterly debt-to-GDP, percent)
    gdp_raw: valuation_raw.csv, for nominal GDP behind today's debt-to-GDP estimate
    """
    d = raw.copy()
    d["date"] = pd.to_datetime(d["date"])
    d = d.sort_values("date").drop_duplicates("date", keep="last")
    daily = pd.DataFrame({"date": d["date"]})
    for src, col in (("total_m", "total_b"), ("public_m", "public_b"), ("intragov_m", "intragov_b")):
        daily[col] = (pd.to_numeric(d[src], errors="coerce") / 1e3).round(1)
    daily = daily.reset_index(drop=True)

    # Month by month: debt at the last business day of each month and the change from
    # the month before.
    me = daily.set_index("date").resample("MS").last().dropna(subset=["total_b"])
    monthly = pd.DataFrame({
        "date": me.index,
        "total_b": me["total_b"].values,
        "added_b": me["total_b"].diff().round(1).values,
        "public_b": me["public_b"].values,
        "public_added_b": me["public_b"].diff().round(1).values,
    })
    monthly["fiscal_year"] = [fiscal_year(t) for t in monthly["date"]]

    # Official debt-to-GDP (quarterly).
    quarterly = pd.DataFrame(columns=["date", "quarter", "debt_gdp_total", "debt_gdp_public"])
    if ratios is not None and not ratios.empty:
        wide = ratios.pivot_table(index="date", columns="key", values="value", aggfunc="last").sort_index()
        wide = wide.reindex(columns=list(config.DEBT_GDP_SERIES)).dropna(how="all")
        quarterly = pd.DataFrame({
            "date": wide.index,
            "quarter": pd.PeriodIndex(wide.index, freq="Q").astype(str),
            "debt_gdp_total": wide["debt_gdp_total"].round(2).values,
            "debt_gdp_public": wide["debt_gdp_public"].round(2).values,
        })

    # The latest day and how fast debt is being added.
    last = daily.iloc[-1]
    as_of = last["date"]

    def added_since(when):
        base = _on_or_before(daily, when)
        return (None, None) if base is None else (round(last["total_b"] - base["total_b"], 1), base["date"])

    prev_day = daily.iloc[-2] if len(daily) > 1 else None
    added_30d, _ = added_since(as_of - pd.Timedelta(days=30))
    added_12m, base_12m = added_since(as_of - pd.Timedelta(days=365))
    fy = fiscal_year(as_of)
    added_fytd, _ = added_since(pd.Timestamp(year=fy - 1, month=9, day=30))
    added_cytd, _ = added_since(pd.Timestamp(year=as_of.year - 1, month=12, day=31))
    per_day = None
    if added_12m is not None:
        days = (as_of - base_12m).days
        per_day = round(added_12m / days, 2) if days else None
    milestone = int(last["total_b"] // 1000)               # whole trillions passed
    crossed = daily.loc[daily["total_b"] >= milestone * 1000, "date"].min()
    summary = {
        "as_of": as_of.strftime("%Y-%m-%d"),
        "total_b": last["total_b"], "public_b": last["public_b"], "intragov_b": last["intragov_b"],
        "change_day_b": round(last["total_b"] - prev_day["total_b"], 1) if prev_day is not None else None,
        "prev_date": prev_day["date"].strftime("%Y-%m-%d") if prev_day is not None else None,
        "added_30d_b": added_30d,
        "added_12m_b": added_12m,
        "growth_12m_pct": (round(100 * added_12m / (last["total_b"] - added_12m), 2)
                           if added_12m is not None else None),
        "per_day_b": per_day,
        "days_per_trillion": round(1000 / per_day) if per_day and per_day > 0 else None,
        "fiscal_year": fy,
        "added_fytd_b": added_fytd,
        "added_cytd_b": added_cytd,
        "milestone_t": milestone,
        "milestone_date": crossed.strftime("%Y-%m-%d") if pd.notna(crossed) else None,
    }
    if not quarterly.empty:
        q_last = quarterly.dropna(subset=["debt_gdp_total"]).iloc[-1]
        summary.update({"official_quarter": q_last["quarter"],
                        "official_total_pct": q_last["debt_gdp_total"],
                        "official_public_pct": q_last["debt_gdp_public"]})
    if gdp_raw is not None and not gdp_raw.empty:
        gdp = gdp_raw[gdp_raw["key"] == "gdp_nominal"].dropna(subset=["value"]).sort_values("date")
        if not gdp.empty:
            gdp_b = float(gdp["value"].iloc[-1])            # $ billions, seasonally adjusted annual rate
            summary.update({
                "gdp_quarter": str(pd.Period(gdp["date"].iloc[-1], freq="Q")),
                "gdp_b": round(gdp_b, 1),
                "debt_gdp_est_pct": round(100 * last["total_b"] / gdp_b, 2),
                "public_gdp_est_pct": (round(100 * last["public_b"] / gdp_b, 2)
                                       if pd.notna(last["public_b"]) else None),
            })
    daily["date"] = daily["date"].dt.strftime("%Y-%m-%d")
    monthly["date"] = monthly["date"].dt.strftime("%Y-%m-%d")
    if not quarterly.empty:
        quarterly["date"] = pd.to_datetime(quarterly["date"]).dt.strftime("%Y-%m-%d")
    return daily, monthly, quarterly, pd.DataFrame([summary])


# ---------------------------------------------------------------------------
# Quarterly GDP measures
# ---------------------------------------------------------------------------
def select_industry_groups(raw: pd.DataFrame) -> pd.DataFrame:
    """Keep the 22 industry groups. Match by BEA code; fall back to the description."""
    raw = raw.copy()
    raw["industry_code"] = raw["industry_code"].astype(str)
    desc = raw["industry_description"].fillna("").str.strip().str.lower()

    picked = []
    fallback_used, missing = [], []
    for code, (label, prefix) in config.INDUSTRY_GROUPS.items():
        rows = raw[raw["industry_code"] == code]
        if rows.empty:
            matches = desc.str.startswith(prefix)
            if matches.any():
                # The group itself has the shortest description ("Federal", not
                # "Federal Reserve banks, ..."), so prefer the shortest match.
                best = desc[matches].str.len().idxmin()
                rows = raw[raw["industry_code"] == raw.loc[best, "industry_code"]]
                fallback_used.append(label)
            else:
                missing.append(label)
                continue
        picked.append(rows.assign(group_code=code, industry=label))

    if fallback_used:
        print(f"Note: matched by description instead of code: {fallback_used}")
    if missing:
        print(f"Warning: industry groups not found in BEA data: {missing}")
    if not picked:
        return pd.DataFrame(columns=["quarter", "industry_code", "industry", "contribution"])
    groups = pd.concat(picked, ignore_index=True)
    return (
        groups[["quarter", "group_code", "industry", "contribution"]]
        .rename(columns={"group_code": "industry_code"})
        .sort_values(["quarter", "contribution"], ascending=[True, False])
        .reset_index(drop=True)
    )


def build_gdp(gdp_raw: pd.DataFrame | None, industry_raw: pd.DataFrame | None):
    contributions = (
        select_industry_groups(industry_raw) if industry_raw is not None
        else pd.DataFrame(columns=["quarter", "industry_code", "industry", "contribution"])
    )

    summary_rows = []
    for quarter, grp in contributions.groupby("quarter"):
        values = grp["contribution"].dropna()
        total = values.sum()
        top3 = values.nlargest(3).sum()
        summary_rows.append({
            "quarter": quarter,
            "industries_reported": len(values),
            "industries_growing": int((values > 0).sum()),
            "breadth_pct": 100 * (values > 0).mean() if len(values) else np.nan,
            "industry_total": total,
            # Share of growth from the top three. Left blank when total growth is
            # below half a point: dividing by a number near zero gives meaningless
            # shares in the hundreds of percent.
            "top3_share_pct": 100 * top3 / total if total >= 0.5 else np.nan,
        })
    summary = pd.DataFrame(summary_rows, columns=[
        "quarter", "industries_reported", "industries_growing",
        "breadth_pct", "industry_total", "top3_share_pct",
    ])

    headline = gdp_raw if gdp_raw is not None else pd.DataFrame(columns=["quarter", "gdp_growth"])
    quarterly = headline.merge(summary, on="quarter", how="outer").sort_values("quarter")
    if not quarterly.empty:
        quarterly["date"] = pd.PeriodIndex(quarterly["quarter"], freq="Q").start_time.strftime("%Y-%m-%d")
    else:
        quarterly["date"] = []
    quarterly = quarterly[[
        "quarter", "date", "gdp_growth", "industries_reported", "industries_growing",
        "breadth_pct", "industry_total", "top3_share_pct",
    ]].round(4)
    return quarterly.reset_index(drop=True), contributions.round(4)


def main() -> int:
    bls_raw = read_csv_or_none(config.BLS_RAW_FILE, dtype={"footnotes": str})
    if bls_raw is None or bls_raw.empty:
        print("No BLS data yet. Run collect_bls.py first.")
        return 1

    monthly = build_monthly(bls_raw)
    changed = write_csv_if_changed(monthly, config.MONTHLY_FILE)
    print(f"monthly.csv: {'updated' if changed else 'unchanged'} "
          f"({monthly['date'].min()} to {monthly['date'].max()})")

    claims_raw = read_csv_or_none(config.CLAIMS_RAW_FILE)
    if claims_raw is not None and not claims_raw.empty:
        claims = build_claims(claims_raw)
        changed = write_csv_if_changed(claims, config.CLAIMS_FILE)
        print(f"claims_weekly.csv: {'updated' if changed else 'unchanged'} (through {claims['date'].max()})")

    rates_raw = read_csv_or_none(config.RATES_RAW_FILE)
    if rates_raw is not None and not rates_raw.empty:
        rates = build_rates(rates_raw)
        changed = write_csv_if_changed(rates, config.RATES_FILE)
        print(f"rates_daily.csv: {'updated' if changed else 'unchanged'} (through {rates['date'].max()})")

    tech_raw = read_csv_or_none(config.TECH_RAW_FILE)
    if tech_raw is not None and not tech_raw.empty:
        tech_m, tech_d = build_tech(tech_raw)
        write_csv_if_changed(tech_m, config.TECH_MONTHLY_FILE)
        write_csv_if_changed(tech_d, config.TECH_POSTINGS_FILE)
        print(f"tech files: monthly through {tech_m['date'].max()}, "
              f"postings through {tech_d['date'].max() if not tech_d.empty else 'n/a'}")
    types_raw = read_csv_or_none(config.JOB_TYPES_RAW_FILE)
    if types_raw is not None and not types_raw.empty:
        types_m, types_l = build_job_types(types_raw)
        write_csv_if_changed(types_m, config.JOB_TYPES_FILE)
        write_csv_if_changed(types_l, config.JOB_TYPES_LATEST_FILE)
        print(f"job types: {len(types_l)} types, latest week {types_l['date'].max()}")
    jolts_raw = read_csv_or_none(config.JOLTS_RAW_FILE)
    if jolts_raw is not None and not jolts_raw.empty:
        jolts = build_jolts(jolts_raw)
        write_csv_if_changed(jolts, config.JOLTS_FILE)
        print(f"jolts_industry_monthly.csv: {jolts['key'].nunique()} industries through {jolts['date'].max()}")

    val_raw = read_csv_or_none(config.VALUATION_RAW_FILE)
    if val_raw is not None and not val_raw.empty:
        val_q, val_est = build_valuation(val_raw)
        changed = write_csv_if_changed(val_q, config.VALUATION_FILE)
        print(f"buffett_quarterly.csv: {'updated' if changed else 'unchanged'} (through {val_q['quarter'].iloc[-1]})")
        if not val_est.empty:
            write_csv_if_changed(val_est, config.VALUATION_ESTIMATE_FILE)
            print(f"buffett_estimate.csv: {val_est['buffett_pct'].iloc[0]:.1f}% as of {val_est['as_of'].iloc[0]}")

    debt_raw = read_csv_or_none(config.DEBT_RAW_FILE)
    if debt_raw is not None and not debt_raw.empty:
        daily, dmonthly, dq, dsum = build_debt(debt_raw, read_csv_or_none(config.DEBT_GDP_RAW_FILE), val_raw)
        for df, path in ((daily, config.DEBT_DAILY_FILE), (dmonthly, config.DEBT_MONTHLY_FILE),
                         (dq, config.DEBT_GDP_FILE), (dsum, config.DEBT_SUMMARY_FILE)):
            if not df.empty:
                write_csv_if_changed(df, path)
        row = dsum.iloc[0]
        print(f"debt files: ${row['total_b'] / 1000:,.2f} trillion on {row['as_of']}, "
              f"{row['added_12m_b']:+,.0f} billion over 12 months")

    gdp_raw = read_csv_or_none(config.BEA_GDP_RAW_FILE)
    industry_raw = read_csv_or_none(config.BEA_INDUSTRY_RAW_FILE, dtype={"industry_code": str})
    if gdp_raw is None and industry_raw is None:
        print("No BEA data yet; skipping GDP outputs.")
        return 0

    quarterly, contributions = build_gdp(gdp_raw, industry_raw)
    for df, path in ((quarterly, config.GDP_QUARTERLY_FILE), (contributions, config.GDP_CONTRIB_FILE)):
        changed = write_csv_if_changed(df, path)
        print(f"{path.name}: {'updated' if changed else 'unchanged'}")
    try:   # affordability tab (needs the history files from collect_bea_history.py)
        import affordability
        affordability.build()
    except Exception as err:
        print(f"affordability: skipped ({err})")
    try:   # presidential-terms view (needs the history files from collect_bea_history.py)
        import presidents
        presidents.build()
    except Exception as err:
        print(f"presidents: skipped ({err})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
