"""Affordability measures, computed from public U.S. data (Census, HUD, BLS, Freddie Mac via FRED).

Housing (quarterly, from 1971, when Freddie Mac's 30-year mortgage rate begins):
  payment_share_pct   monthly principal and interest on the median-priced home (Census/HUD median sales
                      price of houses sold), 20% down, 30-year fixed at Freddie Mac's average rate, as a
                      percent of median family income (Census). The National Association of Realtors uses
                      the same set-up for its index.
  affordability_index 25 / payment_share * 100: 100 means a median-income family can just afford the payment
                      under the common rule of spending no more than 25% of income on it; above 100 is more
                      affordable, below 100 less.
  price_to_income     median home price divided by median family income.

Limits, shown on the dashboard: Census publishes median income once a year, about nine months after the
year ends, so the latest quarters carry income forward with the growth in average hourly earnings (BLS) and
are flagged as estimates. The home price is for houses sold (new and existing, Census/HUD), and every measure
is national. Taxes, insurance and mortgage insurance are not included.

Everyday costs (monthly): year-over-year change in the consumer price index for rent, groceries, gasoline,
electricity and car insurance, next to the change in average hourly earnings.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

import config

RAW = config.RAW_DIR / "affordability_raw.csv"
RATES = config.RAW_DIR / "rates_hist.csv"
OUT_Q = config.PROCESSED_DIR / "affordability_quarterly.csv"
OUT_M = config.PROCESSED_DIR / "affordability_monthly.csv"
OUT_SRC = config.PROCESSED_DIR / "affordability_sources.csv"
# key -> (what, source, how often, when it is usually published)
SOURCES = {
    "median_home_price": ("Median price of houses sold", "U.S. Census Bureau and HUD, New Residential Sales "
                          "(FRED MSPUS)", "Quarterly", "About 4 weeks after the quarter ends; revised later"),
    "mortgage_30y": ("30-year fixed mortgage rate", "Freddie Mac Primary Mortgage Market Survey (FRED MORTGAGE30US)",
                     "Weekly", "Every Thursday"),
    "median_family_income": ("Median family income", "U.S. Census Bureau, Income in the United States "
                             "(FRED MEFAINUSA646N)", "Yearly", "September of the following year (about 9 months late)"),
    "hourly_earnings": ("Average hourly earnings (production and nonsupervisory workers)", "BLS, Employment "
                        "Situation (FRED AHETPI)", "Monthly", "First Friday of the next month"),
    "cpi_rent": ("Rent prices", "BLS Consumer Price Index, rent of primary residence (FRED CUSR0000SEHA)", "Monthly",
                 "About 2 weeks after the month ends"),
    "cpi_food_home": ("Grocery prices", "BLS Consumer Price Index, food at home (FRED CUSR0000SAF11)", "Monthly",
                      "About 2 weeks after the month ends"),
    "cpi_gasoline": ("Gasoline prices", "BLS Consumer Price Index, gasoline (FRED CUSR0000SETB01)", "Monthly",
                     "About 2 weeks after the month ends"),
    "cpi_electricity": ("Electricity prices", "BLS Consumer Price Index, electricity (FRED CUSR0000SEHF01)",
                        "Monthly", "About 2 weeks after the month ends"),
    "cpi_car_insurance": ("Car insurance prices", "BLS Consumer Price Index, motor vehicle insurance "
                          "(BLS CUUR0000SETE)", "Monthly", "About 2 weeks after the month ends"),
}
COSTS = {"cpi_rent": "Rent", "cpi_food_home": "Groceries", "cpi_gasoline": "Gasoline",
         "cpi_electricity": "Electricity", "cpi_car_insurance": "Car insurance"}


def _series(df: pd.DataFrame, key: str) -> pd.Series:
    s = df[df["key"] == key].set_index("date")["value"].dropna()
    s.index = pd.to_datetime(s.index)
    return s.sort_index()


def payment(price, rate_pct, down=0.20, years=30):
    """Monthly principal and interest on a fixed-rate loan."""
    r = rate_pct / 100 / 12
    n = years * 12
    loan = price * (1 - down)
    return loan * r * (1 + r) ** n / ((1 + r) ** n - 1)


def build() -> tuple[pd.DataFrame | None, pd.DataFrame | None]:
    if not RAW.exists():
        print("affordability: no data yet (run collect_bea_history.py).")
        return None, None
    raw = pd.read_csv(RAW)
    price = _series(raw, "median_home_price")
    fam = _series(raw, "median_family_income")
    ahe = _series(raw, "hourly_earnings")
    q = None
    if len(price) and len(fam) and RATES.exists():
        rates = pd.read_csv(RATES, parse_dates=["date"])
        mort = rates[rates["key"] == "mortgage_30y"].set_index("date")["value"].dropna().resample("QS").mean()
        p = price.resample("QS").last()
        # Annual income placed mid-year and spread across quarters; after the last published year it grows
        # with average hourly earnings (flagged as an estimate).
        inc_q = fam.copy()
        inc_q.index = inc_q.index + pd.DateOffset(months=6)
        idx = p.index
        inc = inc_q.reindex(inc_q.index.union(idx)).interpolate("time").reindex(idx)
        last_pub = inc_q.index.max()
        est = idx > last_pub
        if est.any() and len(ahe):
            a = ahe.resample("QS").mean()
            base = a.reindex(a.index.union([last_pub])).interpolate("time").get(last_pub)
            for t in idx[est]:
                g = a.get(t)
                inc[t] = fam.iloc[-1] * (g / base) if g is not None and base else np.nan
        q = pd.DataFrame({"median_home_price": p, "median_family_income": inc, "mortgage_rate_pct": mort.reindex(idx)})
        q["monthly_payment"] = payment(q["median_home_price"], q["mortgage_rate_pct"])
        q["payment_share_pct"] = q["monthly_payment"] / (q["median_family_income"] / 12) * 100
        q["affordability_index"] = 25 / q["payment_share_pct"] * 100
        q["price_to_income"] = q["median_home_price"] / q["median_family_income"]
        q["income_estimated"] = est
        q = q.dropna(subset=["payment_share_pct"]).round(3)
        q.insert(0, "quarter", q.index.to_period("Q").astype(str))
        q = q.reset_index(drop=True)
        q.to_csv(OUT_Q, index=False)
    m = None
    if len(ahe):
        cols = {"hourly_earnings": ahe.resample("MS").mean()}
        for k in COSTS:
            s = _series(raw, k)
            if len(s):
                cols[k] = s.resample("MS").mean()
        m = pd.DataFrame(cols)
        for k in cols:
            m[f"{k}_yoy"] = (m[k] / m[k].shift(12) - 1) * 100
        m = m.dropna(subset=["hourly_earnings_yoy"]).round(3)
        m.insert(0, "date", m.index.strftime("%Y-%m-%d"))
        m = m.reset_index(drop=True)
        m.to_csv(OUT_M, index=False)
    # What each input covers, so the page can say exactly which period every number is valid for.
    rows = []
    rates = pd.read_csv(RATES, parse_dates=["date"]) if RATES.exists() else pd.DataFrame(columns=["key", "date"])
    for key, (what, src, freq, pub) in SOURCES.items():
        sr = rates[rates["key"] == key]["date"] if key == "mortgage_30y" else _series(raw, key).index
        if len(sr) == 0:
            latest = "not available"
        else:
            d = pd.Timestamp(max(sr))
            latest = (f"{d.year}" if freq == "Yearly" else f"{d.to_period('Q')}" if freq == "Quarterly"
                      else d.strftime("%b %-d, %Y") if freq == "Weekly" else d.strftime("%b %Y"))
        rows.append({"measure": what, "source": src, "frequency": freq, "latest_period": latest, "published": pub})
    pd.DataFrame(rows).to_csv(OUT_SRC, index=False)
    print(f"affordability: {0 if q is None else len(q)} quarters, {0 if m is None else len(m)} months")
    return q, m


if __name__ == "__main__":
    build()
