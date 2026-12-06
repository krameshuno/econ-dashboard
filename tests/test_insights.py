"""Tests for the Insights rules and periods."""

import numpy as np
import pandas as pd
import pytest

import config
import insights as I


@pytest.mark.parametrize("breadth, top3, total, expected", [
    (77, 55, 2.4, "Broad growth"),          # many industries, growth spread out
    (64, 71, 2.2, "Mixed growth"),          # many industries, but top three dominate
    (59, 50, 2.5, "Mixed growth"),          # between the breadth cutoffs
    (64, 85, 2.5, "Narrow growth"),         # top three supply over 80%
    (36, np.nan, 0.1, "Narrow growth"),     # few industries; top-three share undefined
    (68, np.nan, 0.3, "Broad growth"),      # tiny growth: breadth alone decides
    (40, np.nan, -0.5, "Economy shrinking"),
])
def test_classify_breadth(breadth, top3, total, expected):
    status, tone, reason = I.classify_breadth(breadth, top3, total)
    assert status == expected
    assert tone == {"Broad growth": "blue", "Mixed growth": "gray"}.get(status, "orange")
    assert reason


def monthly_frame():
    dates = pd.date_range("2025-01-01", "2026-11-01", freq="MS")
    n = len(dates)
    df = pd.DataFrame({
        "date": dates,
        "nonfarm": 159000 + np.arange(n) * 50.0,
        "payroll_change": [50.0] * 21 + [100.0, -20.0],      # Oct +100, Nov -20 in 2026
        "unemployment": [4.2] * (n - 1) + [4.0],
        "ahe_yoy": [3.5] * n,
        "cpi_yoy": [3.0] * 15 + [4.0] * 6 + [np.nan, np.nan],  # inflation jumps from Apr 2026
        "nonfarm_preliminary": [False] * (n - 2) + [True, True],
    })
    df["real_wage_growth"] = df["ahe_yoy"] - df["cpi_yoy"]
    return df


def test_periods_follow_latest_month():
    q, ytd = I.make_periods(monthly_frame())
    assert q.label == "Q4 2026" and q.compare_label == "Q3 2026"
    assert (q.start, q.end) == (pd.Timestamp("2026-10-01"), pd.Timestamp("2026-12-31"))
    assert ytd.label == "2026 through November" and ytd.compare_label == "the same months of 2025"
    assert ytd.compare_end == pd.Timestamp("2025-11-30")


def test_jobs_insight_compares_averages():
    m = monthly_frame()
    q, ytd = I.make_periods(m)
    ins = I.jobs_insight(m, q)
    assert ins.status == "Hiring slowing"          # 40K a month vs 50K in Q3
    assert "added 80K jobs" in ins.headline
    assert ("Months with job losses", "1 of 2") in ins.facts
    assert ins.note and "preliminary" in ins.note


def test_wages_insight_falls_back_and_flags_turns():
    m = monthly_frame()
    q, ytd = I.make_periods(m)
    qi = I.wages_insight(m, q)                     # Q4 has no CPI: uses Q3
    assert qi.status == "Inflation outpacing pay" and "uses Q3 2026" in qi.note
    yi = I.wages_insight(m, ytd)                   # Jan-Mar +0.5, Apr-Sep -0.5: average negative
    assert yi.status == "Inflation outpacing pay"
    assert ("Gap (wages minus inflation)", "-0.2 pts") in yi.facts


def test_yield_insight_counts_inverted_days():
    days = pd.bdate_range("2026-01-01", "2026-12-03")
    spread = np.where(days < pd.Timestamp("2026-03-01"), -0.1, 0.2)
    rates = pd.DataFrame({"date": days, "spread_10y2y": spread, "spread_10y3m": spread + 0.3,
                          "fed_lower": 3.75, "fed_upper": 4.0})
    q, ytd = I.make_periods(monthly_frame())
    yi = I.yield_insight(rates, ytd)
    inverted = int((days < pd.Timestamp("2026-03-01")).sum())
    assert yi.status == "Not inverted"
    assert (f"Days inverted (10y–2y below zero)", f"{inverted} of {len(days)}") in yi.facts
    assert I.yield_insight(rates.assign(spread_10y2y=-0.3), q).status == "Inverted"


def test_gdp_insight_uses_latest_industry_quarter():
    rows = []
    for qtr, n_pos in (("2026Q1", 12), ("2026Q2", 16)):
        for i, code in enumerate(config.INDUSTRY_GROUPS):
            rows.append({"quarter": qtr, "industry_code": code, "industry": config.INDUSTRY_GROUPS[code][0],
                         "contribution": 0.2 if i < n_pos else -0.05})
    contrib = pd.DataFrame(rows)
    gdp_q = pd.DataFrame({"quarter": ["2026Q2", "2026Q3"], "gdp_growth": [2.0, 3.0]})
    q, ytd = I.make_periods(monthly_frame())
    gi = I.gdp_insight(gdp_q, contrib, q)
    assert "Q2 2026" in gi.headline and "not published yet" in gi.note
    assert ("Industries adding to growth", "16 of 22 (73%)") in gi.facts
    assert gi.status == "Broad growth"
    yi = I.gdp_insight(gdp_q, contrib, ytd)
    assert "Q1 2026" in yi.headline and "Q2 2026" in yi.headline
