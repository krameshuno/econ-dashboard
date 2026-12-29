"""Tests for collection, processing, and the dashboard, using synthetic API responses."""

import json
import shutil
from datetime import date

import numpy as np
import pandas as pd
import pytest

import collect_adp
import collect_bea
import collect_bls
import collect_claims
import collect_debt
import collect_treasury
import collect_rates
import collect_tech
import collect_valuation
import config
import process
from tests import fake_api


@pytest.fixture(autouse=True)
def clean_data_dir():
    shutil.rmtree(config.DATA_DIR, ignore_errors=True)
    config.DATA_DIR.mkdir(parents=True)
    yield


def run_bls(monkeypatch, response):
    monkeypatch.setattr(collect_bls, "fetch_bls", lambda *a, **k: response)
    assert collect_bls.main() == 0


def run_debt(monkeypatch, end=fake_api.DEBT_END):
    pages = fake_api.treasury_debt_pages(end=end)
    monkeypatch.setattr(collect_debt, "fetch_debt_page", lambda n: pages[n - 1])
    monkeypatch.setattr(collect_debt, "fetch_series", lambda sid, start: fake_api.fred_debt_gdp_csv(sid))
    monkeypatch.setattr(collect_debt.time, "sleep", lambda s: None)
    assert collect_debt.main() == 0


def run_claims(monkeypatch, **kwargs):
    def fake(series_id, start):
        base = 220000 if series_id == "ICSA" else 1900000
        return fake_api.fred_csv(series_id, base=base, **kwargs)
    monkeypatch.setattr(collect_claims, "fetch_series", fake)
    assert collect_claims.main() == 0


def run_rates(monkeypatch):
    monkeypatch.setattr(collect_rates, "fetch_series", lambda sid, start: fake_api.fred_rates_csv(sid))
    monkeypatch.setattr(collect_rates.time, "sleep", lambda s: None)
    assert collect_rates.main() == 0


def run_tech(monkeypatch, fail=()):
    def fake(sid, start):
        if sid in fail:
            return "<html>error</html>"
        return fake_api.fred_tech_csv(sid)
    monkeypatch.setattr(collect_tech, "fetch_series", fake)
    monkeypatch.setattr(collect_tech, "fetch_bls", lambda ids, start, end, key: fake_api.bls_jolts_response(ids))
    monkeypatch.setattr(collect_tech, "fetch_types_csv", fake_api.indeed_types_csv)
    monkeypatch.setattr(collect_tech.time, "sleep", lambda s: None)
    return collect_tech.main()


def run_treasury(monkeypatch):
    monkeypatch.setattr(collect_treasury, "fetch_curve_csv", fake_api.treasury_curve_csv)
    monkeypatch.setattr(collect_treasury, "fetch_auctions", lambda since: fake_api.treasury_auctions_response())
    monkeypatch.setattr(collect_treasury, "fetch_upcoming", lambda: {"data": []})
    monkeypatch.setattr(collect_treasury, "fetch_announced", lambda: {"data": []})
    monkeypatch.setattr(collect_treasury.time, "sleep", lambda s: None)
    assert collect_treasury.main() == 0


def run_valuation(monkeypatch):
    monkeypatch.setattr(collect_valuation, "fetch_series", lambda sid, start: fake_api.fred_valuation_csv(sid))
    monkeypatch.setattr(collect_valuation.time, "sleep", lambda s: None)
    assert collect_valuation.main() == 0


def run_adp(monkeypatch, missing=()):
    def fetch(sid, start):
        if sid in missing:
            raise RuntimeError(f"Unexpected FRED response for {sid}: 'not found'")
        return fake_api.fred_adp_csv(sid)
    monkeypatch.setattr(collect_adp, "fetch_series", fetch)
    monkeypatch.setattr(collect_adp.time, "sleep", lambda s: None)
    return collect_adp.main()


def run_bea(monkeypatch, gdp, industry):
    monkeypatch.setenv("BEA_API_KEY", "test")
    responses = iter([gdp, industry])
    monkeypatch.setattr(collect_bea, "fetch", lambda *a, **k: next(responses))
    assert collect_bea.main() == 0


