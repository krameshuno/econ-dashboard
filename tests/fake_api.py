"""Build synthetic responses shaped like the BLS and BEA APIs.

The numbers are made up. They exist only so the tests can check parsing and
arithmetic without network access; they never go into data/.
"""

from __future__ import annotations

import pandas as pd

import config


def bls_response(end_year: int = 2026, end_month: int = 10, start_year: int = 2021,
                 missing: dict[str, str] | None = None, overrides: dict | None = None) -> dict:
    """A REQUEST_SUCCEEDED payload with every configured series.

    missing:   {key: "YYYY-MM"} months reported as "-" (unavailable)
    overrides: {(key, "YYYY-MM"): value} to simulate revisions
    """
    missing = missing or {}
    overrides = overrides or {}
    series_list = []
    for i, (key, (sid, _, _)) in enumerate(config.BLS_SERIES.items()):
        data = []
        n = 0
        for year in range(start_year, end_year + 1):
            last_month = end_month if year == end_year else 12
            for month in range(1, last_month + 1):
                n += 1
                ym = f"{year}-{month:02d}"
                value = 100.0 + i + 0.5 * n           # simple rising series
                value = overrides.get((key, ym), value)
                text = "-" if missing.get(key) == ym else f"{value:.1f}"
                notes = [{}]
                if key == "nonfarm" and year == end_year and month >= end_month - 1:
                    notes = [{"code": "P", "text": "preliminary"}]
                data.append({"year": str(year), "period": f"M{month:02d}",
                             "periodName": "", "value": text, "footnotes": notes})
            if year < end_year:
                data.append({"year": str(year), "period": "M13", "periodName": "Annual",
                             "value": "999", "footnotes": [{}]})
        series_list.append({"seriesID": sid, "data": list(reversed(data))})
    return {"status": "REQUEST_SUCCEEDED", "responseTime": 50,
            "message": ["No Data Available for Series X Year: 2027"],
            "Results": {"series": series_list}}


def bea_gdp_response(quarters: dict[str, float]) -> dict:
    data = []
    for period, value in quarters.items():
        data.append({"TableName": "T10101", "SeriesCode": "A191RL", "LineNumber": "1",
                     "LineDescription": "Gross domestic product", "TimePeriod": period,
                     "DataValue": f"{value}", "NoteRef": "T10101"})
        data.append({"TableName": "T10101", "SeriesCode": "DPCERL", "LineNumber": "2",
                     "LineDescription": "Personal consumption expenditures",
                     "TimePeriod": period, "DataValue": "9.9", "NoteRef": "T10101"})
    return {"BEAAPI": {"Request": {}, "Results": {"Data": data}}}


def bea_industry_response(contribs: dict[str, dict[str, float]],
                          rename_codes: dict[str, str] | None = None) -> dict:
    """contribs: {"2026Q2": {"11": 0.1, ...}}. Roman-numeral quarters, as BEA sends them."""
    rename_codes = rename_codes or {}
    roman = {1: "I", 2: "II", 3: "III", 4: "IV"}
    data = []
    for quarter, values in contribs.items():
        year, q = quarter.split("Q")
        total = sum(values.values())
        data.append({"TableID": "13", "Frequency": "Q", "Year": year, "Quarter": roman[int(q)],
                     "Industry": "GDP", "IndustrYDescription": "Gross domestic product",
                     "DataValue": f"{total:.2f}", "NoteRef": "13"})
        # A sub-industry that must NOT be picked up as a group.
        data.append({"TableID": "13", "Frequency": "Q", "Year": year, "Quarter": roman[int(q)],
                     "Industry": "521CI", "IndustrYDescription": "Federal Reserve banks, credit intermediation",
                     "DataValue": "0.50", "NoteRef": "13"})
        for code, value in values.items():
            label, prefix = config.INDUSTRY_GROUPS[code]
            data.append({"TableID": "13", "Frequency": "Q", "Year": year,
                         "Quarter": roman[int(q)], "Industry": rename_codes.get(code, code),
                         "IndustrYDescription": prefix.capitalize() + " (sample)",
                         "DataValue": f"{value:.2f}", "NoteRef": "13"})
    return {"BEAAPI": {"Request": {}, "Results": [{"Statistic": "Contributions", "Data": data}]}}


