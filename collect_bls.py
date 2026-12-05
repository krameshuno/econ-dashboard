"""Collect the monthly BLS series and add any new or revised months to data/raw/bls_raw.csv.

Run:  python collect_bls.py
Env:  BLS_API_KEY (optional but recommended; without it BLS allows only 25 queries a day)
"""

from __future__ import annotations

import os
import sys

import pandas as pd

import config
from pipeline_utils import (
    read_csv_or_none,
    request_with_retry,
    update_metadata,
    upsert,
    write_csv_if_changed,
    year_window,
)

COLUMNS = ["series_id", "key", "date", "value", "footnotes"]


def fetch_bls(series_ids: list[str], start_year: int, end_year: int, api_key: str | None) -> dict:
    payload = {
        "seriesid": series_ids,
        "startyear": str(start_year),
        "endyear": str(end_year),
    }
    if api_key:
        payload["registrationkey"] = api_key
    response = request_with_retry("POST", config.BLS_API_URL, json=payload)
    return response.json()


def parse_bls_response(data: dict) -> pd.DataFrame:
    """Turn a BLS API response into tidy rows: one row per series per month."""
    status = data.get("status")
    messages = data.get("message", [])
    if status != "REQUEST_SUCCEEDED":
        raise RuntimeError(f"BLS request failed ({status}): {messages}")
    bad = [m for m in messages if "does not exist" in m.lower() or "invalid" in m.lower()]
    if bad:
        raise RuntimeError(f"BLS reported a problem with the series list: {bad}")

    rows = []
    for series in data["Results"]["series"]:
        series_id = series["seriesID"]
        for obs in series["data"]:
            period = obs["period"]
            if not period.startswith("M") or period == "M13":   # skip annual averages
                continue
            notes = "; ".join(f["text"] for f in obs.get("footnotes", []) if f and f.get("text"))
            rows.append({
                "series_id": series_id,
                "key": config.SERIES_ID_TO_KEY.get(series_id, series_id),
                "date": f"{obs['year']}-{period[1:]}-01",
                # BLS marks unavailable months with "-"; keep the row, leave the value blank.
                "value": pd.to_numeric(obs["value"].replace(",", ""), errors="coerce"),
                "footnotes": notes,
            })
    return pd.DataFrame(rows, columns=COLUMNS)


def main() -> int:
    api_key = os.environ.get("BLS_API_KEY")
    if not api_key:
        print("Warning: BLS_API_KEY is not set; using the unregistered limit (25 queries a day).")

    existing = read_csv_or_none(config.BLS_RAW_FILE, dtype={"footnotes": str})
    start, end = year_window(existing)
    series_ids = [sid for sid, _, _ in config.BLS_SERIES.values()]
    print(f"Requesting {len(series_ids)} BLS series for {start}-{end}")

    new = parse_bls_response(fetch_bls(series_ids, start, end, api_key))
    missing = set(series_ids) - set(new["series_id"])
    if missing:
        print(f"Warning: BLS returned no data for {sorted(missing)}")
    if new.empty:
        print("BLS returned no observations; nothing to update.")
        return 0

    old_latest = existing["date"].max() if existing is not None and not existing.empty else None
    combined = upsert(existing, new, keys=["series_id", "date"])
    combined["footnotes"] = combined["footnotes"].fillna("")
    changed = write_csv_if_changed(combined[COLUMNS], config.BLS_RAW_FILE)

    latest = combined.loc[combined["value"].notna(), "date"].max()
    if changed:
        update_metadata("bls", latest)
        if old_latest is None:
            print(f"Backfilled BLS data through {latest} ({len(combined)} rows).")
        elif latest > old_latest:
            print(f"New BLS month added: {latest}.")
        else:
            print("BLS revised existing months; file updated.")
    else:
        print(f"No new BLS data (latest month on file: {latest}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