# ---------------------------------------------------------------------------
# BLS collection
# ---------------------------------------------------------------------------
def test_parse_bls_skips_annual_and_keeps_missing_months_blank():
    df = collect_bls.parse_bls_response(
        fake_api.bls_response(missing={"cpi": "2025-10"}))
    assert not df["date"].str.endswith("13-01").any()
    months = 5 * 12 + 10
    assert len(df) == months * len(config.BLS_SERIES)
    gap = df[(df["key"] == "cpi") & (df["date"] == "2025-10-01")]
    assert len(gap) == 1 and pd.isna(gap["value"].iloc[0])


def test_parse_bls_raises_on_failed_request():
    with pytest.raises(RuntimeError):
        collect_bls.parse_bls_response({"status": "REQUEST_NOT_PROCESSED", "message": ["bad key"]})
    bad = fake_api.bls_response()
    bad["message"].append("Series does not exist for Series XYZ")
    with pytest.raises(RuntimeError):
        collect_bls.parse_bls_response(bad)


def test_new_month_is_appended_and_revisions_replace_old_values(monkeypatch):
    run_bls(monkeypatch, fake_api.bls_response(end_month=9))
    first = pd.read_csv(config.BLS_RAW_FILE)
    assert first["date"].max() == "2026-09-01"

    revised = fake_api.bls_response(end_month=10, overrides={("nonfarm", "2026-09"): 555.0})
    run_bls(monkeypatch, revised)
    second = pd.read_csv(config.BLS_RAW_FILE)
    assert second["date"].max() == "2026-10-01"
    sep = second[(second["key"] == "nonfarm") & (second["date"] == "2026-09-01")]["value"]
    assert sep.tolist() == [555.0]
    assert not second.duplicated(["series_id", "date"]).any()
    meta = json.loads(config.METADATA_FILE.read_text())
    assert meta["bls"]["latest_period"] == "2026-10-01"


def test_rerun_with_same_data_changes_nothing(monkeypatch):
    response = fake_api.bls_response()
    run_bls(monkeypatch, response)
    process.main()
    before = {p: p.read_bytes() for p in config.DATA_DIR.rglob("*") if p.is_file()}
    run_bls(monkeypatch, response)
    process.main()
    after = {p: p.read_bytes() for p in config.DATA_DIR.rglob("*") if p.is_file()}
    assert before == after


# ---------------------------------------------------------------------------
# Processing: monthly measures
# ---------------------------------------------------------------------------
def test_monthly_measures(monkeypatch):
    run_bls(monkeypatch, fake_api.bls_response(missing={"cpi": "2025-10"}))
    assert process.main() == 0
    m = pd.read_csv(config.MONTHLY_FILE, parse_dates=["date"]).set_index("date")

    # Payroll change is the month-to-month difference (0.5 per month in the fake data).
    assert m["payroll_change"].dropna().round(6).eq(0.5).all()
    # Year-over-year growth matches a hand calculation.
    now, year_ago = m.loc["2026-06-01", "ahe"], m.loc["2025-06-01", "ahe"]
    assert m.loc["2026-06-01", "ahe_yoy"] == pytest.approx((now / year_ago - 1) * 100, abs=1e-3)
    # Real wage growth = wage growth minus inflation.
    row = m.loc["2026-06-01"]
    assert row["real_wage_growth"] == pytest.approx(row["ahe_yoy"] - row["cpi_yoy"], abs=1e-3)
    # A missing CPI month leaves gaps in that month and a year later, not interpolated values.
    assert np.isnan(m.loc["2025-10-01", "cpi_yoy"])
    assert np.isnan(m.loc["2026-10-01", "cpi_yoy"])
    assert not np.isnan(m.loc["2026-09-01", "cpi_yoy"])
    # Latest two payroll months carry the preliminary flag.
    assert m["nonfarm_preliminary"].tail(2).all() and not m["nonfarm_preliminary"].iloc[-3]


# ---------------------------------------------------------------------------
# Weekly claims
# ---------------------------------------------------------------------------
def test_parse_fred_csv_handles_missing_and_old_header():
    text = "DATE,ICSA\n2026-11-21,215000\n2026-11-28,.\n"
    df = collect_claims.parse_fred_csv(text, "ICSA", "initial_claims")
    assert df["date"].tolist() == ["2026-11-21", "2026-11-28"]
    assert df["value"].iloc[0] == 215000 and pd.isna(df["value"].iloc[1])
    with pytest.raises(RuntimeError):
        collect_claims.parse_fred_csv("<html>error</html>", "ICSA", "initial_claims")