def fred_csv(series_id: str, start: str = "2021-01-02", end: str = "2026-11-28",
             base: float = 220000, missing: tuple = ()) -> str:
    """FRED's CSV download: observation_date plus one value column, '.' for missing."""
    import pandas as pd
    weeks = pd.date_range(start, end, freq="W-SAT")
    lines = [f"observation_date,{series_id}"]
    for i, d in enumerate(weeks):
        day = d.strftime("%Y-%m-%d")
        value = "." if day in missing else f"{base + 1000 * (i % 7):.0f}"
        lines.append(f"{day},{value}")
    return "\n".join(lines) + "\n"


def fred_rates_csv(series_id: str, start: str = "2021-01-01", end: str = "2026-12-04") -> str:
    """Fake daily rate series. Target-range series cover every calendar day; the rest only
    weekdays, with 2026-11-26 (a market holiday) reported as '.'. The Fed cuts 0.25 on
    2026-10-29."""
    import pandas as pd
    daily = series_id in ("DFEDTARU", "DFEDTARL")
    days = pd.date_range(start, end, freq="D" if daily else "B")
    base = {"DFEDTARU": 4.25, "DFEDTARL": 4.00, "EFFR": 4.08, "DGS1MO": 4.3, "DGS3MO": 4.25,
            "DGS6MO": 4.1, "DGS1": 3.9, "DGS2": 3.7, "DGS5": 3.8, "DGS10": 4.2, "DGS20": 4.65, "DGS30": 4.6}[series_id]
    lines = [f"observation_date,{series_id}"]
    for i, d in enumerate(days):
        day = d.strftime("%Y-%m-%d")
        v = base - (0.25 if day >= "2026-10-29" and series_id in ("DFEDTARU", "DFEDTARL", "EFFR") else 0)
        if not daily and series_id != "EFFR":
            v += 0.01 * (i % 5)
        lines.append(f"{day},{'.' if (day == '2026-11-26' and not daily) else f'{v:.2f}'}")
    return "\n".join(lines) + "\n"


def fred_valuation_csv(series_id: str, start: str = "1950-01-01") -> str:
    """Fake Buffett Indicator inputs. Equities ($ millions) grow faster than GDP ($ billions),
    so the ratio climbs from 50% to 250% across 1950-Q2 2026. GDP runs one quarter ahead
    (Q3 2026), and the S&P 500 is 10% higher on 2026-12-04 than on 2026-06-30."""
    import numpy as np
    import pandas as pd
    lines = [f"observation_date,{series_id}"]
    if series_id == "SP500":
        days = pd.bdate_range("2025-01-01", "2026-12-04")
        for d in days:
            v = 5000.0 if d <= pd.Timestamp("2026-06-30") else 5500.0
            lines.append(f"{d:%Y-%m-%d},{v:.2f}")
        return "\n".join(lines) + "\n"
    end = "2026-04-01" if series_id == "NCBEILQ027S" else "2026-07-01"
    quarters = pd.date_range(start, end, freq="QS")
    n = len(pd.date_range(start, "2026-04-01", freq="QS"))
    for i, d in enumerate(quarters):
        gdp_b = 300.0 * (1.015 ** i)                     # $ billions
        ratio = 0.5 + 2.0 * min(i, n - 1) / (n - 1)      # 0.5 -> 2.5
        value = gdp_b if series_id == "GDP" else gdp_b * ratio * 1000   # equities in $ millions
        lines.append(f"{d:%Y-%m-%d},{value:.1f}")
    return "\n".join(lines) + "\n"


DEBT_END = "2026-12-03"


