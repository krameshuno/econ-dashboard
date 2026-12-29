"""Shape the ADP National Employment Report data (data/raw/adp_raw.csv) for the dashboard.

Values are thousands of private payroll jobs. ADP's headline is the monthly change; its weekly
preliminary estimate is the average weekly change over the latest four weeks.
"""

from __future__ import annotations

import pandas as pd

import config


def load() -> pd.DataFrame | None:
    path = config.ADP_RAW_FILE
    if not path.exists():
        return None
    df = pd.read_csv(path)
    df["date"] = pd.to_datetime(df["date"])
    return df.dropna(subset=["value"])


def _wide(raw: pd.DataFrame, keys) -> pd.DataFrame:
    part = raw[raw["key"].isin(list(keys))]
    return part.pivot_table(index="date", columns="key", values="value").sort_index()


def monthly(raw: pd.DataFrame | None) -> pd.DataFrame | None:
    """date, adp_total (thousands), adp_change (jobs added that month), adp_change_3mo."""
    if raw is None:
        return None
    w = _wide(raw, ["adp_total"])
    if w.empty:
        return None
    out = w.rename_axis(None, axis=1).reset_index()
    out["adp_change"] = out["adp_total"].diff()
    out["adp_change_3mo"] = out["adp_change"].rolling(3).mean()
    return out


def weekly(raw: pd.DataFrame | None) -> pd.DataFrame | None:
    """date (week ending), adp_weekly level, weekly change, and the 4-week average change."""
    if raw is None:
        return None
    w = _wide(raw, ["adp_weekly"])
    if w.empty:
        return None
    out = w.rename_axis(None, axis=1).reset_index()
    out["weekly_change"] = out["adp_weekly"].diff()
    out["change_4wk"] = out["weekly_change"].rolling(4).mean()
    return out


def latest_breakdown(raw: pd.DataFrame | None, group: dict) -> pd.DataFrame | None:
    """Jobs added in the latest month for each industry or size group: label, change, month."""
    if raw is None:
        return None
    w = _wide(raw, group.keys())
    if len(w) < 2:
        return None
    w = w.dropna(how="all")
    last, prev = w.iloc[-1], w.iloc[-2]
    rows = [{"label": group[k][1], "change": last[k] - prev[k]}
            for k in group if k in w.columns and pd.notna(last.get(k)) and pd.notna(prev.get(k))]
    if not rows:
        return None
    out = pd.DataFrame(rows)
    out["month"] = w.index[-1]
    return out