def test_claims_collect_and_process(monkeypatch):
    run_claims(monkeypatch, missing=("2025-10-11",))
    run_bls(monkeypatch, fake_api.bls_response())
    process.main()
    w = pd.read_csv(config.CLAIMS_FILE).set_index("date")
    assert w.index.max() == "2026-11-28"
    last_line = fake_api.fred_csv("ICSA").strip().splitlines()[-1]
    assert w.loc["2026-11-28", "initial_claims"] == float(last_line.split(",")[1])
    last4 = w["initial_claims"].tail(4).mean()
    assert w["initial_claims_4wk"].iloc[-1] == pytest.approx(last4, abs=0.1)
    assert np.isnan(w.loc["2025-10-11", "initial_claims"])
    assert np.isnan(w.loc["2025-10-11", "initial_claims_4wk"])      # gap is not averaged over
    meta = json.loads(config.METADATA_FILE.read_text())
    assert meta["claims"]["latest_period"] == "2026-11-28"
    # A rerun with the same data changes nothing.
    before = config.CLAIMS_RAW_FILE.read_bytes()
    run_claims(monkeypatch, missing=("2025-10-11",))
    assert config.CLAIMS_RAW_FILE.read_bytes() == before


# ---------------------------------------------------------------------------
# Interest rates
# ---------------------------------------------------------------------------
def test_rates_collect_and_process(monkeypatch):
    run_rates(monkeypatch)
    run_bls(monkeypatch, fake_api.bls_response())
    process.main()
    r = pd.read_csv(config.RATES_FILE).set_index("date")
    # Only Treasury trading days: no weekends, no market holiday.
    assert "2026-11-28" not in r.index and "2026-11-26" not in r.index
    assert r.index.max() == "2026-12-04"
    row = r.loc["2026-12-04"]
    assert (row["fed_lower"], row["fed_upper"]) == (3.75, 4.00)       # after the cut
    assert r.loc["2026-10-28", "fed_upper"] == 4.25                   # before the cut
    assert row["spread_10y2y"] == pytest.approx(row["y10"] - row["y2"], abs=1e-6)
    assert row["spread_10y3m"] == pytest.approx(row["y10"] - row["y3m"], abs=1e-6)
    meta = json.loads(config.METADATA_FILE.read_text())
    assert meta["rates"]["latest_period"] == "2026-12-04"


def test_rates_survive_one_failed_series(monkeypatch):
    def flaky(sid, start):
        if sid == "DGS30":
            return "<html>temporarily unavailable</html>"
        return fake_api.fred_rates_csv(sid)
    monkeypatch.setattr(collect_rates, "fetch_series", flaky)
    monkeypatch.setattr(collect_rates.time, "sleep", lambda s: None)
    assert collect_rates.main() == 0
    raw = pd.read_csv(config.RATES_RAW_FILE)
    assert "DGS30" not in set(raw["series_id"]) and "DGS10" in set(raw["series_id"])


# ---------------------------------------------------------------------------
# Buffett Indicator
# ---------------------------------------------------------------------------
def test_buffett_indicator_and_estimate(monkeypatch):
    run_valuation(monkeypatch)
    run_bls(monkeypatch, fake_api.bls_response())
    process.main()
    q = pd.read_csv(config.VALUATION_FILE)
    assert q["buffett_pct"].iloc[0] == pytest.approx(50.0, abs=0.01)
    assert q["buffett_pct"].iloc[-1] == pytest.approx(250.0, abs=0.01)
    assert q["quarter"].iloc[-1] == "2026Q2"
    last = q.iloc[-1]
    assert last["buffett_pct"] == pytest.approx(100 * last["equities_t"] / last["gdp_t"], rel=1e-4)
    est = pd.read_csv(config.VALUATION_ESTIMATE_FILE).iloc[0]
    assert est["based_on_quarter"] == "2026Q2" and est["gdp_quarter"] == "2026Q3"
    assert est["index_change_pct"] == pytest.approx(10.0, abs=1e-3)
    # Q2 equities moved up 10%, divided by Q3 GDP (1.5% larger than Q2 GDP).
    assert est["buffett_pct"] == pytest.approx(250.0 * 1.10 / 1.015, rel=1e-3)
    assert est["percentile"] == pytest.approx(100.0)


