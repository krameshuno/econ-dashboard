"""Download series from FRED's keyless CSV endpoint (fredgraph.csv)."""

from __future__ import annotations

import io

import pandas as pd

import config
from pipeline_utils import request_with_retry

HEADERS = {"User-Agent": "econ-dashboard data pipeline (GitHub Actions)"}
COLUMNS = ["series_id", "key", "date", "value"]


def fetch_series(series_id: str, start: str) -> str:
    response = request_with_retry(
        "GET", config.FRED_CSV_URL, params={"id": series_id, "cosd": start}, headers=HEADERS,
    )
    return response.text


def parse_fred_csv(text: str, series_id: str, key: str) -> pd.DataFrame:
    """FRED CSV: a date column (observation_date or DATE) and one value column; '.' = missing."""
    try:
        df = pd.read_csv(io.StringIO(text), na_values=["."])
    except Exception as err:  # HTML error pages and empty bodies end up here
        raise RuntimeError(f"Unexpected FRED response for {series_id}: {text[:200]!r}") from err
    if df.shape[1] < 2 or series_id not in df.columns:
        raise RuntimeError(f"Unexpected FRED response for {series_id}: {text[:200]!r}")
    date_col = df.columns[0]
    out = pd.DataFrame({
        "series_id": series_id,
        "key": key,
        "date": pd.to_datetime(df[date_col]).dt.strftime("%Y-%m-%d"),
        "value": pd.to_numeric(df[series_id], errors="coerce"),
    })
    return out.dropna(subset=["date"])[COLUMNS]
