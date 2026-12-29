"""Collect ADP National Employment Report data into data/raw/adp_raw.csv (thousands of jobs).

    ADPMNUSNERSA   private payroll employment, monthly (persons, seasonally adjusted)
    ADPWNUSNERSA   private payroll employment, weekly (ADP's preliminary weekly series)
    ADPMIND*NERSA  monthly employment by industry (config.ADP_INDUSTRIES)
    ADPMES*ENERSA  monthly employment by establishment size (config.ADP_SIZES)

ADP publishes the data; FRED republishes it as a keyless CSV download, which is what this
script reads. ADP reweights the whole history each February, so every run downloads the full
range and the file changes only when a value does.

Run:  python collect_adp.py
"""

from __future__ import annotations

import sys
import time

import pandas as pd

import config
import fred
from pipeline_utils import read_csv_or_none, update_metadata, upsert, write_csv_if_changed

# Module attributes so tests can swap in fake downloads.
fetch_series = fred.fetch_series
parse_fred_csv = fred.parse_fred_csv


def wanted() -> list[tuple[str, str, bool]]:
    """(FRED id, key, required) for every ADP series."""
    rows = [(config.ADP_TOTAL_MONTHLY[0], "adp_total", True),
            (config.ADP_TOTAL_WEEKLY[0], "adp_weekly", True)]
    for group in (config.ADP_INDUSTRIES, config.ADP_SIZES):
        rows += [(sid, key, False) for key, (sid, _) in group.items()]
    return rows


def main() -> int:
    existing = read_csv_or_none(config.ADP_RAW_FILE)
    frames = []
    for series_id, key, required in wanted():
        try:
            df = parse_fred_csv(fetch_series(series_id, config.ADP_HISTORY_START), series_id, key)
            df["value"] = df["value"] / 1000          # persons -> thousands, like the BLS series
            frames.append(df)
        except RuntimeError as err:
            if required:
                raise
            print(f"Warning: {err} (this series will be skipped)")
        time.sleep(0.3)
    new = pd.concat(frames, ignore_index=True)
    combined = upsert(existing, new, keys=["series_id", "date"])
    monthly = combined[combined["key"] == "adp_total"].dropna(subset=["value"])
    weekly = combined[combined["key"] == "adp_weekly"].dropna(subset=["value"])
    latest = monthly["date"].max()          # the headline monthly report
    if write_csv_if_changed(combined[fred.COLUMNS], config.ADP_RAW_FILE):
        update_metadata("adp", latest)
        print(f"ADP data updated; latest month {monthly['date'].max()}, latest week {weekly['date'].max()}.")
    else:
        print(f"No new ADP data (latest month {monthly['date'].max()}, latest week {weekly['date'].max()}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
