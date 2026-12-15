"""Parse the Treasury's yield curve and auction calendar, and build the yield table.

Shared by collect_treasury.py (parsing) and app.py (the table on the Interest rates tab).
"""

from __future__ import annotations

import io
import re
from datetime import date, timedelta

import pandas as pd

import config

MATURITY_KEYS = list(config.TREASURY_MATURITIES)
CURVE_COLUMNS = ["date", *MATURITY_KEYS]
AUCTION_COLUMNS = ["auction_date", "maturity", "security_type", "security_term", "cusip"]

_HEADER = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*(mo|mos|month|months|yr|yrs|year|years)\b", re.I)
_TERM_PART = re.compile(r"(\d+(?:\.\d+)?)\s*-?\s*(day|week|month|year)s?", re.I)


def curve_key(header: str) -> str | None:
    """'1.5 Month' -> '1.5 Mo', '10 Yr' -> '10 Yr'; anything else -> None."""
    m = _HEADER.match(header)
    if not m:
        return None
    number = m.group(1).rstrip("0").rstrip(".") if "." in m.group(1) else m.group(1)
    unit = "Mo" if m.group(2).lower().startswith("mo") else "Yr"
    key = f"{number} {unit}"
    return key if key in config.TREASURY_MATURITIES else None


def parse_curve_csv(text: str) -> pd.DataFrame:
    """The Treasury's daily par yield curve CSV -> one row per day, one column per maturity."""
    raw = pd.read_csv(io.StringIO(text))
    if "Date" not in raw.columns:
        raise RuntimeError(f"Unexpected Treasury yield curve file: columns {list(raw.columns)[:6]}")
    out = pd.DataFrame({"date": pd.to_datetime(raw["Date"], format="mixed").dt.strftime("%Y-%m-%d")})
    for col in raw.columns:
        key = curve_key(str(col))
        if key:
            out[key] = pd.to_numeric(raw[col], errors="coerce")
    for key in MATURITY_KEYS:
        if key not in out:
            out[key] = float("nan")
    return out[CURVE_COLUMNS].sort_values("date").reset_index(drop=True)


def term_years(term: str) -> float | None:
    """'13-Week' -> 0.25, '9-Year 10-Month' -> 9.83 (a reopened 10-year note)."""
    total = 0.0
    found = False
    for number, unit in _TERM_PART.findall(term or ""):
        found = True
        n = float(number)
        unit = unit.lower()
        total += n / 365 if unit == "day" else n / 52 if unit == "week" else n / 12 if unit == "month" else n
    return total if found else None


def match_maturity(term: str) -> str | None:
    """The standard maturity an auctioned term belongs to, within 10 percent; else None."""
    if re.search(r"\bday", term or "", re.I):      # only cash management bills are sold in days
        return None
    years = term_years(term)
    if not years:
        return None
    key, (target, _) = min(config.TREASURY_MATURITIES.items(), key=lambda kv: abs(kv[1][0] - years))
    return key if abs(target - years) <= 0.10 * target else None


def _is_plain(rec: dict) -> bool:
    """Skip TIPS, floating rate notes, and cash management bills: the curve has none of them."""
    for flag in ("inflation_index_security", "floating_rate", "cash_management_bill_ind", "cash_management_bill_cmb"):
        if str(rec.get(flag, "")).strip().lower() == "yes":
            return False
    kind = f"{rec.get('security_type', '')} {rec.get('type', '')}".upper()
    return not any(tag in kind for tag in ("TIPS", "FRN", "CMB", "CASH MANAGEMENT"))


def from_treasurydirect(records: list) -> dict:
    """TreasuryDirect's records -> the Fiscal Data field names parse_auctions reads.
    Field names are matched without regard to case or underscores."""
    def get(r, *names):
        norm = {k.lower().replace("_", ""): v for k, v in r.items()}
        for n in names:
            v = norm.get(n.lower().replace("_", ""))
            if v not in (None, ""):
                return v
        return ""
    out = []
    for r in records or []:
        out.append({"auction_date": str(get(r, "auctionDate", "auction_date", "competitiveAuctionCloseDate"))[:10] or None,
                    "security_type": get(r, "securityType"), "type": get(r, "type"),
                    "security_term": get(r, "securityTerm"), "cusip": get(r, "cusip"),
                    "inflation_index_security": get(r, "tips", "inflationIndexSecurity"),
                    "floating_rate": get(r, "floatingRate"),
                    "cash_management_bill_cmb": get(r, "cashManagementBillCMB", "cmb")})
    return {"data": out}


