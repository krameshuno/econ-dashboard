"""Collect the Treasury's daily yield curve and auction calendar into data/raw.

    treasury_curve_raw.csv     Daily Treasury par yield curve rates for every maturity the
                               Treasury publishes (1 month to 30 years), this year and last.
    treasury_auctions_raw.csv  Bill, note, and bond auctions from the last 120 days plus every
                               auction already announced, so the dashboard can show each
                               maturity's last and next auction date.

Both sources are keyless. The yield curve comes from home.treasury.gov as a CSV download;
the auctions come from the Fiscal Data API. Either one can fail without stopping the other.

Run:  python collect_treasury.py
"""

from __future__ import annotations

import sys
import time
from datetime import date, timedelta

import pandas as pd
import requests

import config
import treasury
from pipeline_utils import read_csv_or_none, request_with_retry, update_metadata, upsert, write_csv_if_changed

HEADERS = {"User-Agent": "econ-dashboard data pipeline (GitHub Actions)"}


def fetch_curve_csv(year: int, allow_not_published: bool = False) -> str | None:
    params = {"type": "daily_treasury_yield_curve", "field_tdr_date_value": year, "page": "", "_format": "csv"}
    url = config.TREASURY_CURVE_URL.format(year=year)
    if allow_not_published:
        resp = requests.get(url, params=params, headers=HEADERS, timeout=20)
        if resp.status_code == 404:
            print(f"Treasury yield curve for {year} is not published yet (404); keeping prior year data.")
            return None
        resp.raise_for_status()
        return resp.text
    return request_with_retry("GET", url, params=params, headers=HEADERS).text


def fetch_auctions(since: str) -> dict:
    """Every auction on or after `since`, all pages merged into one payload."""
    data, page, pages = [], 1, 1
    while page <= pages:
        params = {"filter": f"auction_date:gte:{since}", "sort": "auction_date",
                  "page[size]": 1000, "page[number]": page}
        payload = request_with_retry("GET", config.TREASURY_AUCTIONS_URL, params=params, headers=HEADERS).json()
        if "data" not in payload:
            return payload
        data += payload["data"]
        pages = int(payload.get("meta", {}).get("total-pages", 1) or 1)
        page += 1
        time.sleep(0.3)
    return {"data": data}


def fetch_announced() -> dict:
    """Auctions TreasuryDirect has announced and not yet held (exact dates)."""
    resp = request_with_retry("GET", config.TREASURY_ANNOUNCED_URL, params={"format": "json"}, headers=HEADERS)
    raw = resp.json()
    if raw:
        print(f"  TreasuryDirect date fields: {[k for k in raw[0] if 'date' in k.lower()]}")
    return treasury.from_treasurydirect(raw)


def fetch_upcoming() -> dict:
    """Auctions the Treasury has announced but not yet held."""
    params = {"page[size]": 1000}
    return request_with_retry("GET", config.TREASURY_UPCOMING_URL, params=params, headers=HEADERS).json()


def collect_curve(today: date) -> bool:
    frames = []
    early_jan = today.month == 1 and today.day <= 10
    for year in (today.year - 1, today.year):
        text = fetch_curve_csv(year, allow_not_published=(year == today.year and early_jan))
        if text is None:
            continue
        frames.append(treasury.parse_curve_csv(text))
        time.sleep(0.3)
    if not frames:
        raise RuntimeError("No Treasury yield curve files could be fetched.")
    new = pd.concat(frames, ignore_index=True).dropna(subset=treasury.MATURITY_KEYS, how="all")
    if new.empty:
        raise RuntimeError("The Treasury yield curve file had no rows.")
    old = read_csv_or_none(config.TREASURY_CURVE_RAW_FILE)
    combined = upsert(old, new, keys=["date"])[treasury.CURVE_COLUMNS]
    latest = combined["date"].max()
    if write_csv_if_changed(combined, config.TREASURY_CURVE_RAW_FILE):
        update_metadata("treasury_curve", latest)
        print(f"Treasury yield curve updated through {latest}.")
        return True
    print(f"No new Treasury yield curve data (latest day on file {latest}).")
    return False


def collect_auctions(today: date) -> bool:
    since = (today - timedelta(days=config.TREASURY_AUCTION_LOOKBACK_DAYS)).isoformat()
    skipped: dict = {}
    frames = [treasury.parse_auctions(fetch_auctions(since), skipped)]
    try:
        announced = fetch_announced()
        frames.append(treasury.parse_auctions(announced, skipped))
        dates = sorted(r["auction_date"] for r in announced["data"] if r.get("auction_date"))
        print(f"Announced auctions from TreasuryDirect: {len(announced['data'])}, "
              f"auction dates {dates[0] if dates else '-'} to {dates[-1] if dates else '-'}")
    except Exception as err:
        print(f"Warning: TreasuryDirect announced auctions unavailable: {err}")
    try:
        upcoming = fetch_upcoming()
        frames.append(treasury.parse_auctions(upcoming, skipped))
        print(f"Upcoming auctions listed by the Treasury: {len(upcoming.get('data', []))}")
    except Exception as err:             # the history alone still gives the last auction dates
        print(f"Warning: upcoming auctions unavailable: {err}")
    auctions = (pd.concat(frames, ignore_index=True)
                .drop_duplicates(subset=["auction_date", "maturity"])
                .sort_values(["auction_date", "maturity"]).reset_index(drop=True))
    for reason, n in sorted(skipped.items()):
        print(f"  left out {n} auction record(s): {reason}")
    if auctions.empty:
        raise RuntimeError("The Treasury auctions response had no bill, note, or bond auctions.")
    ahead = auctions[auctions["auction_date"] >= today.isoformat()]
    if write_csv_if_changed(auctions, config.TREASURY_AUCTIONS_RAW_FILE):
        print(f"Treasury auctions updated: {len(auctions)} on file, {len(ahead)} announced ahead.")
        print("  latest per maturity: " + ", ".join(
            f"{k} {d}" for k, d in auctions.groupby("maturity")["auction_date"].max().items()))
        return True
    print("No change in the Treasury auction calendar.")
    return False


def main(today: date | None = None) -> int:
    today = today or date.today()
    failures = []
    for name, step in (("yield curve", collect_curve), ("auctions", collect_auctions)):
        try:
            step(today)
        except Exception as err:          # keep the other half running; fail the step at the end
            print(f"Warning: Treasury {name} failed: {err}")
            failures.append(name)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