def treasury_debt_pages(end: str = DEBT_END, page_size: int = 5000) -> list[dict]:
    """Fake Debt to the Penny pages. Debt rises $5 billion every business day from
    $4.2 trillion on 1993-04-01; the public/intragovernmental split starts in October 2001
    (earlier rows report "null"), with the public holding 80%."""
    import pandas as pd
    days = pd.bdate_range("1993-04-01", end)
    rows = []
    for i, d in enumerate(days):
        total = 4.2e12 + 5e9 * i + 0.37
        split = d >= pd.Timestamp("2001-10-01")
        rows.append({
            "record_date": f"{d:%Y-%m-%d}",
            "tot_pub_debt_out_amt": f"{total:.2f}",
            "debt_held_public_amt": f"{0.8 * total:.2f}" if split else "null",
            "intragov_hold_amt": f"{0.2 * total:.2f}" if split else "null",
        })
    chunks = [rows[i:i + page_size] for i in range(0, len(rows), page_size)]
    return [{"data": c, "meta": {"count": len(c), "total-count": len(rows), "total-pages": len(chunks)}}
            for c in chunks]


def fred_debt_gdp_csv(series_id: str, start: str = "1966-01-01") -> str:
    """Fake quarterly debt-to-GDP: total from 40% to 120% (1966 to Q3 2026), public 80% of that."""
    import pandas as pd
    quarters = pd.date_range(start, "2026-07-01", freq="QS")
    lines = [f"observation_date,{series_id}"]
    for i, d in enumerate(quarters):
        total = 40 + 80 * i / (len(quarters) - 1)
        v = total if series_id == "GFDEGDQ188S" else 0.8 * total
        lines.append(f"{d:%Y-%m-%d},{v:.3f}")
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Treasury yield curve CSV and auctions (made-up numbers)
# ---------------------------------------------------------------------------
TREASURY_HEADER = ("Date,\"1 Mo\",\"1.5 Month\",\"2 Mo\",\"3 Mo\",\"4 Mo\",\"6 Mo\",\"1 Yr\",\"2 Yr\",\"3 Yr\","
                   "\"5 Yr\",\"7 Yr\",\"10 Yr\",\"20 Yr\",\"30 Yr\"")


def treasury_curve_csv(year: int) -> str:
    """Two days per year, newest first as the Treasury lists them; the 20-year pays the most."""
    if year < 2026:
        return TREASURY_HEADER + "\n12/31/2025,4.30,4.29,4.28,4.25,4.22,4.18,4.05,3.95,3.97,4.05,4.20,4.40,4.90,4.85\n"
    return (TREASURY_HEADER + "\n"
            "12/11/2026,4.31,4.32,4.33,4.36,4.40,4.54,4.70,4.78,4.75,4.78,4.85,4.93,5.35,5.30\n"
            "12/10/2026,4.29,4.30,4.31,4.34,4.39,4.52,4.69,4.78,4.74,4.77,4.83,4.92,5.33,5.31\n")


def treasury_auctions_response() -> dict:
    def rec(when, kind, term, original="", tips="No", frn="No", cmb="No"):
        return {"auction_date": when, "security_type": kind, "security_term": term,
                "original_security_term": original or term, "cusip": "912797XX0",
                "inflation_index_security": tips, "floating_rate": frn, "cash_management_bill_ind": cmb}
    return {"data": [
        rec("2026-12-08", "Bill", "13-Week"), rec("2026-12-15", "Bill", "13-Week"),
        rec("2026-12-08", "Bill", "26-Week"), rec("2026-12-15", "Bill", "26-Week"),
        rec("2026-12-09", "Note", "9-Year 11-Month", original="10-Year"),
        rec("2026-12-10", "Bond", "29-Year 11-Month", original="30-Year"),
        rec("2026-12-17", "Note", "2-Year"),
        rec("2026-12-18", "Note", "5-Year", tips="Yes"),          # TIPS: left out
        rec("2026-12-16", "Bill", "42-Day", cmb="Yes") | {"cash_management_bill_cmb": "Yes"},            # cash management bill: left out
        rec("2026-11-19", "Bond", "20-Year"),
    ], "meta": {"total-pages": 1}}


