"""Helpers shared by the collection and processing scripts."""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import requests

import config


def request_with_retry(method: str, url: str, *, attempts: int = 4, **kwargs) -> requests.Response:
    """Call an API, retrying on network errors and 5xx/429 responses."""
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            response = requests.request(method, url, timeout=60, **kwargs)
            if response.status_code in (429, 500, 502, 503, 504):
                raise requests.HTTPError(f"HTTP {response.status_code}", response=response)
            response.raise_for_status()
            return response
        except (requests.ConnectionError, requests.Timeout, requests.HTTPError) as err:
            last_error = err
            if attempt < attempts:
                wait = 2 ** attempt
                print(f"  request failed ({err}); retrying in {wait}s")
                time.sleep(wait)
    raise RuntimeError(f"Request to {url} failed after {attempts} attempts: {last_error}")


def upsert(existing: pd.DataFrame | None, new: pd.DataFrame, keys: list[str]) -> pd.DataFrame:
    """Merge new rows into existing ones. New values win, so revisions replace old values."""
    if existing is None or existing.empty:
        combined = new.copy()
    else:
        combined = pd.concat([existing, new], ignore_index=True)
        combined = combined.drop_duplicates(subset=keys, keep="last")
    return combined.sort_values(keys).reset_index(drop=True)


def read_csv_or_none(path: Path, **kwargs) -> pd.DataFrame | None:
    return pd.read_csv(path, **kwargs) if path.exists() else None


def write_csv_if_changed(df: pd.DataFrame, path: Path) -> bool:
    """Write a CSV only when its content differs, so unchanged days create no commit."""
    path.parent.mkdir(parents=True, exist_ok=True)
    new_text = df.to_csv(index=False, float_format="%.6g", lineterminator="\n")
    if path.exists() and path.read_text() == new_text:
        return False
    path.write_text(new_text)
    return True


def update_metadata(source: str, latest_period: str) -> None:
    """Record when a source last brought new data. Called only when data changed."""
    meta = {}
    if config.METADATA_FILE.exists():
        meta = json.loads(config.METADATA_FILE.read_text())
    meta[source] = {
        "latest_period": latest_period,
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
    }
    config.METADATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    config.METADATA_FILE.write_text(json.dumps(meta, indent=2, sort_keys=True) + "\n")


def year_window(existing: pd.DataFrame | None, today: datetime | None = None) -> tuple[int, int]:
    """First run: backfill several years. Later runs: re-pull recent years for revisions."""
    today = today or datetime.now(timezone.utc)
    lookback = config.BACKFILL_YEARS if existing is None or existing.empty else config.REFRESH_YEARS
    return today.year - lookback, today.year