def test_buffett_estimate_skipped_without_index(monkeypatch):
    def no_index(sid, start):
        if sid == "SP500":
            return "<html>error</html>"
        return fake_api.fred_valuation_csv(sid)
    monkeypatch.setattr(collect_valuation, "fetch_series", no_index)
    monkeypatch.setattr(collect_valuation.time, "sleep", lambda s: None)
    assert collect_valuation.main() == 0
    run_bls(monkeypatch, fake_api.bls_response())
    process.main()
    assert config.VALUATION_FILE.exists() and not config.VALUATION_ESTIMATE_FILE.exists()


# ---------------------------------------------------------------------------
# BEA collection and GDP measures
# ---------------------------------------------------------------------------
def industry_values(n_positive: int, big: tuple = (1.0, 0.6, 0.4)) -> dict:
    codes = list(config.INDUSTRY_GROUPS)
    values = {}
    for i, code in enumerate(codes):
        if i < len(big):
            values[code] = big[i]
        elif i < n_positive:
            values[code] = 0.05
        else:
            values[code] = -0.02
    return values


def test_quarter_labels():
    assert collect_bea.to_quarter_label("2026", "III") == "2026Q3"
    assert collect_bea.to_quarter_label(2026, "4") == "2026Q4"
    assert collect_bea.to_quarter_label("2025", "Q1") == "2025Q1"


def test_gdp_breadth_and_concentration(monkeypatch):
    gdp = fake_api.bea_gdp_response({"2026Q1": -0.5, "2026Q2": 2.1, "2026Q3": 3.0})
    industry = fake_api.bea_industry_response({
        "2026Q1": {c: -0.1 for c in config.INDUSTRY_GROUPS},
        "2026Q2": industry_values(n_positive=15),
    })
    run_bea(monkeypatch, gdp, industry)
    run_bls(monkeypatch, fake_api.bls_response())
    process.main()

    q = pd.read_csv(config.GDP_QUARTERLY_FILE).set_index("quarter")
    contrib = pd.read_csv(config.GDP_CONTRIB_FILE, dtype={"industry_code": str})

    assert set(contrib["industry_code"]) == set(config.INDUSTRY_GROUPS)   # 22 groups, no sub-industries
    assert q.loc["2026Q2", "industries_reported"] == 22
    assert q.loc["2026Q2", "industries_growing"] == 15
    assert q.loc["2026Q2", "breadth_pct"] == pytest.approx(100 * 15 / 22, abs=1e-3)
    total = 1.0 + 0.6 + 0.4 + 12 * 0.05 - 7 * 0.02
    assert q.loc["2026Q2", "top3_share_pct"] == pytest.approx(100 * 2.0 / total, abs=1e-2)
    # Shrinking quarter: concentration is undefined, breadth is zero.
    assert np.isnan(q.loc["2026Q1", "top3_share_pct"])
    assert q.loc["2026Q1", "breadth_pct"] == 0
    # Headline GDP can be a quarter ahead of the industry detail.
    assert q.loc["2026Q3", "gdp_growth"] == 3.0 and np.isnan(q.loc["2026Q3", "breadth_pct"])


def test_industry_fallback_matches_by_description(monkeypatch):
    industry = fake_api.bea_industry_response(
        {"2026Q2": industry_values(n_positive=22)},
        rename_codes={"44RT": "44-45", "GF": "G-FED"},
    )
    run_bea(monkeypatch, fake_api.bea_gdp_response({"2026Q2": 2.0}), industry)
    run_bls(monkeypatch, fake_api.bls_response())
    process.main()
    contrib = pd.read_csv(config.GDP_CONTRIB_FILE, dtype={"industry_code": str})
    fed = contrib[contrib["industry"] == "Federal government"]["contribution"]
    assert len(contrib) == 22
    assert fed.tolist() != [0.5]     # not the "Federal Reserve banks" sub-industry


def test_bea_skips_without_key(monkeypatch):
    monkeypatch.delenv("BEA_API_KEY", raising=False)
    assert collect_bea.main() == 0
    assert not config.BEA_GDP_RAW_FILE.exists()


