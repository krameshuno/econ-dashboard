"""Collect the inputs for the Buffett Indicator into data/raw/valuation_raw.csv.

    NCBEILQ027S  market value of U.S. corporate equities (Fed Z.1, quarterly, $ millions)
    GDP          nominal GDP (BEA, quarterly, $ billions at an annual rate)
    SP500        S&P 500 index (daily); carries the latest quarterly value forward

Equities and GDP are pulled back to 1950 so the dashboard can compare today with history.

Run:  python collect_valuation.py
"""

from __future__ import annotations

import sys
import time
from datetime import datetime, timezone

import pandas as pd

import config
import fred
from pipeline_utils import read_csv_or_none, update_metadata, upsert, write_csv_if_changed

# Module attributes so tests can swap in fake downloads.
fetch_series = fred.fetch_series
parse_fred_csv = fred.parse_fred_csv


def main() -> int:
    existing = read_csv_or_none(config.VALUATION_RAW_FILE)
    index_start = f"{datetime.now(timezone.utc).year - 2}-01-01"
    wanted = [(sid, key, config.VALUATION_HISTORY_START) for key, (sid, _) in config.VALUATION_SERIES.items()]
    wanted.append((config.MARKET_INDEX[0], "market_index", index_start))

    frames = []
    for series_id, key, start in wanted:
        try:
            frames.append(parse_fred_csv(fetch_series(series_id, start), series_id, key))
        except RuntimeError as err:
            if key != "market_index":
                raise                       # equities and GDP are required
            print(f"Warning: {err} (the current estimate will be skipped)")
        time.sleep(0.3)
    new = pd.concat(frames, ignore_index=True)

    combined = upsert(existing, new, keys=["series_id", "date"])
    eq = combined[(combined["key"] == "equities")].dropna(subset=["value"])
    latest = eq["date"].max()
    if write_csv_if_changed(combined[fred.COLUMNS], config.VALUATION_RAW_FILE):
        update_metadata("valuation", latest)
        print(f"Valuation inputs updated; latest equities quarter starts {latest}.")
    else:
        print(f"No new valuation data (latest equities quarter starts {latest}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