def _term(rec: dict) -> str:
    """The term actually sold. Reopened bills are often sold as shorter bills (a 26-week bill
    reopened as a 13-week bill), so security_term wins; a reopened note's remaining term
    ('9-Year 11-Month') still maps to its standard maturity."""
    for field in ("security_term", "security_term_week_year", "original_security_term"):
        value = str(rec.get(field) or "").strip()
        if value and value.lower() != "null":
            return value
    return ""


def parse_auctions(payload: dict, skipped: dict | None = None) -> pd.DataFrame:
    """Fiscal Data auctions_query or upcoming_auctions response -> one row per plain bill,
    note, or bond auction. `skipped`, when given, counts what was left out and why."""
    if "data" not in payload:
        raise RuntimeError(f"Unexpected Treasury auctions response: {str(payload)[:200]}")
    rows = []
    for rec in payload["data"]:
        term = _term(rec)
        if not _is_plain(rec):
            reason = "TIPS, FRN, or cash management bill"
        elif rec.get("auction_date") in (None, "", "null"):
            reason = "no auction date"
        elif match_maturity(term) is None:
            reason = f"term '{term}' matches no maturity"
        else:
            reason = None
        if reason:
            if skipped is not None:
                skipped[reason] = skipped.get(reason, 0) + 1
            continue
        when = rec["auction_date"]
        key = match_maturity(term)
        rows.append({"auction_date": when, "maturity": key, "security_type": rec.get("security_type", ""),
                     "security_term": term, "cusip": rec.get("cusip", "")})
    df = pd.DataFrame(rows, columns=AUCTION_COLUMNS)
    return df.drop_duplicates().sort_values(["auction_date", "maturity"]).reset_index(drop=True)


def estimate_next(last: date, cadence: tuple[str, int], today: date) -> date:
    """The next regular auction on or after today, stepping from the last one on file.
    Weekly and every-4-weeks bills keep their weekday; monthly notes and bonds land on the
    same weekday nearest the same day of the month."""
    unit, n = cadence
    if unit == "weeks":
        step = timedelta(weeks=n)
        nxt = last + step
        while nxt < today:
            nxt += step
        return nxt
    months = 1
    while True:
        target = (pd.Timestamp(last) + pd.DateOffset(months=months * n)).date()
        shift = (last.weekday() - target.weekday() + 3) % 7 - 3      # nearest same weekday, -3..+3 days
        nxt = target + timedelta(days=shift)
        if nxt >= today:
            return nxt
        months += 1


def build_table(curve: pd.DataFrame | None, auctions: pd.DataFrame | None, today: date) -> pd.DataFrame:
    """One row per maturity: latest yield, change from the day before, last and next auction."""
    rows = []
    latest = prev = None
    if curve is not None and not curve.empty:
        c = curve.sort_values("date").dropna(subset=MATURITY_KEYS, how="all")
        if len(c):
            latest = c.iloc[-1]
            prev = c.iloc[-2] if len(c) > 1 else None
    a = None
    if auctions is not None and not auctions.empty:
        a = auctions.copy()
        a["auction_date"] = pd.to_datetime(a["auction_date"]).dt.date
    for key, (_, sold_as) in config.TREASURY_MATURITIES.items():
        y = latest[key] if latest is not None else float("nan")
        p = prev[key] if prev is not None else float("nan")
        last_auction = next_auction = None
        estimated = False
        if a is not None:
            mine = a.loc[a["maturity"] == key, "auction_date"]
            past = mine[mine < today]
            ahead = mine[mine >= today]
            last_auction = past.max() if len(past) else None
            next_auction = ahead.min() if len(ahead) else None
        predicted = estimate_next(last_auction, config.TREASURY_CADENCE[key], today) if last_auction else None
        unit, n = config.TREASURY_CADENCE[key]
        schedule = ("Weekly" if (unit, n) == ("weeks", 1) else f"Every {n} weeks" if unit == "weeks" else "Monthly")
        rows.append({"maturity": key, "sold_as": sold_as, "yield": y,
                     "change": (y - p) if pd.notna(y) and pd.notna(p) else float("nan"),
                     "schedule": schedule, "last_auction": last_auction, "next_auction": next_auction,
                     "next_estimated": estimated, "predicted_next": predicted})
    table = pd.DataFrame(rows)
    table["highest"] = False
    if table["yield"].notna().any():
        table.loc[table["yield"] == table["yield"].max(), "highest"] = True
    table.attrs["as_of"] = latest["date"] if latest is not None else None
    return table


def maturity_label(key: str) -> str:
    """'1.5 Mo' -> '1.5-month', '10 Yr' -> '10-year'."""
    number, unit = key.split()
    return f"{number}-{'month' if unit == 'Mo' else 'year'}"