def fred_tech_csv(series_id: str, start: str = "2019-01-01") -> str:
    """Fake FRED tech job series. Indeed indexes are daily (Feb 2020 onward) through 2026-12-19;
    CES runs through November 2026. Computer systems design
    employment rises 2 thousand a month, so every month adds +2.0K."""
    import pandas as pd
    lines = [f"observation_date,{series_id}"]
    if series_id.startswith("IHLIDX"):
        for i, d in enumerate(pd.date_range("2020-02-01", "2026-12-19", freq="D")):
            v = (100 + 0.02 * i) if series_id == "IHLIDXUS" else (100 + 60 * (i < 900) - 0.01 * i)
            lines.append(f"{d:%Y-%m-%d},{v:.5f}")
        return "\n".join(lines) + "\n"
    base = {"CES6054150001": 2500.0, "USINFO": 2950.0}[series_id]
    for i, d in enumerate(pd.date_range(start, "2026-11-01", freq="MS")):
        v = base + 2.0 * i if series_id == "CES6054150001" else base + (i % 6)
        lines.append(f"{d:%Y-%m-%d},{v:.1f}")
    return "\n".join(lines) + "\n"


def bls_jolts_response(series_ids, start_year: int = 2019, end_year: int = 2026, end_month: int = 10,
                       skip=()) -> dict:
    """JOLTS-shaped BLS API payload: monthly values through October 2026 plus an annual row.
    Total openings are 7,000K; each industry 100K plus its position in the list."""
    out = []
    for n, sid in enumerate(series_ids):
        if sid in skip:
            continue
        base = 7000 if sid.startswith("JTS000000") else (120 if sid == "JTS510000000000000JOL" else
                                                          90 if sid.endswith("HIL") else 100 + n)
        data = []
        for y in range(start_year, end_year + 1):
            for m in range(1, (end_month if y == end_year else 12) + 1):
                data.append({"year": str(y), "period": f"M{m:02d}", "value": str(base + m % 6), "footnotes": [{}]})
            data.append({"year": str(y), "period": "M13", "value": "999", "footnotes": [{}]})
        out.append({"seriesID": sid, "data": list(reversed(data))})
    return {"status": "REQUEST_SUCCEEDED", "message": [], "Results": {"series": out}}


def indeed_types_csv(end: str = "2026-12-04") -> str:
    """Indeed postings by job type: daily rows for two tech types and one non-tech type.
    Software development postings grow 10% a year; data and analytics stay flat."""
    import pandas as pd
    lines = ["date,jobcountry,indeed_job_postings_index,variable,display_name"]
    days = pd.date_range("2020-02-01", end, freq="D")
    for name, growth in (("Software Development", 0.10), ("Data & Analytics", 0.0), ("Nursing", 0.5),
                         ("Retail", -0.2)):
        for i, d in enumerate(days):
            v = 100 * (1 + growth) ** (i / 365)
            for var in ("total postings", "new postings"):
                lines.append(f"{d:%Y-%m-%d},US,{v:.2f},{var},{name}")
    return "\n".join(lines) + "\n"


def fred_adp_csv(series_id: str, start: str = "2018-01-01") -> str:
    """ADP series in persons: monthly totals and groups grow steadily; weekly totals step up."""
    weekly = series_id.startswith("ADPW")
    dates = pd.date_range("2025-01-04" if weekly else start, "2026-12-19" if weekly else "2026-11-01",
                          freq="W-SAT" if weekly else "MS")
    base = 132_000_000 if "NUS" in series_id else 2_000_000 + (abs(hash(series_id)) % 9) * 500_000
    step = 30_000 if weekly else (40_000 if "NUS" in series_id else 3_000)
    values = [base + step * i for i in range(len(dates))]
    lines = [f"observation_date,{series_id}"] + [f"{d:%Y-%m-%d},{v}" for d, v in zip(dates, values)]
    return "\n".join(lines) + "\n"
