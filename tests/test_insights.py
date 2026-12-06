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


@pytest.mark.parametrize("ratio, expected", [
    (45, "Significantly undervalued"), (50, "Significantly undervalued"), (60, "Modestly undervalued"),
    (80, "Fair value"), (90, "Fair value"), (100, "Modestly overvalued"), (240, "Significantly overvalued"),
])
def test_buffett_bands(ratio, expected):
    assert I.buffett_band(ratio)[0] == expected


def test_valuation_insight_reports_trend_and_estimate():
    quarters = pd.date_range("1950-01-01", "2026-04-01", freq="QS")
    val_q = pd.DataFrame({
        "date": quarters, "quarter": pd.PeriodIndex(quarters, freq="Q").astype(str),
        "equities_t": 1.0, "gdp_t": 1.0,
        "buffett_pct": np.linspace(60, 230, len(quarters)),
        "trend_pct": np.linspace(60, 150, len(quarters)),
        "vs_trend_pct": 10.0, "trend_sd": 1.0,
    })
    est = pd.DataFrame([{"as_of": "2026-12-04", "based_on_quarter": "2026Q2", "index_change_pct": 8.0,
                         "equities_t": 84.0, "gdp_quarter": "2026Q3", "gdp_t": 32.8, "buffett_pct": 256.0,
                         "vs_trend_pct": 66.0, "trend_sd": 2.1, "percentile": 100.0}])
    q, ytd = I.make_periods(monthly_frame())
    ins = I.valuation_insight(val_q, est, ytd)
    assert ins.status == "Significantly overvalued" and ins.tone == "orange"
    assert "256% of GDP" in ins.headline and "66% above its long-run trend" in ins.headline
    assert ("End of Q4 2025", ins.facts[2][1]) == ins.facts[2]           # compared with the end of last year
    assert "S&P 500's +8.0% change" in ins.note


def test_rank_text():
    val_q = pd.DataFrame({"date": pd.date_range("1950-01-01", periods=5, freq="QS"),
                          "quarter": ["1950Q1", "1950Q2", "1950Q3", "1950Q4", "1951Q1"],
                          "buffett_pct": [50, 60, 70, 80, 255]})
    assert I.rank_text(val_q, 260) == "highest of all 5 quarters since 1950"
    assert I.rank_text(val_q, 248) == "above all but 1 of 5 quarters since 1950 (Q1 1951)"
    assert I.rank_text(val_q, 55) == "higher than 1 of 5 quarters since 1950"


# ---------------------------------------------------------------------------
# Federal debt
# ---------------------------------------------------------------------------
def debt_series(rates: dict[str, float], start="2024-12-02", end="2026-12-03", freeze=None):
    """Daily debt ($ billions) on business days; `rates` maps a start date to $ billions added
    per business day from then on. freeze=(a, b) holds debt flat between two dates."""
    days = pd.bdate_range(start, end)
    level, out, rate = 36000.0, [], 0.0
    for d in days:
        for when, r in rates.items():
            if d >= pd.Timestamp(when):
                rate = r
        frozen = freeze and pd.Timestamp(freeze[0]) <= d <= pd.Timestamp(freeze[1])
        level += 0 if frozen else rate
        out.append(level)
    return pd.DataFrame({"date": days, "total_b": out})


def periods_through_nov_2026():
    return I.make_periods(pd.DataFrame({"date": pd.date_range("2024-01-01", "2026-11-01", freq="MS"),
                                        "nonfarm": 1.0}))


def test_debt_faster_slower_and_similar():
    q, ytd = periods_through_nov_2026()
    faster = I.debt_insight(debt_series({"2024-12-01": 5.0, "2026-10-01": 8.0}), q)
    assert faster.status == "Borrowing faster" and faster.tone == "orange"
    assert "60% more than" in faster.headline and "same span of Q3 2026" in faster.headline
    slower = I.debt_insight(debt_series({"2024-12-01": 5.0, "2026-10-01": 3.0}), q)
    assert slower.status == "Borrowing slower" and slower.tone == "blue"
    steady = I.debt_insight(debt_series({"2024-12-01": 5.0}), ytd)
    assert steady.status == "Borrowing at a similar pace"
    # Year to date counts from Dec 31 of the prior year and compares the same span of the prior year.
    assert steady.facts[0][0] == "Debt added" and steady.headline.startswith("Federal debt rose $1.21T in 2026 so far")  # 242 business days x $5B
    assert any(label == "Same span, 2025" for label, _ in steady.facts)


def test_debt_limit_freeze_is_flagged():
    q, ytd = periods_through_nov_2026()
    # Frozen through the end of the period.
    held = I.debt_insight(debt_series({"2024-12-01": 5.0}, freeze=("2026-09-01", "2026-12-31")), q)
    assert held.status == "Held by the debt limit" and held.tone == "gray"
    # A freeze earlier in the comparison year, lifted inside the same span: totals are comparable.
    lifted = I.debt_insight(debt_series({"2024-12-01": 5.0, "2025-07-01": 9.0, "2025-09-01": 5.0},
                                        freeze=("2025-02-01", "2025-06-30")), ytd)
    assert "froze borrowing during part of 2025" in lifted.note and "comparable" in lifted.note


def test_debt_card_without_data():
    q, _ = periods_through_nov_2026()
    assert I.debt_insight(None, q).status == "No data"
