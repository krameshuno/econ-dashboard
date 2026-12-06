"""Collect weekly unemployment insurance claims and add new weeks to data/raw/claims_raw.csv.

Source: U.S. Department of Labor, Employment and Training Administration, Unemployment
Insurance Weekly Claims Report, released Thursdays at 8:30 a.m. Eastern. The seasonally
adjusted national series are read from FRED's CSV download, which needs no API key:
    ICSA  initial claims (new filings for unemployment benefits)
    CCSA  continuing claims (people still receiving benefits)

Run:  python collect_claims.py
"""

from __future__ import annotations

import sys

import pandas as pd

import config
import fred
from pipeline_utils import (
    read_csv_or_none,
    update_metadata,
    upsert,
    write_csv_if_changed,
    year_window,
)

COLUMNS = fred.COLUMNS
# Kept as module attributes so tests can swap in fake downloads.
fetch_series = fred.fetch_series
parse_fred_csv = fred.parse_fred_csv


def main() -> int:
    existing = read_csv_or_none(config.CLAIMS_RAW_FILE)
    start_year, _ = year_window(existing)
    start = f"{start_year}-01-01"
    print(f"Requesting weekly claims since {start}")

    frames = []
    for key, (series_id, _) in config.CLAIMS_SERIES.items():
        frames.append(parse_fred_csv(fetch_series(series_id, start), series_id, key))
    new = pd.concat(frames, ignore_index=True)
    if new.empty:
        print("No claims data returned; nothing to update.")
        return 0

    old_latest = existing["date"].max() if existing is not None and not existing.empty else None
    combined = upsert(existing, new, keys=["series_id", "date"])
    latest = combined.loc[combined["key"] == "initial_claims"].dropna(subset=["value"])["date"].max()
    if write_csv_if_changed(combined[COLUMNS], config.CLAIMS_RAW_FILE):
        update_metadata("claims", latest)
        if old_latest is None:
            print(f"Backfilled claims through the week ending {latest} ({len(combined)} rows).")
        elif latest > old_latest:
            print(f"New claims week added: week ending {latest}.")
        else:
            print("Claims revised; file updated.")
    else:
        print(f"No new claims data (latest week on file ends {latest}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