def test_bea_error_is_reported():
    with pytest.raises(RuntimeError):
        collect_bea.parse_gdp({"BEAAPI": {"Results": {"Error": {"APIErrorDescription": "bad"}}}})


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------
def test_dashboard_renders_every_tab(monkeypatch):
    from streamlit.testing.v1 import AppTest

    run_bls(monkeypatch, fake_api.bls_response(missing={"cpi": "2025-10", "unemployment": "2025-10"}))
    run_claims(monkeypatch)
    run_rates(monkeypatch)
    run_valuation(monkeypatch)
    run_debt(monkeypatch)
    run_treasury(monkeypatch)
    assert run_tech(monkeypatch) == 0
    assert run_adp(monkeypatch) == 0
    run_bea(
        monkeypatch,
        fake_api.bea_gdp_response({"2026Q1": -0.5, "2026Q2": 2.1, "2026Q3": 3.0}),
        fake_api.bea_industry_response({
            "2026Q1": {c: -0.1 for c in config.INDUSTRY_GROUPS},
            "2026Q2": industry_values(n_positive=15),
        }),
    )
    process.main()

    at = AppTest.from_file(str(config.ROOT / "app.py"), default_timeout=180).run()
    assert not at.exception, at.exception
    assert len(at.tabs) == 12
    debt_tab = next(t for t in at.tabs if t.label == "Federal debt")
    debt_metrics = {m.label: m.value for m in debt_tab.metric}
    assert debt_metrics["Total federal debt, Dec 3, 2026"] == "$48.12T"
    assert debt_metrics["Added in the last 12 months"] == "+$1.30T"
    assert debt_metrics["Added this fiscal year (FY2027)"] == "+$230B"
    insights_tab = at.tabs[1]
    assert insights_tab.label == "Insights"
    badges = [b.proto.body for b in insights_tab.get("badge")] if insights_tab.get("badge") else []
    md = " ".join(m.value for m in insights_tab.markdown)
    assert "GDP growth: broad or narrow?" in md and "Yield curve" in md
    assert md.count("Job growth") >= 2        # one card per period
    assert md.count("Buffett Indicator") >= 2
    assert md.count("Federal debt added") >= 2   # one debt card per period
    assert len(at.metric) >= 9
    assert at.metric[0].value.endswith("K")
    assert at.metric[2].label.startswith("Jobless claims") and at.metric[2].value.endswith("K")

    # Every chart is a D3 component; heat maps are present on four tabs.
    charts = at.get("iframe")
    assert len(charts) >= 25
    html = " ".join(c.proto.srcdoc for c in charts)
    assert html.count('const KIND = "heatmap"') == 12                # borrowing calendar, industry openings, three tech heat maps
    assert '"band": {' in html and '"xType": "point"' in html   # Fed range band and yield curve
    labels = [m.label for m in at.metric]
    assert "Fed funds target range" in labels
    assert [m.value for m in at.metric if m.label == "Fed funds target range"] == ["3.75\u20134.00%"]
    assert "Not published" in html            # missing CPI month is hatched, not filled

    rates_tab = next(t for t in at.tabs if t.label == "Interest rates")
    assert "All Treasury yields and auction dates" in [h.value for h in rates_tab.subheader]
    tables = [d.value for d in rates_tab.dataframe]
    ttable = next(t for t in tables if "Last auction" in t.columns)
    assert len(ttable) == 14
    assert "Highest" not in ttable.columns
    assert {"Last auction", "Next auction (announced)", "Predicted next auction"} <= set(ttable.columns)

    tech_tab = next(t for t in at.tabs if t.label == "Job openings")
    tech_metrics = {m.label: m.value for m in tech_tab.metric}
    assert tech_metrics["New tech jobs, Nov 2026"] == "+2.0K"
    assert tech_metrics["Tech jobs added, last 12 months"] == "+24K"
    assert tech_metrics["Tech job openings, Oct 2026"].endswith("K")
    assert tech_metrics["Job openings, Oct 2026"] == "7.00M"
    assert tech_metrics["Job types with growing demand"] == "2 of 4"
    soft = next(v for k, v in tech_metrics.items() if k.startswith("Software job postings vs. Feb 2020, week of Dec 19"))
    assert soft.endswith("%") and soft[0] in "+-"

    # Changing the quarter and the date range reruns cleanly.
    at.selectbox[0].set_value("2026Q1").run()
    at.slider[0].set_value((date(2022, 1, 1), date(2026, 10, 1))).run()
    assert not at.exception, at.exception


def test_dashboard_without_data_shows_instructions():
    from streamlit.testing.v1 import AppTest

    at = AppTest.from_file(str(config.ROOT / "app.py"), default_timeout=180).run()
    assert not at.exception
    assert "No data yet" in at.info[0].value


