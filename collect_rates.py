"""Collect the federal funds rate and Treasury yields and add new days to data/raw/rates_raw.csv.

Series (daily, from FRED's keyless CSV download):
    DFEDTARU, DFEDTARL  federal funds target range set by the FOMC (updated each morning)
    EFFR                effective federal funds rate (Federal Reserve Bank of New York)
    DGS1MO ... DGS30    Treasury constant-maturity yields (1-month to 30-year, including 20-year) (H.15; each day's values
                        post the next business day, mid-afternoon Central time)

Run:  python collect_rates.py
"""

from __future__ import annotations

import sys
import time

import pandas as pd

import config
import fred
from pipeline_utils import read_csv_or_none, update_metadata, upsert, write_csv_if_changed, year_window

# Module attributes so tests can swap in fake downloads.
fetch_series = fred.fetch_series
parse_fred_csv = fred.parse_fred_csv


def main() -> int:
    existing = read_csv_or_none(config.RATES_RAW_FILE)
    start_year, _ = year_window(existing)
    start = f"{start_year}-01-01"
    backfill = f"{year_window(None)[0]}-01-01"
    on_file = set() if existing is None else set(existing["series_id"])
    print(f"Requesting {len(config.RATE_SERIES)} interest-rate series since {start}")

    frames, failed = [], []
    for key, (series_id, _) in config.RATE_SERIES.items():
        # A series added to config.py later (such as the 20-year yield) gets the full history.
        since = start if series_id in on_file else backfill
        if since != start:
            print(f"  {series_id} is new: backfilling since {since}")
        try:
            frames.append(parse_fred_csv(fetch_series(series_id, since), series_id, key))
        except RuntimeError as err:
            failed.append(series_id)
            print(f"Warning: {err}")
        time.sleep(0.3)                      # be gentle with FRED
    if failed and len(failed) == len(config.RATE_SERIES):
        raise RuntimeError("Every interest-rate download failed.")
    new = pd.concat(frames, ignore_index=True)

    combined = upsert(existing, new, keys=["series_id", "date"])
    latest = combined.dropna(subset=["value"]).query("key == 'y10'")["date"].max()
    if write_csv_if_changed(combined[fred.COLUMNS], config.RATES_RAW_FILE):
        update_metadata("rates", latest)
        print(f"Rates updated; latest 10-year yield is for {latest}.")
    else:
        print(f"No new rate data (latest 10-year yield on file: {latest}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
