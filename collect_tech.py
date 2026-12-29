"""Collect tech job openings and tech employment and save them to data/raw/tech_raw.csv.

Series (FRED's keyless CSV download, config.TECH_SERIES, and the BLS API, config.TECH_BLS_SERIES):
    IHLIDXUSTPSOFTDEVE  software development job postings on Indeed (Indeed Hiring Lab; daily
                        7-day average, Feb 1, 2020 = 100, seasonally adjusted, updated weekly)
    IHLIDXUS            all job postings on Indeed, for comparison
    JTS510000000000000JOL  job openings, information sector (BLS JOLTS API; monthly, seasonally adjusted)
    JTS510000000000000HIL  hires, information sector (BLS JOLTS API; monthly, seasonally adjusted)
    CES6054150001       employment in computer systems design and related services (BLS CES; monthly)
    USINFO              employment in the information sector (BLS CES; monthly)

Indeed revises its whole index when it updates its seasonal adjustment, and BLS revises
recent months, so every run downloads the full history since TECH_HISTORY_START (a few
thousand rows) and the file changes only when a value does.

Run:  python collect_tech.py
Env:  BLS_API_KEY (optional but recommended, as for collect_bls.py)
"""

from __future__ import annotations

import os
import sys
import time
from datetime import datetime, timezone

import pandas as pd

import io

import collect_bls
import config
import fred
from pipeline_utils import (read_csv_or_none, request_with_retry, update_metadata, upsert,
                            write_csv_if_changed)

# Module attributes so tests can swap in fake downloads.
fetch_series = fred.fetch_series
parse_fred_csv = fred.parse_fred_csv
fetch_bls = collect_bls.fetch_bls


def bls_frames() -> pd.DataFrame:
    """JOLTS openings and hires for the information sector, from the BLS API."""
    ids = {sid: key for key, (sid, _) in config.TECH_BLS_SERIES.items()}
    start = int(config.TECH_HISTORY_START[:4])
    end = datetime.now(timezone.utc).year
    rows = collect_bls.parse_bls_response(fetch_bls(list(ids), start, end, os.environ.get("BLS_API_KEY")))
    rows = rows[rows["series_id"].isin(ids)].copy()
    rows["key"] = rows["series_id"].map(ids)
    missing = set(ids) - set(rows["series_id"])
    if missing:
        raise RuntimeError(f"BLS returned no data for {sorted(missing)}")
    return rows[fred.COLUMNS]


def fetch_types_csv() -> str:
    return request_with_retry("GET", config.TECH_TYPES_URL, headers=fred.HEADERS).text


def parse_types(text: str) -> pd.DataFrame:
    """Indeed postings by job type -> weekly rows: date, category, variable, value."""
    try:
        df = pd.read_csv(io.StringIO(text))
    except Exception as err:
        raise RuntimeError(f"Unexpected Indeed response: {text[:200]!r}") from err
    need = {"date", "display_name", "variable", "indeed_job_postings_index"}
    if not need <= set(df.columns):
        raise RuntimeError(f"Unexpected Indeed columns: {list(df.columns)}")
    df = df[df["display_name"].isin(config.TECH_TYPES)].copy()
    if df.empty:
        raise RuntimeError("Indeed file has none of the tech job types.")
    df["date"] = pd.to_datetime(df["date"])
    last = df["date"].max()
    df = df[((last - df["date"]).dt.days % 7) == 0]          # one day a week, ending on the latest
    out = pd.DataFrame({
        "date": df["date"].dt.strftime("%Y-%m-%d"),
        "category": df["display_name"],
        "variable": df["variable"].str.replace(" postings", "", regex=False),   # total / new
        "value": pd.to_numeric(df["indeed_job_postings_index"], errors="coerce").round(1),
    })
    return out.sort_values(["category", "variable", "date"]).reset_index(drop=True)


def collect_types() -> str | None:
    """Replace the job-type file with Indeed's latest (it revises its whole history weekly)."""
    new = parse_types(fetch_types_csv())
    if write_csv_if_changed(new, config.TECH_TYPES_RAW_FILE):
        print(f"Tech job types updated through {new['date'].max()}.")
    else:
        print(f"No new tech job type data (through {new['date'].max()}).")
    return new["date"].max()


def main() -> int:
    existing = read_csv_or_none(config.TECH_RAW_FILE)
    start = config.TECH_HISTORY_START
    print(f"Requesting {len(config.TECH_SERIES)} FRED and {len(config.TECH_BLS_SERIES)} BLS tech job series since {start}")

    frames, failed = [], []
    for key, (series_id, _) in config.TECH_SERIES.items():
        try:
            frames.append(parse_fred_csv(fetch_series(series_id, start), series_id, key))
        except RuntimeError as err:
            failed.append(series_id)
            print(f"Warning: {err}")
        time.sleep(0.3)                      # be gentle with FRED
    try:
        frames.append(bls_frames())
    except RuntimeError as err:
        failed.append("BLS JOLTS")
        print(f"Warning: {err}")
    try:
        collect_types()
    except RuntimeError as err:
        failed.append("Indeed job types")
        print(f"Warning: {err}")
    if len(failed) == len(config.TECH_SERIES) + 2:
        raise RuntimeError("Every tech job download failed.")
    new = pd.concat(frames, ignore_index=True)
    # Indeed's indexes come with five decimals and shift slightly each week as its seasonal
    # adjustment updates; one decimal keeps those tiny shifts from counting as revisions.
    daily = new["key"].isin(config.TECH_DAILY_KEYS)
    new.loc[daily, "value"] = new.loc[daily, "value"].round(1)

    combined = upsert(existing, new, keys=["series_id", "date"])
    have = combined.dropna(subset=["value"])
    latest = have.query("key == 'softdev_postings'")["date"].max()
    if pd.isna(latest):
        latest = have["date"].max()
    if write_csv_if_changed(combined[fred.COLUMNS], config.TECH_RAW_FILE):
        update_metadata("tech", latest)
        print(f"Tech jobs updated; latest software postings value is for {latest}.")
    else:
        print(f"No new tech job data (latest software postings value on file: {latest}).")
    if failed:
        print(f"Could not download: {', '.join(failed)}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
