"""Collect the long GDP history used by the presidential-terms view.

Writes, from the BEA API:
  data/raw/bea_gdp_level_hist.csv      real GDP in chained dollars, quarterly from 1947 (NIPA table 1.1.6, line 1)
  data/raw/bea_industry_q_hist.csv     industry contributions to real GDP growth, quarterly (BEA publishes from 2005)
  data/raw/bea_industry_a_hist.csv     the same contributions, annual (BEA's API publishes from 1998)
and from FRED:
  data/raw/cpi_hist.csv                consumer prices (CPI-U, all items, seasonally adjusted), monthly from 1947

These change only when BEA revises history, so the workflow runs this once a week.

Run:  python collect_bea_history.py
Env:  BEA_API_KEY
"""

from __future__ import annotations

import os
import re
import sys

import pandas as pd

import config
from collect_bea import bea_results, fetch, parse_industry, to_quarter_label
from pipeline_utils import write_csv_if_changed

LEVEL_TABLE = "T10106"   # NIPA 1.1.6: real GDP, chained dollars
LEVEL_FILE = config.RAW_DIR / "bea_gdp_level_hist.csv"
INDUSTRY_Q_FILE = config.RAW_DIR / "bea_industry_q_hist.csv"
INDUSTRY_A_FILE = config.RAW_DIR / "bea_industry_a_hist.csv"


def parse_level(data: dict) -> pd.DataFrame:
    rows = []
    for rec in bea_results(data).get("Data", []):
        if int(rec.get("LineNumber", 0)) != 1 or not re.fullmatch(r"\d{4}Q\d", rec.get("TimePeriod", "")):
            continue
        rows.append({"quarter": rec["TimePeriod"],
                     "real_gdp_b": pd.to_numeric(str(rec["DataValue"]).replace(",", ""), errors="coerce")})
    return pd.DataFrame(rows, columns=["quarter", "real_gdp_b"]).sort_values("quarter")


def parse_industry_annual(data: dict) -> pd.DataFrame:
    rows = []
    for rec in bea_results(data).get("Data", []):
        if rec.get("Frequency", "A") != "A":
            continue
        rows.append({"quarter": str(rec["Year"]), "industry_code": str(rec["Industry"]),
                     "industry_description": rec.get("IndustrYDescription") or rec.get("IndustryDescription", ""),
                     "contribution": pd.to_numeric(str(rec["DataValue"]).replace(",", ""), errors="coerce")})
    return pd.DataFrame(rows, columns=["quarter", "industry_code", "industry_description", "contribution"])


CPI_FILE = config.RAW_DIR / "cpi_hist.csv"


def collect_cpi() -> None:
    import fred
    cpi = fred.parse_fred_csv(fred.fetch_series("CPIAUCSL", "1947-01-01"), "CPIAUCSL", "cpi")
    print(f"CPI history: {len(cpi)} months, {cpi['date'].min()} to {cpi['date'].max()}")
    write_csv_if_changed(cpi[["date", "value"]], CPI_FILE)


def main() -> int:
    collect_cpi()   # FRED needs no key
    key = os.environ.get("BEA_API_KEY")
    if not key:
        print("BEA_API_KEY is not set; skipping.")
        return 0
    level = parse_level(fetch({"DataSetName": "NIPA", "TableName": LEVEL_TABLE, "Frequency": "Q", "Year": "ALL"}, key))
    print(f"Real GDP level: {len(level)} quarters, {level['quarter'].min()} to {level['quarter'].max()}")
    write_csv_if_changed(level, LEVEL_FILE)
    years = ",".join(str(y) for y in range(1997, pd.Timestamp.now().year + 1))
    q = parse_industry(fetch({"DataSetName": "GDPbyIndustry", "TableID": config.BEA_INDUSTRY_TABLE_ID,
                              "Frequency": "Q", "Year": years, "Industry": "ALL"}, key))
    print(f"Quarterly industry rows: {len(q)}, {q['quarter'].min()} to {q['quarter'].max()}")
    write_csv_if_changed(q.sort_values(["quarter", "industry_code"]), INDUSTRY_Q_FILE)
    a = parse_industry_annual(fetch({"DataSetName": "GDPbyIndustry", "TableID": config.BEA_INDUSTRY_TABLE_ID,
                                     "Frequency": "A", "Year": years, "Industry": "ALL"}, key))
    print(f"Annual industry rows: {len(a)}, {a['quarter'].min()} to {a['quarter'].max()}")
    write_csv_if_changed(a.sort_values(["quarter", "industry_code"]), INDUSTRY_A_FILE)
    return 0


if __name__ == "__main__":
    sys.exit(main())
