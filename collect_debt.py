"""Collect federal debt data into data/raw.

    debt_raw.csv      Treasury's Debt to the Penny: total public debt outstanding every
                      business day since April 1993, split into debt held by the public and
                      intragovernmental holdings (split available from September 1997). Whole millions.
    debt_gdp_raw.csv  Official debt-to-GDP ratios (quarterly, from FRED).

Both sources are keyless. The whole daily history fits in one request, so every run
downloads all of it, which also picks up any revisions.

Run:  python collect_debt.py
"""

from __future__ import annotations

import sys
import time

import pandas as pd

import config
import fred
from pipeline_utils import read_csv_or_none, request_with_retry, update_metadata, upsert, write_csv_if_changed

HEADERS = {"User-Agent": "econ-dashboard data pipeline (GitHub Actions)"}
PAGE_SIZE = 10000
DEBT_COLUMNS = ["date", *config.DEBT_FIELDS.values()]

# Module attributes so tests can swap in fake downloads.
fetch_series = fred.fetch_series
parse_fred_csv = fred.parse_fred_csv


def fetch_debt_page(page: int) -> dict:
    params = {
        "fields": ",".join(["record_date", *config.DEBT_FIELDS]),
        "sort": "record_date",
        "page[size]": PAGE_SIZE,
        "page[number]": page,
    }
    return request_with_retry("GET", config.DEBT_API_URL, params=params, headers=HEADERS).json()


def _millions(value) -> float | None:
    """API amounts are strings in dollars and cents; "null" means not reported."""
    if value in (None, "", "null"):
        return None
    return round(float(value) / 1e6)


def parse_debt(pages: list[dict]) -> pd.DataFrame:
    rows = []
    for payload in pages:
        if "data" not in payload:
            raise RuntimeError(f"Unexpected Treasury response: {str(payload)[:200]}")
        for rec in payload["data"]:
            row = {"date": rec["record_date"]}
            for field, col in config.DEBT_FIELDS.items():
                row[col] = _millions(rec.get(field))
            rows.append(row)
    df = pd.DataFrame(rows, columns=DEBT_COLUMNS)
    for col in config.DEBT_FIELDS.values():
        df[col] = df[col].astype("Int64")       # whole millions; blanks where not reported
    return df.dropna(subset=["total_m"])


def download_debt() -> pd.DataFrame:
    first = fetch_debt_page(1)
    pages = [first]
    total_pages = int(first.get("meta", {}).get("total-pages", 1) or 1)
    for page in range(2, total_pages + 1):
        time.sleep(0.3)
        pages.append(fetch_debt_page(page))
    return parse_debt(pages)


def main() -> int:
    # Daily debt (required).
    existing = read_csv_or_none(config.DEBT_RAW_FILE)
    new = download_debt()
    if new.empty:
        raise RuntimeError("Treasury returned no debt data.")
    if existing is not None:
        for col in config.DEBT_FIELDS.values():
            existing[col] = existing[col].astype("Int64")
    combined = upsert(existing, new, keys=["date"])[DEBT_COLUMNS]
    latest = combined["date"].max()
    if write_csv_if_changed(combined, config.DEBT_RAW_FILE):
        update_metadata("debt", latest)
        total = combined["total_m"].iloc[-1] / 1e6
        print(f"Debt updated through {latest}: ${total:,.3f} trillion ({len(combined)} days on file).")
    else:
        print(f"No new debt data (latest day on file {latest}).")

    # Official debt-to-GDP ratios (optional: a FRED outage keeps the file on disk).
    frames = []
    for key, (series_id, _) in config.DEBT_GDP_SERIES.items():
        try:
            frames.append(parse_fred_csv(fetch_series(series_id, config.DEBT_GDP_HISTORY_START), series_id, key))
        except RuntimeError as err:
            print(f"Warning: {err} (keeping the debt-to-GDP history on file)")
        time.sleep(0.3)
    if frames:
        old = read_csv_or_none(config.DEBT_GDP_RAW_FILE)
        ratios = upsert(old, pd.concat(frames, ignore_index=True), keys=["series_id", "date"])
        q_latest = ratios.loc[ratios["key"] == "debt_gdp_total"].dropna(subset=["value"])["date"].max()
        if write_csv_if_changed(ratios[fred.COLUMNS], config.DEBT_GDP_RAW_FILE):
            update_metadata("debt_gdp", q_latest)
            print(f"Debt-to-GDP ratios updated; latest quarter starts {q_latest}.")
        else:
            print(f"No new debt-to-GDP data (latest quarter starts {q_latest}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
