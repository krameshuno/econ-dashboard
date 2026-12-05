"""Collect quarterly GDP growth and industry contributions from the BEA API.

Writes data/raw/bea_gdp_raw.csv (headline real GDP growth) and
data/raw/bea_industry_raw.csv (each industry's contribution to that growth).

Run:  python collect_bea.py
Env:  BEA_API_KEY (required; free at https://apps.bea.gov/api/signup/)
"""

from __future__ import annotations

import os
import re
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

ROMAN = {"I": 1, "II": 2, "III": 3, "IV": 4}


def to_quarter_label(year, quarter) -> str:
    """Normalize BEA quarter formats ('I', '1', 'Q1') to '2024Q1'."""
    q = str(quarter).strip().upper().lstrip("Q")
    q_num = ROMAN.get(q) or int(q)
    return f"{int(year)}Q{q_num}"


def bea_results(data: dict):
    """Return the Results block, raising a readable error when BEA reports one."""
    api = data.get("BEAAPI", {})
    if "Error" in api:
        raise RuntimeError(f"BEA error: {api['Error']}")
    results = api.get("Results", {})
    first = results[0] if isinstance(results, list) and results else results
    if isinstance(first, dict) and "Error" in first:
        raise RuntimeError(f"BEA error: {first['Error']}")
    return first


def fetch(params: dict, api_key: str) -> dict:
    query = {"UserID": api_key, "method": "GetData", "ResultFormat": "JSON", **params}
    return request_with_retry("GET", config.BEA_API_URL, params=query).json()


def parse_gdp(data: dict) -> pd.DataFrame:
    rows = []
    for rec in bea_results(data).get("Data", []):
        if int(rec.get("LineNumber", 0)) != config.BEA_GDP_LINE:
            continue
        period = rec["TimePeriod"]                       # e.g. 2024Q3
        match = re.fullmatch(r"(\d{4})Q(\d)", period)
        if not match:
            continue
        rows.append({
            "quarter": period,
            "gdp_growth": pd.to_numeric(str(rec["DataValue"]).replace(",", ""), errors="coerce"),
        })
    return pd.DataFrame(rows, columns=["quarter", "gdp_growth"])


def parse_industry(data: dict) -> pd.DataFrame:
    rows = []
    for rec in bea_results(data).get("Data", []):
        if rec.get("Frequency", "Q") != "Q":
            continue
        if rec.get("Quarter"):
            quarter = to_quarter_label(rec["Year"], rec["Quarter"])
        elif re.fullmatch(r"\d{4}Q\d", str(rec.get("TimePeriod", ""))):
            quarter = rec["TimePeriod"]
        else:
            continue
        rows.append({
            "quarter": quarter,
            "industry_code": str(rec["Industry"]),
            "industry_description": rec.get("IndustrYDescription") or rec.get("IndustryDescription", ""),
            "contribution": pd.to_numeric(str(rec["DataValue"]).replace(",", ""), errors="coerce"),
        })
    return pd.DataFrame(
        rows, columns=["quarter", "industry_code", "industry_description", "contribution"]
    )


def save(new: pd.DataFrame, path, keys: list[str], source: str) -> None:
    existing = read_csv_or_none(path, dtype={"industry_code": str})
    combined = upsert(existing, new, keys=keys)
    latest = combined["quarter"].max()
    if write_csv_if_changed(combined, path):
        update_metadata(source, latest)
        print(f"  {path.name}: updated, latest quarter {latest}")
    else:
        print(f"  {path.name}: no new data (latest quarter {latest})")


def main() -> int:
    api_key = os.environ.get("BEA_API_KEY")
    if not api_key:
        print("BEA_API_KEY is not set; skipping GDP collection.")
        return 0

    existing = read_csv_or_none(config.BEA_GDP_RAW_FILE)
    start, end = year_window(existing)
    years = ",".join(str(y) for y in range(start, end + 1))
    print(f"Requesting BEA GDP data for {start}-{end}")

    gdp = parse_gdp(fetch(
        {"DataSetName": "NIPA", "TableName": config.BEA_GDP_TABLE, "Frequency": "Q", "Year": years},
        api_key,
    ))
    industry = parse_industry(fetch(
        {"DataSetName": "GDPbyIndustry", "TableID": config.BEA_INDUSTRY_TABLE_ID,
         "Frequency": "Q", "Year": years, "Industry": "ALL"},
        api_key,
    ))

    if gdp.empty:
        print("Warning: BEA returned no GDP growth rows.")
    else:
        save(gdp, config.BEA_GDP_RAW_FILE, ["quarter"], "bea_gdp")
    if industry.empty:
        print("Warning: BEA returned no industry rows.")
    else:
        save(industry, config.BEA_INDUSTRY_RAW_FILE, ["quarter", "industry_code"], "bea_industry")
    return 0


if __name__ == "__main__":
    sys.exit(main())