# ---------------------------------------------------------------------------
# Federal debt
# ---------------------------------------------------------------------------
def test_debt_collection_keeps_whole_millions_and_split(monkeypatch):
    run_debt(monkeypatch)
    raw = config.DEBT_RAW_FILE.read_text().splitlines()
    assert raw[0] == "date,total_m,public_m,intragov_m"
    assert raw[1] == "1993-04-01,4200000,,"                # no split reported before 2001
    assert raw[-1] == "2026-12-03,48125000,38500000,9625000"
    meta = json.loads(config.METADATA_FILE.read_text())
    assert meta["debt"]["latest_period"] == "2026-12-03"
    assert meta["debt_gdp"]["latest_period"] == "2026-07-01"
    before = config.DEBT_RAW_FILE.read_text()
    run_debt(monkeypatch)                                   # a second run changes nothing
    assert config.DEBT_RAW_FILE.read_text() == before


def test_debt_pace_and_debt_to_gdp(monkeypatch):
    run_debt(monkeypatch)
    run_valuation(monkeypatch)                              # supplies nominal GDP
    daily, monthly, quarterly, summary = process.build_debt(
        pd.read_csv(config.DEBT_RAW_FILE), pd.read_csv(config.DEBT_GDP_RAW_FILE),
        pd.read_csv(config.VALUATION_RAW_FILE))
    s = summary.iloc[0]
    # $5 billion every business day.
    assert s["change_day_b"] == pytest.approx(5.0)
    assert s["added_12m_b"] == pytest.approx(261 * 5.0)     # business days in the last 365 days
    assert s["added_fytd_b"] == pytest.approx(46 * 5.0)     # Oct 1 to Dec 3, 2026
    assert s["fiscal_year"] == 2027
    assert s["per_day_b"] == pytest.approx(1305 / 365, abs=0.01)
    assert s["days_per_trillion"] == round(1000 / s["per_day_b"])
    assert s["milestone_t"] == 48 and s["milestone_date"] <= "2026-12-03"
    gdp_b = pd.read_csv(config.VALUATION_RAW_FILE).query("key == 'gdp_nominal'")["value"].iloc[-1]
    assert s["debt_gdp_est_pct"] == pytest.approx(100 * 48125.0 / gdp_b, abs=0.01)
    assert s["official_quarter"] == "2026Q3" and s["official_total_pct"] == pytest.approx(120.0)
    # Months: end-of-month debt and the change from the month before, tagged by fiscal year.
    nov = monthly[monthly["date"] == "2026-11-01"].iloc[0]
    assert nov["added_b"] == pytest.approx(21 * 5.0)        # 21 business days in Nov 2026
    assert nov["fiscal_year"] == 2027
    assert monthly[monthly["date"] == "2026-09-01"]["fiscal_year"].iloc[0] == 2026
    assert quarterly["quarter"].iloc[-1] == "2026Q3"
    assert pd.isna(daily["public_b"].iloc[0]) and daily["public_b"].iloc[-1] == pytest.approx(38500.0)


def test_debt_treasury_error_is_reported():
    with pytest.raises(RuntimeError):
        collect_debt.parse_debt([{"error": "bad request"}])


# ---------------------------------------------------------------------------
# Tech jobs
# ---------------------------------------------------------------------------
def test_tech_collect_and_process(monkeypatch):
    assert run_tech(monkeypatch) == 0
    raw = pd.read_csv(config.TECH_RAW_FILE)
    assert set(raw["key"]) == set(config.TECH_ALL_KEYS)
    post = raw[raw["key"] == "softdev_postings"]["value"]
    assert (post.round(1) == post).all()                 # Indeed values kept to one decimal
    meta = json.loads(config.METADATA_FILE.read_text())
    assert meta["tech"]["latest_period"] == "2026-12-19"

    monthly, daily = process.build_tech(raw)
    m = monthly.set_index("date")
    assert m.loc["2026-11-01", "compsys_change"] == pytest.approx(2.0)
    assert m.loc["2026-11-01", "compsys_change_3mo"] == pytest.approx(2.0)
    assert np.isnan(m.loc["2026-11-01", "info_openings"])  # JOLTS runs a month behind
    assert m.loc["2026-10-01", "info_openings"] > 0
    assert not np.isnan(m.loc["2026-12-01", "softdev_postings_avg"])
    assert daily["date"].iloc[0] == "2020-02-01" and daily["date"].iloc[-1] == "2026-12-19"

    before = config.TECH_RAW_FILE.read_text()
    assert run_tech(monkeypatch) == 0                     # a second run changes nothing
    assert config.TECH_RAW_FILE.read_text() == before


