"""Clean the raw API data and compute the measures the dashboard shows.

Inputs  (data/raw):       bls_raw.csv, claims_raw.csv, rates_raw.csv, valuation_raw.csv,
                          bea_gdp_raw.csv, bea_industry_raw.csv
Outputs (data/processed): monthly.csv, claims_weekly.csv, rates_daily.csv,
                          buffett_quarterly.csv, buffett_estimate.csv,
                          gdp_quarterly.csv, gdp_contributions.csv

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
# Daily interest rates
# ---------------------------------------------------------------------------
def build_rates(raw: pd.DataFrame) -> pd.DataFrame:
    """One row per Treasury trading day with the Fed's rates, yields, and curve spreads."""
    wide = raw.pivot_table(index="date", columns="key", values="value", aggfunc="last").sort_index()
    for key in config.RATE_SERIES:
        if key not in wide:
            wide[key] = np.nan
    out = wide[list(config.RATE_SERIES)].copy()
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

    val_raw = read_csv_or_none(config.VALUATION_RAW_FILE)
    if val_raw is not None and not val_raw.empty:
        val_q, val_est = build_valuation(val_raw)
        changed = write_csv_if_changed(val_q, config.VALUATION_FILE)
        print(f"buffett_quarterly.csv: {'updated' if changed else 'unchanged'} (through {val_q['quarter'].iloc[-1]})")
        if not val_est.empty:
            write_csv_if_changed(val_est, config.VALUATION_ESTIMATE_FILE)
            print(f"buffett_estimate.csv: {val_est['buffett_pct'].iloc[0]:.1f}% as of {val_est['as_of'].iloc[0]}")

    gdp_raw = read_csv_or_none(config.BEA_GDP_RAW_FILE)
    industry_raw = read_csv_or_none(config.BEA_INDUSTRY_RAW_FILE, dtype={"industry_code": str})
    if gdp_raw is None and industry_raw is None:
        print("No BEA data yet; skipping GDP outputs.")
        return 0

    quarterly, contributions = build_gdp(gdp_raw, industry_raw)
    for df, path in ((quarterly, config.GDP_QUARTERLY_FILE), (contributions, config.GDP_CONTRIB_FILE)):
        changed = write_csv_if_changed(df, path)
        print(f"{path.name}: {'updated' if changed else 'unchanged'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
