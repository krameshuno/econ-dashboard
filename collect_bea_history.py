"""Collect the long GDP history used by the presidential-terms view.

Writes, from the BEA API:
  data/raw/bea_gdp_level_hist.csv      real GDP in chained dollars, quarterly from 1947 (NIPA table 1.1.6, line 1)
  data/raw/bea_industry_q_hist.csv     industry contributions to real GDP growth, quarterly (BEA publishes from 2005)
  data/raw/bea_industry_a_hist.csv     the same contributions, annual (BEA's API publishes from 1998)
and from FRED:
  data/raw/cpi_hist.csv                consumer prices (CPI-U, all items, seasonally adjusted), monthly from 1947
  data/raw/debt_q_hist.csv             total public debt (GFDEBTN, millions of dollars), quarterly from 1966
  data/raw/rates_hist.csv              federal funds rate (FEDFUNDS, from 1954), 10-year Treasury yield (GS10,
                                       from 1953), monthly; 30-year mortgage rate (MORTGAGE30US, weekly, from 1971);
                                       unemployment rate (UNRATE, monthly, from 1948) and
                                       total nonfarm payroll jobs (BLS CES via FRED PAYEMS, thousands, from 1939)
and from the U.S. Treasury (Fiscal Data, Historical Debt Outstanding):
  data/raw/debt_a_hist.csv             total debt at the end of each fiscal year, from 1790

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


DEBT_Q_FILE = config.RAW_DIR / "debt_q_hist.csv"
DEBT_A_FILE = config.RAW_DIR / "debt_a_hist.csv"
DEBT_HIST_URL = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v2/accounting/od/debt_outstanding"


def collect_debt_history() -> None:
    import fred
    from pipeline_utils import request_with_retry
    q = fred.parse_fred_csv(fred.fetch_series("GFDEBTN", "1966-01-01"), "GFDEBTN", "debt")
    print(f"Quarterly debt: {len(q)} quarters, {q['date'].min()} to {q['date'].max()}")
    write_csv_if_changed(q[["date", "value"]], DEBT_Q_FILE)
    rows = request_with_retry("GET", DEBT_HIST_URL, params={
        "fields": "record_date,debt_outstanding_amt", "sort": "record_date", "page[size]": 1000}).json()["data"]
    a = pd.DataFrame(rows).rename(columns={"debt_outstanding_amt": "debt_dollars"})
    a["debt_dollars"] = pd.to_numeric(a["debt_dollars"], errors="coerce")
    print(f"Annual debt: {len(a)} fiscal years, {a['record_date'].min()} to {a['record_date'].max()}")
    write_csv_if_changed(a[["record_date", "debt_dollars"]], DEBT_A_FILE)


RATES_FILE = config.RAW_DIR / "rates_hist.csv"


def collect_rates_history() -> None:
    import fred
    frames = []
    for sid, key in (("FEDFUNDS", "fed_funds"), ("GS10", "treasury_10y"), ("MORTGAGE30US", "mortgage_30y"),
                     ("UNRATE", "unemployment"), ("PAYEMS", "payrolls")):
        d = fred.parse_fred_csv(fred.fetch_series(sid, "1947-01-01"), sid, key)
        print(f"{sid}: {len(d)} observations, {d['date'].min()} to {d['date'].max()}")
        frames.append(d)
    write_csv_if_changed(pd.concat(frames)[["key", "date", "value"]], RATES_FILE)


AFFORD_FILE = config.RAW_DIR / "affordability_raw.csv"
AFFORD_SERIES = {   # FRED id -> key (all public U.S. government or Freddie Mac data)
    "MSPUS": "median_home_price",            # Census/HUD, median sales price of houses sold, quarterly, 1963-
    "MEFAINUSA646N": "median_family_income", # Census, median family income (current dollars), annual, 1953-
    "MEHOINUSA646N": "median_household_income",  # Census, median household income, annual, 1984-
    "AHETPI": "hourly_earnings",             # BLS, avg hourly earnings, production & nonsupervisory, 1964-
    "CUSR0000SEHA": "cpi_rent",              # BLS CPI, rent of primary residence
    "CUSR0000SAF11": "cpi_food_home",        # BLS CPI, food at home (groceries)
    "CUSR0000SETB01": "cpi_gasoline",        # BLS CPI, gasoline
    "CUSR0000SEHF01": "cpi_electricity",     # BLS CPI, electricity
}


def collect_affordability() -> None:
    import fred
    frames = []
    for sid, key in AFFORD_SERIES.items():
        try:
            d = fred.parse_fred_csv(fred.fetch_series(sid, "1947-01-01"), sid, key)
            print(f"{sid}: {len(d)} observations, {d['date'].min()} to {d['date'].max()}")
            frames.append(d)
        except Exception as err:          # one missing series must not stop the rest
            print(f"{sid} skipped: {err}")
    # Car insurance prices are not on FRED, so they come straight from the BLS API (CPI motor vehicle
    # insurance, not seasonally adjusted; the dashboard uses it only as a year-over-year change).
    try:
        from collect_bls import fetch_bls, parse_bls_response
        key = os.environ.get("BLS_API_KEY")
        span = 19 if key else 9                      # BLS allows 20 years a request with a key, 10 without
        end = pd.Timestamp.now().year
        rows = []
        for stop in (end, end - span - 1):
            data = fetch_bls(["CUUR0000SETE"], stop - span, stop, key)
            rows.append(parse_bls_response(data))
        ins = pd.concat(rows).dropna(subset=["value"]).drop_duplicates("date")
        ins = ins.assign(key="cpi_car_insurance")[["key", "date", "value"]].sort_values("date")
        print(f"BLS car insurance: {len(ins)} months, {ins['date'].min()} to {ins['date'].max()}")
        frames.append(ins)
    except Exception as err:
        print(f"BLS car insurance skipped: {err}")
    if frames:
        write_csv_if_changed(pd.concat(frames)[["key", "date", "value"]], AFFORD_FILE)


def main() -> int:
    collect_cpi()   # FRED needs no key
    try:
        collect_affordability()
    except Exception as err:
        print(f"Affordability history skipped: {err}")
    try:
        collect_rates_history()
    except Exception as err:
        print(f"Rates history skipped: {err}")
    try:
        collect_debt_history()
    except Exception as err:   # never block the GDP history over the debt history
        print(f"Debt history skipped: {err}")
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