def test_tech_keeps_going_when_one_series_fails(monkeypatch):
    assert run_tech(monkeypatch, fail=("USINFO",)) == 1   # step is flagged, other series saved
    raw = pd.read_csv(config.TECH_RAW_FILE)
    assert "emp_info" not in set(raw["key"]) and "emp_compsys" in set(raw["key"])
    monthly, _ = process.build_tech(raw)
    assert monthly["info_change"].isna().all()


def test_job_types_and_industry_openings(monkeypatch):
    assert run_tech(monkeypatch) == 0
    raw = pd.read_csv(config.JOB_TYPES_RAW_FILE)
    assert set(raw["category"]) == {"Software Development", "Data & Analytics", "Nursing", "Retail"}
    assert raw["date"].min() >= config.JOB_TYPES_START and raw["date"].max() == "2026-12-04"
    assert raw.groupby(["category", "variable"]).size().max() < 400                   # one row a week
    monthly, latest = process.build_job_types(raw)
    assert list(latest["category"]) == ["Nursing", "Software development", "Data and analytics", "Retail"]
    assert latest.set_index("category")["is_tech"].to_dict() == {
        "Nursing": False, "Software development": True, "Data and analytics": True, "Retail": False}
    sd = latest.set_index("category").loc["Software development"]
    assert sd["total_vs_year_ago_pct"] == pytest.approx(10.0, abs=0.3)
    assert latest.set_index("category").loc["Retail", "total_vs_year_ago_pct"] < 0
    m = monthly[monthly["category"] == "Software development"].set_index("date")
    assert m.loc["2026-11-01", "new_yoy"] == pytest.approx(10.0, abs=0.5)

    jolts = process.build_jolts(pd.read_csv(config.JOLTS_RAW_FILE))
    assert set(jolts["key"]) == set(config.JOLTS_INDUSTRIES)
    total = jolts[jolts["key"] == "total"].set_index("date")
    assert total.loc["2026-10-01", "openings"] == pytest.approx(7000 + 10 % 6)
    assert jolts.loc[jolts["key"] == "information", "industry"].iloc[0] == "Information (tech and media)"


def test_jolts_keeps_going_without_one_industry(monkeypatch):
    monkeypatch.setattr(collect_tech, "fetch_series", lambda sid, start: fake_api.fred_tech_csv(sid))
    monkeypatch.setattr(collect_tech, "fetch_bls", lambda ids, s, e, k: fake_api.bls_jolts_response(
        ids, skip=("JTS110099000000000JOL",)))
    monkeypatch.setattr(collect_tech, "fetch_types_csv", fake_api.indeed_types_csv)
    monkeypatch.setattr(collect_tech.time, "sleep", lambda s: None)
    assert collect_tech.main() == 1                                     # flagged, rest saved
    keys = set(pd.read_csv(config.JOLTS_RAW_FILE)["key"])
    assert "mining" not in keys and "total" in keys


# ---------------------------------------------------------------------------
# ADP National Employment Report
# ---------------------------------------------------------------------------
def test_adp_collects_and_shapes(monkeypatch):
    import adp
    assert run_adp(monkeypatch, missing={"ADPMINDOTHSRVNERSA"}) == 0     # an optional series may be gone
    meta = json.loads(config.METADATA_FILE.read_text())
    assert meta["adp"]["latest_period"] == "2026-12-19"
    raw = adp.load()
    m, w = adp.monthly(raw), adp.weekly(raw)
    assert m["adp_change"].iloc[-1] == pytest.approx(40)                 # thousands
    assert w["change_4wk"].iloc[-1] == pytest.approx(30)
    ind = adp.latest_breakdown(raw, config.ADP_INDUSTRIES)
    assert len(ind) == len(config.ADP_INDUSTRIES) - 1 and ind["change"].eq(3).all()
    assert len(adp.latest_breakdown(raw, config.ADP_SIZES)) == 5
    assert run_adp(monkeypatch) >= 0 and json.loads(config.METADATA_FILE.read_text())["adp"]


def test_adp_requires_the_totals(monkeypatch):
    with pytest.raises(RuntimeError):
        run_adp(monkeypatch, missing={"ADPMNUSNERSA"})
