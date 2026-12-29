"""Collect job openings data for the Job openings tab.

Writes three raw files:
    data/raw/tech_raw.csv       tech series (FRED's keyless CSV download and the BLS API):
        IHLIDXUSTPSOFTDEVE  software development job postings on Indeed (Indeed Hiring Lab; daily
                            7-day average, Feb 1, 2020 = 100, seasonally adjusted, updated weekly)
        IHLIDXUS            all job postings on Indeed
        CES6054150001       employment in computer systems design and related services (BLS CES)
        USINFO              employment in the information sector (BLS CES)
        JTS510000000000000JOL / HIL  information-sector openings and hires (BLS JOLTS API)
    data/raw/jolts_raw.csv      job openings by industry (BLS JOLTS API, config.JOLTS_INDUSTRIES)
    data/raw/job_types_raw.csv  Indeed postings for every job type it tracks (Indeed Hiring Lab
                                data repository, weekly; config.JOB_TYPES_URL)

Indeed revises its whole index when it updates its seasonal adjustment, and BLS revises recent
months, so every run downloads the full history and a file changes only when a value does.

Run:  python collect_tech.py
Env:  BLS_API_KEY (optional but recommended, as for collect_bls.py)
"""

from __future__ import annotations

import io
import os
import sys
import time
from datetime import datetime, timezone

import pandas as pd

import config
import collect_bls
import fred
from pipeline_utils import (read_csv_or_none, request_with_retry, update_metadata, upsert,
                            write_csv_if_changed)

# Module attributes so tests can swap in fake downloads.
fetch_series = fred.fetch_series
parse_fred_csv = fred.parse_fred_csv
fetch_bls = collect_bls.fetch_bls


def fetch_types_csv() -> str:
    return request_with_retry("GET", config.JOB_TYPES_URL, headers=fred.HEADERS).text


def parse_bls(data: dict, ids: dict[str, str]) -> pd.DataFrame:
    """Monthly rows (series_id, key, date, value) for the requested ids. Series BLS does not
    return are left out, so one bad id does not lose the rest."""
    if data.get("status") != "REQUEST_SUCCEEDED":
        raise RuntimeError(f"BLS request failed ({data.get('status')}): {data.get('message')}")
    rows = []
    for series in data.get("Results", {}).get("series", []):
        sid = series.get("seriesID")
        if sid not in ids:
            continue
        for obs in series.get("data", []):
            period = obs.get("period", "")
            if not period.startswith("M") or period == "M13":
                continue
            rows.append({"series_id": sid, "key": ids[sid], "date": f"{obs['year']}-{period[1:]}-01",
                         "value": pd.to_numeric(str(obs.get("value", "")).replace(",", ""), errors="coerce")})
    return pd.DataFrame(rows, columns=fred.COLUMNS)


def bls_rows() -> tuple[pd.DataFrame, pd.DataFrame, list[str]]:
    """Information-sector openings and hires, and openings in every JOLTS industry."""
    tech_ids = {sid: key for key, (sid, _) in config.TECH_BLS_SERIES.items()}
    ind_ids = {sid: key for key, (sid, _) in config.JOLTS_INDUSTRIES.items()}
    start = int(config.TECH_HISTORY_START[:4])
    end = datetime.now(timezone.utc).year
    data = fetch_bls(sorted(set(tech_ids) | set(ind_ids)), start, end, os.environ.get("BLS_API_KEY"))
    tech = parse_bls(data, tech_ids)
    ind = parse_bls(data, ind_ids)
    returned = set(tech["series_id"]) | set(ind["series_id"])
    missing = sorted((set(tech_ids) | set(ind_ids)) - returned)
    return tech, ind, missing


def parse_types(text: str) -> pd.DataFrame:
    """Indeed postings by job type -> weekly rows: date, category, variable, value."""
    try:
        df = pd.read_csv(io.StringIO(text))
    except Exception as err:
        raise RuntimeError(f"Unexpected Indeed response: {text[:200]!r}") from err
    need = {"date", "display_name", "variable", "indeed_job_postings_index"}
    if not need <= set(df.columns):
        raise RuntimeError(f"Unexpected Indeed columns: {list(df.columns)}")
    df = df[df["date"] >= config.JOB_TYPES_START].copy()
    if df.empty:
        raise RuntimeError("Indeed file has no job type data.")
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


def collect_types() -> None:
    """Replace the job-type file with Indeed's latest (it revises its whole history weekly)."""
    new = parse_types(fetch_types_csv())
    if write_csv_if_changed(new, config.JOB_TYPES_RAW_FILE):
        print(f"Job types updated through {new['date'].max()} ({new['category'].nunique()} types).")
    else:
        print(f"No new job type data (through {new['date'].max()}).")


def main() -> int:
    existing = read_csv_or_none(config.TECH_RAW_FILE)
    start = config.TECH_HISTORY_START
    print(f"Requesting {len(config.TECH_SERIES)} FRED series and BLS JOLTS openings since {start}")

    frames, failed = [], []
    for key, (series_id, _) in config.TECH_SERIES.items():
        try:
            frames.append(parse_fred_csv(fetch_series(series_id, start), series_id, key))
        except RuntimeError as err:
            failed.append(series_id)
            print(f"Warning: {err}")
        time.sleep(0.3)                      # be gentle with FRED
    try:
        tech_bls, industries, missing = bls_rows()
        frames.append(tech_bls)
        if missing:
            failed.extend(missing)
            print(f"Warning: BLS returned no data for {missing}")
        if not industries.empty:
            old = read_csv_or_none(config.JOLTS_RAW_FILE)
            both = upsert(old, industries, keys=["series_id", "date"])
            if write_csv_if_changed(both[fred.COLUMNS], config.JOLTS_RAW_FILE):
                print(f"JOLTS openings by industry updated through {industries.dropna()['date'].max()}.")
    except RuntimeError as err:
        failed.append("BLS JOLTS")
        print(f"Warning: {err}")
    try:
        collect_types()
    except RuntimeError as err:
        failed.append("Indeed job types")
        print(f"Warning: {err}")
    if not frames:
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
