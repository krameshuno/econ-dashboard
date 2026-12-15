"""Treasury yield table: parsing the yield curve and auctions, and building the table."""

from datetime import date

import pandas as pd

import collect_treasury
import config
import treasury
from tests import fake_api

TODAY = date(2026, 12, 15)


def test_curve_headers_cover_every_maturity():
    assert treasury.curve_key("1.5 Month") == "1.5 Mo"
    assert treasury.curve_key("10 Yr") == "10 Yr"
    assert treasury.curve_key("Date") is None
    curve = treasury.parse_curve_csv(fake_api.treasury_curve_csv(2026))
    assert list(curve.columns) == treasury.CURVE_COLUMNS
    assert curve["date"].tolist() == ["2026-12-10", "2026-12-11"]     # oldest first
    assert curve["1.5 Mo"].iloc[-1] == 4.32 and curve["20 Yr"].iloc[-1] == 5.35


def test_auction_terms_map_to_standard_maturities():
    assert treasury.match_maturity("13-Week") == "3 Mo"
    assert treasury.match_maturity("52-Week") == "1 Yr"
    assert treasury.match_maturity("9-Year 11-Month") == "10 Yr"      # reopened 10-year note
    assert treasury.match_maturity("42-Day") is None
    auctions = treasury.parse_auctions(fake_api.treasury_auctions_response())
    assert set(auctions["maturity"]) == {"3 Mo", "6 Mo", "10 Yr", "30 Yr", "2 Yr", "20 Yr"}
    assert "5 Yr" not in set(auctions["maturity"])                    # TIPS left out


def test_table_marks_the_highest_yield_and_next_auctions():
    curve = treasury.parse_curve_csv(fake_api.treasury_curve_csv(2026))
    auctions = treasury.parse_auctions(fake_api.treasury_auctions_response())
    table = treasury.build_table(curve, auctions, TODAY).set_index("maturity")
    assert len(table) == 14
    assert table["highest"].sum() == 1 and table.loc["20 Yr", "highest"]
    assert round(table.loc["20 Yr", "change"], 2) == 0.02
    assert table.loc["3 Mo", "next_auction"] == date(2026, 12, 15)    # today's auction counts as next
    assert table.loc["3 Mo", "last_auction"] == date(2026, 12, 8)
    assert table.loc["2 Yr", "next_auction"] == date(2026, 12, 17)
    assert not table.loc["2 Yr", "next_estimated"]
    assert table.loc["20 Yr", "next_auction"] is None                 # not announced: no guess
    assert table.loc["7 Yr", "next_auction"] is None
    assert table.loc["20 Yr", "predicted_next"] == date(2026, 12, 17)   # Nov 19 + 1 month, same weekday
    assert table.loc["7 Yr", "predicted_next"] is None                  # no auction on file at all
    assert table.loc["1 Yr", "schedule"] == "Every 4 weeks" and table.loc["3 Mo", "schedule"] == "Weekly"


def test_weekly_bill_estimate_steps_past_today():
    assert treasury.estimate_next(date(2026, 10, 22), ("weeks", 1), TODAY) == date(2026, 12, 17)


def test_collector_writes_both_files(monkeypatch):
    monkeypatch.setattr(collect_treasury, "fetch_curve_csv", fake_api.treasury_curve_csv)
    monkeypatch.setattr(collect_treasury, "fetch_auctions", lambda since: fake_api.treasury_auctions_response())
    monkeypatch.setattr(collect_treasury, "fetch_announced", lambda: treasury.from_treasurydirect([
        {"auctionDate": "2026-12-22T00:00:00", "securityType": "Note", "securityTerm": "7-Year", "tips": "No"},
        {"auctionDate": "2026-12-18T00:00:00", "securityType": "TIPS", "securityTerm": "5-Year", "tips": "Yes"}]))
    monkeypatch.setattr(collect_treasury, "fetch_upcoming", lambda: {"data": [
        {"auction_date": "2026-12-21", "security_type": "Bill", "security_term": "4-Week"},
        {"auction_date": "2026-12-17", "security_type": "Note", "security_term": "2-Year"}]})
    monkeypatch.setattr(collect_treasury.time, "sleep", lambda s: None)
    assert collect_treasury.main(TODAY) == 0
    curve = pd.read_csv(config.TREASURY_CURVE_RAW_FILE)
    assert curve["date"].tolist() == ["2025-12-31", "2026-12-10", "2026-12-11"]
    auctions = pd.read_csv(config.TREASURY_AUCTIONS_RAW_FILE)
    assert len(auctions) == 10                                         # the 2-year appears once; TIPS left out
    assert "2026-12-22" in auctions.loc[auctions["maturity"] == "7 Yr", "auction_date"].tolist()
    assert "2026-12-21" in auctions.loc[auctions["maturity"] == "1 Mo", "auction_date"].tolist()


def test_collector_keeps_going_when_one_source_fails(monkeypatch):
    def broken(year):
        raise RuntimeError("Treasury site down")
    monkeypatch.setattr(collect_treasury, "fetch_curve_csv", broken)
    monkeypatch.setattr(collect_treasury, "fetch_auctions", lambda since: fake_api.treasury_auctions_response())
    monkeypatch.setattr(collect_treasury, "fetch_upcoming", lambda: {"data": []})
    monkeypatch.setattr(collect_treasury, "fetch_announced", lambda: {"data": []})
    assert collect_treasury.main(TODAY) == 1
    assert config.TREASURY_AUCTIONS_RAW_FILE.exists()
